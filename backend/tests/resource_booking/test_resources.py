"""Private inventory through sign-in, real migrations and SQLite references."""

import sqlite3

from contextlib import closing
from pathlib import Path

import pytest

from fastapi.testclient import TestClient
from requests_mock import Mocker

from resource_booking.application import Settings, create_app
from tests.resource_booking.test_identity import ORIGIN, sign_in

pytest_plugins = ['tests.resource_booking.test_identity']
RESOURCES = '/api/v1/resources'
TYPES = '/api/v1/resource-types'
ORG = '/api/v1/organization'


@pytest.fixture
def admin(browser: TestClient, requests_mock: Mocker) -> TestClient:
    sign_in(browser, requests_mock)
    browser.headers.update({'Origin': ORIGIN})
    return browser


def create(admin: TestClient, slug: str = 'sportbus') -> dict:
    assert admin.post(TYPES, json={'name': 'Fahrzeug', 'template': 'vehicle'}).status_code == 204
    (definition,) = admin.get(RESOURCES).json()['types']
    assert admin.post(RESOURCES, json={'name': 'Bus', 'type_id': definition['id'], 'slug': slug}).status_code == 204
    (item,) = admin.get(RESOURCES).json()['resources']
    return item


def test__resources__rejects_unauthorized_requests(browser: TestClient, requests_mock: Mocker) -> None:
    assert browser.get('/resources/secret').status_code == 404
    sign_in(browser, requests_mock)
    assert browser.post(TYPES, json={'template': 'room', 'name': 'Raum'}).status_code == 403
    browser.headers.update({'Origin': ORIGIN})
    item = create(browser)
    sign_in(browser, requests_mock, groups=[])
    assert browser.get('/resources/sportbus').status_code == 404
    for path in ('/resources', RESOURCES, RESOURCES + '?slug=unknown'):
        response = browser.get(path)
        assert response.status_code == 403
        assert response.json() == {'detail': 'denied'}
    assert browser.delete(f'{RESOURCES}/{item["id"]}?version=1').status_code == 403


def test__resources__templates_and_isolation(admin: TestClient, requests_mock: Mocker, tmp_path: Path) -> None:
    assert admin.get('/resources').status_code == 200
    for template in ('room', 'equipment', 'custom', 'vehicle'):
        assert admin.post(TYPES, json={'template': template, 'name': template}).status_code == 204
    assert admin.post(TYPES, json={'template': 'room', 'name': ' ROOM '}).json() == {'detail': 'duplicate_type'}
    types = admin.get(RESOURCES).json()['types']
    assert [row['template'] for row in types] == ['custom', 'equipment', 'room', 'vehicle']
    path = f'{TYPES}/{types[0]["id"]}'
    assert admin.put(path, json={'name': 'Room', 'version': 1}).json() == {'detail': 'duplicate_type'}
    assert admin.put(path, json={'name': 'Court', 'version': 1}).status_code == 204
    for row in types:
        assert (
            admin.post(RESOURCES, json={'type_id': row['id'], 'name': row['name'], 'slug': row['template']}).status_code
            == 204
        )
    room = admin.get(RESOURCES, params={'slug': 'room'}).json()['resources'][0]
    assert admin.put(f'{TYPES}/{room["type_id"]}', json={'name': 'Seminar', 'version': 1}).status_code == 204
    assert admin.get(RESOURCES, params={'slug': 'room'}).json()['resources'] == [{**room, 'type_name': 'Seminar'}]
    other = tmp_path / 'other'
    other.mkdir()
    with TestClient(create_app(Settings(data_dir=other)), base_url=ORIGIN, follow_redirects=False) as second:
        sign_in(second, requests_mock)
        response = second.get(RESOURCES)
        assert response.headers['cache-control'] == 'no-store'
        assert response.json()['resources'] == []
        assert response.json()['types'] == []
        assert second.get(RESOURCES, params={'slug': 'room'}).status_code == 404
        assert (
            second.post(
                RESOURCES, json={'type_id': room['type_id'], 'name': 'Room', 'slug': 'room'}, headers={'Origin': ORIGIN}
            ).status_code
            == 404
        )


