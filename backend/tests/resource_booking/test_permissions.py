"""Exercise effective permissions through independent sessions on the same installation."""

import sqlite3
import time

from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from fastapi.testclient import TestClient
from requests_mock import Mocker

from tests.resource_booking.test_identity import ISSUER, ORIGIN, sign_in, signed_token
from tests.resource_booking.test_resources import RESOURCES, TYPES, create

pytest_plugins = ['tests.resource_booking.test_identity']
POLICY = '/api/v1/permissions'
USERS = '/api/v1/users'
ACTIVE = {'name': 'Bus', 'version': 1, 'state': 'active', 'timezone': None}


def _prove(browser: TestClient, provider: Mocker) -> None:
    redirect = browser.post('/admin/reauthenticate')
    params = parse_qs(urlsplit(redirect.headers['location']).query)
    token = signed_token(groups=['operators'], nonce=params['nonce'][0], auth_time=int(time.time()))
    provider.post(ISSUER + '/token', json={'access_token': 'opaque', 'id_token': token})
    assert browser.get('/admin/callback', params={'state': params['state'][0], 'code': 'fresh'}).status_code == 303


def _login(browser: TestClient, provider: Mocker, subject: str, groups: list[str]) -> dict[str, str]:
    admin = browser.cookies.pop('__Host-session')
    sign_in(browser, provider, sub=subject, groups=groups, email=f'{subject}@example.org', email_verified=True)
    cookie = browser.cookies.pop('__Host-session')
    browser.cookies.set('__Host-session', admin, domain=urlsplit(ORIGIN).netloc, path='/')
    return {'Cookie': f'__Host-session={cookie}'}


def _user(browser: TestClient, subject: str) -> dict:
    return next(row for row in browser.get(USERS).json() if row['email'] == f'{subject}@example.org')


@pytest.fixture
def resource(browser: TestClient, requests_mock: Mocker) -> dict:
    browser.headers.update({'Origin': ORIGIN})
    sign_in(browser, requests_mock)
    item = create(browser)
    assert browser.put(f'{RESOURCES}/{item["id"]}', json=ACTIVE).status_code == 204
    assert (
        browser.post(RESOURCES, json={'name': 'Private', 'slug': 'private', 'type_id': item['type_id']}).status_code
        == 204
    )
    return item


def test__permissions__union_and_revocation(browser: TestClient, requests_mock: Mocker, resource: dict) -> None:
    guest = _login(browser, requests_mock, 'guest', [])
    user = _user(browser, 'guest')['id']
    assert browser.get(POLICY, headers=guest).status_code == 403
    group = {'kind': 'group', 'name': 'Team'}
    assert browser.post(POLICY, json=group, headers=guest).status_code == 403
    assert browser.post(POLICY, json=group).status_code == 204
    assert browser.post(POLICY, json={**group, 'name': ' team '}).status_code == 409
    view = browser.get(POLICY)
    assert view.headers['cache-control'] == 'no-store'
    (team,) = view.json()['groups']
    mapping = {'kind': 'mapping', 'group_id': team['id'], 'provider': 'Coach', 'remove': False}
    member = {'kind': 'member', 'group_id': team['id'], 'user_id': user, 'remove': False}
    direct = {
        'kind': 'grant',
        'user_id': user,
        'group_id': None,
        'role': 'booker',
        'resource_id': resource['id'],
        'remove': False,
    }
    inherited = {**direct, 'user_id': None, 'group_id': team['id'], 'role': 'manager'}
    for change in (mapping, member, direct, inherited):
        assert browser.post(POLICY, json=change).json() == {'detail': 'proof'}
    _prove(browser, requests_mock)
    for invalid in ({'group_id': team['id']}, {'user_id': None}, {'resource_id': 'missing'}):
        assert browser.post(POLICY, json={**direct, **invalid}).status_code == 409
    assert browser.post(POLICY, json={**direct, 'role': 'admin'}).status_code == 422
    for change in (mapping, direct, inherited):
        assert browser.post(POLICY, json=change).status_code == 204
    path = f'{RESOURCES}/{resource["id"]}'
    update = {**ACTIVE, 'version': 2, 'timezone': 'Europe/Berlin'}
    assert browser.put(path, json=update, headers=guest).status_code == 403
    assert browser.get('/resources/sportbus', headers=guest).status_code == 200
    assert browser.get('/resources/private', headers=guest).status_code == 404
    assert browser.get(RESOURCES + '?slug=private', headers=guest).status_code == 403
    assert browser.get(RESOURCES + '?slug=unknown', headers=guest).status_code == 403
    guest = _login(browser, requests_mock, 'guest', ['coach'])
    assert browser.get(POLICY).json()['members'] == []
    guest = _login(browser, requests_mock, 'guest', ['Coach'])
    scoped = browser.get(RESOURCES, headers=guest).json()
    assert scoped['types'] == []
    assert [r['slug'] for r in scoped['resources']] == ['sportbus']
    private = next(r for r in browser.get(RESOURCES).json()['resources'] if r['slug'] == 'private')
    assert browser.put(f'{RESOURCES}/{private["id"]}', json=update, headers=guest).status_code == 403
    assert browser.post(TYPES, json={'name': 'Room', 'template': 'room'}, headers=guest).status_code == 403
    assert browser.post(POLICY, json=direct, headers=guest).status_code == 403
    assert browser.delete(path + '?version=2', headers=guest).status_code == 403
    for forbidden in ({'name': 'Other'}, {'state': 'archived'}):
        assert browser.put(path, json={**update, **forbidden}, headers=guest).status_code == 403
    assert browser.put(path, json=update, headers=guest).status_code == 204
    assert browser.post(POLICY, json=member).status_code == 204
    assert sorted(m['source'] for m in browser.get(POLICY).json()['members']) == ['manual', 'provider']
    _login(browser, requests_mock, 'guest', [])
    assert browser.get(POLICY).json()['members'] == [{'user_id': user, 'group_id': team['id'], 'source': 'manual'}]
    assert browser.get(RESOURCES, headers=guest).json()['resources'][0]['manageable'] is True
    assert browser.post(POLICY, json={**member, 'remove': True}).status_code == 204
    assert browser.get(RESOURCES, headers=guest).json()['resources'][0]['manageable'] is False
    _login(browser, requests_mock, 'guest', ['Coach'])
    for change in (direct, mapping):
        assert browser.get(RESOURCES, headers=guest).status_code == 200
        assert browser.post(POLICY, json={**change, 'remove': True}).status_code == 204
    assert browser.post(POLICY, json={**direct, 'remove': True}).status_code == 409
    assert browser.get(RESOURCES, headers=guest).status_code == 403
    assert browser.get('/resources/sportbus', headers=guest).status_code == 404
    assert browser.get('/api/v1/session', headers=guest).json()['state'] == 'unassigned'
    assert browser.post(POLICY, json={**inherited, 'remove': True}).status_code == 204


