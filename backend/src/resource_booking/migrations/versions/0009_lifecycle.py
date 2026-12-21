"""Version reservations and keep enough audit context to follow owners and changes."""

from alembic import op

revision = '0009_lifecycle'
down_revision = '0008_calendar'


def upgrade() -> None:
    op.execute('ALTER TABLE bookings ADD COLUMN version INTEGER NOT NULL DEFAULT 1')
    op.execute("ALTER TABLE bookings ADD COLUMN cancel_reason TEXT NOT NULL DEFAULT ''")
    op.execute('ALTER TABLE booking_audit ADD COLUMN version INTEGER NOT NULL DEFAULT 1')
    op.execute('ALTER TABLE booking_audit ADD COLUMN owner_id TEXT')
    op.execute("ALTER TABLE booking_audit ADD COLUMN reason TEXT NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE booking_audit ADD COLUMN changes TEXT NOT NULL DEFAULT ''")
    op.execute("""UPDATE booking_audit SET owner_id=(
        SELECT owner_id FROM booking_intervals b WHERE b.booking_id=booking_audit.booking_id)""")
    # While groups are disabled an owner may still change; only the retained group link is immutable.
    op.execute('DROP TRIGGER booking_group_update')
    op.execute("""CREATE TRIGGER booking_group_update BEFORE UPDATE OF group_id,owner_id ON booking_intervals
        WHEN (NEW.group_id IS NOT OLD.group_id OR NEW.owner_id IS NOT OLD.owner_id)
            AND CASE WHEN (SELECT groups_enabled FROM organization) THEN
                NOT EXISTS (SELECT 1 FROM booking_groups g WHERE g.id=NEW.group_id AND g.active
                    AND (NEW.owner_id IS NULL OR EXISTS (SELECT 1 FROM affiliations a
                        WHERE a.user_id=NEW.owner_id AND a.group_id=g.id)))
                ELSE NEW.group_id IS NOT OLD.group_id END
        BEGIN SELECT RAISE(ABORT, 'invalid booking group'); END""")
