"""Each data class expires on its own clock while occupancy statistics remain."""

import sqlite3

from pathlib import Path
from unittest import mock

import pytest

from fastapi.testclient import TestClient
from requests_mock import Mocker

from resource_booking import privacy
from resource_booking.privacy import run_cleanup
from resource_booking.retention import expire_invitations
from tests.resource_booking.test_booking_groups import ENABLE, _save
from tests.resource_booking.test_bookings import _body, _path
from tests.resource_booking.test_bookings import bus as bus_fixture
from tests.resource_booking.test_fields import DRIVER, FIELDS, _add
from tests.resource_booking.test_permissions import POLICY, USERS, _login, _prove
from tests.resource_booking.test_privacy import (
    POLICY_DEFAULTS,
    RETENTION,
    change_policy,
    engine,
    markers,
    sql,
)
from tests.resource_booking.test_privacy import admin as admin_fixture

pytest_plugins = ['tests.resource_booking.test_identity']
admin = admin_fixture
bus = bus_fixture


def _run(tmp_path: Path) -> int:
    with mock.patch.object(privacy, 'record_cleanup') as mock_record_cleanup:
        run_cleanup(engine(tmp_path), tmp_path)
    mock_record_cleanup.assert_called_once_with('succeeded', removed=mock.ANY)
    return mock_record_cleanup.call_args.kwargs['removed']


def _book(browser: TestClient, bus: dict, fields: dict, **interval: object) -> str:
    body = {**_body(**interval), 'versions': dict.fromkeys(fields, 1), 'values': fields}
    response = browser.post(_path(bus), json=body)
    assert response.status_code == 201
    return response.json()['id']


def test__retention__apply_retention__anonymizes_at_the_booking_deadline(
    browser: TestClient, bus: dict, tmp_path: Path
) -> None:
    fields = f'{FIELDS}/resource/{bus["id"]}'
    driver = _add(browser, fields, {**DRIVER, 'personal': False})['id']
    seats = _add(browser, fields, {'kind': 'number', 'label': 'Plätze', 'personal': False})['id']
    age = _add(browser, fields, {'kind': 'number', 'label': 'Alter'})['id']
    answers = {driver: 'Erika', seats: 7, age: 61}
    expired = _book(browser, bus, answers)
    kept = _book(browser, bus, answers, start_time='12:00', end_time='13:00')
    cancel = {'version': 1, 'reason': 'Erika ist krank'}
    assert browser.post(f'{_path(bus)}/{expired}/cancel', json=cancel).status_code == 200
    for booking, offset in ((expired, '+0 seconds'), (kept, '+60 seconds')):
        sql(
            tmp_path,
            "UPDATE booking_intervals SET start_utc=1,end_utc=unixepoch('now','-3 years',?) WHERE booking_id=?",
            offset,
            booking,
        )
        sql(
            tmp_path,
            """INSERT INTO mail_deliveries(id,event_id,kind,role,recipient,booking_id)
            VALUES (?1,?1,'booking','extra','office@example.org',?1)""",
            booking,
        )
    # Removing the owner of a booking without a group must not trip the group eligibility trigger.
    _save(browser, **ENABLE)

    assert _run(tmp_path) > 0

    rows = """SELECT b.owner_id IS NULL,d.actor_id IS NULL,d.purpose,d.cancel_reason,b.cancelled
        FROM booking_intervals b JOIN bookings d USING(booking_id) WHERE b.booking_id=?"""
    assert sql(tmp_path, rows, expired) == [(1, 1, '', '', 1)]
    assert sql(tmp_path, rows, kept) == [(0, 0, 'Training', '', 0)]
    values = 'SELECT value FROM booking_answers WHERE booking_id=? ORDER BY value'
    assert sql(tmp_path, values, expired) == [('7',)]
    assert sql(tmp_path, values, kept) == [('"Erika"',), ('61',), ('7',)]
    audit = 'SELECT DISTINCT actor_id IS NULL,owner_id IS NULL,reason FROM booking_audit WHERE booking_id=?'
    assert sql(tmp_path, audit, expired) == [(1, 1, '')]
    assert sql(tmp_path, audit, kept) == [(0, 0, '')]
    assert sql(tmp_path, 'SELECT booking_id FROM mail_deliveries') == [(kept,)]
    outbox = 'SELECT DISTINCT booking_id FROM notification_outbox JOIN booking_audit USING(event_id)'
    assert sql(tmp_path, outbox) == [(kept,)]
    history = {item['id']: item for item in browser.get(_path(bus) + '/history').json()['bookings']}
    assert (history[expired]['owner'], history[expired]['purpose'], history[expired]['cancelled']) == (None, '', True)
    assert browser.get('/api/v1/audit').status_code == 200
    assert browser.get('/api/v1/calendar').status_code == 200
    assert _run(tmp_path) == 0