def test__resources__stable_urls_and_defaults(admin: TestClient, tmp_path: Path) -> None:
    item = create(admin)
    path = f'{RESOURCES}/{item["id"]}'
    assert admin.get('/resources/missing').status_code == 404
    assert admin.get(RESOURCES, params={'slug': 'missing'}).status_code == 404
    assert 'no-store' in admin.get('/resources/sportbus').headers['cache-control']
    assert item['effective_timezone'] == 'UTC'
    settings = {'language': 'de-AT', 'timezone': 'Europe/Vienna', 'version': 1}
    for invalid in ({'timezone': '../etc/passwd'}, {'language': 'en'}):
        assert admin.put(ORG, json={**settings, **invalid}).status_code == 422
    assert admin.put(ORG, json=settings).status_code == 204
    assert admin.put(ORG, json=settings).json() == {'detail': 'changed'}
    inventory = admin.get(RESOURCES).json()
    assert inventory['organization'] == {**settings, 'version': 2}
    assert inventory['resources'] == [{**item, 'effective_timezone': 'Europe/Vienna'}]
    change = {'name': 'Vereinsbus', 'state': 'active', 'timezone': 'America/New_York', 'version': 1}
    for invalid in ({'name': '  '}, {'timezone': 'Mars'}, {'state': 'retired'}, {'slug': 'new'}, {'type_id': 'other'}):
        assert admin.put(path, json={**change, **invalid}).status_code == 422
    assert admin.put(path, json=change).status_code == 204
    assert admin.get('/resources/sportbus').status_code == 200
    assert admin.get(RESOURCES, params={'slug': 'sportbus'}).json()['resources'] == [
        {**item, **change, 'effective_timezone': 'America/New_York', 'version': 2, 'bookable': True}
    ]
    assert admin.delete(path, params={'version': 1}).status_code == 409
    assert admin.delete(path, params={'version': 2}).status_code == 204
    assert admin.delete(path, params={'version': 2}).status_code == 404
    assert admin.get('/resources/sportbus').status_code == 404
    for slug, code in [('sportbus', 409), ('bad slug', 422), ('a/b', 422), ('new-bus-2', 204)]:
        assert admin.post(RESOURCES, json={'name': 'Bus', 'slug': slug, 'type_id': item['type_id']}).status_code == code
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        assert db.execute(
            'SELECT action FROM resource_audit WHERE actor IS NOT NULL AND target=? ORDER BY rowid', (item['id'],)
        ).fetchall() == [
            (f'resource.create:{item["type_id"]}',),
            ('resource.rename',),
            ('state:draft->active',),
            ('timezone:None->America/New_York',),
            ('resource.delete',),
        ]


def test__resources__override_and_restore_inheritance(admin: TestClient) -> None:
    item = create(admin)
    path = f'{RESOURCES}/{item["id"]}'
    for version, zone in enumerate(('Asia/Tokyo', None), start=1):
        assert (
            admin.put(path, json={'name': 'Bus', 'state': 'draft', 'timezone': zone, 'version': version}).status_code
            == 204
        )
        assert admin.get(RESOURCES).json()['resources'] == [
            {**item, 'timezone': zone, 'effective_timezone': zone or 'UTC', 'version': version + 1}
        ]


def test__resources__lifecycle(admin: TestClient, tmp_path: Path) -> None:
    item = create(admin)
    path = f'{RESOURCES}/{item["id"]}'

    def transition(state: str, version: int, expected: int = 204) -> None:
        assert (
            admin.put(path, json={'name': 'Bus', 'timezone': None, 'state': state, 'version': version}).status_code
            == expected
        )

    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        insert = 'INSERT INTO booking_intervals(booking_id,resource_id,start_utc,end_utc) VALUES (?, ?, unixepoch()-60,unixepoch()+3600)'
        for version, state in enumerate(('draft', 'active', 'inactive', 'archived'), start=1):
            (current,) = admin.get(RESOURCES).json()['resources']
            assert (current['state'], current['bookable']) == (state, state == 'active')
            if state == 'active':
                db.execute(insert, ('booking', item['id']))
                db.commit()
                transition('inactive', version)
            else:
                with pytest.raises(sqlite3.IntegrityError, match='unavailable'):
                    db.execute(insert, ('new', item['id']))
                db.rollback()
                if state == 'draft':
                    transition('active', version)
                elif state == 'inactive':
                    transition('archived', version, 409)
                    db.execute('UPDATE booking_intervals SET cancelled=1')
                    db.commit()
                    assert admin.delete(path, params={'version': version}).json() == {'detail': 'referenced'}
                    transition('archived', version)
                else:
                    transition('active', version, 409)
        assert db.execute('SELECT resource_id FROM booking_intervals').fetchall() == [(item['id'],)]
