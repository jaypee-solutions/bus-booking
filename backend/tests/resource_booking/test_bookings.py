"""Exercise self-service creation through independent browser sessions and SQLite writers."""

import sqlite3

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier
from unittest import mock
from uuid import uuid4

import pytest

from fastapi.testclient import TestClient
from requests_mock import Mocker

from resource_booking import bookings
from resource_booking.application import Settings, create_app
from tests.resource_booking.test_booking_groups import ENABLE, _save
from tests.resource_booking.test_fields import DRIVER, FIELDS, _add
from tests.resource_booking.test_identity import ORIGIN, sign_in
from tests.resource_booking.test_permissions import ACTIVE, POLICY, _login, _prove, _user
from tests.resource_booking.test_publication import ANON, INFO, SETTINGS, _editor, _grant
from tests.resource_booking.test_resources import RESOURCES, TYPES, create

pytest_plugins = ['tests.resource_booking.test_identity']
START = int(datetime(2095, 6, 10, 10, tzinfo=UTC).timestamp())


def _body(**interval: object) -> dict:
    return {
        'request_id': str(uuid4()),
        'timezone': 'UTC',
        'purpose': ' Training ',
        'group_id': None,
        'versions': {},
        'values': {},
        'interval': {
            'start_date': '10.06.95',
            'end_date': '',
            'start_time': '10:00',
            'end_time': '11:00',
            'open_end': False,
            'all_day': False,
            **interval,
        },
    }


@pytest.fixture
def bus(browser: TestClient, requests_mock: Mocker) -> dict:
    browser.headers.update({'Origin': ORIGIN})
    sign_in(browser, requests_mock)
    item = create(browser)
    assert browser.put(f'{RESOURCES}/{item["id"]}', json=ACTIVE).status_code == 204
    return item


def _path(item: dict) -> str:
    return f'{RESOURCES}/{item["id"]}/bookings'


def test__bookings__owner_visibility_and_access_loss(
    browser: TestClient, bus: dict, requests_mock: Mocker, tmp_path: Path
) -> None:
    path = _path(bus)
    guest = _login(browser, requests_mock, 'guest', [])
    user = _user(browser, 'guest')['id']
    _prove(browser, requests_mock)
    assert browser.put(_editor(bus), json=SETTINGS).status_code == 204
    assert browser.get(path, headers=ANON).status_code == 401
    assert browser.post(path, headers=guest, json=_body()).status_code == 403
    grant = _grant(browser, bus, user, 'booker')
    template = f'{FIELDS}/type/{bus["type_id"]}'
    key = _add(browser, template, DRIVER)['id']
    _add(browser, template, {**DRIVER, 'label': 'Internal', 'visibility': 'administrative'})
    form = browser.get(path, headers=guest)
    assert form.headers['cache-control'] == 'no-store'
    assert [field['id'] for field in form.json()['fields']] == [key]
    assert browser.post(path, headers=guest, json=_body()).json() == {'detail': 'changed'}
    body = {**_body(end_time='23:59'), 'versions': {key: 1}}
    assert browser.post(path, headers=guest, json=body).json() == {'detail': {key: 'required'}}
    body['values'] = {key: 'Robin'}
    assert browser.post(path, headers={'X-Draft-Scope': form.json()['draft_scope']}, json=body).status_code == 403
    response = browser.post(path, headers={**guest, 'X-Draft-Scope': user}, json=body)
    assert response.status_code == 201
    assert response.headers['cache-control'] == 'no-store'
    saved = response.json()
    slot = {'start_utc': START, 'end_utc': START + 14 * 3600, 'group': None}
    assert saved == {
        **slot,
        'id': saved['id'],
        'kind': 'open',
        'timezone': 'UTC',
        'purpose': 'Training',
        'answers': [{'label': 'Fahrer', 'value': 'Robin'}],
    }
    assert browser.post(path, headers=guest, json=body).json() == {'detail': 'duplicate'}
    assert browser.get(path).json()['bookings'] == []
    assert browser.get(INFO, headers=ANON).json()['occupancy'] == [{**slot, 'kind': 'open', 'answers': []}]
    conflict = browser.post(path, json={**body, 'request_id': str(uuid4()), 'values': {key: 'Alex'}})
    assert conflict.status_code == 409
    assert conflict.json() == {'detail': {**slot, 'kind': 'open'}}
    assert browser.put(f'{template}/{key}', json={**DRIVER, 'label': 'Driver', 'version': 1}).status_code == 204
    assert browser.get(path, headers=guest).json()['bookings'] == [saved]
    assert (
        browser.put(f'{template}/{key}', json={**DRIVER, 'visibility': 'administrative', 'version': 2}).status_code
        == 204
    )
    assert browser.get(path, headers=guest).json()['bookings'] == [{**saved, 'answers': []}]
    assert browser.delete(f'{template}/{key}?version=3').status_code == 204
    assert browser.get(path, headers=guest).json()['bookings'] == [{**saved, 'answers': []}]
    assert browser.post(POLICY, json={**grant, 'remove': True}).status_code == 204
    assert browser.get(path, headers=guest).status_code == 403
    assert browser.post(path, headers=guest, json=body).status_code == 403
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        assert db.execute("""SELECT b.booking_id,b.owner_id,b.cancelled,d.actor_id,a.actor_id,a.action FROM booking_intervals b
            JOIN bookings d USING(booking_id) JOIN booking_audit a USING(booking_id)
            JOIN notification_outbox USING(event_id)""").fetchall() == [(saved['id'], user, 0, user, user, 'created')]
        assert db.execute('SELECT field_id,version,value FROM booking_answers').fetchall() == [(key, 1, '"Robin"')]


