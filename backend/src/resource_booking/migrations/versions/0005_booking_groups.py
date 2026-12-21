"""Keep affiliations independent of resource grants and historical links independent of membership."""

from alembic import op

revision = '0005_booking_groups'
down_revision = '0004_booking_fields'


def upgrade() -> None:
    op.execute('ALTER TABLE organization ADD COLUMN groups_enabled INTEGER NOT NULL DEFAULT 0')
    op.execute('ALTER TABLE organization ADD COLUMN groups_version INTEGER NOT NULL DEFAULT 1')
    op.execute("""CREATE TABLE booking_groups (
        id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
        active INTEGER NOT NULL DEFAULT 1)""")
    op.execute("""CREATE TABLE affiliations (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        group_id TEXT NOT NULL REFERENCES booking_groups(id), is_default INTEGER NOT NULL,
        PRIMARY KEY(user_id,group_id))""")
    op.execute('CREATE UNIQUE INDEX one_default ON affiliations(user_id) WHERE is_default')
    op.execute('ALTER TABLE booking_intervals ADD COLUMN group_id TEXT REFERENCES booking_groups(id)')
    op.execute("""CREATE VIEW booking_group_labels AS
        SELECT b.booking_id,g.name FROM booking_intervals b JOIN booking_groups g ON g.id=b.group_id
        WHERE (SELECT groups_enabled FROM organization)""")
    # Changes are checked just like inserts; an unchanged historical link may outlive eligibility.
    for event, operation, condition in (
        ('insert', 'INSERT', '1'),
        (
            'update',
            'UPDATE OF group_id,owner_id',
            'NEW.group_id IS NOT OLD.group_id OR NEW.owner_id IS NOT OLD.owner_id',
        ),
    ):
        previous = 'NULL' if event == 'insert' else 'OLD.group_id'
        op.execute(f"""CREATE TRIGGER booking_group_{event} BEFORE {operation} ON booking_intervals
            WHEN ({condition}) AND CASE WHEN (SELECT groups_enabled FROM organization) THEN
                NOT EXISTS (SELECT 1 FROM booking_groups g WHERE g.id=NEW.group_id AND g.active
                    AND (NEW.owner_id IS NULL OR EXISTS (SELECT 1 FROM affiliations a
                        WHERE a.user_id=NEW.owner_id AND a.group_id=g.id)))
                ELSE NEW.group_id IS NOT NULL OR {previous} IS NOT NULL END
            BEGIN SELECT RAISE(ABORT, 'invalid booking group'); END""")