def test__permissions__retained_commitments(
    browser: TestClient, requests_mock: Mocker, resource: dict, tmp_path: Path
) -> None:
    _prove(browser, requests_mock)
    owner = _login(browser, requests_mock, 'owner', [])
    manager = _login(browser, requests_mock, 'manager', [])
    other = _login(browser, requests_mock, 'other', [])
    account = _user(browser, 'owner')
    for subject, role in [('manager', 'manager'), ('other', 'booker'), ('owner', 'booker')]:
        grant = {
            'kind': 'grant',
            'resource_id': resource['id'],
            'role': role,
            'group_id': None,
            'user_id': _user(browser, subject)['id'],
            'remove': False,
        }
        assert browser.post(POLICY, json=grant).status_code == 204
    assert browser.get('/api/v1/session', headers=owner).json()['state'] == 'assigned'
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        db.executemany(
            'INSERT INTO booking_intervals(booking_id,resource_id,owner_id,start_utc,end_utc,cancelled) VALUES (?,?,?,unixepoch()-60,unixepoch()+?,?)',
            [
                (key, resource['id'], account['id'], end, cancel)
                for key, end, cancel in [('live', 600, 0), ('past', -1, 0), ('cancelled', 600, 1)]
            ],
        )
        db.commit()
        assert browser.get(RESOURCES, headers=manager).json()['resources'][0]['access_losses'] == 0
        assert browser.post(POLICY, json={**grant, 'remove': True}).status_code == 204
        assert browser.get(RESOURCES, headers=manager).json()['resources'][0]['access_losses'] == 1
        assert browser.get(RESOURCES, headers=other).json()['resources'][0]['access_losses'] == 0
        assert browser.post(POLICY, json=grant).status_code == 204
        path = f'{USERS}/{account["id"]}'
        assert browser.delete(path, params={'version': account['version']}).status_code == 409
        assert (
            browser.put(
                path, json={'name': '', 'note': '', 'version': account['version'], 'enabled': False}
            ).status_code
            == 204
        )
        assert browser.get(RESOURCES, headers=owner).status_code == 401
        assert browser.get(RESOURCES, headers=manager).json()['resources'][0]['access_losses'] == 1
        assert db.execute("SELECT owner_id,cancelled FROM booking_intervals WHERE booking_id='live'").fetchone() == (
            account['id'],
            0,
        )
        assert db.execute(
            "SELECT count(*) FROM user_audit WHERE action='permission.grant' AND actor IS NOT NULL"
        ).fetchone() == (5,)
