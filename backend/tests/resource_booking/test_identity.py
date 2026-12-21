"""Unified sign-in through browser-facing routes and a controlled Pocket ID boundary."""

import base64
import hashlib
import json
import sqlite3
import time

from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
import requests
import sqlalchemy as sa
import time_machine

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm
from requests_mock import Mocker

from resource_booking.application import Settings, create_app
from resource_booking.privacy import run_cleanup

ISSUER = 'https://identity.example'
ORIGIN = 'https://bus.example'
CLIENT = 'sportbus'
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def browser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, requests_mock: Mocker) -> Iterator[TestClient]:
    monkeypatch.setenv(
        'RESOURCE_BOOKING_POCKET_ID',
        json.dumps(
            {
                'issuer': ISSUER,
                'origin': ORIGIN,
                'client_id': CLIENT,
                'client_secret': 'test-only',
                'admin_group': 'operators',
            }
        ),
    )
    requests_mock.get(
        ISSUER + '/.well-known/openid-configuration',
        json={
            'issuer': ISSUER,
            'authorization_endpoint': ISSUER + '/authorize',
            'token_endpoint': ISSUER + '/token',
            'jwks_uri': ISSUER + '/keys',
            'end_session_endpoint': ISSUER + '/end-session',
        },
    )
    key = json.loads(RSAAlgorithm.to_jwk(KEY.public_key()))
    requests_mock.get(ISSUER + '/keys', json={'keys': [dict(key, kid='one')]})
    site = tmp_path / 'site'
    (site / 'assets').mkdir(parents=True)
    (site / 'index.html').write_text('<main>Resource Booking</main>')
    app = create_app(Settings(data_dir=tmp_path, frontend_dir=site))
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as client:
        yield client


def authorize(browser: TestClient) -> dict[str, str]:
    redirect = browser.get('/login')
    assert redirect.status_code == 303
    url = urlsplit(redirect.headers['location'])
    assert url._replace(query='').geturl() == ISSUER + '/authorize'
    return {name: values[0] for name, values in parse_qs(url.query).items()}


def test__identity__starts_code_flow(browser: TestClient) -> None:
    query = authorize(browser)
    assert query['client_id'] == CLIENT
    assert query['response_type'] == 'code'
    assert query['redirect_uri'] == ORIGIN + '/admin/callback'
    assert set(query['scope'].split()) == {'openid', 'email', 'groups'}
    assert query['code_challenge_method'] == 'S256'
    assert query['nonce'] and query['state'] and query['code_challenge']


def signed_token(*, kind: str = 'JWT', **claims: object) -> str:
    now = int(time.time())
    payload = {'iss': ISSUER, 'aud': CLIENT, 'sub': 'person-42', 'sid': 'device', 'iat': now, 'exp': now + 600}
    values = {key: value for key, value in {**payload, **claims}.items() if value is not None}
    return jwt.encode(values, KEY, algorithm='RS256', headers={'kid': 'one', 'typ': kind})


def sign_in(browser: TestClient, provider: Mocker, **claims: object) -> str:
    query = authorize(browser)
    token = signed_token(**{'nonce': query['nonce'], 'groups': ['operators'], **claims})
    provider.post(ISSUER + '/token', json={'access_token': 'opaque', 'token_type': 'Bearer', 'id_token': token})
    callback = browser.get('/admin/callback', params={'code': 'fresh', 'state': query['state']})
    assert callback.status_code == 303
    assert callback.headers['location'] == '/'
    assert 'SameSite=lax' in callback.headers['set-cookie']
    assert 'HttpOnly' in callback.headers['set-cookie']
    assert 'Secure' in callback.headers['set-cookie']
    request = next(r for r in reversed(provider.request_history) if r.method == 'POST')
    fields = parse_qs(request.text)
    assert fields['code'] == ['fresh']
    assert fields['grant_type'] == ['authorization_code']
    assert fields['redirect_uri'] == [ORIGIN + '/admin/callback']
    verifier = fields['code_verifier'][0]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    assert challenge == query['code_challenge']
    return token