def test__retention__apply_retention__uses_a_clock_per_data_class(admin: TestClient, tmp_path: Path) -> None:
    for age in ('-4 years', '-2 years'):
        for statement in (
            "INSERT INTO user_audit VALUES (unixepoch('now',?1),?1,'target','suspend')",
            "INSERT INTO resource_audit VALUES (unixepoch('now',?1),?1,'organization','configure')",
        ):
            sql(tmp_path, statement, age)
    for age in ('-91 days', '-89 days'):
        sql(tmp_path, "INSERT INTO identity_audit VALUES (unixepoch('now',?1),'logout','issuer',?1)", age)
        sql(
            tmp_path,
            """INSERT INTO mail_deliveries(id,event_id,kind,role,recipient,created)
            VALUES (?1,?1,'suspend','user','someone',unixepoch('now',?1))""",
            age,
        )
    old = 'SELECT actor,target FROM user_audit WHERE occurred<unixepoch()-365*86400 ORDER BY occurred'

    assert _run(tmp_path) == 4
    assert sql(tmp_path, old) == [(None, None), ('-2 years', 'target')]
    actors = 'SELECT actor FROM resource_audit WHERE occurred<unixepoch()-365*86400 ORDER BY occurred'
    assert sql(tmp_path, actors) == [(None,), ('-2 years',)]
    subjects = "SELECT subject FROM identity_audit WHERE action='logout' ORDER BY occurred"
    assert sql(tmp_path, subjects) == [(None,), ('-89 days',)]
    assert sql(tmp_path, 'SELECT id FROM mail_deliveries') == [('-89 days',)]

    change_policy(admin, audit_years=1, authentication_days=1)
    assert _run(tmp_path) == 3
    assert sql(tmp_path, old) == [(None, None), (None, None)]
    assert sql(tmp_path, subjects) == [(None,), (None,)]


@pytest.mark.parametrize('foreign_keys', ['ON', 'OFF'])
def test__retention__expire_invitations__withdraws_only_overdue_ones(
    admin: TestClient, tmp_path: Path, foreign_keys: str
) -> None:
    invitations = {'addresses': ['old@example.org', 'new@example.org'], 'name': 'Gast', 'note': ''}
    assert admin.post(USERS, json=invitations).status_code == 204
    ((old,),) = sql(tmp_path, "SELECT id FROM users WHERE email='old@example.org'")
    assert sql(tmp_path, 'SELECT count(*) FROM users WHERE subject IS NULL AND invited>=unixepoch()-60') == [(2,)]
    sql(tmp_path, "INSERT INTO access_groups VALUES ('team','Team','team')")
    sql(tmp_path, "INSERT INTO manual_members VALUES (?,'team')", old)
    sql(tmp_path, "UPDATE users SET invited=unixepoch('now','-30 days') WHERE id=?", old)

    with engine(tmp_path).begin() as db:
        db.exec_driver_sql(f'PRAGMA foreign_keys={foreign_keys}')
        assert expire_invitations(db) == 2
    with engine(tmp_path).begin() as db:
        assert expire_invitations(db) == 0

    assert sql(tmp_path, 'SELECT email FROM users WHERE subject IS NULL') == [('new@example.org',)]
    assert sql(tmp_path, 'SELECT * FROM manual_members') == []
    events = "SELECT actor,target FROM user_audit WHERE action='invitation.expired'"
    assert sql(tmp_path, events) == [(None, None)]


