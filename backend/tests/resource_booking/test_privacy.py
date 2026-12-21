"""The erasure ledger, its reconciliation and the scheduled cleanup around it."""

import json
import sqlite3
import threading
import time

from contextlib import closing
from pathlib import Path
from unittest import mock

import pydantic
import pytest
import sqlalchemy as sa
import time_machine

from fastapi.testclient import TestClient
from requests_mock import Mocker

from resource_booking import privacy
from resource_booking.privacy import cleanup_worker, ledger_path, merge_ledger, run_cleanup
from tests.resource_booking.test_identity import ORIGIN, sign_in

pytest_plugins = ['tests.resource_booking.test_identity']
RETENTION = '/api/v1/privacy/retention'
POLICY_DEFAULTS = {
    'version': 1,
    'booking_years': 3,
    'audit_years': 3,
    'authentication_days': 90,
    'invitation_days': 30,
    'marker_days': 35,
}
DAY = 86400


def engine(tmp_path: Path) -> sa.Engine:
    return sa.create_engine(
        sa.URL.create('sqlite', database=str(tmp_path / 'bus-booking.sqlite3')), poolclass=sa.pool.NullPool
    )


def sql(tmp_path: Path, statement: str, *values: object) -> list[tuple]:
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3', autocommit=True)) as db:
        return db.execute(statement, values).fetchall()


def dump(tmp_path: Path) -> str:
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        return '\n'.join(db.iterdump())


def markers(tmp_path: Path) -> list[dict]:
    path = ledger_path(tmp_path)
    return json.loads(path.read_text()) if path.exists() else []


@pytest.fixture
def admin(browser: TestClient, requests_mock: Mocker) -> TestClient:
    browser.headers.update({'Origin': ORIGIN})
    sign_in(browser, requests_mock)
    return browser


def change_policy(admin: TestClient, **changes: int) -> None:
    current = admin.get(RETENTION).json()
    del current['notification_days']
    assert admin.put(RETENTION, json={**current, **changes}).status_code == 204


def test__privacy__run_cleanup__retires_markers_after_the_last_restorable_copy(
    admin: TestClient, tmp_path: Path
) -> None:
    change_policy(admin, booking_years=2)
    assert ledger_path(tmp_path).stat().st_mode & 0o777 == 0o600
    assert ledger_path(tmp_path).parent.stat().st_mode & 0o777 == 0o700
    (marker,) = markers(tmp_path)
    with time_machine.travel(marker['at'] + 35 * DAY - 60, tick=False):
        run_cleanup(engine(tmp_path), tmp_path)
    assert markers(tmp_path) == [marker]
    with time_machine.travel(marker['at'] + 35 * DAY, tick=False):
        run_cleanup(engine(tmp_path), tmp_path)
    assert markers(tmp_path) == []
    assert sql(tmp_path, 'SELECT * FROM privacy_markers') == []


def test__privacy__run_cleanup__keeps_an_old_marker_until_its_application_is_committed(
    admin: TestClient, tmp_path: Path
) -> None:
    change_policy(admin, booking_years=2)
    (marker,) = markers(tmp_path)
    sql(tmp_path, 'DELETE FROM privacy_markers')
    with time_machine.travel(marker['at'] + 36 * DAY, tick=False):
        run_cleanup(engine(tmp_path), tmp_path)
    assert markers(tmp_path) == [marker]


def test__privacy__run_cleanup__refuses_lost_ledger(admin: TestClient, tmp_path: Path) -> None:
    change_policy(admin, booking_years=2)
    ledger_path(tmp_path).unlink()
    with pytest.raises(RuntimeError, match='Missing privacy ledger'):
        run_cleanup(engine(tmp_path), tmp_path)
    assert sql(tmp_path, 'SELECT count(*) FROM privacy_markers') == [(1,)]


def test__privacy__run_cleanup__refuses_a_damaged_ledger(admin: TestClient, tmp_path: Path) -> None:
    change_policy(admin, booking_years=2)
    ledger_path(tmp_path).write_text('[{"id": "torn"')
    with (
        mock.patch.object(privacy, 'record_cleanup') as mock_record_cleanup,
        pytest.raises(pydantic.ValidationError),
    ):
        run_cleanup(engine(tmp_path), tmp_path)
    mock_record_cleanup.assert_called_once_with('failed')


def test__privacy__merge_ledger__never_forgets_newer_markers(admin: TestClient, tmp_path: Path) -> None:
    change_policy(admin, booking_years=2)
    copy = tmp_path / 'copy.json'
    copy.write_bytes(ledger_path(tmp_path).read_bytes())
    change_policy(admin, booking_years=1)
    both = markers(tmp_path)
    merge_ledger(tmp_path, copy)
    assert markers(tmp_path) == both
    # A clean installation has only the backed up copy.
    ledger_path(tmp_path).unlink()
    merge_ledger(tmp_path, copy)
    assert markers(tmp_path) == both[:1]


def test__privacy__cleanup_worker__repeats_and_survives_failures(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    repeated = threading.Event()
    failure = RuntimeError('database is locked')
    results = iter([None, failure])

    def run(*_: object) -> None:
        result = next(results, repeated)
        if result is failure:
            raise failure
        if result is repeated:
            repeated.set()

    with (
        mock.patch.object(privacy, 'run_cleanup', side_effect=run) as mock_run_cleanup,
        cleanup_worker(mock.sentinel.ENGINE, tmp_path, interval=0.001),
    ):
        assert repeated.wait(5)
    mock_run_cleanup.assert_called_with(mock.sentinel.ENGINE, tmp_path)
    assert 'Retention cleanup failed' in caplog.messages
    calls = mock_run_cleanup.call_count
    time.sleep(0.01)
    assert mock_run_cleanup.call_count == calls


def test__privacy__cleanup_worker__fails_closed_before_serving(tmp_path: Path) -> None:
    failing = mock.patch.object(privacy, 'run_cleanup', side_effect=OSError)
    with failing, pytest.raises(OSError), cleanup_worker(mock.sentinel.ENGINE, tmp_path):
        pytest.fail('served without reconciliation')


def test__privacy__run_cleanup__creates_the_ledger_for_backups(admin: TestClient, tmp_path: Path) -> None:
    run_cleanup(engine(tmp_path), tmp_path)
    assert ledger_path(tmp_path).read_text() == '[]'
