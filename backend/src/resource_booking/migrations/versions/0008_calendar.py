"""Remember filter choices without retaining labels or extending resource lifetimes."""

from alembic import op

revision = '0008_calendar'
down_revision = '0007_bookings'


def upgrade() -> None:
    op.execute("""CREATE TABLE calendar_filters (
        user_id TEXT PRIMARY KEY NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        resource_id TEXT REFERENCES resources(id) ON DELETE SET NULL,
        group_id TEXT REFERENCES booking_groups(id) ON DELETE SET NULL,
        mine INTEGER NOT NULL CHECK(mine IN (0,1)))""")
    op.execute("""CREATE VIEW calendar_answers AS
        SELECT a.booking_id,a.value,v.definition->>'label' AS label,
            v.definition->>'visibility'!='administrative' AND
            (SELECT latest.definition->>'visibility' FROM field_versions latest
                WHERE latest.field_id=a.field_id ORDER BY version DESC LIMIT 1)!='administrative' AS owner_visible,
            v.definition->>'visibility'='public' AND p.resource_id IS NOT NULL AS published
        FROM booking_answers a JOIN booking_intervals b USING(booking_id)
        JOIN field_versions v USING(field_id,version)
        LEFT JOIN field_approvals p ON p.field_id=a.field_id AND p.version=a.version AND p.resource_id=b.resource_id""")