def test__retention__expire_invitations__happens_before_an_overdue_invitation_is_claimed(
    admin: TestClient, requests_mock: Mocker, tmp_path: Path
) -> None:
    invitation = {'addresses': ['guest@example.org'], 'name': 'Gast', 'note': ''}
    assert admin.post(USERS, json=invitation).status_code == 204
    ((invited,),) = sql(tmp_path, 'SELECT id FROM users WHERE subject IS NULL')
    sql(tmp_path, "UPDATE users SET invited=unixepoch('now','-31 days') WHERE id=?", invited)

    _login(admin, requests_mock, 'guest', [])

    assert sql(tmp_path, "SELECT id=?,name FROM users WHERE subject='guest'", invited) == [(0, '')]
    assert sql(tmp_path, 'SELECT id FROM users WHERE id=?', invited) == []


def test__retention__run_cleanup__is_atomic_and_repeatable_after_interruption(
    admin: TestClient, tmp_path: Path
) -> None:
    sql(tmp_path, "INSERT INTO user_audit VALUES (1,'actor','target','suspend')")
    sql(tmp_path, "INSERT INTO resource_audit VALUES (1,'actor','organization','configure')")
    sql(tmp_path, "CREATE TRIGGER interrupt BEFORE UPDATE ON resource_audit BEGIN SELECT RAISE(ABORT,'power'); END")
    with mock.patch.object(privacy, 'record_cleanup') as mock_record_cleanup, pytest.raises(Exception, match='power'):
        run_cleanup(engine(tmp_path), tmp_path)
    mock_record_cleanup.assert_called_once_with('failed')
    assert sql(tmp_path, 'SELECT actor FROM user_audit WHERE occurred=1') == [('actor',)]
    sql(tmp_path, 'DROP TRIGGER interrupt')
    assert _run(tmp_path) == 2


def test__retention__policy__is_configured_by_administrators_and_survives_a_restore(
    admin: TestClient, requests_mock: Mocker, tmp_path: Path
) -> None:
    view = admin.get(RETENTION)
    assert view.headers['cache-control'] == 'no-store'
    assert view.json() == {**POLICY_DEFAULTS, 'notification_days': 90}
    guest = _login(admin, requests_mock, 'guest', [])
    assert admin.get(RETENTION, headers=guest).status_code == 403
    assert admin.put(RETENTION, headers=guest, json=POLICY_DEFAULTS).status_code == 403
    for invalid in ({'booking_years': 0}, {'marker_days': 29}, {'invitation_days': 366}, {'notification_days': 1}):
        assert admin.put(RETENTION, json={**POLICY_DEFAULTS, **invalid}).status_code == 422
    backup = tmp_path / 'backup.sqlite3'
    _copy(tmp_path / 'bus-booking.sqlite3', backup)

    change_policy(admin, booking_years=1)
    changed = {**POLICY_DEFAULTS, 'version': 2, 'booking_years': 1, 'notification_days': 90}
    assert admin.get(RETENTION).json() == changed
    assert admin.put(RETENTION, json=POLICY_DEFAULTS).json() == {'detail': 'changed'}
    assert len(markers(tmp_path)) == 1
    _prove(admin, requests_mock)
    assert [entry['category'] for entry in admin.get('/api/v1/audit?action=privacy.retention').json()['entries']] == [
        'privacy'
    ]
    assert admin.get(POLICY).status_code == 200

    _copy(backup, tmp_path / 'bus-booking.sqlite3')
    assert admin.get(RETENTION).json()['booking_years'] == 3
    _run(tmp_path)
    assert admin.get(RETENTION).json() == changed


def _copy(source: Path, target: Path) -> None:
    with sqlite3.connect(source) as origin, sqlite3.connect(target) as destination:
        origin.backup(destination)
    origin.close()
    destination.close()
