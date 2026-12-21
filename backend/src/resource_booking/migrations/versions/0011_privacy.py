"""Configurable retention clocks, invitation age and the applied half of the erasure ledger."""

from alembic import op

revision = '0011_privacy'
down_revision = '0010_mail'


def upgrade() -> None:
    # Offline cleanup and migration need the same audit schema even before the first sign-in.
    op.execute("""CREATE TABLE IF NOT EXISTS identity_audit (
        occurred INTEGER NOT NULL DEFAULT (unixepoch()), action TEXT NOT NULL, issuer TEXT, subject TEXT)""")
    op.execute('CREATE INDEX IF NOT EXISTS identity_audit_expiry ON identity_audit(occurred) WHERE subject IS NOT NULL')
    op.execute("""CREATE TABLE retention_policy (
        id INTEGER PRIMARY KEY CHECK(id=1), booking_years INTEGER NOT NULL DEFAULT 3,
        audit_years INTEGER NOT NULL DEFAULT 3, authentication_days INTEGER NOT NULL DEFAULT 90,
        invitation_days INTEGER NOT NULL DEFAULT 30, marker_days INTEGER NOT NULL DEFAULT 35,
        version INTEGER NOT NULL DEFAULT 1)""")
    op.execute('INSERT INTO retention_policy (id) VALUES (1)')
    # Restoring an older database also forgets which ledger markers it received, so they are applied again.
    op.execute('CREATE TABLE privacy_markers (id TEXT PRIMARY KEY NOT NULL)')
    # Invitations that predate the clock start it now rather than expiring at once.
    op.execute('ALTER TABLE users ADD COLUMN invited INTEGER NOT NULL DEFAULT 0')
    op.execute('UPDATE users SET invited=unixepoch() WHERE subject IS NULL')
    op.execute("""CREATE TRIGGER invitation_clock AFTER INSERT ON users WHEN NEW.subject IS NULL BEGIN
        UPDATE users SET invited=unixepoch() WHERE id=NEW.id; END""")
    # Anonymization removes an owner while the historical group link stays for statistics.
    op.execute('DROP TRIGGER booking_group_update')
    op.execute("""CREATE TRIGGER booking_group_update BEFORE UPDATE OF group_id,owner_id ON booking_intervals
        WHEN (NEW.group_id IS NOT OLD.group_id OR (NEW.owner_id IS NOT OLD.owner_id AND NEW.owner_id IS NOT NULL))
            AND CASE WHEN (SELECT groups_enabled FROM organization) THEN
                NOT EXISTS (SELECT 1 FROM booking_groups g WHERE g.id=NEW.group_id AND g.active
                    AND (NEW.owner_id IS NULL OR EXISTS (SELECT 1 FROM affiliations a
                        WHERE a.user_id=NEW.owner_id AND a.group_id=g.id)))
                ELSE NEW.group_id IS NOT OLD.group_id END
        BEGIN SELECT RAISE(ABORT, 'invalid booking group'); END""")
