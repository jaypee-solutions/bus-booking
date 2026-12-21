"""Check booking field configuration through the real identity, storage and preview boundaries."""

import json
import sqlite3

from contextlib import closing
from pathlib import Path

import pytest

from fastapi.testclient import TestClient
from requests_mock import Mocker

from tests.resource_booking.test_identity import ORIGIN, sign_in
from tests.resource_booking.test_permissions import ACTIVE, POLICY, _login, _prove, _user
from tests.resource_booking.test_resources import RESOURCES, TYPES, create

pytest_plugins = ['tests.resource_booking.test_identity']
FIELDS = '/api/v1/fields'
DRIVER = {'kind': 'text', 'label': 'Fahrer', 'required': True}


def test__fields__resource_veto_blocks_public_approval(browser: TestClient, bus: dict, tmp_path: Path) -> None:
    resource = bus['id']
    field = _add(browser, f'{FIELDS}/resource/{resource}', {**DRIVER, 'visibility': 'public'})
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3', autocommit=True)) as db:
        db.execute('UPDATE resources SET allow_public_fields=0 WHERE id=?', (resource,))
    approval = f'{RESOURCES}/{resource}/field-approval/{field["id"]}'
    assert browser.put(approval, json={'approved': True, 'version': 1}).status_code == 403


@pytest.fixture
def bus(browser: TestClient, requests_mock: Mocker) -> dict:
    browser.headers.update({'Origin': ORIGIN})
    sign_in(browser, requests_mock)
    return create(browser)


def _add(browser: TestClient, path: str, definition: dict) -> dict:
    assert browser.post(path, json=definition).status_code == 204
    return browser.get(path).json()[-1]


def _submit(
    browser: TestClient,
    resource_id: str,
    fields: list[dict],
    values: dict,
    *,
    manager: bool = False,
    headers: dict | None = None,
) -> int:
    return browser.post(
        f'{RESOURCES}/{resource_id}/field-preview',
        headers=headers,
        json={
            'manager': manager,
            'versions': {f['id']: f['version'] for f in fields},
            'values': values,
        },
    ).status_code


def test__fields__inheritance_and_isolation(browser: TestClient, bus: dict) -> None:
    template = f'{FIELDS}/type/{bus["type_id"]}'
    path = f'{FIELDS}/resource/{bus["id"]}'
    assert browser.get(f'{FIELDS}/type/missing').status_code == 404
    assert browser.get(f'{FIELDS}/resource/missing').status_code == 404
    driver = _add(browser, template, DRIVER)
    assert driver == {
        **DRIVER,
        'version': 1,
        'id': driver['id'],
        'choices': [],
        'minimum': None,
        'maximum': None,
        'personal': True,
        'visibility': 'restricted',
        'inherited': False,
        'approved': False,
    }
    response = browser.get(path)
    assert response.headers['cache-control'] == 'no-store'
    assert response.json() == [{**driver, 'inherited': True}]
    assert browser.post(path, json={**DRIVER, 'label': '  FAHRER  '}).status_code == 409
    assert browser.put(f'{path}/{driver["id"]}', json={**DRIVER, 'version': 1, 'required': False}).status_code == 409
    assert browser.delete(f'{path}/{driver["id"]}?version=1').status_code == 409
    _add(browser, path, {'label': 'Ziel', 'kind': 'text'})
    assert browser.post(template, json={'label': 'Ziel', 'kind': 'checkbox'}).status_code == 409
    assert browser.post(RESOURCES, json={'slug': 'bus2', 'name': 'Bus 2', 'type_id': bus['type_id']}).status_code == 204
    sibling = browser.get(RESOURCES + '?slug=bus2').json()['resources'][0]
    assert browser.get(f'{FIELDS}/resource/{sibling["id"]}').json() == response.json()
    assert browser.post(TYPES, json={'template': 'room', 'name': 'Raum'}).status_code == 204
    room_type = next(t for t in browser.get(RESOURCES).json()['types'] if t['template'] == 'room')
    assert browser.post(RESOURCES, json={'slug': 'room', 'name': 'Room', 'type_id': room_type['id']}).status_code == 204
    room = browser.get(RESOURCES + '?slug=room').json()['resources'][0]
    assert browser.get(f'{RESOURCES}/{room["id"]}/field-preview').json() == []
    assert _submit(browser, room['id'], [], {driver['id']: 'Private'}) == 422
    assert _submit(browser, room['id'], [], {}) == 204
    assert browser.put(f'{RESOURCES}/{room["id"]}', json={**ACTIVE, 'state': 'archived'}).status_code == 204
    assert browser.post(f'{FIELDS}/resource/{room["id"]}', json=DRIVER).status_code == 409


