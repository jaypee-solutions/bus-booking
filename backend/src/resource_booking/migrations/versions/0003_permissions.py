"""Keep grant paths independent and derive access from current memberships."""

from alembic import op

revision = '0003_permissions'
down_revision = '0002_resources'


def upgrade() -> None:
    op.execute('ALTER TABLE booking_intervals ADD COLUMN owner_id TEXT REFERENCES users(id)')
    op.execute(
        'CREATE TABLE access_groups (id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE)'
    )
    op.execute("""CREATE TABLE mappings (
        group_id TEXT NOT NULL REFERENCES access_groups(id), provider TEXT NOT NULL,
        PRIMARY KEY(group_id,provider))""")
    op.execute("""CREATE TABLE mapped_members (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        group_id TEXT NOT NULL, provider TEXT NOT NULL,
        FOREIGN KEY(group_id,provider) REFERENCES mappings(group_id,provider) ON DELETE CASCADE,
        PRIMARY KEY(user_id,group_id,provider))""")
    op.execute("""CREATE TABLE manual_members (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        group_id TEXT NOT NULL REFERENCES access_groups(id), PRIMARY KEY(user_id,group_id))""")
    op.execute("""CREATE VIEW members AS
        SELECT user_id,group_id,'manual' AS source FROM manual_members UNION
        SELECT user_id,group_id,'provider' FROM mapped_members""")
    op.execute("""CREATE TABLE grants (
        resource_id TEXT NOT NULL REFERENCES resources(id) ON DELETE CASCADE,
        role TEXT NOT NULL CHECK(role IN ('booker','manager')),
        user_id TEXT REFERENCES users(id) ON DELETE CASCADE, group_id TEXT REFERENCES access_groups(id),
        CHECK((user_id IS NULL) != (group_id IS NULL)), UNIQUE(user_id,resource_id,role), UNIQUE(group_id,resource_id,role))""")
    op.execute("""CREATE VIEW resource_access AS
        SELECT u.id AS user_id,g.resource_id,max(g.role='manager') AS manager
        FROM users u JOIN (
            SELECT user_id,resource_id,role FROM grants WHERE user_id IS NOT NULL UNION ALL
            SELECT m.user_id,g.resource_id,g.role FROM members m JOIN grants g USING(group_id)
        ) g ON g.user_id=u.id WHERE u.enabled AND u.subject IS NOT NULL GROUP BY u.id,g.resource_id""")
    op.execute("""CREATE VIEW visible_resources AS
        SELECT a.user_id,a.resource_id,a.manager,r.slug FROM resource_access a
        JOIN resources r ON r.id=a.resource_id WHERE a.manager OR r.state='active' """)
    op.execute("""CREATE VIEW access_losses AS
        SELECT b.resource_id,count(*) AS total FROM booking_intervals b JOIN users u ON u.id=b.owner_id
        LEFT JOIN resource_access a ON a.user_id=u.id AND a.resource_id=b.resource_id
        WHERE NOT b.cancelled AND b.end_utc>unixepoch() AND a.user_id IS NULL AND u.admin_until<=unixepoch()
        GROUP BY b.resource_id""")
