"""Keep the occupied interval authoritative and reference immutable answer definitions."""

from alembic import op

revision = '0007_bookings'
down_revision = '0006_publication'


def upgrade() -> None:
    op.execute('CREATE INDEX owned_intervals ON booking_intervals(owner_id,resource_id,start_utc)')
    op.execute("""CREATE TABLE bookings (
        booking_id TEXT PRIMARY KEY NOT NULL REFERENCES booking_intervals(booking_id) ON DELETE CASCADE,
        actor_id TEXT, request_id TEXT NOT NULL, timezone TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('timed','open','all_day')), purpose TEXT NOT NULL,
        UNIQUE(actor_id,request_id))""")
    op.execute("""CREATE TABLE booking_answers (
        booking_id TEXT NOT NULL REFERENCES bookings(booking_id) ON DELETE CASCADE,
        field_id TEXT NOT NULL, version INTEGER NOT NULL, value TEXT NOT NULL,
        PRIMARY KEY(booking_id,field_id), FOREIGN KEY(field_id,version) REFERENCES field_versions(field_id,version))""")
    op.execute("""CREATE TABLE booking_audit (
        event_id TEXT PRIMARY KEY NOT NULL, occurred INTEGER NOT NULL DEFAULT (unixepoch()),
        booking_id TEXT NOT NULL REFERENCES bookings(booking_id) ON DELETE CASCADE, actor_id TEXT,
        action TEXT NOT NULL)""")
    op.execute("""CREATE TABLE notification_outbox (
        event_id TEXT PRIMARY KEY NOT NULL REFERENCES booking_audit(event_id) ON DELETE CASCADE,
        created INTEGER NOT NULL DEFAULT (unixepoch()))""")
