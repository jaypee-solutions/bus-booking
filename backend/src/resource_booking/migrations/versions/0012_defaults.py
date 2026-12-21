"""Allow deployment-specific name prefills and an absolute ban on publishing booking fields."""

from alembic import op

revision = '0012_defaults'
down_revision = '0011_privacy'


def upgrade() -> None:
    op.execute('ALTER TABLE booking_fields ADD COLUMN default_from_user INTEGER NOT NULL DEFAULT 0')
    op.execute('ALTER TABLE resources ADD COLUMN allow_public_fields INTEGER NOT NULL DEFAULT 1')
    op.execute('DROP VIEW calendar_answers')
    op.execute("""CREATE VIEW calendar_answers AS
        SELECT a.booking_id,a.value,v.definition->>'label' AS label,
            v.definition->>'visibility'!='administrative' AND
            (SELECT latest.definition->>'visibility' FROM field_versions latest
             WHERE latest.field_id=a.field_id ORDER BY version DESC LIMIT 1)!='administrative' AS owner_visible,
            r.allow_public_fields AND v.definition->>'visibility'='public' AND p.resource_id IS NOT NULL AS published
        FROM booking_answers a JOIN booking_intervals b USING(booking_id)
        JOIN resources r ON r.id=b.resource_id JOIN field_versions v USING(field_id,version)
        LEFT JOIN field_approvals p ON p.field_id=a.field_id AND p.version=a.version AND p.resource_id=b.resource_id""")
