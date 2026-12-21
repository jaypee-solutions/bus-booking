"""Run packaged upgrades on the application's existing SQLite transaction."""

from alembic import context

context.configure(connection=context.config.attributes['connection'], transactional_ddl=True)
context.run_migrations()
