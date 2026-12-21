"""An invitation becomes a bound user without changing its local ID."""

from alembic import op

revision = '0001_users'
down_revision = None


def upgrade() -> None:
    op.execute("""CREATE TABLE users (
        id TEXT PRIMARY KEY NOT NULL, issuer TEXT, subject TEXT, email TEXT,
        name TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
        enabled INTEGER NOT NULL DEFAULT 1, admin_until INTEGER NOT NULL DEFAULT 0,
        version INTEGER NOT NULL DEFAULT 1,
        UNIQUE (issuer, subject), CHECK ((issuer IS NULL) = (subject IS NULL)),
        CHECK (subject IS NOT NULL OR email IS NOT NULL))""")
    op.execute('CREATE UNIQUE INDEX pending_address ON users(email) WHERE subject IS NULL')
    op.execute("""CREATE TABLE verified_addresses (
        email TEXT NOT NULL, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        PRIMARY KEY (email, user_id))""")
    op.execute("""CREATE TABLE user_audit (
        occurred INTEGER NOT NULL DEFAULT (unixepoch()), actor TEXT, target TEXT, action TEXT NOT NULL)""")
    op.execute('CREATE INDEX user_audit_expiry ON user_audit(occurred) WHERE actor IS NOT NULL')
