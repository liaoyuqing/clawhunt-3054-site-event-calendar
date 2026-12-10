# 活动日历查询接口（site events API）

对外只读接口，数据源是**读模型表** `site_event_view`（由活动同步服务写入，本仓库只读）：

- `GET /api/site/events`：按 `month`（默认当月，允许当月 −6 ~ +12）、`event_type`（可多选 `public` / `member_only` / `closed_door`，重复参数或逗号分隔均可）、
  `industry_tag` 过滤；`view=calendar`（默认）按日期分组，`view=list` 分页。闭门会（`closed_door`）可落库，
  但站内一律不暴露：不在日历与列表中，详情返回 `404`，作为 `event_type` 取值时返回 `200` 空结果。
- `GET /api/site/events/{id}`：单个活动详情（11 类业务字段 + 小程序链接）；`{id}` 是读模型主键，可选 `org_id`/`site_id` 做租户对照。

技术栈：Python 3.11+ / FastAPI 0.115 / SQLAlchemy 2.0 / Alembic 1.14 / psycopg 3；SQLite 可直接跑（演示与单测默认档），
PostgreSQL 16 实测档见下文。

## 目录

```
app/
  config.py   环境变量读取（数据库 URL、小程序链接 base/path、站点租户 SITE_ORG_ID/SITE_SITE_ID）
  db.py       engine / session 工厂 / DeclarativeBase
  models.py   site_event_view 读模型（20 列、2 个枚举、唯一约束与索引）
  timeutil.py 北京时间（+08:00）工具：iso_beijing、month_bounds
  schemas.py  响应模型、月份窗口常量、错误信封、mini_program_link 解析
  service.py  查询层：过滤、日历分组、分页、capacity_status 覆盖、按 id 取行
  main.py     FastAPI 应用工厂、两个路由、统一错误处理
alembic/      迁移（upgrade 建表 + PG 原生枚举，downgrade 反向清理）
tests/        pytest：月份窗口、日历视图、列表分页、event_type 参数写法、详情、闭门会落库但不暴露、时间格式、服务规则、租户范围、
              SQLite CHECK 约束、OpenAPI、迁移
docs/openapi.json     导出的 OpenAPI 3.1 文档
docs/evidence/*.txt   真实运行记录（命令 + 原始输出 + EXIT=）
scripts/export_openapi.py 导出 openapi.json
scripts/pg_smoke.py        PostgreSQL 16 端到端冒烟（迁移→造数→HTTP→降级）
scripts/capture_evidence.py 重跑并重写 docs/evidence/；仓库根目录的 repro.py（正文附同一份）是离线复现脚本
```

## 环境准备

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

不设 `SITE_EVENT_DATABASE_URL` 时默认落到仓库根目录的 `site_event.db`（SQLite），适合本地演示。
生产/验收请设置：

| 变量 | 说明 |
| --- | --- |
| `SITE_EVENT_DATABASE_URL` | 读模型库连接串（PostgreSQL：`postgresql+psycopg://…`） |
| `SITE_ORG_ID` | 本部署所属组织的 UUID；请求不带 `org_id` 时用它，带了但不一致返回 403 |
| `SITE_SITE_ID` | 本部署所属站点的 UUID；请求不带 `site_id` 时用它，带了但不一致返回 403 |
| `SITE_SINGLE_TENANT_READS` | 默认 `false`：既没配置租户、请求也没带参数时**拒绝读取**（列表/日历 200 但空结果，详情 404）。单租户部署显式设为 `true` 后才不加租户过滤 |
| `MINI_PROGRAM_LINK_BASE` | 小程序链接 base；不设则详情 `mini_program_link` 为 `null` |
| `MINI_PROGRAM_LINK_PATH` | 默认 `/pages/events/detail?event_id={event_id}` |
| `SITE_EVENT_TEST_DATABASE_URL` | 仅测试用；设置后 pytest 在 PostgreSQL 上跑（每个测试进程一个独立 schema，跑完即删） |
| `SITE_EVENT_TEST_SCHEMA` | 可选，固定测试 schema 名（默认 `site_event_test_<进程随机后缀>`，便于多人共用同一测试库并行跑） |

## 运行

