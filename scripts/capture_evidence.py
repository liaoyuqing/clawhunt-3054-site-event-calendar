"""Regenerate docs/evidence/*.txt from a real run (credentials come from the environment).

Usage (from the repository root, inside the virtual environment):
    python scripts/capture_evidence.py                         # SQLite profile
    SITE_EVENT_DATABASE_URL=<postgres url> \
        SITE_EVENT_TEST_DATABASE_URL=<postgres url> \
        python scripts/capture_evidence.py                     # SQLite + PostgreSQL 16 profile
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "evidence"
# -p no:cacheprovider keeps the tree clean; the reporter is spelled out so the
# "<N> passed" summary line always reaches the saved transcript.
PYTEST = ["-m", "pytest", "-p", "no:cacheprovider", "--tb=no", "-rs", "-o", "addopts="]


PG_ENV = ("SITE_EVENT_DATABASE_URL", "SITE_EVENT_TEST_DATABASE_URL", "SITE_EVENT_TEST_SCHEMA")


def record(name: str, argv: list[str], drop: tuple[str, ...] = ()) -> int:
    """Run one command, print it and its combined output, and save both to docs/evidence.

    `drop` removes variables from the child environment, so the SQLite profile is recorded in a
    genuinely clean shell even when the caller exported a PostgreSQL URL.
    """
    OUT.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    for key in drop:
        env.pop(key, None)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    proc = subprocess.run([sys.executable] + argv, cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)
    # quiet mode keeps the "<N> passed" summary line in the saved transcript
    header = "PS> python " + " ".join(argv)
    body = header + "\n" + proc.stdout + proc.stderr + f"\nEXIT={proc.returncode}\n\n"
    (OUT / name).write_text(body, encoding="utf-8")
    print(body[:1500])
    return proc.returncode


def main() -> int:
    codes = [
        # SQLite profile: no database URL at all, so the suite really is the sqlite one.
        record("pytest-sqlite.txt", PYTEST, drop=PG_ENV),
        record("pytest-sqlite-verbose.txt", PYTEST[:2] + ["-v"] + PYTEST[2:], drop=PG_ENV),
        record("export-openapi.txt", ["scripts/export_openapi.py"]),
        # AC3: closed-door ids have no row in the view, so they are plain 404s (both profiles).
        record("pytest-closed-door-sqlite.txt", PYTEST[:2] + ["-v", "tests/test_closed_door_404.py"] + PYTEST[2:], drop=PG_ENV),
    ]
    if os.environ.get("SITE_EVENT_TEST_DATABASE_URL") and os.environ.get("SITE_EVENT_DATABASE_URL"):
        # the CLI and the smoke script read SITE_EVENT_DATABASE_URL, the suite reads SITE_EVENT_TEST_DATABASE_URL
        codes += [
            record("pytest-postgresql16.txt", PYTEST),
            record("pytest-postgresql16-verbose.txt", PYTEST[:2] + ["-v"] + PYTEST[2:]),
            record("pytest-closed-door-postgresql16.txt", PYTEST[:2] + ["-v", "tests/test_closed_door_404.py"] + PYTEST[2:]),
            record("pg16-smoke.txt", ["scripts/pg_smoke.py"]),
            record("alembic-postgresql16.txt", ["-m", "alembic", "upgrade", "head"]),
            record("alembic-postgresql16-head.txt", ["-m", "alembic", "current"]),
            record("alembic-postgresql16-history.txt", ["-m", "alembic", "history"]),
            record("alembic-postgresql16-downgrade.txt", ["-m", "alembic", "downgrade", "base"]),
        ]
    else:
        print("SITE_EVENT_DATABASE_URL / SITE_EVENT_TEST_DATABASE_URL not both set: PostgreSQL evidence skipped")
    print(f"evidence written to {OUT}")
    return 0 if all(code == 0 for code in codes) else 1


if __name__ == "__main__":
    raise SystemExit(main())