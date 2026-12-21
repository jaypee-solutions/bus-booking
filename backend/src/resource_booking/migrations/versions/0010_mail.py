"""Keep delivery state per recipient and record access loss and security changes as they commit."""

from alembic import op

revision = '0010_mail'
down_revision = '0009_lifecycle'

_LOST = """u.enabled AND u.admin_until<=unixepoch()
    AND NOT EXISTS(SELECT 1 FROM resource_access a WHERE a.user_id=u.id AND a.resource_id={resource})
    AND EXISTS(SELECT 1 FROM booking_intervals b WHERE b.owner_id=u.id AND b.resource_id={resource}
        AND NOT b.cancelled AND b.end_utc>unixepoch())"""


def upgrade() -> None:
    op.execute("""CREATE TABLE mail_settings (
        id INTEGER PRIMARY KEY CHECK(id=1), sender TEXT, sender_name TEXT NOT NULL DEFAULT '',
        managers INTEGER NOT NULL DEFAULT 1, addresses TEXT NOT NULL DEFAULT '[]',
        history_days INTEGER NOT NULL DEFAULT 90, version INTEGER NOT NULL DEFAULT 1)""")
    op.execute('INSERT INTO mail_settings (id) VALUES (1)')
    # A NULL choice inherits the organization default; the row survives to keep its version.
    op.execute("""CREATE TABLE resource_mail_settings (
        resource_id TEXT PRIMARY KEY NOT NULL REFERENCES resources(id) ON DELETE CASCADE,
        managers INTEGER, addresses TEXT, version INTEGER NOT NULL DEFAULT 1)""")
    # Booking changes use notification_outbox; this queues everything that has no booking audit event.
    op.execute("""CREATE TABLE mail_events (
        event_id TEXT PRIMARY KEY NOT NULL DEFAULT (lower(hex(randomblob(16)))),
        kind TEXT NOT NULL CHECK(kind IN ('access','suspend','reactivate','erasure')),
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        resource_id TEXT REFERENCES resources(id) ON DELETE CASCADE,
        booking_id TEXT REFERENCES booking_intervals(booking_id) ON DELETE CASCADE)""")
    op.execute("""CREATE TABLE mail_deliveries (
        id TEXT PRIMARY KEY NOT NULL, event_id TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('booking','access','suspend','reactivate','erasure')),
        role TEXT NOT NULL CHECK(role IN ('owner','manager','extra','user','admin')),
        recipient TEXT NOT NULL, subject_id TEXT,
        booking_id TEXT REFERENCES booking_intervals(booking_id) ON DELETE CASCADE,
        resource_id TEXT REFERENCES resources(id) ON DELETE CASCADE,
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','sending','sent','failed','suppressed')),
        attempts INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT (unixepoch()), error TEXT,
        created INTEGER NOT NULL DEFAULT (unixepoch()), updated INTEGER NOT NULL DEFAULT (unixepoch()),
        UNIQUE(event_id,role,recipient))""")
    op.execute("CREATE INDEX due_mail ON mail_deliveries(due) WHERE status IN ('pending','sending')")
    op.execute('CREATE INDEX booking_mail ON mail_deliveries(booking_id)')

    op.execute(f"""CREATE TRIGGER mail_grant_removed AFTER DELETE ON grants BEGIN
        INSERT INTO mail_events(kind,user_id,resource_id)
        SELECT 'access',u.id,OLD.resource_id FROM users u
        WHERE (u.id=OLD.user_id OR u.id IN (SELECT user_id FROM members WHERE group_id=OLD.group_id))
            AND {_LOST.format(resource='OLD.resource_id')};
        END""")
    for table in ('manual_members', 'mapped_members'):
        op.execute(f"""CREATE TRIGGER mail_{table}_removed AFTER DELETE ON {table} BEGIN
            INSERT INTO mail_events(kind,user_id,resource_id)
            SELECT DISTINCT 'access',u.id,g.resource_id FROM users u JOIN grants g ON g.group_id=OLD.group_id
            WHERE u.id=OLD.user_id AND {_LOST.format(resource='g.resource_id')};
            END""")
    op.execute("""CREATE TRIGGER mail_user_suspended AFTER UPDATE OF enabled ON users
        WHEN OLD.enabled AND NOT NEW.enabled BEGIN
        INSERT INTO mail_events(kind,user_id,resource_id)
        SELECT DISTINCT 'access',NEW.id,resource_id FROM booking_intervals
        WHERE owner_id=NEW.id AND NOT cancelled AND end_utc>unixepoch();
        END""")
    op.execute("""CREATE TRIGGER mail_security_change AFTER INSERT ON user_audit
        WHEN NEW.action IN ('suspend','reactivate') BEGIN
        INSERT INTO mail_events(kind,user_id) SELECT NEW.action,id FROM users WHERE id=NEW.target;
        END""")
