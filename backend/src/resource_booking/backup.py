"""Consistent backup and reconciled restore of the data directory: `python -m resource_booking.backup`.

A backup is a directory with a database snapshot, the erasure ledger and its creation time. Restoring
prepares a copy beside the clean target, reconciles it and only then renames it into place, so the
target holds either a reconciled installation or nothing.
"""

import argparse
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
import time

from collections.abc import Generator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path

import sqlalchemy as sa

from pydantic import BaseModel, ConfigDict

from resource_booking import privacy
from resource_booking.monitoring import LogFormatter
from resource_booking.users import migrate

_logger = logging.getLogger(__name__)

_DATABASE = 'bus-booking.sqlite3'
_MANIFEST = 'backup.json'
# Backups rotate within 30 days, the shortest time erasure markers are kept. An older one could bring
# back people whose markers have been retired.
_MAX_AGE = 30 * 86400


class BackupError(Exception):
    """A refused operation. The message is meant for the operator and names no personal data."""


class _Manifest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    created: int


def _sync(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


@contextmanager
def _publishing(target: Path) -> Generator[Path]:
    """Fill a private directory beside `target` and atomically rename it there once complete."""
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise BackupError('The target must be a new or empty directory')
    staging = Path(tempfile.mkdtemp(dir=target.parent, prefix='.incomplete-'))
    try:
        yield staging
        for path in (*staging.rglob('*'), staging):
            _sync(path)
        # Renaming onto a directory that has been filled in the meantime fails instead of overwriting it.
        staging.replace(target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    _sync(target.parent)


def _verify(database: Path) -> None:
    with closing(sqlite3.connect(database)) as db:
        if (
            db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]
            or db.execute('PRAGMA foreign_key_check').fetchone()
            # An emptied file passes both checks.
            or not db.execute("SELECT 1 FROM sqlite_schema WHERE name='alembic_version'").fetchone()
        ):
            raise BackupError('The database failed its integrity check')


def _snapshot(source: Path, target: Path) -> None:
    """Copy a database, including what is only in its WAL, into one verified self-contained file."""
    with (
        closing(sqlite3.connect(f'{source.resolve().as_uri()}?mode=ro', uri=True)) as original,
        closing(sqlite3.connect(target)) as duplicate,
    ):
        original.backup(duplicate)
        duplicate.execute('PRAGMA journal_mode=DELETE').fetchone()
    _verify(target)


def _discard_mail(engine: sa.Engine) -> None:
    """Restored mail may already have been sent or be overtaken by lost changes: send none of it."""
    with engine.begin() as db:
        db.exec_driver_sql('PRAGMA foreign_keys=ON')
        db.exec_driver_sql(
            """UPDATE mail_deliveries SET status='suppressed',error='restored',updated=unixepoch()
            WHERE status IN ('pending','sending')"""
        )
        db.exec_driver_sql('DELETE FROM notification_outbox')
        db.exec_driver_sql('DELETE FROM mail_events')


def backup(data_dir: Path, destination: Path) -> None:
    """Snapshot an installation, which may be serving, into a new directory."""
    with _publishing(destination) as staging:
        (staging / _MANIFEST).write_text(_Manifest(created=int(time.time())).model_dump_json())
        _snapshot(data_dir / _DATABASE, staging / _DATABASE)
        # Read after the snapshot, so that it holds every marker the snapshot has applied.
        privacy.merge_ledger(staging, privacy.ledger_path(data_dir))


def restore(source: Path, data_dir: Path, latest_ledger: Path) -> None:
    """Build a reconciled installation in a clean directory from a backup and the latest erasure ledger.

    `latest_ledger` comes from the installation being replaced, so that no later erasure is rolled back.
    """
    if latest_ledger.resolve().is_relative_to(source.resolve()):
        raise BackupError('The latest ledger must not be the copy inside the backup')
    manifest = _Manifest.model_validate_json((source / _MANIFEST).read_bytes())
    if not 0 <= time.time() - manifest.created < _MAX_AGE:
        raise BackupError('The backup must be less than 30 days old and not dated in the future')
    with _publishing(data_dir) as staging:
        database = staging / _DATABASE
        _snapshot(source / _DATABASE, database)
        privacy.merge_ledger(staging, privacy.ledger_path(source))
        privacy.merge_ledger(staging, latest_ledger)
        engine = sa.create_engine(sa.URL.create('sqlite', database=str(database)), poolclass=sa.pool.NullPool)
        migrate(engine)
        privacy.run_cleanup(engine, staging)
        # Last, because reapplying erasures queues notices of its own.
        _discard_mail(engine)
        _verify(database)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog='python -m resource_booking.backup', description='Back up or restore.')
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('backup', help='snapshot an installation, also while it is serving')
    create.add_argument('data_dir', type=Path)
    create.add_argument('destination', type=Path, help='new or empty directory')
    recover = commands.add_parser('restore', help='build a data directory from a backup')
    recover.add_argument('source', type=Path, help='backup directory')
    recover.add_argument('data_dir', type=Path, help='new or empty directory')
    recover.add_argument(
        '--ledger',
        type=Path,
        required=True,
        help='latest privacy/ledger.json of the replaced installation, not the backed up copy',
    )
    arguments = parser.parse_args(argv)
    handler = logging.StreamHandler()
    handler.setFormatter(LogFormatter('%(asctime)s %(levelname)s %(name)s %(message)s'))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    try:
        if arguments.command == 'backup':
            backup(arguments.data_dir, arguments.destination)
        else:
            restore(arguments.source, arguments.data_dir, arguments.ledger)
    except BackupError as error:
        _logger.critical('Refused: %s', error)
        sys.exit(1)
    except Exception:
        _logger.critical('The %s failed', arguments.command, exc_info=True)
        sys.exit(1)
    _logger.info('The %s is complete', arguments.command)


if __name__ == '__main__':
    main()
