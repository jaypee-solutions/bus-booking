"""Exercise administrative API operations and sign-in against the same SQLite volume."""

import sqlite3
import time

from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import time_machine

from fastapi.testclient import TestClient
from requests_mock import Mocker

from tests.resource_booking.test_identity import ISSUER, ORIGIN, authorize, sign_in, signed_token

pytest_plugins = ['tests.resource_booking.test_identity']
USERS = '/api/v1/users'
HEADERS = {'Origin': ORIGIN}
PROFILE = {'name': 'Guest', 'note': 'internal'}


def test__users__denies_access(browser: TestClient, requests_mock: Mocker) -> None:
    assert browser.get(USERS).status_code == 401
    sign_in(browser, requests_mock, groups=[])
    assert browser.get(USERS).status_code == 403
    batch = {**PROFILE, 'addresses': ['guest@example.org']}
    assert browser.post(USERS, headers=HEADERS, json=batch).status_code == 403
    sign_in(browser, requests_mock)
    assert browser.post(USERS, json=batch).status_code == 403
    assert browser.post(USERS, headers=HEADERS, json={**batch, 'admin': True}).status_code == 422
    assert browser.post(USERS, headers=HEADERS, json={**batch, 'addresses': ['a'] * 101}).status_code == 422


def test__users__invitations(browser: TestClient, requests_mock: Mocker, tmp_path: Path) -> None:
    browser.headers.update(HEADERS)
    sign_in(browser, requests_mock, email='admin@example.org', email_verified=True)
    invalid = browser.post(
        USERS, json={**PROFILE, 'addresses': ['a@example.org', ' A@EXAMPLE.org ', 'bad', 'admin@example.org']}
    )
    assert invalid.status_code == 422
    assert invalid.json() == {'detail': {'1': 'duplicate', '2': 'invalid', '3': 'duplicate'}}
    assert browser.post(USERS, json={**PROFILE, 'addresses': [' A@Example.ORG ', 'b@example.org']}).status_code == 204
    assert browser.post(USERS, json={**PROFILE, 'addresses': ['a@example.org']}).status_code == 422
    response = browser.get(USERS)
    assert response.headers['cache-control'] == 'no-store'
    first, second, admin = response.json()
    assert first == {
        **PROFILE,
        'id': first['id'],
        'email': 'a@example.org',
        'pending': True,
        'enabled': True,
        'version': 1,
        'admin': False,
    }
    assert second['email'] == 'b@example.org'
    assert 'subject' not in admin
    path = f'{USERS}/{first["id"]}'
    assert browser.put(path, json={**PROFILE, 'enabled': False, 'version': 1}).status_code == 409
    assert browser.put(path, json={'name': ' New ', 'note': 'Review', 'enabled': True, 'version': 1}).status_code == 204
    assert browser.delete(path, params={'version': 1}).status_code == 409
    assert browser.delete(path, params={'version': 2}).status_code == 204
    assert browser.get(USERS).json() == [second, admin]
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        assert db.execute('SELECT actor,action FROM user_audit WHERE target=?', (first['id'],)).fetchall() == [
            (admin['id'], action) for action in ('invite', 'edit.name', 'edit.note', 'withdraw')
        ]


@pytest.mark.parametrize('verified', [None, False, 'true', 1, True])
def test__users__claim_once(browser: TestClient, requests_mock: Mocker, verified: object) -> None:
    browser.headers.update(HEADERS)
    sign_in(browser, requests_mock)
    assert (
        browser.post(USERS, json={**PROFILE, 'addresses': ['guest@example.org', 'other@example.org']}).status_code
        == 204
    )
    invitation, other, _ = browser.get(USERS).json()
    sign_in(browser, requests_mock, sub='guest', groups=[], email='Guest@example.org', email_verified=verified)
    assert browser.get('/api/v1/session').json()['state'] == 'unassigned'
    sign_in(browser, requests_mock, sub='guest', groups=[], email='other@example.org', email_verified=True)
    sign_in(browser, requests_mock, sub='reuse', groups=[], email='guest@example.org', email_verified=True)
    sign_in(browser, requests_mock, sub='ambiguous', groups=[], email='other@example.org', email_verified=True)
    sign_in(browser, requests_mock)
    rows = {row['id']: row for row in browser.get(USERS).json()}
    assert rows[other['id']] == other
    assert rows[invitation['id']] == {
        **invitation,
        'pending': False,
        'version': 3 if verified is True else 2,
        'email': 'other@example.org' if verified is True else 'guest@example.org',
    }
    assert len(rows) == 5
    assert browser.delete(f'{USERS}/{invitation["id"]}', params={'version': 1}).status_code == 409