@pytest.mark.parametrize('groups', [None, [], ['Operators'], ['operators-extra'], ['bus-booking-admins']])
def test__identity__unassigned(browser: TestClient, requests_mock: Mocker, groups: list[str] | None) -> None:
    sign_in(browser, requests_mock, groups=groups, email='admin@example.org', email_verified=True)
    assert browser.get('/api/v1/session').json() == {'state': 'unassigned', 'verified': False}
    assert browser.post('/admin/reauthenticate', headers={'Origin': ORIGIN}).status_code == 403
    assert browser.post('/admin/logout', headers={'Origin': ORIGIN}).status_code == 303


def test__identity__personal_subject(browser: TestClient, requests_mock: Mocker, tmp_path: Path) -> None:
    assert browser.get('/').text == '<main>Resource Booking</main>'
    token = sign_in(browser, requests_mock)
    page = browser.get('/api/v1/session')
    assert page.json() == {'state': 'admin', 'verified': False}
    assert page.headers['cache-control'] == 'no-store'
    assert browser.get('/admin').status_code == 404
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        assert db.execute('SELECT action, issuer, subject FROM identity_audit').fetchall() == [
            ('login.admin', ISSUER, 'person-42')
        ]
        assert token not in ''.join(db.iterdump())


@pytest.mark.parametrize(
    'claims',
    [
        {'groups': 'operators'},
        {'exp': '9999999999'},
        {'iat': []},
        {'events': {}},
        {'nonce': 'wrong'},
        {'sub': ''},
        {'sub': '   '},
        {'sub': 7},
        {'sub': None},
        {'aud': [CLIENT, 'other']},
        {'iss': 'https://other.example'},
        {'aud': 'other'},
        {'azp': 'other'},
        {'exp': 1},
    ],
)
def test__identity__denies_untrusted_identity(
    browser: TestClient, requests_mock: Mocker, claims: dict[str, object]
) -> None:
    query = authorize(browser)
    payload = {'nonce': query['nonce'], 'groups': ['operators'], **claims}
    requests_mock.post(ISSUER + '/token', json={'access_token': 'opaque', 'id_token': signed_token(**payload)})
    response = browser.get('/admin/callback', params={'code': 'code', 'state': query['state']})
    assert response.status_code == 403
    assert response.text == 'Kein Zugriff'
    assert browser.get('/api/v1/session').json()['state'] == 'anonymous'


@pytest.mark.parametrize(
    'case', ['fresh', 'missing', 'stale', 'future', 'wrong-user', 'lost-group', 'revoked', 'wrong-cookie']
)
def test__identity__fresh_proof(browser: TestClient, requests_mock: Mocker, case: str) -> None:
    now = int(time.time())
    with time_machine.travel(now, tick=False):
        sign_in(browser, requests_mock, auth_time=now)
        original = browser.cookies['__Host-session']
        assert browser.get('/api/v1/session').json()['verified'] is False
        assert browser.post('/admin/reauthenticate').status_code == 403
        redirect = browser.post('/admin/reauthenticate', headers={'Origin': ORIGIN})
        query = parse_qs(urlsplit(redirect.headers['location']).query)
        assert query['max_age'] == ['0']
        claims = {'nonce': query['nonce'][0], 'auth_time': now, 'groups': ['operators']}
        match case:
            case 'missing':
                del claims['auth_time']
            case 'stale':
                claims['auth_time'] = now - 1
            case 'future':
                claims['auth_time'] = now + 1
            case 'wrong-user':
                claims['sub'] = 'another'
            case 'lost-group':
                claims['groups'] = []
            case 'revoked':
                browser.post('/admin/backchannel-logout', data={'logout_token': logout_token()})
            case 'wrong-cookie':
                browser.cookies.pop('__Host-session')
        requests_mock.post(ISSUER + '/token', json={'access_token': 'opaque', 'id_token': signed_token(**claims)})
        result = browser.get('/admin/callback', params={'code': 'proof', 'state': query['state'][0]})
        assert result.status_code == (303 if case == 'fresh' else 403)
        assert browser.get('/api/v1/session').json()['verified'] is (case == 'fresh')
        if case in {'lost-group', 'missing', 'stale', 'future'}:
            assert browser.get('/api/v1/session').json()['state'] == 'expired'
        if case == 'fresh':
            assert browser.cookies['__Host-session'] != original
            with time_machine.travel(now + 300, tick=False):
                assert browser.get('/api/v1/session').json() == {'state': 'admin', 'verified': False}


