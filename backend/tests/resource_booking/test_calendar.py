"""Exercise calendar projections with independent identity cookies and current grants."""

import sqlite3

from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient
from requests_mock import Mocker

from tests.resource_booking.test_booking_groups import ENABLE, _save
from tests.resource_booking.test_bookings import START, _body, _path
from tests.resource_booking.test_bookings import bus as bus_fixture
from tests.resource_booking.test_fields import DRIVER, FIELDS, _add
from tests.resource_booking.test_permissions import POLICY, _login, _prove, _user
from tests.resource_booking.test_publication import ANON, INFO, SETTINGS, _editor, _grant
from tests.resource_booking.test_resources import RESOURCES

pytest_plugins = ['tests.resource_booking.test_identity']
bus = bus_fixture
CAL = '/api/v1/calendar'
FILTER = CAL + '/filters'
EMPTY = {'resource': None, 'group': None, 'mine': False}


def test__calendar__scope_and_history(browser: TestClient, bus: dict, requests_mock: Mocker, tmp_path: Path) -> None:
    owner = _login(browser, requests_mock, 'guest', [])
    manager = _login(browser, requests_mock, 'manager', [])
    outsider = _login(browser, requests_mock, 'other', [])
    _prove(browser, requests_mock)
    hidden = {'resources': [], 'entries': [], 'filters': None}
    assert browser.get(CAL, headers=ANON).json() == hidden
    assert browser.get(CAL, headers=outsider).json() == {**hidden, 'filters': EMPTY}
    grant = _grant(browser, bus, _user(browser, 'guest')['id'], 'booker')
    _grant(browser, bus, _user(browser, 'manager')['id'], 'manager')
    assert browser.post(_path(bus), headers=owner, json=_body()).status_code == 201
    assert browser.post(_path(bus), json=_body(start_time='12:00', end_time='13:00')).status_code == 201
    entry = {
        'slug': 'sportbus',
        'mine': False,
        'purpose': None,
        'answers': [],
        'group': None,
        'kind': 'timed',
        'start_utc': START,
        'end_utc': START + 3600,
    }
    second = {**entry, 'start_utc': START + 7200, 'end_utc': START + 10800}
    assert browser.get(CAL, headers=owner).json()['entries'] == [{**entry, 'mine': True, 'purpose': 'Training'}, second]
    assert browser.get(CAL, headers=manager).json()['entries'] == [
        {**item, 'purpose': 'Training'} for item in (entry, second)
    ]
    saved = {**EMPTY, 'resource': 'sportbus', 'mine': True}
    assert browser.put(FILTER, headers=ANON, json=saved).status_code == 401
    assert browser.put(FILTER, headers=outsider, json=saved).status_code == 409
    assert browser.put(FILTER, headers=owner, json=saved).status_code == 204
    assert browser.get(CAL, headers=owner).json()['filters'] == saved
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3', autocommit=True)) as db:
        db.execute('UPDATE booking_intervals SET start_utc=1,end_utc=2 WHERE start_utc=?', (START + 7200,))
    assert [row['start_utc'] for row in browser.get(CAL, headers=owner).json()['entries']] == [START]
    assert [row['start_utc'] for row in browser.get(CAL, headers=manager).json()['entries']] == [1, START]
    assert browser.get(CAL).json()['entries'][0]['mine'] is True
    assert browser.post(POLICY, json={**grant, 'remove': True}).status_code == 204
    assert browser.get(CAL, headers=owner).json() == {**hidden, 'filters': {**EMPTY, 'mine': True}}
    assert browser.put(_editor(bus), json=SETTINGS).status_code == 204
    response = browser.get(CAL, headers=ANON)
    assert response.headers['cache-control'] == 'private, no-store'
    assert response.json() == {
        **hidden,
        'resources': [{'slug': 'sportbus', 'name': 'Bus', 'timezone': 'UTC', 'resource_id': None}],
        'entries': [entry],
    }
    assert browser.get(CAL, headers=owner).json()['entries'] == [entry]


def test__calendar__publication_and_filters(browser: TestClient, bus: dict) -> None:
    state = _save(browser, kind='create', name='Team')
    group = state['groups'][0]['id']
    _save(browser, **ENABLE)
    _save(browser, kind='assign', user_id=state['users'][0]['id'], group_ids=[group], default_id=group)
    field = _add(browser, f'{FIELDS}/resource/{bus["id"]}', {**DRIVER, 'visibility': 'public'})['id']
    approval = f'{RESOURCES}/{bus["id"]}/field-approval/{field}'
    assert browser.put(_editor(bus), json=SETTINGS).status_code == 204
    body = {**_body(), 'group_id': group, 'versions': {field: 1}, 'values': {field: 'Example'}}
    assert browser.post(_path(bus), json=body).status_code == 201
    for approved in (False, True, False):
        if approved or browser.get(CAL, headers=ANON).json()['entries'][0]['answers']:
            assert browser.put(approval, json={'approved': approved, 'version': 1}).status_code == 204
        answers = [{'label': 'Fahrer', 'value': 'Example'}] if approved else []
        assert browser.get(CAL, headers=ANON).json()['entries'][0]['answers'] == answers
        assert browser.get(INFO, headers=ANON).json()['occupancy'][0]['answers'] == answers
    filters = {**EMPTY, 'group': 'Team'}
    assert browser.put(FILTER, json=filters).status_code == 204
    assert browser.get(CAL).json()['filters'] == filters
    _save(browser, kind='configure', enabled=False)
    assert browser.get(CAL).json()['filters'] == EMPTY
    assert browser.put(FILTER, json=filters).status_code == 409