def test__users__suspension(browser: TestClient, requests_mock: Mocker, tmp_path: Path) -> None:
    browser.headers.update(HEADERS)
    sign_in(browser, requests_mock, sub='backup')
    (backup,) = browser.get(USERS).json()
    cookie = browser.cookies.pop('__Host-session')
    sign_in(browser, requests_mock)
    admin = next(row for row in browser.get(USERS).json() if row != backup)
    path = f'{USERS}/{backup["id"]}'
    change = {**PROFILE, 'enabled': False, 'version': 1}
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        db.execute('CREATE TABLE booking (owner TEXT REFERENCES users(id) ON DELETE RESTRICT)')
        db.execute('INSERT INTO booking VALUES (?)', (backup['id'],))
        db.commit()
        assert browser.delete(path, params={'version': 1}).json() == {'detail': 'referenced'}
        assert browser.put(path, json=change).status_code == 204
        assert db.execute('SELECT owner FROM booking').fetchall() == [(backup['id'],)]
    assert browser.delete(f'{USERS}/{admin["id"]}', params={'version': 1}).json() == {'detail': 'last_admin'}
    assert browser.get(USERS, headers={'Cookie': f'__Host-session={cookie}'}).status_code == 401
    query = authorize(browser)
    token = signed_token(
        sub='backup', groups=['operators'], nonce=query['nonce'], email='new@example.org', email_verified=True
    )
    requests_mock.post(ISSUER + '/token', json={'access_token': 'opaque', 'id_token': token})
    assert browser.get('/admin/callback', params={'state': query['state'], 'code': 'fresh'}).status_code == 403
    assert browser.delete(path, params={'version': 2}).json() == {'detail': 'proof'}
    change.update(enabled=True, version=2)
    assert browser.put(path, json=change).json() == {'detail': 'proof'}
    redirect = browser.post('/admin/reauthenticate')
    params = parse_qs(urlsplit(redirect.headers['location']).query)
    token = signed_token(groups=['operators'], nonce=params['nonce'][0], auth_time=int(time.time()))
    requests_mock.post(ISSUER + '/token', json={'access_token': 'opaque', 'id_token': token})
    assert browser.get('/admin/callback', params={'state': params['state'][0], 'code': 'fresh'}).status_code == 303
    assert browser.put(path, json=change).status_code == 204
    assert browser.get(USERS, headers={'Cookie': f'__Host-session={cookie}'}).status_code == 401
    sign_in(browser, requests_mock, sub='backup')
    assert browser.get(USERS).status_code == 200
    assert browser.delete(f'{USERS}/{admin["id"]}', params={'version': 1}).status_code == 204
    assert browser.get(USERS).json() == [{**backup, **PROFILE, 'version': 3}]


def test__users__administrator_expiry_and_demotion(browser: TestClient, requests_mock: Mocker) -> None:
    browser.headers.update(HEADERS)
    now = int(time.time())
    sign_in(browser, requests_mock, sub='backup', exp=now + 60)
    sign_in(browser, requests_mock)
    cookie = browser.cookies.pop('__Host-session')
    sign_in(browser, requests_mock, groups=[])
    assert browser.get(USERS, headers={'Cookie': f'__Host-session={cookie}'}).status_code == 401
    sign_in(browser, requests_mock)
    with time_machine.travel(now + 61, tick=False):
        (admin,) = [row for row in browser.get(USERS).json() if row['admin']]
        assert browser.put(f'{USERS}/{admin["id"]}', json={**PROFILE, 'enabled': False, 'version': 1}).json() == {
            'detail': 'last_admin'
        }
