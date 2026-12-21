"""Installation inventory, permanent URL ownership and reservation references."""

from alembic import op

revision = '0002_resources'
down_revision = '0001_users'


def upgrade() -> None:
    op.execute("""CREATE TABLE organization (
        id INTEGER PRIMARY KEY CHECK(id=1), language TEXT NOT NULL, timezone TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1)""")
    op.execute("INSERT INTO organization (id,language,timezone) VALUES (1,'de-DE','UTC')")
    op.execute("""CREATE TABLE resource_types (
        id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
        template TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1)""")
    op.execute('CREATE TABLE resource_urls (slug TEXT PRIMARY KEY NOT NULL)')
    op.execute("""CREATE TABLE resources (
        id TEXT PRIMARY KEY NOT NULL, slug TEXT NOT NULL UNIQUE REFERENCES resource_urls(slug),
        type_id TEXT NOT NULL REFERENCES resource_types(id), name TEXT NOT NULL, timezone TEXT,
        state TEXT NOT NULL CHECK(state IN ('draft','active','inactive','archived')),
        version INTEGER NOT NULL DEFAULT 1)""")
    op.execute("""CREATE TABLE booking_intervals (
        booking_id TEXT PRIMARY KEY NOT NULL, resource_id TEXT NOT NULL REFERENCES resources(id) ON DELETE RESTRICT,
        start_utc INTEGER NOT NULL, end_utc INTEGER NOT NULL CHECK(end_utc > start_utc),
        cancelled INTEGER NOT NULL DEFAULT 0 CHECK(cancelled IN (0,1)))""")
    op.execute('CREATE INDEX resource_intervals ON booking_intervals(resource_id, cancelled, end_utc)')
    op.execute("""CREATE TRIGGER require_active_resource BEFORE INSERT ON booking_intervals
        WHEN NOT EXISTS (SELECT 1 FROM resources WHERE id=NEW.resource_id AND state='active')
        BEGIN SELECT RAISE(ABORT, 'resource unavailable'); END""")
    op.execute("""CREATE TABLE resource_audit (
        occurred INTEGER NOT NULL DEFAULT (unixepoch()), actor TEXT, target TEXT NOT NULL, action TEXT NOT NULL)""")
    op.execute('CREATE INDEX resource_audit_expiry ON resource_audit(occurred) WHERE actor IS NOT NULL')
