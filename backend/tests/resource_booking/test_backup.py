"""Back up real WAL databases and restore them into clean directories with later erasures reapplied."""

import json
import sqlite3
import time

from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from unittest import mock
from uuid import uuid4

import pytest

from fastapi.testclient import TestClient
from requests_mock import Mocker

from resource_booking import backup, privacy
from resource_booking.application import Settings, create_app
from resource_booking.retention import RetentionPolicy
from tests.resource_booking.test_bookings import _body
from tests.resource_booking.test_erasure import _erase
from tests.resource_booking.test_lifecycle import club as club_fixture

pytest_plugins = ['tests.resource_booking.test_identity']
club = club_fixture

DATABASE = 'bus-booking.sqlite3'
USER = "INSERT INTO users(id,email) VALUES (?, ? || '@example.org')"


def _execute(data_dir: Path, statement: str, *values: object) -> list[tuple]:
    with closing(sqlite3.connect(data_dir / DATABASE)) as db, db:
        return db.execute(statement, values).fetchall()


def _serve(data_dir: Path) -> None:
    """Start and stop the service, which creates or upgrades the data directory, and check its health."""
    with TestClient(create_app(Settings(data_dir=data_dir))) as started:
        assert started.get('/healthz').status_code == 200


@pytest.fixture
def installation(tmp_path: Path) -> Path:
    data_dir = tmp_path / 'data'
    data_dir.mkdir()
    _serve(data_dir)
    return data_dir


@pytest.fixture
def saved(installation: Path, tmp_path: Path) -> Path:
    destination = tmp_path / 'saved'
    backup.backup(installation, destination)
    return destination


def test__backup__backup__includes_committed_wal_state_only(installation: Path, tmp_path: Path) -> None:
    with closing(sqlite3.connect(installation / DATABASE, isolation_level=None)) as writer:
        writer.execute('PRAGMA wal_autocheckpoint=0')
        writer.execute(USER, ('committed', 'committed'))
        writer.execute('BEGIN IMMEDIATE')
        writer.execute(USER, ('open', 'open'))
        backup.backup(installation, tmp_path / 'saved')
        writer.execute('ROLLBACK')
    assert _execute(tmp_path / 'saved', 'SELECT id FROM users') == [('committed',)]
    assert sorted(path.name for path in (tmp_path / 'saved').iterdir()) == ['backup.json', DATABASE, 'privacy']


def test__backup__restore__applies_a_change_recorded_after_the_snapshot(installation: Path, tmp_path: Path) -> None:
    """A change that reaches the ledger while the backup runs is in the backup, though not in its database."""
    policy = RetentionPolicy(
        version=2, booking_years=1, audit_years=2, authentication_days=3, invitation_days=4, marker_days=30
    )
    pending = tmp_path / 'pending.json'
    marker = privacy.Marker(id=str(uuid4()), at=int(time.time()), change=policy)
    pending.write_text(f'[{marker.model_dump_json()}]')
    empty = tmp_path / 'latest.json'
    empty.write_text('[]')
    snapshot = backup._snapshot

    def snapshot_then_change(source: Path, target: Path) -> None:
        snapshot(source, target)
        privacy.merge_ledger(installation, pending)

    with mock.patch.object(backup, '_snapshot', side_effect=snapshot_then_change):
        backup.backup(installation, tmp_path / 'saved')
    restored = tmp_path / 'restored'
    restored.mkdir()
    backup.restore(tmp_path / 'saved', restored, empty)
    assert _execute(restored, 'SELECT booking_years,audit_years FROM retention_policy') == [(1, 2)]
    assert _execute(restored, 'SELECT id FROM privacy_markers') == [(marker.id,)]


def test__backup__restore__reapplies_later_erasure_and_sends_no_stale_mail(
    browser: TestClient, club: dict, requests_mock: Mocker, tmp_path: Path
) -> None:
    booking = browser.post(club['path'], headers=club['guest'], json=_body()).json()['id']
    for status in ('pending', 'sending', 'sent', 'failed'):
        _execute(
            tmp_path,
            """INSERT INTO mail_deliveries(id,event_id,kind,role,recipient,status)
            VALUES (?,?,'booking','extra','office@example.org',?)""",
            status,
            status,
            status,
        )
    _execute(tmp_path, "INSERT INTO mail_events(kind,user_id) VALUES ('reactivate',?)", club['user'])
    assert _execute(tmp_path, 'SELECT count(*) FROM notification_outbox') == [(1,)]
    backup.backup(tmp_path, tmp_path / 'saved')
    _erase(browser, club['user'])
    restored = tmp_path / 'restored'

    backup.restore(tmp_path / 'saved', restored, privacy.ledger_path(tmp_path))

    assert _execute(restored, 'SELECT 1 FROM users WHERE id=?', club['user']) == []
    assert _execute(restored, 'SELECT owner_id,cancelled FROM booking_intervals WHERE booking_id=?', booking) == [
        (None, 1)
    ]
    assert _execute(restored, 'SELECT id,status,error FROM mail_deliveries ORDER BY id') == [
        ('failed', 'failed', None),
        ('pending', 'suppressed', 'restored'),
        ('sending', 'suppressed', 'restored'),
        ('sent', 'sent', None),
    ]
    assert _execute(restored, 'SELECT 1 FROM notification_outbox UNION ALL SELECT 1 FROM mail_events') == []
    latest = json.loads(privacy.ledger_path(tmp_path).read_bytes())
    assert json.loads(privacy.ledger_path(restored).read_bytes()) == latest
    _serve(restored)