def test__identity__scrubs_expired_audit(browser: TestClient, requests_mock: Mocker, tmp_path: Path) -> None:
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        db.execute("INSERT INTO identity_audit VALUES (unixepoch('now','-4 years'), 'logout', 'issuer', 'old')")
        db.commit()
        sign_in(browser, requests_mock)
        engine = sa.create_engine(
            sa.URL.create('sqlite', database=str(tmp_path / 'bus-booking.sqlite3')), poolclass=sa.pool.NullPool
        )
        run_cleanup(engine, tmp_path)
        assert db.execute('SELECT action, issuer, subject FROM identity_audit ORDER BY occurred').fetchall() == [
            ('logout', None, None),
            ('login.admin', ISSUER, 'person-42'),
        ]


def test__identity__rejects_wrong_state_and_replay(browser: TestClient) -> None:
    query = authorize(browser)
    for state in ['ungültig', query['state']]:
        assert browser.get('/admin/callback', params={'code': 'code', 'state': state}).status_code == 403


def test__identity__denies_cancelled_login(browser: TestClient) -> None:
    query = authorize(browser)
    assert browser.get('/admin/callback', params={'error': 'access_denied', 'state': query['state']}).status_code == 403


def test__identity__rejects_discovery_mismatch(tmp_path: Path, requests_mock: Mocker, browser: TestClient) -> None:
    requests_mock.get(ISSUER + '/.well-known/openid-configuration', json={'issuer': 'https://other.example'})
    with pytest.raises(ValueError, match='issuer'):
        create_app(Settings(data_dir=tmp_path))


def test__identity__logout_revokes_cookie_and_ends_provider_session(browser: TestClient, requests_mock: Mocker) -> None:
    token = sign_in(browser, requests_mock)
    cookie = browser.cookies['__Host-session']
    assert browser.post('/admin/logout', headers={'Origin': 'https://other.example'}).status_code == 403
    response = browser.post('/admin/logout', headers={'Origin': ORIGIN})
    assert response.status_code == 303
    location = urlsplit(response.headers['location'])
    assert location._replace(query='').geturl() == ISSUER + '/end-session'
    assert parse_qs(location.query) == {'id_token_hint': [token], 'client_id': [CLIENT]}
    assert response.headers['clear-site-data'] == '"storage"'
    assert '__Host-session' not in browser.cookies
    assert browser.get('/api/v1/session', headers={'Cookie': f'__Host-session={cookie}'}).json()['state'] == 'expired'
    assert browser.post('/admin/logout', headers={'Origin': ORIGIN}).status_code == 403


def test__identity__expires_with_provider(browser: TestClient, requests_mock: Mocker) -> None:
    expiry = int(time.time()) + 60
    sign_in(browser, requests_mock, exp=expiry)
    with time_machine.travel(expiry, tick=False):
        assert browser.get('/api/v1/session').json()['state'] == 'expired'


def logout_token(**claims: object) -> str:
    event = {'http://schemas.openid.net/event/backchannel-logout': {}}
    return signed_token(**{'kind': 'logout+jwt', 'events': event, 'jti': 'logout-1', **claims})


@pytest.mark.parametrize(('subject', 'sid'), [('person-42', 'device'), ('person-42', None), (None, 'device')])
def test__identity__provider_ends_session(
    browser: TestClient, requests_mock: Mocker, subject: str | None, sid: str | None
) -> None:
    sign_in(browser, requests_mock)
    for unrelated in [
        logout_token(jti='other-device', sid='another-device'),
        logout_token(jti='other-person', sub='different-person'),
    ]:
        assert browser.post('/admin/backchannel-logout', data={'logout_token': unrelated}).status_code == 200
        assert browser.get('/api/v1/session').json()['state'] == 'admin'

    token = logout_token(sub=subject, sid=sid)
    assert browser.post('/admin/backchannel-logout', data={'logout_token': token}).status_code == 200
    assert browser.get('/api/v1/session').json()['state'] == 'expired'
    sign_in(browser, requests_mock)
    assert browser.post('/admin/backchannel-logout', data={'logout_token': token}).status_code == 200
    assert browser.get('/api/v1/session').json()['state'] == 'admin'


