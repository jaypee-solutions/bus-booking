"""Exercise editing, cancellation and manager corrections of retained reservations over HTTP."""

import json
import sqlite3

from contextlib import closing
from pathlib import Path
from unittest import mock
from uuid import uuid4

import pytest

from fastapi.testclient import TestClient
from requests_mock import Mocker

from resource_booking import bookings, lifecycle
from tests.resource_booking.test_booking_groups import ENABLE, _save
from tests.resource_booking.test_bookings import START, _body, _path
from tests.resource_booking.test_fields import DRIVER, FIELDS, _add
from tests.resource_booking.test_identity import ORIGIN, sign_in
from tests.resource_booking.test_permissions import ACTIVE, POLICY, _login, _prove, _user
from tests.resource_booking.test_publication import _grant
from tests.resource_booking.test_resources import RESOURCES, create

pytest_plugins = ['tests.resource_booking.test_identity']
HISTORY_RESOURCES = '/api/v1/booking-history/resources'
HOUR = 3600


@pytest.fixture
def club(browser: TestClient, requests_mock: Mocker) -> dict:
    """An active bus, a verified administrator and one signed-in Booker."""
    browser.headers.update({'Origin': ORIGIN})
    sign_in(browser, requests_mock)
    bus = create(browser)
    assert browser.put(f'{RESOURCES}/{bus["id"]}', json=ACTIVE).status_code == 204
    guest = _login(browser, requests_mock, 'guest', [])
    user = _user(browser, 'guest')['id']
    _prove(browser, requests_mock)
    grant = _grant(browser, bus, user, 'booker')
    return {'bus': bus, 'path': _path(bus), 'guest': guest, 'user': user, 'grant': grant}


def _history(browser: TestClient, path: str, headers: dict | None = None) -> dict:
    response = browser.get(f'{path}/history', headers=headers)
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    return response.json()


def _find(browser: TestClient, path: str, booking: str, headers: dict | None = None) -> dict:
    return next(item for item in _history(browser, path, headers)['bookings'] if item['id'] == booking)


def _change(item: dict, **changes: object) -> dict:
    return {
        'version': item['version'],
        'timezone': 'UTC',
        'interval': None,
        'purpose': item['purpose'],
        'group_id': item['group_id'],
        'owner_id': item['owner_id'],
        'values': item['values'],
        'versions': {field['id']: field['version'] for field in item['fields']},
        **changes,
    }


def _interval(start: str, end: str, day: str = '10.06.2095') -> dict:
    return {**_body()['interval'], 'start_date': day, 'end_date': day, 'start_time': start, 'end_time': end}


def _query(tmp_path: Path, statement: str) -> list[tuple]:
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        return db.execute(statement).fetchall()