@pytest.mark.parametrize(
    'bad',
    [
        {'kind': 'script'},
        {'label': '  '},
        {'label': 'new\nline'},
        {'required': 1},
        {'personal': 'false'},
        {'kind': 'dropdown'},
        {'kind': 'dropdown', 'choices': ['X', ' x ']},
        {'choices': ['X']},
        {'minimum': 3, 'maximum': 2},
        {'maximum': 0},
        {'minimum': -1},
        {'maximum': 1.5},
        {'maximum': 10001},
        {'kind': 'dropdown', 'choices': ['X'], 'minimum': 1},
        {'kind': 'checkbox', 'maximum': 1},
        {'approved': True},
        {'id': 'override'},
        {'visibility': 'private'},
    ],
)
def test__fields__rejects_invalid_definitions(browser: TestClient, bus: dict, bad: dict) -> None:
    path = f'{FIELDS}/type/{bus["type_id"]}'
    assert browser.post(path, json={**DRIVER, **bad}).status_code == 422
    assert browser.get(path).json() == []


@pytest.mark.parametrize(
    ('kind', 'rules', 'valid', 'invalid'),
    [
        ('text', {'minimum': 2, 'maximum': 5}, ['ab', 'abcde'], ['a', 'abcdef', 'x\ny', 'x\ry', 1, '  ', 'a\x00b']),
        ('multiline', {}, ['a\nb'], ['', 'x' * 10001, False]),
        ('number', {'minimum': -1, 'maximum': 5}, [-1, 0, 1.5, 5], [True, '2', -2, 6, None]),
        ('checkbox', {}, [True], [False, 'true', 1]),
        ('dropdown', {'choices': ['Rot', 'Blau']}, ['Rot', 'Blau'], ['rot', 'Gelb', True]),
    ],
)
def test__fields__required_and_optional(
    browser: TestClient, bus: dict, *, kind: str, rules: dict, valid: list, invalid: list
) -> None:
    path = f'{FIELDS}/resource/{bus["id"]}'
    definition = {'label': 'Test', 'kind': kind, **rules}
    field = _add(browser, path, {**definition, 'required': True})
    key = field['id']
    assert _submit(browser, bus['id'], [field], {}) == 422
    for value in valid:
        assert _submit(browser, bus['id'], [field], {key: value}) == 204
    for value in invalid:
        assert _submit(browser, bus['id'], [field], {key: value}) == 422
    assert browser.put(f'{path}/{key}', json={**definition, 'version': 1}).status_code == 204
    (optional,) = browser.get(path).json()
    assert _submit(browser, bus['id'], [optional], {}) == 204
    assert _submit(browser, bus['id'], [optional], {key: False if kind == 'checkbox' else valid[0]}) == 204
    assert _submit(browser, bus['id'], [optional], {key: []}) == 422


