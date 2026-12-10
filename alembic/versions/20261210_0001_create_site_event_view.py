"""Create the site_event_view read model.

Revision ID: 20261210_0001
Revises:"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261210_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EVENT_TYPES = ("public", "member_only")
CAPACITY_STATES = ("open", "few_left", "full", "ended")


def _uuid():
    """Native uuid on PostgreSQL, CHAR(32) on SQLite (same as the ORM column)."""
    return sa.Uuid(as_uuid=True)


def _json():
    return sa.JSON().with_variant(postgresql.JSONB, "postgresql")


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect == "postgresql":
        # Version tables of other projects live in public; keep this one in the migration schema.
        op.execute("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) PRIMARY KEY)")
        for name, values in (("site_event_type", EVENT_TYPES), ("site_event_capacity", CAPACITY_STATES)):
            literals = ", ".join(f"'{v}'" for v in values)
            op.execute(f"DO $$ BEGIN CREATE TYPE {name} AS ENUM ({literals}); EXCEPTION WHEN duplicate_object THEN NULL; END $$;")

    op.create_table(
        "site_event_view",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column("org_id", _uuid(), nullable=False),
        sa.Column("site_id", _uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", _uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("event_id", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("venue_label", sa.String(120), nullable=False),
        sa.Column("event_type", sa.String(16), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("industry_tags", _json(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("capacity_status", sa.String(16), nullable=False),
        sa.Column("signup_note", sa.Text(), nullable=True),
        sa.Column("mini_program_code_url", sa.String(500), nullable=True),
        sa.Column("mini_program_path", sa.String(300), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("org_id", "site_id", "event_id", name="uq_site_event_view_org_site_event"),
    )
    op.create_index("ix_site_event_view_month", "site_event_view", ["org_id", "site_id", "start_at"])
    op.create_index("ix_site_event_view_type", "site_event_view", ["event_type"])

    if dialect == "postgresql":
        # Use the native enum types created above instead of plain varchar columns.
        for column, type_name in (("event_type", "site_event_type"), ("capacity_status", "site_event_capacity")):
            op.execute(
                f"ALTER TABLE site_event_view ALTER COLUMN {column} TYPE {type_name} "
                f"USING {column}::text::{type_name}"
            )
    else:
        # SQLite has no native enums; CHECK constraints give the same guarantee.
        for column, values in (("event_type", EVENT_TYPES), ("capacity_status", CAPACITY_STATES)):
            literals = ", ".join(f"'{v}'" for v in values)
            op.execute(
                f"CREATE TRIGGER ck_{column} BEFORE INSERT ON site_event_view "
                f"WHEN NEW.{column} NOT IN ({literals}) "
                f"BEGIN SELECT RAISE(ABORT, 'invalid {column}'); END"
            )


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect != "postgresql":
        for column in ("event_type", "capacity_status"):
            op.execute(f"DROP TRIGGER IF EXISTS ck_{column}")
    op.drop_index("ix_site_event_view_type", table_name="site_event_view")
    op.drop_index("ix_site_event_view_month", table_name="site_event_view")
    op.drop_table("site_event_view")
    if dialect == "postgresql":
        op.execute("DROP TYPE IF EXISTS site_event_capacity")
        op.execute("DROP TYPE IF EXISTS site_event_type")