@pytest.mark.parametrize(
    'claims',
    [{'nonce': 'forbidden'}, {'events': {}}, {'kind': 'JWT'}, {'jti': ''}, {'exp': 1}, {'aud': 'other'}],
)
def test__identity__invalid_logout_keeps_session(
    browser: TestClient, requests_mock: Mocker, claims: dict[str, object]
) -> None:
    sign_in(browser, requests_mock)
    response = browser.post('/admin/backchannel-logout', data={'logout_token': logout_token(**claims)})
    assert response.status_code == 400
    assert browser.get('/api/v1/session').json()['state'] == 'admin'


def test__identity__rejects_unsigned_or_forged_logout(browser: TestClient, requests_mock: Mocker) -> None:
    sign_in(browser, requests_mock)
    content = logout_token().rsplit('.', 1)[0]
    for token in ['', content + '.AAAA']:
        assert browser.post('/admin/backchannel-logout', data={'logout_token': token}).status_code == 400
    assert browser.get('/api/v1/session').json()['state'] == 'admin'


def test__identity__rejects_insecure_token_endpoint(tmp_path: Path, requests_mock: Mocker, browser: TestClient) -> None:
    requests_mock.get(
        ISSUER + '/.well-known/openid-configuration',
        json={
            'issuer': ISSUER,
            'authorization_endpoint': ISSUER + '/authorize',
            'token_endpoint': 'http://identity.example/token',
            'jwks_uri': ISSUER + '/keys',
            'end_session_endpoint': ISSUER + '/end-session',
        },
    )
    with pytest.raises(ValueError, match='token_endpoint'):
        create_app(Settings(data_dir=tmp_path))


def test__identity__logout_key_outage_is_retryable(browser: TestClient, requests_mock: Mocker) -> None:
    requests_mock.get(ISSUER + '/keys', exc=requests.Timeout)
    response = browser.post('/admin/backchannel-logout', data={'logout_token': logout_token()})
    assert response.status_code == 503


def test__identity__logout_replay_after_restart(browser: TestClient, requests_mock: Mocker, tmp_path: Path) -> None:
    sign_in(browser, requests_mock)
    data = {'logout_token': logout_token(sid=None)}
    assert browser.post('/admin/backchannel-logout', data=data).status_code == 200
    with TestClient(create_app(Settings(data_dir=tmp_path)), base_url=ORIGIN, follow_redirects=False) as restarted:
        sign_in(restarted, requests_mock, sid='new-device')
        assert restarted.post('/admin/backchannel-logout', data=data).status_code == 200
        assert restarted.get('/api/v1/session').json()['state'] == 'admin'


def test__identity__new_login_revokes_old_handle(browser: TestClient, requests_mock: Mocker) -> None:
    sign_in(browser, requests_mock)
    previous = browser.cookies['__Host-session']
    query = authorize(browser)
    token = signed_token(nonce=query['nonce'], groups=['operators'])
    requests_mock.post(ISSUER + '/token', json={'access_token': 'opaque', 'id_token': token})
    callback = {'code': 'fresh', 'state': query['state']}
    login_cookie = browser.cookies['__Host-login']
    assert browser.get('/admin/callback', params=callback).status_code == 303
    assert browser.get('/api/v1/session', headers={'Cookie': f'__Host-session={previous}'}).json()['state'] == 'expired'
    replay = browser.get('/admin/callback', params=callback, headers={'Cookie': f'__Host-login={login_cookie}'})
    assert replay.status_code == 403


def test__identity__provider_rotates_signing_key(browser: TestClient, requests_mock: Mocker) -> None:
    sign_in(browser, requests_mock)
    rotated = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key = json.loads(RSAAlgorithm.to_jwk(rotated.public_key()))
    requests_mock.get(ISSUER + '/keys', json={'keys': [dict(key, kid='two')]})
    claims = jwt.decode(logout_token(), KEY.public_key(), algorithms=['RS256'], audience=CLIENT)
    token = jwt.encode(claims, rotated, algorithm='RS256', headers={'kid': 'two', 'typ': 'logout+jwt'})
    assert browser.post('/admin/backchannel-logout', data={'logout_token': token}).status_code == 200
    assert browser.get('/api/v1/session').json()['state'] == 'expired'
    assert browser.post('/admin/backchannel-logout', data={'logout_token': logout_token()}).status_code == 400