def test__lifecycle__booker_edits_and_cancels(
    browser: TestClient, club: dict, requests_mock: Mocker, tmp_path: Path
) -> None:
    path, guest, user = club['path'], club['guest'], club['user']
    booking = browser.post(path, headers=guest, json=_body()).json()['id']
    assert browser.post(path, headers=guest, json=_body(start_time='12:00', end_time='13:00')).status_code == 201
    page = _history(browser, path, guest)
    assert (page['draft_scope'], page['manager'], page['fields'], page['owners']) == (user, False, [], [])
    original = page['bookings'][0]
    assert original == {
        'id': booking,
        'version': 1,
        'start_utc': START,
        'end_utc': START + HOUR,
        'timezone': 'UTC',
        'kind': 'timed',
        'purpose': 'Training',
        'group_id': None,
        'group': None,
        'owner_id': user,
        'owner': None,
        'cancelled': False,
        'cancel_reason': None,
        'editable': True,
        'reason_required': False,
        'interval': _interval('10:00', '11:00'),
        'fields': [],
        'values': {},
    }
    target = f'{path}/{booking}'
    unchanged = browser.put(target, headers=guest, json=_change(original, interval=original['interval']))
    assert unchanged.json() == original

    for change, status, detail in (
        (
            {'interval': _interval('10:30', '12:30')},
            409,
            {'start_utc': START + 2 * HOUR, 'end_utc': START + 3 * HOUR, 'group': None, 'kind': 'timed'},
        ),
        ({'version': 2}, 409, 'changed'),
        ({'timezone': 'Europe/Berlin'}, 409, 'changed'),
        ({'purpose': ' '}, 422, {'purpose': 'invalid'}),
        ({'reason': 'x' * 2001}, 422, {'reason': 'invalid'}),
        ({'owner_id': None}, 403, 'denied'),
        ({'group_id': 'foreign'}, 422, {'group_id': 'invalid'}),
        ({'interval': _interval('10:00', '11:00', '1.1.2000')}, 422, {'start_date': 'future'}),
    ):
        response = browser.put(target, headers=guest, json=_change(original, **change))
        assert (response.status_code, response.json()) == (status, {'detail': detail})
    assert (
        browser.put(target, headers={**guest, 'Origin': 'https://other.example'}, json=_change(original)).status_code
        == 403
    )
    assert _find(browser, path, booking, guest) == original

    edited = browser.put(
        target, headers=guest, json=_change(original, purpose='Match', interval=_interval('10:00', '11:30'))
    )
    assert edited.headers['cache-control'] == 'no-store'
    assert edited.json() == {
        **original,
        'version': 2,
        'end_utc': START + HOUR * 3 // 2,
        'purpose': 'Match',
        'interval': _interval('10:00', '11:30'),
    }

    other = _login(browser, requests_mock, 'other', [])
    _prove(browser, requests_mock)
    _grant(browser, club['bus'], _user(browser, 'other')['id'], 'booker')
    assert _history(browser, path, other)['bookings'] == []
    cancel = {'version': 2}
    assert browser.put(target, headers=other, json=_change(edited.json())).status_code == 404
    assert browser.post(f'{target}/cancel', headers=other, json=cancel).status_code == 404
    assert browser.post(f'{path}/{uuid4()}/cancel', headers=guest, json=cancel).json() == {'detail': 'missing'}

    cancelled = browser.post(f'{target}/cancel', headers=guest, json={**cancel, 'reason': ' Illness '})
    assert cancelled.headers['cache-control'] == 'no-store'
    assert cancelled.json() == {
        **edited.json(),
        'version': 3,
        'cancelled': True,
        'cancel_reason': 'Illness',
        'editable': False,
    }
    assert _find(browser, path, booking, guest) == cancelled.json()
    assert browser.post(f'{target}/cancel', headers=guest, json=cancel).json() == {'detail': 'changed'}
    assert browser.post(f'{target}/cancel', headers=guest, json={'version': 3}).json() == {'detail': 'cancelled'}
    assert browser.put(target, headers=guest, json=_change(cancelled.json())).json() == {'detail': 'cancelled'}
    assert browser.post(path, headers=other, json=_body()).status_code == 201

    audit = _query(
        tmp_path,
        f"""SELECT a.action,a.version,a.actor_id,a.owner_id,a.reason,a.changes FROM booking_audit a
        JOIN notification_outbox USING(event_id) WHERE a.booking_id='{booking}' ORDER BY a.version""",
    )
    assert audit == [
        ('created', 1, user, user, '', ''),
        (
            'updated',
            2,
            user,
            user,
            '',
            json.dumps(
                {
                    'interval': [[START, START + HOUR], [START, START + HOUR * 3 // 2]],
                    'purpose': True,
                }
            ),
        ),
        ('cancelled', 3, user, user, 'Illness', ''),
    ]

    assert browser.post(POLICY, json={**club['grant'], 'remove': True}).status_code == 204
    assert browser.get(f'{path}/history', headers=guest).status_code == 403
    assert browser.get(HISTORY_RESOURCES, headers=guest).json() == []


def test__lifecycle__booker_deadline_is_strict(browser: TestClient, club: dict) -> None:
    path, guest = club['path'], club['guest']
    booking = browser.post(path, headers=guest, json=_body()).json()['id']
    original = _find(browser, path, booking, guest)
    target = f'{path}/{booking}'
    edit = _change(original, purpose='Late')
    cancel = {'version': 1}
    expired = {'detail': 'expired'}

    with mock.patch.object(lifecycle, 'time') as mock_time:
        mock_time.time.return_value = START
        assert browser.put(target, headers=guest, json=edit).json() == expired
        assert browser.post(f'{target}/cancel', headers=guest, json=cancel).json() == expired
        assert _find(browser, path, booking, guest) == {**original, 'editable': False}
        # the deadline passes between the first check and the commit
        mock_time.time.side_effect = [START - 1, START - 1, START]
        assert browser.put(target, headers=guest, json=edit).json() == expired
        mock_time.time.side_effect = [START - 1, START - 1, START]
        assert browser.post(f'{target}/cancel', headers=guest, json=cancel).json() == expired
    with mock.patch.object(bookings, 'time') as mock_time:
        # the proposed start passes before commit
        mock_time.time.side_effect = [START + HOUR - 1, START + HOUR]
        response = browser.put(target, headers=guest, json={**edit, 'interval': _interval('11:00', '12:00')})
        assert response.json() == {'detail': {'start_date': 'future'}}
    assert _find(browser, path, booking, guest) == original


def test__lifecycle__keeps_historical_field_definitions(browser: TestClient, club: dict, tmp_path: Path) -> None:
    path, guest = club['path'], club['guest']
    template = f'{FIELDS}/type/{club["bus"]["type_id"]}'
    destination = {'kind': 'dropdown', 'label': 'Ziel', 'choices': ['A', 'B']}
    driver = _add(browser, template, DRIVER)['id']
    target_field = _add(browser, template, destination)['id']
    body = {**_body(), 'versions': {driver: 1, target_field: 1}, 'values': {driver: 'Robin', target_field: 'A'}}
    booking = browser.post(path, headers=guest, json=body).json()['id']

    assert browser.put(f'{template}/{driver}', json={**DRIVER, 'label': 'Driver', 'version': 1}).status_code == 204
    assert (
        browser.put(f'{template}/{target_field}', json={**destination, 'choices': ['C'], 'version': 1}).status_code
        == 204
    )
    occasion = _add(browser, template, {'kind': 'text', 'label': 'Anlass', 'required': True})['id']
    internal = _add(browser, template, {'kind': 'text', 'label': 'Intern', 'visibility': 'administrative'})['id']

    original = _find(browser, path, booking, guest)
    assert [(f['id'], f['version'], f['label'], f['required']) for f in original['fields']] == [
        (driver, 1, 'Fahrer', True),
        (target_field, 1, 'Ziel', False),
        (occasion, 1, 'Anlass', False),
    ]
    assert original['values'] == {driver: 'Robin', target_field: 'A'}
    target = f'{path}/{booking}'
    versions = _change(original)['versions']
    for change, status, detail in (
        ({'values': {driver: 'Robin', target_field: 'C'}}, 422, {target_field: 'invalid'}),
        ({'values': {target_field: 'A'}}, 422, {driver: 'required'}),
        ({'values': {driver: 'Robin', internal: 'x'}}, 422, {internal: 'invalid'}),
        ({'versions': {**versions, driver: 2}}, 409, 'changed'),
    ):
        response = browser.put(target, headers=guest, json=_change(original, **change))
        assert (response.status_code, response.json()) == (status, {'detail': detail})

    # an unrelated edit does not need the newly required field
    renamed = browser.put(target, headers=guest, json=_change(original, purpose='Match')).json()
    assert renamed['values'] == original['values']
    values = {driver: 'Alex', target_field: 'B', occasion: 'Cup'}
    answered = browser.put(target, headers=guest, json=_change(renamed, values=values)).json()
    assert answered['values'] == values

    assert (
        browser.put(f'{template}/{driver}', json={**DRIVER, 'visibility': 'administrative', 'version': 2}).status_code
        == 204
    )
    assert browser.delete(f'{template}/{target_field}?version=2').status_code == 204
    hidden = _find(browser, path, booking, guest)
    assert hidden['values'] == {target_field: 'B', occasion: 'Cup'}
    assert [f['id'] for f in hidden['fields']] == [target_field, occasion]
    saved = browser.put(target, headers=guest, json=_change(hidden, values={target_field: 'A', occasion: 'Cup'}))
    assert saved.status_code == 200
    assert sorted(_query(tmp_path, 'SELECT field_id,version,value FROM booking_answers')) == sorted(
        [
            (driver, 1, '"Alex"'),
            (target_field, 1, '"A"'),
            (occasion, 1, '"Cup"'),
        ]
    )
    assert _find(browser, path, booking)['values'] == {driver: 'Alex', target_field: 'A', occasion: 'Cup'}


def test__lifecycle__affiliation_history(browser: TestClient, club: dict, tmp_path: Path) -> None:
    path, guest, user = club['path'], club['guest'], club['user']
    _save(browser, kind='create', name='Club')
    state = _save(browser, kind='create', name='West')
    first, second = [group['id'] for group in state['groups']]
    _save(browser, **ENABLE)
    _save(browser, kind='assign', user_id=user, group_ids=[first], default_id=first)
    booking = browser.post(path, headers=guest, json={**_body(), 'group_id': first}).json()['id']
    _save(browser, kind='update', group_id=first, name='Club', active=False)
    target = f'{path}/{booking}'

    original = _find(browser, path, booking, guest)
    assert (original['group_id'], original['group']) == (first, 'Club')
    kept = browser.put(target, headers=guest, json=_change(original, purpose='Match')).json()
    assert kept['group_id'] == first
    rejected = {'detail': {'group_id': 'invalid'}}
    assert browser.put(target, headers=guest, json=_change(kept, group_id=second)).json() == rejected
    _save(browser, kind='assign', user_id=user, group_ids=[second], default_id=second)
    assert _history(browser, path, guest)['groups'] == {
        'enabled': True,
        'groups': [{'id': second, 'name': 'West'}],
        'default_id': second,
    }
    moved = browser.put(target, headers=guest, json=_change(kept, group_id=second)).json()
    assert moved['group'] == 'West'
    assert browser.put(target, headers=guest, json=_change(moved, group_id=first)).json() == rejected

    admin = _history(browser, path)
    assert admin['groups']['groups'] == [{'id': second, 'name': 'West'}]
    ownerless = {**_body(start_time='14:00', end_time='15:00'), 'owner_id': None}
    assert browser.post(f'{path}/managed', json=ownerless).json() == rejected
    assert browser.post(f'{path}/managed', json={**ownerless, 'group_id': second}).status_code == 201

    _save(browser, kind='configure', enabled=False)
    hidden = _find(browser, path, booking, guest)
    assert (hidden['group_id'], hidden['group']) == (None, None)
    assert browser.put(target, headers=guest, json=_change(hidden, group_id=first)).json() == rejected
    released = browser.put(target, json=_change(hidden, owner_id=None, reason='Correction'))
    assert released.status_code == 200
    assert _query(tmp_path, f"SELECT owner_id,group_id FROM booking_intervals WHERE booking_id='{booking}'") == [
        (None, second)
    ]
    assert browser.post(f'{path}/managed', json={**_body(), 'owner_id': None, 'group_id': second}).json() == rejected


def test__lifecycle__manager_scope_and_corrections(
    browser: TestClient, club: dict, requests_mock: Mocker, tmp_path: Path
) -> None:
    path, bus = club['path'], club['bus']
    rider, rider_id = club['guest'], club['user']
    manager = _login(browser, requests_mock, 'coach', [])
    manager_id = _user(browser, 'coach')['id']
    _login(browser, requests_mock, 'outsider', [])
    outsider_id = _user(browser, 'outsider')['id']
    _prove(browser, requests_mock)
    _grant(browser, bus, manager_id, 'manager')
    assert browser.post(RESOURCES, json={'name': 'Van', 'type_id': bus['type_id'], 'slug': 'van'}).status_code == 204
    van = browser.get(RESOURCES + '?slug=van').json()['resources'][0]
    assert browser.put(f'{RESOURCES}/{van["id"]}', json={**ACTIVE, 'name': 'Van'}).status_code == 204
    template = f'{FIELDS}/type/{bus["type_id"]}'
    key = _add(browser, template, {**DRIVER, 'label': 'Key', 'visibility': 'administrative'})['id']

    page = _history(browser, path, manager)
    assert (page['manager'], page['state'], [f['id'] for f in page['fields']]) == (True, 'active', [key])
    assert page['owners'] == [
        {'id': manager_id, 'label': 'coach@example.org', 'group_ids': [], 'default_id': None},
        {'id': rider_id, 'label': 'guest@example.org', 'group_ids': [], 'default_id': None},
    ]
    for resource in (_path(van), _path({'id': 'absent'})):
        assert browser.get(f'{resource}/history', headers=manager).status_code == 403
        assert (
            browser.post(f'{resource}/managed', headers=manager, json={**_body(), 'owner_id': None}).status_code == 403
        )

    form = {'versions': {key: 1}, 'values': {key: 'K1'}}
    managed = f'{path}/managed'
    assert browser.post(managed, headers=rider, json={**_body(), **form, 'owner_id': rider_id}).status_code == 403
    past = _interval('10:00', '11:00', '10.06.2020')
    for change, detail in (
        ({'owner_id': outsider_id}, {'owner_id': 'invalid'}),
        ({'owner_id': None, 'values': {}}, {key: 'required'}),
        ({'owner_id': None, 'interval': past}, {'reason': 'required'}),
    ):
        response = browser.post(managed, headers=manager, json={**_body(), **form, **change})
        assert (response.status_code, response.json()) == (422, {'detail': detail})

    body = {**_body(), **form, 'owner_id': rider_id}
    created = browser.post(managed, headers=manager, json=body)
    assert created.status_code == 201
    assert created.headers['cache-control'] == 'no-store'
    booked = created.json()
    assert (booked['owner_id'], booked['owner'], booked['values']) == (rider_id, 'guest@example.org', {key: 'K1'})
    assert browser.post(managed, headers=manager, json=body).json() == {'detail': 'duplicate'}
    assert _find(browser, path, booked['id'], rider)['values'] == {}
    conflict = browser.post(managed, headers=manager, json={**_body(), **form, 'owner_id': None})
    assert conflict.status_code == 409
    assert conflict.json()['detail']['start_utc'] == START

    historic = browser.post(
        managed, headers=manager, json={**_body(), **form, 'owner_id': None, 'interval': past, 'reason': 'Paper log'}
    ).json()
    assert (historic['owner_id'], historic['editable'], historic['reason_required']) == (None, True, True)
    assert [item['id'] for item in _history(browser, path, rider)['bookings']] == [booked['id']]
    target = f'{path}/{historic["id"]}'
    correction = _change(historic, purpose='Corrected', owner_id=rider_id)
    assert browser.put(target, headers=manager, json=correction).json() == {'detail': {'reason': 'required'}}
    assert browser.put(target, headers=manager, json={**correction, 'owner_id': outsider_id}).status_code == 422
    overlap = {**correction, 'reason': 'Fix', 'interval': _interval('10:30', '12:00')}
    assert browser.put(target, headers=manager, json=overlap).status_code == 409
    assigned = browser.put(target, headers=manager, json={**correction, 'reason': 'Fix'})
    assert assigned.status_code == 200
    assert (assigned.json()['owner_id'], assigned.json()['purpose']) == (rider_id, 'Corrected')
    assert _find(browser, path, historic['id'], rider)['editable'] is False
    assert _query(
        tmp_path,
        f"""SELECT a.actor_id,a.owner_id,a.reason,a.changes FROM booking_audit a
        JOIN notification_outbox USING(event_id) WHERE a.booking_id='{historic['id']}' AND a.version=2""",
    ) == [(manager_id, rider_id, 'Fix', json.dumps({'purpose': True, 'owner': True}))]

    own = browser.post(
        managed, headers=manager, json={**_body(start_time='12:00', end_time='13:00'), **form, 'owner_id': manager_id}
    ).json()
    assert own['reason_required'] is False
    renamed = browser.put(f'{path}/{own["id"]}', headers=manager, json=_change(own, purpose='Own'))
    assert renamed.status_code == 200
    assert browser.post(f'{path}/{own["id"]}/cancel', headers=manager, json={'version': 2}).status_code == 200
    cancel = f'{path}/{booked["id"]}/cancel'
    assert browser.post(cancel, headers=manager, json={'version': 1}).json() == {'detail': {'reason': 'required'}}

    assert browser.get(HISTORY_RESOURCES, headers=manager).json() == [
        {'id': bus['id'], 'name': 'Bus', 'manager': True, 'state': 'active'}
    ]
    assert [item['id'] for item in browser.get(HISTORY_RESOURCES).json()] == [bus['id'], van['id']]

    version = browser.get(RESOURCES + '?slug=sportbus').json()['resources'][0]['version']
    inactive = {**ACTIVE, 'version': version, 'state': 'inactive'}
    assert browser.put(f'{RESOURCES}/{bus["id"]}', json=inactive).status_code == 204
    page = _history(browser, path, manager)
    assert (page['state'], page['fields']) == ('inactive', [])
    assert browser.post(managed, headers=manager, json={**_body(), **form, 'owner_id': None}).status_code == 403
    item = _find(browser, path, booked['id'], rider)
    assert browser.put(f'{path}/{booked["id"]}', headers=rider, json=_change(item, purpose='Kept')).status_code == 200
    assert browser.post(cancel, headers=manager, json={'version': 2, 'reason': 'Repair'}).status_code == 200

    archived = {**inactive, 'version': version + 1, 'state': 'archived'}
    assert browser.put(f'{RESOURCES}/{bus["id"]}', json=archived).status_code == 204
    page = _history(browser, path, manager)
    assert [item['editable'] for item in page['bookings']] == [False, False, False]
    final = _find(browser, path, historic['id'], manager)
    assert final['values'] == {key: 'K1'}
    response = browser.put(target, headers=manager, json=_change(final, reason='Late fix'))
    assert response.json() == {'detail': 'archived'}


@pytest.mark.parametrize(
    ('change', 'kind', 'prefill'),
    [
        # an all-day booking ends on its last occupied date
        ({'all_day': True}, 'all_day', {'start_time': '', 'end_time': '', 'all_day': True}),
        # an open end keeps its explicit start without an end time
        ({'open_end': True}, 'open', {'end_time': '', 'open_end': True}),
    ],
)
def test__lifecycle__prefills_local_interval(
    browser: TestClient, club: dict, change: dict, kind: str, prefill: dict
) -> None:
    path, guest = club['path'], club['guest']
    booking = browser.post(path, headers=guest, json=_body(**change)).json()['id']
    original = _find(browser, path, booking, guest)
    assert original['kind'] == kind
    end_time = '' if kind == 'all_day' else '23:59'
    assert original['interval'] == {**_interval('10:00', end_time), **prefill}
    target = f'{path}/{booking}'
    assert browser.put(target, headers=guest, json=_change(original, interval=original['interval'])).json() == original

    zoned = {**ACTIVE, 'version': 2, 'timezone': 'Europe/Berlin'}
    assert browser.put(f'{RESOURCES}/{club["bus"]["id"]}', json=zoned).status_code == 204
    shifted = _find(browser, path, booking, guest)
    assert (shifted['interval']['all_day'], shifted['interval']['open_end']) == (False, False)
    assert shifted['interval']['end_date'] == '11.06.2095'
    saved = browser.put(target, headers=guest, json=_change(shifted, timezone='Europe/Berlin', purpose='Match'))
    assert (saved.json()['kind'], saved.json()['timezone'], saved.json()['end_utc']) == (
        kind,
        'UTC',
        original['end_utc'],
    )