def test__bookings__affiliation_and_server_validation(browser: TestClient, bus: dict) -> None:
    path = _path(bus)
    for change in (
        {'purpose': '  '},
        {'purpose': 'x' * 2001},
        {'purpose': 'x\x00'},
        {'group_id': 'foreign'},
        {'owner_id': 'other'},
    ):
        assert browser.post(path, json={**_body(), **change}).status_code == 422
    assert browser.post(path, json={**_body(), 'timezone': 'Europe/Berlin'}).json() == {'detail': 'changed'}
    assert browser.post(path, json=_body(start_date='1.1.2000')).json() == {'detail': {'start_date': 'future'}}
    assert browser.post(path, json=_body(), headers={'Origin': 'https://other.example'}).status_code == 403
    state = _save(browser, kind='create', name='Team')
    group = state['groups'][0]['id']
    _save(browser, **ENABLE)
    body = {**_body(), 'group_id': group}
    for entry in (_body(), body):
        assert browser.post(path, json=entry).json() == {'detail': {'group_id': 'invalid'}}
    _save(browser, kind='assign', user_id=state['users'][0]['id'], group_ids=[group], default_id=group)
    assert browser.get(path).json()['groups']['default_id'] == group
    assert browser.post(path, json=body).json()['group'] == 'Team'
    _save(browser, kind='update', group_id=group, name='West', active=False)
    assert browser.post(path, json={**body, 'request_id': str(uuid4())}).status_code == 422
    assert browser.get(path).json()['bookings'][0]['group'] == 'West'
    _save(browser, kind='configure', enabled=False)
    assert browser.get(path).json()['bookings'][0]['group'] is None
    assert (
        browser.put(f'{RESOURCES}/{bus["id"]}', json={**ACTIVE, 'version': 2, 'state': 'inactive'}).status_code == 204
    )
    assert browser.post(path, json=_body()).status_code == 403


def test__bookings__deadline_rolls_back_every_write(browser: TestClient, bus: dict, tmp_path: Path) -> None:
    path = _path(bus)
    with mock.patch.object(bookings, 'time') as mock_time:
        mock_time.time.side_effect = [START - 1, START]
        assert browser.post(path, json=_body()).json() == {'detail': {'start_date': 'future'}}
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        for table in ('booking_intervals', 'bookings', 'booking_audit', 'notification_outbox'):
            assert db.execute(f'SELECT * FROM {table}').fetchall() == []
    assert browser.post(path, json=_body()).status_code == 201


@pytest.mark.parametrize('case', ['collision', 'adjacent', 'other', 'replay'])
def test__bookings__independent_writers(
    browser: TestClient, bus: dict, requests_mock: Mocker, tmp_path: Path, case: str
) -> None:
    first = _path(bus)
    second = first
    left = _body()
    right = _body(start_time='10:30', end_time='12:00')
    if case == 'other':
        assert browser.post(TYPES, json={'name': 'Studio', 'template': 'room'}).status_code == 204
        room_type = next(t for t in browser.get(RESOURCES).json()['types'] if t['template'] == 'room')
        assert (
            browser.post(RESOURCES, json={'name': 'Studio', 'slug': 'studio', 'type_id': room_type['id']}).status_code
            == 204
        )
        room = browser.get(RESOURCES + '?slug=studio').json()['resources'][0]
        assert browser.put(f'{RESOURCES}/{room["id"]}', json={**ACTIVE, 'name': 'Studio'}).status_code == 204
        second = _path(room)
        right = _body()
    elif case == 'adjacent':
        right = _body(start_time='11:00', end_time='12:00')
    elif case == 'replay':
        right = left
    barrier = Barrier(2, timeout=5)

    def submit(client: TestClient, path: str, body: dict) -> int:
        barrier.wait()
        return client.post(path, json=body).status_code

    with TestClient(create_app(Settings(data_dir=tmp_path)), base_url=ORIGIN, follow_redirects=False) as other:
        other.headers.update({'Origin': ORIGIN})
        sign_in(other, requests_mock, sub='second' if case != 'replay' else 'person-42')
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(submit, browser, first, left)
            b = pool.submit(submit, other, second, right)
            expected = [201, 409] if case in ('collision', 'replay') else [201, 201]
            assert sorted([a.result(), b.result()]) == expected
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3', autocommit=True)) as db:
        assert db.execute('SELECT count(*) FROM notification_outbox').fetchone() == (expected.count(201),)
        db.execute('UPDATE booking_intervals SET cancelled=1')
    assert browser.post(first, json=_body()).status_code == 201