```powershell
$env:SITE_EVENT_DATABASE_URL="postgresql+psycopg://<user>:<pwd>@<host>:<port>/<db>?options=-csearch_path%3D<schema>"
.venv\Scripts\python.exe -m alembic upgrade head      # 建读模型
.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

接口文档：运行后 `/docs`、`/openapi.json`；离线版本见 `docs/openapi.json`。

## 测试

```powershell
# SQLite 档（默认，无外部依赖）：105 passed, 1 skipped（UTC timestamptz 往返只能在 PG 验证）
# PostgreSQL 16 档（同一套用例，每个测试进程自建一个 site_event_test_<随机后缀> schema，并发跑互不干扰）
# 实测 99 passed, 7 skipped（SQLite 专属的 CHECK 约束用例在 PG 上跳过）
$env:SITE_EVENT_TEST_DATABASE_URL="postgresql+psycopg://…"
.venv\Scripts\python.exe -m pytest -p no:cacheprovider

# 端到端冒烟（迁移→造数→HTTP→downgrade→删 schema），需要 SITE_EVENT_DATABASE_URL
.venv\Scripts\python.exe scripts/pg_smoke.py

# 一键重写证据文件
.venv\Scripts\python.exe scripts/capture_evidence.py

# 离线复现（正文附同一份脚本）：在仓库根目录存为 repro.py 后运行，打印 REPRO_ITEMS 4 / REPRO_OK
# 脚本把库建在 tempfile.mkdtemp() 的临时目录，finally 里 dispose + rmtree，退出后工作目录不留 .db
.venv\Scripts\python.exe repro.py
```

## 行为约定

- `month`：`YYYY-MM`，缺省为北京时间当月；可查范围是当月 −6 到 +12，越界返回 `422`（`month_out_of_range`），
  格式非法返回 `422`（`invalid_month_format`）。
- `event_type`：重复参数（`?event_type=public&event_type=member_only`）与标准逗号写法（`?event_type=public,member_only`，元素前后空格会被去掉）等价，返回同一批行；空值（`?event_type=`、尾随逗号）、未知值（`foo`、`secret_gala`）、空格分隔（`public member_only`）一律 `422 invalid_parameter`——未知筛选值不会被静默丢弃。`closed_door` 是合法取值但不列出任何行：`?event_type=closed_door` → `200` 空页，`?event_type=public,closed_door` 只返回 `public`。
- 租户范围：`org_id` / `site_id` 是**可选**的对照参数（不属于本单需求列出的筛选参数）。不带时用环境变量
  `SITE_ORG_ID` / `SITE_SITE_ID`；带了但不等于配置值返回 `403 tenant_mismatch`（防止跨租户枚举）；
  两边都没有时**默认拒绝**（列表/日历 200 但 `items=[] total=0`、详情 404），只有显式 `SITE_SINGLE_TENANT_READS=true` 的单租户部署才不加租户过滤；**只带其中一个**返回 `422 invalid_parameter`（`org_id and site_id must be provided together`），不会拿配置去补另一半。查询始终同时按 org_id + site_id 精确过滤。
- `industry_tag`：对 JSON 数组做「引号内精确匹配」，标签位于数组首位、中间、末位都命中（三条 LIKE 分别对应），`ai` 不会命中 `aiot`，大小写不敏感。
- `view=calendar`：返回 `dates: {"YYYY-MM-DD": [摘要…]}`，同一天按开始时间升序，日期键为北京日期。
- `view=list`：`page`（≥1）、`page_size`（1~30，默认 10）；超过 30 **直接 422** 而不是静默截断，避免调用方误以为拿到全量；
  日历视图不分页，返回整月。
- 详情：`id` 为读模型主键（UUID），不存在 / 已软删 / 格式非法 / 非本租户一律 `404`。详情同样接受可选 `org_id`/`site_id`：不带时按 `SITE_ORG_ID`/`SITE_SITE_ID` 过滤，带了但属于别的租户返回与「不存在」逐字节相同的 `404`（不泄露存在性），只带一个参数返回 `422`；部署未配置租户且请求未带参数时按 `SITE_SINGLE_TENANT_READS` 决定是 404（默认）还是不加过滤（`tests/test_detail_tenant_scope.py` 五条用例）。**闭门会与会员专享是两件事**：`member_only` 是站内可见的会员专享活动，列表与详情都正常返回（详情 200）；`closed_door` 是闭门会，读模型与 PostgreSQL 原生枚举都接受它落库，但查询层对 `calendar` / `list` 一律追加 `event_type IN ('public','member_only')`，详情对 `closed_door` 行返回与「id 不存在」完全一致的 `404`，`event_type=closed_door` 作为查询参数是 `200` 空页（`tests/test_closed_door_404.py` 六条用例从存储、列表、详情、参数四个面钉住）。
- `capacity_status`：`end_at` 已过的活动一律返回 `ended`（不信任同步列的旧值）。
- 所有时间字段为带偏移的 ISO 8601，固定 `+08:00`。
- 错误信封统一为 `{"error": {"code": ..., "message": ...}}`。
