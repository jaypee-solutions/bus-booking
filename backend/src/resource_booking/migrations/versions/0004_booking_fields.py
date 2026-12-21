"""Field identity belongs to exactly one scope. Approval belongs to one revision."""

from alembic import op

revision = '0004_booking_fields'
down_revision = '0003_permissions'


def upgrade() -> None:
    op.execute("""CREATE TABLE booking_fields (
        id TEXT PRIMARY KEY NOT NULL,
        type_id TEXT REFERENCES resource_types(id), resource_id TEXT REFERENCES resources(id) ON DELETE CASCADE,
        version INTEGER NOT NULL, label_key TEXT,
        CHECK ((type_id IS NULL) != (resource_id IS NULL)),
        UNIQUE(type_id,label_key), UNIQUE(resource_id,label_key))""")
    op.execute("""CREATE TABLE field_versions (
        field_id TEXT NOT NULL REFERENCES booking_fields(id) ON DELETE CASCADE,
        version INTEGER NOT NULL, definition TEXT NOT NULL, PRIMARY KEY(field_id,version))""")
    op.execute("""CREATE TABLE field_approvals (
        resource_id TEXT NOT NULL REFERENCES resources(id) ON DELETE CASCADE,
        field_id TEXT NOT NULL, version INTEGER NOT NULL, PRIMARY KEY(resource_id,field_id),
        FOREIGN KEY(field_id,version) REFERENCES field_versions(field_id,version) ON DELETE CASCADE)""")
