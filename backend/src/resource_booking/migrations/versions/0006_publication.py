"""Version resource information separately from operational settings."""

from alembic import op

revision = '0006_publication'
down_revision = '0005_booking_groups'


def upgrade() -> None:
    op.execute("ALTER TABLE resources ADD COLUMN visibility TEXT NOT NULL DEFAULT 'private'")
    op.execute('ALTER TABLE resources ADD COLUMN owner_hours INTEGER NOT NULL DEFAULT 24')
    op.execute("ALTER TABLE resources ADD COLUMN information TEXT NOT NULL DEFAULT '[]'")
    op.execute('ALTER TABLE resources ADD COLUMN publication_version INTEGER NOT NULL DEFAULT 1')
