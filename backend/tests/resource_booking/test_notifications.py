"""Exercise recipient settings, delivery status, manual recovery and the erasure notice."""

import json

from pathlib import Path
from unittest import mock
from uuid import uuid4

import pytest
import sqlalchemy as sa

from fastapi.testclient import TestClient
from requests_mock import Mocker

from resource_booking import delivery
from resource_booking.delivery import run_once
from resource_booking.notifications import Recipients, erasure_notice, recipients
from tests.resource_booking.test_bookings import _body
from tests.resource_booking.test_delivery import ADMIN, COACH, GUEST, OFFICE, _book, _sql, engine, world
from tests.resource_booking.test_mail import SENDER, Relay, relay
from tests.resource_booking.test_permissions import ACTIVE, USERS, _login, _prove, _user
from tests.resource_booking.test_publication import _grant
from tests.resource_booking.test_resources import RESOURCES

__all__ = ['engine', 'relay', 'world']

pytest_plugins = ['tests.resource_booking.test_identity']
API = '/api/v1/notifications'
SETTINGS = f'{API}/settings'
DELIVERIES = f'{API}/deliveries'
OTHER_SENDER = 'verein@example.org'


@pytest.fixture
def transport() -> bool:
    return True


@pytest.fixture(autouse=True)
def smtp(transport: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    """Configure the application's transport but keep its worker idle; tests deliver explicitly."""
    if transport:
        config = {'host': '127.0.0.1', 'port': 9, 'security': 'none', 'senders': [SENDER, OTHER_SENDER]}
        monkeypatch.setenv('RESOURCE_BOOKING_SMTP', json.dumps(config))
        monkeypatch.setattr(delivery, 'run_once', mock.Mock())


def _resource(browser: TestClient, world: dict) -> str:
    return f'{API}/resources/{world["bus"]["id"]}/settings'


def _van(browser: TestClient, world: dict) -> dict:
    definition = {'name': 'Van', 'type_id': world['bus']['type_id'], 'slug': 'van'}
    assert browser.post(RESOURCES, json=definition).status_code == 204
    van = browser.get(RESOURCES + '?slug=van').json()['resources'][0]
    assert browser.put(f'{RESOURCES}/{van["id"]}', json={**ACTIVE, 'name': 'Van'}).status_code == 204
    return van


def test__notifications__organization_settings(
    browser: TestClient, world: dict, tmp_path: Path, engine: sa.Engine
) -> None:
    response = browser.get(SETTINGS)
    assert response.headers['cache-control'] == 'no-store'
    organization = {
        'version': 1,
        'sender': None,
        'sender_name': '',
        'managers': True,
        'addresses': [OFFICE],
        'history_days': 90,
    }
    bus = {'id': world['bus']['id'], 'name': 'Bus', 'version': 0, 'override': None}
    assert response.json() == {
        'admin': True,
        'transport': True,
        'senders': [SENDER, OTHER_SENDER],
        'organization': organization,
        'resources': [bus],
    }
    assert browser.get(SETTINGS, headers=world['coach']).json() == {
        'admin': False,
        'transport': True,
        'senders': [],
        'organization': None,
        'resources': [bus],
    }
    assert browser.get(SETTINGS, headers=world['guest']).status_code == 403

    change = {**organization, 'sender': OTHER_SENDER, 'sender_name': ' TSV ', 'managers': False, 'history_days': 30}
    change['addresses'] = ['Office@Example.org', 'Office@example.org', '']
    assert browser.put(SETTINGS, headers=world['coach'], json=change).status_code == 403
    for invalid, detail in (
        ({'sender': 'other@example.org'}, {'sender': 'invalid'}),
        ({'addresses': ['nobody']}, {'addresses': 'invalid'}),
    ):
        response = browser.put(SETTINGS, json={**change, **invalid})
        assert (response.status_code, response.json()) == (422, {'detail': detail})
    for invalid in ({'history_days': 0}, {'history_days': 1096}, {'owner': False}, {'sender_name': 'x' * 121}):
        assert browser.put(SETTINGS, json={**change, **invalid}).status_code == 422
    assert browser.put(SETTINGS, json=change).status_code == 204
    assert browser.put(SETTINGS, json=change).json() == {'detail': 'changed'}
    assert browser.get(SETTINGS).json()['organization'] == {
        **change,
        'version': 2,
        'sender_name': 'TSV',
        'addresses': ['Office@example.org'],
    }
    with engine.connect() as db:
        assert recipients(db, world['bus']['id']) == Recipients(managers=False, addresses=['Office@example.org'])
    assert _sql(tmp_path, "SELECT action FROM resource_audit WHERE target='organization'") == [
        ('mail.configure:managers=0,addresses=1,history_days=30',)
    ]


def test__notifications__resource_settings(browser: TestClient, world: dict, engine: sa.Engine, tmp_path: Path) -> None:
    van = _van(browser, world)
    path = _resource(browser, world)
    override = {'managers': False, 'addresses': ['keys@example.org']}
    coach = world['coach']
    assert browser.put(path, headers=world['guest'], json={'version': 0, 'override': override}).status_code == 403
    other = f'{API}/resources/{van["id"]}/settings'
    assert browser.put(other, headers=coach, json={'version': 0, 'override': None}).status_code == 403
    assert [item['name'] for item in browser.get(SETTINGS, headers=coach).json()['resources']] == ['Bus']
    assert browser.put(f'{API}/resources/{uuid4()}/settings', json={'version': 0, 'override': None}).status_code == 409
    invalid = {'version': 0, 'override': {**override, 'addresses': ['nobody']}}
    assert browser.put(path, headers=coach, json=invalid).json() == {'detail': {'addresses': 'invalid'}}

    assert browser.put(path, headers=coach, json={'version': 0, 'override': override}).status_code == 204
    assert browser.put(path, headers=coach, json={'version': 0, 'override': None}).json() == {'detail': 'changed'}
    assert browser.get(SETTINGS, headers=coach).json()['resources'][0] == {
        'id': world['bus']['id'],
        'name': 'Bus',
        'version': 1,
        'override': override,
    }
    with engine.connect() as db:
        assert recipients(db, world['bus']['id']) == Recipients(**override)
        assert recipients(db, van['id']) == Recipients(managers=True, addresses=[OFFICE])

    assert browser.put(path, headers=coach, json={'version': 1, 'override': None}).status_code == 204
    assert browser.get(SETTINGS, headers=coach).json()['resources'][0]['override'] is None
    with engine.connect() as db:
        assert recipients(db, world['bus']['id']) == Recipients(managers=True, addresses=[OFFICE])
    assert _sql(tmp_path, "SELECT action FROM resource_audit WHERE action LIKE 'mail.%' ORDER BY rowid") == [
        ('mail.configure:managers=0,addresses=1',),
        ('mail.configure:inherit',),
    ]


@pytest.mark.parametrize('transport', [False])
def test__notifications__without_transport(browser: TestClient, world: dict) -> None:
    settings = browser.get(SETTINGS).json()
    assert (settings['transport'], settings['senders']) == (False, [])
    change = {**settings['organization'], 'sender': SENDER}
    assert browser.put(SETTINGS, json=change).json() == {'detail': {'sender': 'invalid'}}
    assert browser.put(SETTINGS, json={**change, 'sender': None}).status_code == 204


def test__notifications__status_and_manual_recovery(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine, *, requests_mock: Mocker, tmp_path: Path
) -> None:
    _book(browser, world)
    relay.replies['RCPT'] = '550 unknown mailbox'
    run_once(engine, relay.config())
    suspended = {key: _user(browser, 'guest')[key] for key in ('name', 'note', 'version')}
    path = f'{USERS}/{world["ids"]["guest"]}'
    assert browser.put(path, json={**suspended, 'enabled': False}).status_code == 204
    run_once(engine, relay.config())

    response = browser.get(DELIVERIES)
    assert response.headers['cache-control'] == 'no-store'
    listed = response.json()
    by_target = {(item['event'], item['role']): item for item in listed}
    created = by_target['created', 'owner']
    assert created == {
        'id': created['id'],
        'event': 'created',
        'resource_id': world['bus']['id'],
        'resource': 'Bus',
        'start_utc': _sql(tmp_path, 'SELECT start_utc FROM booking_intervals')[0][0],
        'end_utc': _sql(tmp_path, 'SELECT end_utc FROM booking_intervals')[0][0],
        'timezone': 'UTC',
        'role': 'owner',
        'recipient': GUEST,
        'status': 'failed',
        'attempts': 1,
        'error': 'rejected',
        'updated': created['updated'],
    }
    notice = by_target['suspend', 'user']
    assert (notice['resource'], notice['start_utc'], notice['recipient']) == (None, None, GUEST)
    assert sorted(by_target) == [
        ('access', 'manager'),
        ('created', 'extra'),
        ('created', 'manager'),
        ('created', 'owner'),
        ('suspend', 'user'),
    ]

    coach = world['coach']
    scoped = browser.get(DELIVERIES, headers=coach).json()
    assert {(item['event'], item['role'], item['recipient']) for item in scoped} == {
        ('access', 'manager', None),
        ('created', 'extra', OFFICE),
        ('created', 'manager', None),
        ('created', 'owner', None),
    }
    assert browser.get(DELIVERIES, headers=world['guest']).status_code == 401

    retry = f'{DELIVERIES}/{created["id"]}/retry'
    assert browser.post(retry, headers={**coach, 'Origin': 'https://other.example'}).status_code == 403
    assert browser.post(retry, headers=coach).status_code == 204
    assert browser.post(retry, headers=coach).json() == {'detail': 'changed'}
    assert browser.post(f'{DELIVERIES}/{uuid4()}/retry', headers=coach).json() == {'detail': 'changed'}
    assert browser.post(f'{DELIVERIES}/{notice["id"]}/retry', headers=coach).status_code == 403
    assert browser.post(f'{DELIVERIES}/{notice["id"]}/retry').status_code == 204
    state = next(item for item in browser.get(DELIVERIES).json() if item['id'] == created['id'])
    assert (state['status'], state['attempts'], state['error']) == ('pending', 0, None)
    assert _sql(tmp_path, "SELECT target,action FROM resource_audit WHERE action LIKE 'mail.%' ORDER BY rowid") == [
        (world['bus']['id'], f'mail.retry:{created["id"]}'),
        ('organization', f'mail.retry:{notice["id"]}'),
    ]

    relay.replies.clear()
    run_once(engine, relay.config())
    # the retried notice reaches the suspended account; its booking mail stays withheld
    assert [message['Subject'] for message in relay.messages] == ['Konto gesperrt']
    assert _sql(tmp_path, 'SELECT status,error FROM mail_deliveries WHERE id=?', created['id']) == [
        ('suppressed', 'denied')
    ]


def test__notifications__managers_of_other_resources_see_nothing(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine, requests_mock: Mocker
) -> None:
    van = _van(browser, world)
    other = _login(browser, requests_mock, 'driver', [])
    user = _user(browser, 'driver')['id']
    _prove(browser, requests_mock)
    _grant(browser, van, user, 'manager')
    _book(browser, world)
    relay.replies['RCPT'] = '550 unknown mailbox'
    run_once(engine, relay.config())
    failed = browser.get(DELIVERIES).json()[0]['id']

    assert browser.get(DELIVERIES, headers=other).json() == []
    assert browser.post(f'{DELIVERIES}/{failed}/retry', headers=other).status_code == 403


def test__notifications__erasure_notice(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine, tmp_path: Path
) -> None:
    ids, coach = world['ids'], world['coach']
    delivered = _book(browser, world)
    body = {**_body(start_time='14:00', end_time='15:00'), 'owner_id': ids['coach']}
    kept = browser.post(f'{world["path"]}/managed', headers=coach, json=body).json()['id']
    run_once(engine, relay.config())
    queued = _book(browser, world, start_time='12:00', end_time='13:00')
    _sql(tmp_path, "INSERT INTO mail_events(kind,user_id) VALUES ('suspend',?)", ids['guest'])
    assert _sql(tmp_path, 'SELECT count(*) FROM mail_deliveries WHERE booking_id=?', delivered) == [(3,)]

    with engine.begin() as db:
        erasure_notice(db, user_id=ids['guest'], administrator_id=ids['admin'], booking_ids=[queued])

    assert _sql(tmp_path, 'SELECT DISTINCT booking_id FROM mail_deliveries') == [(kept,)]
    assert _sql(tmp_path, 'SELECT count(*) FROM notification_outbox') == [(0,)]
    assert _sql(tmp_path, 'SELECT kind,user_id,resource_id,booking_id FROM mail_events') == [
        ('erasure', ids['admin'], world['bus']['id'], queued)
    ]
    relay.messages.clear()
    run_once(engine, relay.config())
    (message,) = relay.messages
    assert (message['To'], message['Subject']) == (ADMIN, 'Zeitraum wieder frei: Bus')
    assert COACH != message['To']
