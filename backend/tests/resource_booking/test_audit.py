"""Investigate the retained trail through real sessions, so that its scope follows live grants."""

import sqlite3

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from requests_mock import Mocker

from tests.resource_booking.test_booking_groups import _save
from tests.resource_booking.test_bookings import _body
from tests.resource_booking.test_fields import DRIVER, FIELDS, _add
from tests.resource_booking.test_permissions import POLICY, USERS, _login, _prove, _user
from tests.resource_booking.test_publication import ANON, SETTINGS, _editor, _grant
from tests.resource_booking.test_resources import RESOURCES, TYPES

pytest_plugins = ['tests.resource_booking.test_identity', 'tests.resource_booking.test_publication']
AUDIT = '/api/v1/audit'


def _read(browser: TestClient, headers: dict | None = None, **params: str | int) -> dict:
    response = browser.get(AUDIT, params=params, headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers['cache-control'] == 'no-store'
    return response.json()


def _latest(browser: TestClient, action: str) -> dict:
    entry = _read(browser, action=action)['entries'][0]
    return {
        'category': entry['category'],
        'entity': entry['entity'] and (entry['entity']['kind'], entry['entity']['label']),
        'changes': {change['key']: change['value'] for change in entry['changes']},
    }


def _write(tmp_path: Path, statement: str, *rows: tuple) -> None:
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db, db:
        db.executemany(statement, rows or [()])


def test__audit__scopes_resource_managers(
    browser: TestClient, bus: dict, requests_mock: Mocker, tmp_path: Path
) -> None:
    _prove(browser, requests_mock)
    manager = _login(browser, requests_mock, 'manager', [])
    booker = _login(browser, requests_mock, 'booker', [])
    manager_id, booker_id = _user(browser, 'manager')['id'], _user(browser, 'booker')['id']
    grant = _grant(browser, bus, manager_id, 'manager')
    _grant(browser, bus, booker_id, 'booker')
    other = next(r for r in browser.get(RESOURCES).json()['resources'] if r['slug'] == 'draft')
    booking = browser.post(f'{RESOURCES}/{bus["id"]}/bookings', headers=booker, json=_body()).json()['id']
    _write(
        tmp_path,
        """INSERT INTO booking_audit(event_id,occurred,booking_id,actor_id,owner_id,action,version,reason,changes)
        VALUES ('update',unixepoch()+1,?,?,?,'updated',2,'',?), ('cancel',unixepoch()+2,?,?,?,'cancelled',3,'Ausfall','')""",
        (
            booking,
            manager_id,
            booker_id,
            '{"interval":[[0,3600],[86400,90000]],"purpose":true,"group":true,"owner":true,"fields":true}',
            booking,
            manager_id,
            booker_id,
        ),
    )

    page = _read(browser, manager, resource_id=bus['id'])
    assert page['entries'][0] == {
        'occurred': mock.ANY,
        'category': 'booking',
        'action': 'cancelled',
        'actor': manager_id,
        'owner': booker_id,
        'entity': {'id': booking, 'kind': 'booking', 'label': 'Bus'},
        'changes': [{'key': 'version', 'value': '3'}, {'key': 'reason', 'value': 'Ausfall'}],
    }
    assert page['entries'][1]['changes'] == [
        {'key': 'version', 'value': '2'},
        {'key': 'previous_interval', 'value': '01.01.1970 00:00 – 01.01.1970 01:00'},
        {'key': 'interval', 'value': '02.01.1970 00:00 – 02.01.1970 01:00'},
        *[{'key': f'{key}_changed', 'value': 'true'} for key in ('purpose', 'group', 'owner', 'fields')],
    ]
    assert sorted(entry['action'] for entry in page['entries']) == [
        'cancelled',
        'created',
        'permission.grant',
        'permission.grant',
        'resource.create',
        'state',
        'updated',
    ]
    assert page['actions'] == ['cancelled', 'created', 'permission.grant', 'resource.create', 'state', 'updated']
    assert {entity['id'] for entity in page['entities']} == {bus['id'], manager_id, booker_id}
    assert {actor['label'] for actor in page['actors']} >= {manager_id, booker_id}
    assert page['more'] is False
    admin = _read(browser, resource_id=bus['id'])
    assert admin['entries'][0]['actor'] == 'manager@example.org'
    assert len(admin['entries']) == len(page['entries'])

    # Organization-wide, security and foreign events stay outside every managed scope.
    everything = _read(browser)
    assert {entry['category'] for entry in everything['entries']} == {
        'booking',
        'configuration',
        'permission',
        'security',
    }
    assert other['id'] in {entity['id'] for entity in everything['entities']}
    for foreign in ({'entity': other['id']}, {'category': 'security'}, {'action': 'login.admin'}):
        assert _read(browser, manager, resource_id=bus['id'], **foreign)['entries'] == []
    for params in ({}, {'resource_id': other['id']}, {'resource_id': 'unknown'}):
        denied = browser.get(AUDIT, params=params, headers=manager)
        assert (denied.status_code, denied.json()) == (403, {'detail': 'denied'})
    assert browser.get(AUDIT, params={'resource_id': bus['id']}, headers=booker).status_code == 403
    assert browser.get(AUDIT, params={'resource_id': bus['id']}, headers=ANON).status_code == 401
    assert browser.post(POLICY, json={**grant, 'remove': True}).status_code == 204
    assert browser.get(AUDIT, params={'resource_id': bus['id']}, headers=manager).status_code == 403


def test__audit__filters_and_pages(browser: TestClient, bus: dict, tmp_path: Path) -> None:
    settings = {'language': 'de-DE', 'timezone': 'Europe/Berlin', 'version': 1}
    assert browser.put('/api/v1/organization', json=settings).status_code == 204
    # Already 1 July in Berlin, still 30 June in UTC.
    moment = int(datetime(2095, 6, 30, 22, 30, tzinfo=UTC).timestamp())
    _write(
        tmp_path,
        "INSERT INTO resource_audit(occurred,actor,target,action) VALUES (?,'somebody',?,'resource.rename')",
        *[(moment, bus['id'])] * 51,
    )
    first = _read(browser, actor='somebody')
    assert first['timezone'] == 'Europe/Berlin'
    assert (len(first['entries']), first['more']) == (50, True)
    last = _read(browser, actor='somebody', offset=50)
    assert (len(last['entries']), last['more']) == (1, False)
    day = {'since': '2095-07-01', 'until': '2095-07-01'}
    narrowed = {'category': 'configuration', 'action': 'resource.rename', 'entity': bus['id'], 'offset': 50}
    assert len(_read(browser, **day, **narrowed)['entries']) == 1
    assert _read(browser, until='2095-06-30', actor='somebody')['entries'] == []
    assert _read(browser, since='2095-07-02')['entries'] == []
    assert _read(browser, category='privacy')['entries'] == []
    for invalid in ({'since': 'never'}, {'until': '9999-12-31'}, {'offset': -1}, {'category': 'other'}):
        assert browser.get(AUDIT, params=invalid).status_code == 422


def test__audit__describes_changes_without_personal_text(
    browser: TestClient, bus: dict, requests_mock: Mocker, tmp_path: Path
) -> None:
    _prove(browser, requests_mock)
    _login(browser, requests_mock, 'guest', [])
    user = _user(browser, 'guest')
    invitation = {'addresses': ['new@example.org'], 'name': 'Neu', 'note': 'Geheim'}
    assert browser.post(USERS, json=invitation).status_code == 204
    update = {'name': 'Gast', 'note': 'Geheim', 'version': user['version'], 'enabled': True}
    assert browser.put(f'{USERS}/{user["id"]}', json=update).status_code == 204

    assert browser.post(POLICY, json={'kind': 'group', 'name': 'Team'}).status_code == 204
    (team,) = browser.get(POLICY).json()['groups']
    member = {'kind': 'member', 'group_id': team['id'], 'user_id': user['id'], 'remove': False}
    mapping = {'kind': 'mapping', 'group_id': team['id'], 'provider': 'Coach', 'remove': False}
    for change in (member, mapping):
        assert browser.post(POLICY, json=change).status_code == 204
    _grant(browser, bus, user['id'], 'booker')
    assert browser.post(POLICY, json={**member, 'remove': True}).status_code == 204
    _login(browser, requests_mock, 'guest', ['Coach'])

    _save(browser, kind='configure', enabled=True)
    affiliation = _save(browser, kind='create', name='West')['groups'][0]['id']
    _save(browser, kind='assign', user_id=user['id'], group_ids=[affiliation], default_id=affiliation)
    assigned = _latest(browser, 'booking_group.assign')
    _save(browser, kind='update', group_id=affiliation, name='Ost', active=False)

    template = f'{FIELDS}/type/{bus["type_id"]}'
    field = _add(browser, template, {**DRIVER, 'visibility': 'public'})['id']
    approval = f'{RESOURCES}/{bus["id"]}/field-approval/{field}'
    for approved in (True, False):
        assert browser.put(approval, json={'version': 1, 'approved': approved}).status_code == 204
    assert browser.delete(f'{template}/{field}?version=1').status_code == 204
    assert browser.put(_editor(bus), json=SETTINGS).status_code == 204
    assert browser.put(f'{TYPES}/{bus["type_id"]}', json={'name': 'Wagen', 'version': 1}).status_code == 204
    settings = {'language': 'de-AT', 'timezone': 'Europe/Vienna', 'version': 1}
    assert browser.put('/api/v1/organization', json=settings).status_code == 204
    edit = {'name': 'Bus', 'state': 'active', 'timezone': 'Europe/Berlin', 'version': 2}
    assert browser.put(f'{RESOURCES}/{bus["id"]}', json=edit).status_code == 204
    _write(tmp_path, "INSERT INTO user_audit(action) VALUES ('privacy.erase')")
    _write(tmp_path, "INSERT INTO user_audit(action) VALUES ('permission.grant')")
    _write(tmp_path, "INSERT INTO resource_audit(target,action) VALUES ('gone','field.save:ghost:1')")
    # Details of an action the reader does not know are withheld rather than passed through.
    _write(tmp_path, "INSERT INTO resource_audit(target,action) VALUES ('gone','future:Geheim')")

    person = ('user', 'Gast · guest@example.org')
    assert _latest(browser, 'invite') == {
        'category': 'permission',
        'entity': ('user', 'Neu · new@example.org'),
        'changes': {},
    }
    assert _latest(browser, 'edit.name') == {'category': 'permission', 'entity': person, 'changes': {}}
    assert _latest(browser, 'register') == {'category': 'security', 'entity': mock.ANY, 'changes': {}}
    assert _latest(browser, 'permission.group') == {
        'category': 'permission',
        'entity': None,
        'changes': {'name': 'Team'},
    }
    assert _latest(browser, 'permission.member') == {
        'category': 'permission',
        'entity': person,
        'changes': {'group': 'Team', 'operation': 'remove'},
    }
    assert _latest(browser, 'permission.mapping') == {
        'category': 'permission',
        'entity': ('group', 'Team'),
        'changes': {'provider': 'Coach', 'operation': 'add'},
    }
    assert _read(browser, action='permission.grant', entity=bus['id'])['entries'][0]['changes'] == [
        {'key': 'role', 'value': 'booker'},
        {'key': 'operation', 'value': 'add'},
    ]
    # An entry redacted by retention keeps only what happened and when.
    assert _read(browser, action='permission.grant')['entries'][0] == {
        'occurred': mock.ANY,
        'category': 'permission',
        'action': 'permission.grant',
        'actor': None,
        'owner': None,
        'entity': None,
        'changes': [],
    }
    assert _latest(browser, 'mapped.add') == {'category': 'permission', 'entity': ('group', 'Team'), 'changes': {}}
    assert _latest(browser, 'booking_group.configure') == {
        'category': 'configuration',
        'entity': ('organization', 'organization'),
        'changes': {'enabled': 'true'},
    }
    assert _latest(browser, 'booking_group.create') == {
        'category': 'configuration',
        'entity': ('booking_group', 'Ost'),
        'changes': {'name': 'West'},
    }
    assert assigned == {
        'category': 'configuration',
        'entity': person,
        'changes': {'groups': 'West', 'default': 'West'},
    }
    assert _latest(browser, 'booking_group.update')['changes'] == {'name': 'Ost', 'active': 'false'}
    for action in ('field.approve', 'field.revoke', 'field.remove'):
        assert _latest(browser, action)['changes'] == {'field': 'Fahrer', 'version': '1'}
    assert [entry['changes'][0]['value'] for entry in _read(browser, action='field.save')['entries']] == [
        'ghost',
        'Fahrer',
    ]
    assert _latest(browser, 'publication') == {
        'category': 'configuration',
        'entity': ('resource', 'Bus'),
        'changes': {
            'version': '2',
            'change': 'private->occupancy',
            'owner_hours': '24',
            'items': 'location:public,contact:authorized,instructions:owner,link:public',
        },
    }
    assert _latest(browser, 'type.create') == {
        'category': 'configuration',
        'entity': ('type', 'Wagen'),
        'changes': {'template': 'vehicle'},
    }
    assert _latest(browser, 'type.rename')['changes'] == {}
    assert _latest(browser, 'resource.create')['changes'] == {'type': 'Wagen'}
    assert _latest(browser, 'configure')['changes'] == {'change': 'de-DE/UTC->de-AT/Europe/Vienna'}
    assert _latest(browser, 'timezone')['changes'] == {'change': '–->Europe/Berlin'}
    assert _latest(browser, 'privacy.erase') == {'category': 'privacy', 'entity': None, 'changes': {}}
    assert _latest(browser, 'future')['changes'] == {}
    login = _read(browser, action='login.assigned')['entries'][0]
    assert (login['category'], login['actor'], login['entity']) == ('security', 'Gast · guest@example.org', None)

    # Deleting an account keeps its history without naming it again.
    current = _user(browser, 'guest')
    assert browser.delete(f'{USERS}/{current["id"]}?version={current["version"]}').status_code == 204
    assert _read(browser, action='login.assigned')['entries'][0]['actor'] is None
    response = browser.get(AUDIT)
    for secret in ('Geheim', 'Key safe', 'opaque', 'person-42', 'https://identity.example'):
        assert secret not in response.text
