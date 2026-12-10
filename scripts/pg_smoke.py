"""End-to-end smoke against PostgreSQL 16: alembic upgrade -> seed -> HTTP -> downgrade.

Runs the real migration and the real FastAPI app (via TestClient) against the database
pointed to by SITE_EVENT_DATABASE_URL, inside a dedicated schema that is dropped at the end.
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.main import create_app  # noqa: E402
from app.models import SiteEventView  # noqa: E402
from app.timeutil import BEIJING  # noqa: E402

SCHEMA = "site_event_smoke"


def main() -> int:
    base_url = os.environ["SITE_EVENT_DATABASE_URL"]
    # Everything below runs inside SCHEMA: the connection option keeps search_path on every connection.
    scoped_url = base_url.split("?")[0] + "?options=-csearch_path%3D" + SCHEMA
    connect_args = {"options": f"-csearch_path={SCHEMA}"}

    admin = create_engine(base_url)
    with admin.begin() as conn:
        print("server version:", conn.execute(text("SHOW server_version")).scalar())
        print("pgvector:", [r[0] for r in conn.execute(text("SELECT extname FROM pg_extension"))])
        conn.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
        conn.execute(text(f"CREATE SCHEMA {SCHEMA}"))
    admin.dispose()

    engine = create_engine(base_url.split("?")[0], connect_args=connect_args)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.cmd_opts = argparse.Namespace(x=[f"db_url={scoped_url}"])
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        print("alembic head:", conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all())
    with engine.connect() as conn:
        types = [r[0] for r in conn.execute(text("SELECT typname FROM pg_type WHERE typname LIKE 'site_event_%'"))]
        tables = [r[0] for r in conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"))]
        print("tables:", tables)
        print("enum types:", sorted(t for t in types if t != "site_event_view"))

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    app = create_app(engine=engine, session_factory=factory)
    now = datetime.now(tz=BEIJING)
    month = f"{now.year:04d}-{now.month:02d}"
    org, site = uuid.uuid4(), uuid.uuid4()
    rows = [
        # Tag position matters: "ai" sits first on evt-a, middle on evt-c and last on evt-b.
        dict(event_id="evt-a", title="方向一", start=datetime(now.year, now.month, 8, 14, tzinfo=BEIJING), hours=2,
             tags=["ai", "biotech"]),
        dict(event_id="evt-b", title="方向二", start=datetime(now.year, now.month, 8, 9, tzinfo=BEIJING), hours=1,
             tags=["biotech", "ai"]),
        dict(event_id="evt-c", title="方向三", start=datetime(now.year, now.month, 8, 19, tzinfo=BEIJING), hours=2,
             tags=["biotech", "ai", "iot"]),
        dict(event_id="evt-d", title="会员专场", start=datetime(now.year, now.month, 9, 10, tzinfo=BEIJING), hours=2, type="member_only"),
        # Stored but never exposed: it must stay out of calendar/list and answer 404 on detail.
        dict(event_id="evt-x", title="闭门董事会", start=datetime(now.year, now.month, 8, 11, tzinfo=BEIJING), hours=1, type="closed_door"),
    ]
    with factory() as session:
        for item in rows:
            session.add(
                SiteEventView(
                    id=uuid.uuid4(), org_id=org, site_id=site, created_at=now, updated_at=now,
                    synced_at=now, event_id=item["event_id"], title=item["title"],
                    start_at=item["start"], end_at=item["start"] + timedelta(hours=item["hours"]),
                    venue_label="远山厅", event_type=item.get("type", "public"), summary="摘要",
                    industry_tags=item.get("tags", ["aiot"]),
                    capacity_status="open", signup_note="小程序报名",
                    mini_program_code_url="https://cdn.example.test/qr/x.png", mini_program_path="/p",
                )
            )
        session.commit()

    with TestClient(app) as client:
        params = {"org_id": str(org), "site_id": str(site), "month": month}
        cal = client.get("/api/site/events", params=params)
        print("calendar:", cal.status_code, cal.json()["total"], list(cal.json()["dates"]))
        print("calendar order:", [i["start_at"][11:16] for i in next(iter(cal.json()["dates"].values()))])
        first = next(iter(cal.json()["dates"].values()))[0]
        detail = client.get(f"/api/site/events/{first['id']}", params=params)
        print("detail:", detail.status_code, detail.json()["start_at"], detail.json()["end_at"],
              len(detail.json()), detail.json()["capacity_status"])
        print("detail 404:", client.get(f"/api/site/events/{uuid.uuid4()}", params=params).status_code)
        bare = client.get("/api/site/events", params={"view": "list", "month": month})
        print("no-tenant read denied:", bare.status_code, bare.json()["page"]["total"], bare.json()["page"]["month"])
        both = client.get("/api/site/events", params=[*params.items(), ("view", "list"), ("event_type", "public"), ("event_type", "member_only")])
        only = client.get("/api/site/events", params=[*params.items(), ("view", "list"), ("event_type", "member_only")])
        comma = client.get("/api/site/events", params=[*params.items(), ("event_type", "public,member_only")])
        space = client.get("/api/site/events", params=[*params.items(), ("event_type", "public member_only")])
        print("event_type repeated:", both.status_code, both.json()["page"]["total"],
              sorted({i["event_type"] for i in both.json()["items"]}))
        print("event_type single:", only.status_code, [i["title"] for i in only.json()["items"]])
        print("event_type comma:", comma.status_code, comma.json()["total"],
              sorted({i["event_type"] for g in comma.json()["dates"].values() for i in g}))
        print("event_type space:", space.status_code, space.json()["error"]["code"])
        comma_bad = client.get("/api/site/events", params=[*params.items(), ("event_type", "public,foo")])
        print("event_type comma unknown:", comma_bad.status_code, comma_bad.json()["error"]["code"])
        tag_ai = client.get("/api/site/events", params=[*params.items(), ("industry_tag", "ai")])
        print("industry_tag ai:", tag_ai.status_code, tag_ai.json()["total"],
              [i["title"] for g in tag_ai.json()["dates"].values() for i in g])
        tag_trap = client.get("/api/site/events", params=[*params.items(), ("industry_tag", "aiot")])
        print("industry_tag aiot:", tag_trap.status_code, tag_trap.json()["total"],
              sorted({t for g in tag_trap.json()["dates"].values() for i in g for t in i["industry_tags"]}))
        half = client.get("/api/site/events", params={"month": month, "org_id": str(org)})
        print("half tenant pair:", half.status_code, half.json()["error"]["code"])
        bad_month = client.get("/api/site/events", params={**params, "month": "2001-01"})
        print("month out of window:", bad_month.status_code, bad_month.json())
        page31 = client.get("/api/site/events", params={**params, "view": "list", "page_size": 31})
        print("page_size 31:", page31.status_code, page31.json())
        with factory() as session:
            closed = session.query(SiteEventView).filter(SiteEventView.event_id == "evt-x").one()
            closed_id = str(closed.id)
        closed_detail = client.get(f"/api/site/events/{closed_id}", params=params)
        listed_all = client.get("/api/site/events", params=[*params.items(), ("view", "list"), ("page_size", 30)]).json()
        print("closed_door detail:", closed_detail.status_code, closed_detail.json()["error"]["code"])
        print("closed_door listed:", closed_id in [i["id"] for i in listed_all["items"]], "total:", listed_all["page"]["total"])
        closed_param = client.get("/api/site/events", params={**params, "event_type": "closed_door"})
        print("closed_door query param:", closed_param.status_code, closed_param.json()["error"]["code"])
        foreign = client.get(f"/api/site/events/{closed_id}", params={"org_id": str(uuid.uuid4()), "site_id": str(uuid.uuid4())})
        print("detail foreign tenant:", foreign.status_code, foreign.json()["error"]["code"],
              "same body:", foreign.content == closed_detail.content)
        with factory() as session:
            old = session.query(SiteEventView).first()
            print("old before:", old.capacity_status)
            old.capacity_status = "full"
            session.commit()
            session.execute(text("UPDATE site_event_view SET end_at = :e WHERE id = :i"),
                            {"e": now - timedelta(hours=1), "i": old.id})
            session.commit()
        after = client.get(f"/api/site/events/{first['id']}", params=params)
        print("ended override:", after.json()["capacity_status"])

    command.downgrade(cfg, "base")
    with engine.connect() as conn:
        left = conn.execute(text("SELECT count(*) FROM pg_tables WHERE schemaname = current_schema() AND tablename = 'site_event_view'")).scalar()
        enums_left = conn.execute(text("SELECT count(*) FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace WHERE n.nspname = current_schema() AND t.typname LIKE 'site_event_%'")).scalar()
        print("after downgrade: site_event_view tables =", left, "enum types =", enums_left)
        conn.commit()
        print("alembic rows left:", conn.execute(text("SELECT count(*) FROM alembic_version")).scalar())
        conn.execute(text(f"DROP SCHEMA {SCHEMA} CASCADE"))
        conn.commit()
        print("schema dropped:", conn.execute(text(f"SELECT count(*) FROM pg_namespace WHERE nspname='{SCHEMA}'")).scalar())
    engine.dispose()
    print("PG16 SMOKE: OK")
    return 0


if __name__ == "__main__":
    import argparse

    raise SystemExit(main())