def _age(saved: Path, days: int) -> None:
    (saved / 'backup.json').write_text(json.dumps({'created': int(time.time()) - days * 86400}))


@pytest.mark.parametrize(
    'damage',
    [
        # no manifest: the directory is not a completed backup
        lambda saved, latest: (saved / 'backup.json').unlink(),
        # markers newer than such a backup may already be retired from the latest ledger
        lambda saved, latest: _age(saved, 31),
        lambda saved, latest: _age(saved, 30),
        lambda saved, latest: _age(saved, -1),
        lambda saved, latest: latest.unlink(),
        lambda saved, latest: latest.write_text('[{'),
        lambda saved, latest: privacy.ledger_path(saved).unlink(),
        lambda saved, latest: (saved / DATABASE).unlink(),
        lambda saved, latest: (saved / DATABASE).write_bytes(b'not a database' * 100),
        lambda saved, latest: (saved / DATABASE).write_bytes(b''),
        # dangling reference
        lambda saved, latest: _execute(saved, "INSERT INTO mail_events(kind,user_id) VALUES ('suspend','nobody')"),
        # written by a newer release
        lambda saved, latest: _execute(saved, "UPDATE alembic_version SET version_num='9999_future'"),
    ],
)
def test__backup__restore__publishes_nothing_on_failure(
    installation: Path, saved: Path, tmp_path: Path, damage: Callable[[Path, Path], object]
) -> None:
    latest = privacy.ledger_path(installation)
    damage(saved, latest)
    before = sorted(tmp_path.iterdir())
    with pytest.raises(Exception):  # noqa: B017 - every kind of failure has to leave the target alone
        backup.restore(saved, tmp_path / 'restored', latest)
    assert sorted(tmp_path.iterdir()) == before


def test__backup__restore__requires_a_ledger_from_outside_the_backup(saved: Path, tmp_path: Path) -> None:
    with pytest.raises(backup.BackupError, match='latest ledger'):
        backup.restore(saved, tmp_path / 'restored', privacy.ledger_path(saved))
    assert not (tmp_path / 'restored').exists()


@pytest.mark.parametrize('occupant', [DATABASE, 'unrelated.txt', None])
def test__backup__restore__never_overwrites(
    installation: Path, saved: Path, tmp_path: Path, occupant: str | None
) -> None:
    target = tmp_path / 'target'
    if occupant is None:
        kept = target
    else:
        target.mkdir()
        kept = target / occupant
    kept.write_bytes(b'live')
    with pytest.raises(backup.BackupError, match='empty directory'):
        backup.restore(saved, target, privacy.ledger_path(installation))
    assert kept.read_bytes() == b'live'


@pytest.mark.parametrize('missing', [DATABASE, 'privacy/ledger.json'])
def test__backup__backup__fails_without_complete_source(installation: Path, tmp_path: Path, missing: str) -> None:
    (installation / missing).unlink()
    with pytest.raises((sqlite3.OperationalError, FileNotFoundError)):
        backup.backup(installation, tmp_path / 'saved')
    assert not (tmp_path / 'saved').exists()
    assert not (installation / missing).exists()


def test__backup__main(installation: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    saved, restored = str(tmp_path / 'saved'), str(tmp_path / 'restored')
    ledger = str(privacy.ledger_path(installation))
    backup.main(['backup', str(installation), saved])
    backup.main(['restore', saved, restored, '--ledger', ledger])
    assert (tmp_path / 'restored' / DATABASE).is_file()

    with pytest.raises(SystemExit, match='1'):
        backup.main(['restore', saved, restored, '--ledger', ledger])
    assert 'Refused: The target must be a new or empty directory' in caplog.messages
    with pytest.raises(SystemExit, match='1'):
        backup.main(['backup', str(tmp_path / 'absent'), str(tmp_path / 'other')])
    assert 'The backup failed' in caplog.messages