def test__fields__versioned_disclosure(browser: TestClient, bus: dict, tmp_path: Path) -> None:
    template = f'{FIELDS}/type/{bus["type_id"]}'
    path = f'{FIELDS}/resource/{bus["id"]}'
    definition = {
        'kind': 'dropdown',
        'label': 'Farbe',
        'choices': ['Rot', 'Blau'],
        'visibility': 'public',
        'required': True,
    }
    field = _add(browser, template, definition)
    key = field['id']
    approve = f'{RESOURCES}/{bus["id"]}/field-approval/{key}'
    assert field['personal'] is True and field['approved'] is False
    preview = f'{RESOURCES}/{bus["id"]}/field-preview'
    assert browser.get(preview).json()[0]['visibility'] == 'restricted'
    assert browser.put(approve, json={'version': 1, 'approved': True}).status_code == 204
    assert browser.get(path).json()[0]['approved'] is True
    assert browser.get(preview).json()[0]['visibility'] == 'public'
    assert browser.post(RESOURCES, json={'slug': 'bus2', 'name': 'Bus 2', 'type_id': bus['type_id']}).status_code == 204
    sibling = browser.get(RESOURCES + '?slug=bus2').json()['resources'][0]
    assert browser.get(f'{RESOURCES}/{sibling["id"]}/field-preview').json()[0]['visibility'] == 'restricted'
    assert browser.get(template).json()[0]['approved'] is False
    assert browser.put(approve, json={'version': 1, 'approved': False}).status_code == 204
    assert browser.get(path).json()[0]['approved'] is False
    assert browser.put(approve, json={'version': 1, 'approved': True}).status_code == 204
    edit = {**definition, 'version': 1, 'label': 'Auswahl', 'choices': ['Gruen'], 'personal': False, 'required': False}
    assert browser.put(f'{template}/{key}', json=edit).status_code == 204
    assert browser.put(f'{template}/{key}', json=edit).status_code == 409
    assert browser.put(approve, json={'version': 1, 'approved': True}).status_code == 409
    assert _submit(browser, bus['id'], [field], {key: 'Rot'}) == 409
    (latest,) = browser.get(path).json()
    assert latest == {**field, **edit, 'version': 2, 'inherited': True, 'approved': False}
    assert _submit(browser, bus['id'], [latest], {key: 'Rot'}) == 422
    assert browser.delete(f'{template}/{key}?version=2').status_code == 204
    assert browser.get(path).json() == []
    assert browser.put(approve, json={'version': 2, 'approved': True}).status_code == 409
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        revisions = db.execute(
            'SELECT definition FROM field_versions WHERE field_id=? ORDER BY version', (key,)
        ).fetchall()
        assert [json.loads(row[0]) for row in revisions] == [
            {**definition, 'minimum': None, 'maximum': None, 'personal': True},
            {
                **definition,
                'minimum': None,
                'maximum': None,
                'label': 'Auswahl',
                'choices': ['Gruen'],
                'personal': False,
                'required': False,
            },
        ]
        assert db.execute(
            "SELECT action FROM resource_audit WHERE action LIKE 'field.%' ORDER BY rowid"
        ).fetchall() == [
            (f'field.{event}:{key}:{version}',)
            for event, version in [
                ('save', 1),
                ('approve', 1),
                ('revoke', 1),
                ('approve', 1),
                ('save', 2),
                ('remove', 2),
            ]
        ]


def test__fields__administrative_input(browser: TestClient, bus: dict, requests_mock: Mocker) -> None:
    path = f'{FIELDS}/resource/{bus["id"]}'
    form = f'{RESOURCES}/{bus["id"]}/field-preview'
    secret = _add(browser, path, {**DRIVER, 'visibility': 'administrative'})
    approve = f'{RESOURCES}/{bus["id"]}/field-approval/{secret["id"]}'
    assert browser.put(approve, json={'version': 1, 'approved': True}).status_code == 409
    assert browser.put(f'{RESOURCES}/{bus["id"]}', json=ACTIVE).status_code == 204
    _prove(browser, requests_mock)
    guest = _login(browser, requests_mock, 'guest', [])
    assert browser.get(form, headers=guest).status_code == 403
    grant = {
        'kind': 'grant',
        'user_id': _user(browser, 'guest')['id'],
        'group_id': None,
        'resource_id': bus['id'],
        'remove': False,
    }
    assert browser.post(POLICY, json={**grant, 'role': 'booker'}).status_code == 204
    assert browser.get(form, headers=guest).json() == []
    assert browser.get(form + '?manager=true', headers=guest).status_code == 403
    assert browser.get(path, headers=guest).status_code == 403
    assert _submit(browser, bus['id'], [], {}, headers=guest) == 204
    values = {secret['id']: 'Do not persist'}
    assert _submit(browser, bus['id'], [], values, headers=guest) == 422
    assert _submit(browser, bus['id'], [secret], values, manager=True, headers=guest) == 403
    assert browser.post(POLICY, json={**grant, 'role': 'manager'}).status_code == 204
    assert browser.post(path, json=DRIVER, headers=guest).status_code == 403
    assert browser.put(approve, json={'version': 1, 'approved': True}, headers=guest).status_code == 403
    assert browser.get(form + '?manager=true', headers=guest).json() == [secret]
    assert _submit(browser, bus['id'], [secret], {}, manager=True, headers=guest) == 422
    assert _submit(browser, bus['id'], [secret], values, manager=True, headers=guest) == 204
