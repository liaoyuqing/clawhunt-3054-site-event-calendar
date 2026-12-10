"""Runtime configuration. Every value comes from an environment variable."""

from __future__ import annotations

import os
from pathlib import Path

# Repository root (the directory that holds alembic.ini).
BASE_DIR = Path(__file__).resolve().parent.parent

# Only used when SITE_EVENT_DATABASE_URL is unset (local convenience default).
DEFAULT_SQLITE_URL = "sqlite+pysqlite:///" + str((BASE_DIR / "site_event.db").as_posix())


def database_url() -> str:
    """Connection string of the read-model database."""
    url = os.environ.get("SITE_EVENT_DATABASE_URL", "").strip()
    return url or DEFAULT_SQLITE_URL


def mini_program_link_base() -> str:
    """Base URL of the mini-program link resolver (owned by the mini-program module)."""
    return os.environ.get("MINI_PROGRAM_LINK_BASE", "").strip()


def mini_program_link_path() -> str:
    """URL template resolved by the mini-program module; `{event_id}` is substituted."""
    return os.environ.get("MINI_PROGRAM_LINK_PATH", "/pages/events/detail?event_id={event_id}").strip()


def single_tenant_reads() -> bool:
    """Whether reads may ignore the tenant when the deployment pins none.

    Default false: a deployment that configures no tenant serves nothing (empty pages, 404 details)
    instead of exposing every tenant's rows. Single-tenant installs opt in with
    SITE_SINGLE_TENANT_READS=true and then read without a tenant filter.
    """
    return os.environ.get("SITE_SINGLE_TENANT_READS", "").strip().lower() in {"1", "true", "yes", "on"}


def configured_tenant() -> tuple[str | None, str | None]:
    """Tenant this deployment serves: (org_id, site_id) from SITE_ORG_ID / SITE_SITE_ID.

    The website API only ever exposes the tenant it is deployed for; the values are read once
    per process start-up path but kept as a function so tests can switch deployments.
    """
    return (
        os.environ.get("SITE_ORG_ID", "").strip() or None,
        os.environ.get("SITE_SITE_ID", "").strip() or None,
    )