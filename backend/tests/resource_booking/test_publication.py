"""Exercise discovery, live grants and occupancy disclosure on the real SQLite volume."""

import sqlite3

from contextlib import closing
from pathlib import Path

import pytest

from fastapi.testclient import TestClient
from requests_mock import Mocker

from tests.resource_booking.test_identity import ORIGIN, sign_in
from tests.resource_booking.test_permissions import ACTIVE, POLICY, _login, _prove, _user
from tests.resource_booking.test_resources import RESOURCES, create

pytest_plugins = ['tests.resource_booking.test_identity']
DISCOVERY = '/api/v1/discovery'
INFO = DISCOVERY + '/sportbus'
PAGE = '/resources/sportbus'
ANON = {'Cookie': ''}
PUBLIC = {'kind': 'location', 'text': '<b>West</b>', 'url': None}
LINK = {'kind': 'link', 'text': 'Map', 'url': 'https://example.org/map'}
CONTACT = {'kind': 'contact', 'text': 'Office', 'url': None}
OWNER = {'kind': 'instructions', 'text': 'Key safe', 'url': None}
SETTINGS = {
    'version': 1,
    'visibility': 'occupancy',
    'owner_hours': 24,
    'items': [
        {**PUBLIC, 'access': 'public'},
        {**CONTACT, 'access': 'authorized'},
        {**OWNER, 'access': 'owner'},
        {**LINK, 'access': 'public'},
    ],
}


@pytest.fixture
def bus(browser: TestClient, requests_mock: Mocker) -> dict:
    browser.headers.update({'Origin': ORIGIN})
    sign_in(browser, requests_mock)
    item = create(browser)
    assert browser.put(f'{RESOURCES}/{item["id"]}', json=ACTIVE).status_code == 204
    assert (
        browser.post(RESOURCES, json={'slug': 'draft', 'name': 'Secret', 'type_id': item['type_id']}).status_code == 204
    )
    return item


def _editor(item: dict) -> str:
    return f'{RESOURCES}/{item["id"]}/publication'


def _grant(browser: TestClient, item: dict, user: str, role: str) -> dict:
    grant = {
        'kind': 'grant',
        'user_id': user,
        'role': role,
        'group_id': None,
        'resource_id': item['id'],
        'remove': False,
    }
    assert browser.post(POLICY, json=grant).status_code == 204
    return grant


def test__publication__visibility(browser: TestClient, bus: dict, tmp_path: Path) -> None:
    editor = _editor(bus)
    assert browser.get(editor).json() == {'version': 1, 'visibility': 'private', 'owner_hours': 24, 'items': []}
    assert browser.get(editor, headers=ANON).status_code == 401
    assert browser.put(editor, headers={'Origin': 'https://other.example'}, json=SETTINGS).status_code == 403
    for path in (INFO, PAGE):
        hidden = browser.get(path, headers=ANON)
        assert hidden.status_code == 404
        assert hidden.content == browser.get(path.replace('sportbus', 'absent'), headers=ANON).content
        assert 'no-store' in hidden.headers['cache-control']
    assert browser.get(DISCOVERY, headers=ANON).json() == []
    draft = next(r for r in browser.get(RESOURCES).json()['resources'] if r['slug'] == 'draft')
    assert browser.put(_editor(draft), json=SETTINGS).status_code == 204
    assert browser.get(DISCOVERY, headers=ANON).json() == []
    assert browser.put(editor, json=SETTINGS).status_code == 204
    assert browser.put(editor, json=SETTINGS).status_code == 409
    assert browser.get(editor).json() == {**SETTINGS, 'version': 2}
    assert browser.get(PAGE, headers=ANON).status_code == 200
    listing = browser.get(DISCOVERY, headers=ANON)
    assert listing.json() == [{'slug': 'sportbus', 'name': 'Bus'}]
    assert listing.headers['vary'] == 'Cookie'
    expected = {
        'name': 'Bus',
        'slug': 'sportbus',
        'timezone': 'UTC',
        'assigned': False,
        'items': [PUBLIC, LINK],
        'occupancy': [],
    }
    assert browser.get(INFO, headers=ANON).json() == expected
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        db.execute("INSERT INTO booking_groups VALUES ('club','Club','club',1)")
        db.execute('UPDATE organization SET groups_enabled=1')
        for name, start, end, cancelled in [
            ('ended', -120, -60, 0),
            ('live', -30, 90, 0),
            ('later', 120, 180, 0),
            ('gone', 190, 220, 1),
        ]:
            db.execute(
                """INSERT INTO booking_intervals(booking_id,resource_id,start_utc,end_utc,cancelled,group_id)
                VALUES (?,?,unixepoch()+?,unixepoch()+?,?,'club')""",
                (name, bus['id'], start, end, cancelled),
            )
        db.commit()
        rows = db.execute(
            "SELECT start_utc,end_utc FROM booking_intervals WHERE booking_id IN ('live','later') ORDER BY start_utc"
        ).fetchall()
        assert browser.get(INFO, headers=ANON).json() == {
            **expected,
            'occupancy': [
                {'start_utc': s, 'end_utc': e, 'group': 'Club', 'kind': 'timed', 'answers': []} for s, e in rows
            ],
        }
        db.execute('UPDATE organization SET groups_enabled=0')
        db.commit()
        assert browser.get(INFO, headers=ANON).json()['occupancy'][0]['group'] is None
        assert browser.put(editor, json={**SETTINGS, 'visibility': 'listed', 'version': 2}).status_code == 204
        response = browser.get(INFO, headers={**ANON, 'If-None-Match': '*'})
        assert 'no-store' in response.headers['cache-control']
        assert response.json() == {**expected, 'occupancy': None}
        assert browser.get(PAGE, headers=ANON).status_code == 200
        assert browser.put(editor, json={**SETTINGS, 'visibility': 'private', 'version': 3}).status_code == 204
        assert browser.get(INFO, headers=ANON).status_code == 404
        assert browser.get(DISCOVERY, headers=ANON).json() == []
        actions = db.execute(
            "SELECT action FROM resource_audit WHERE target=? AND actor IS NOT NULL AND action LIKE 'publication:%' ORDER BY rowid",
            (bus['id'],),
        ).fetchall()
        assert [action.split(':')[2] for (action,) in actions] == [
            'private->occupancy',
            'occupancy->listed',
            'listed->private',
        ]
        assert 'Key safe' not in str(actions)


@pytest.mark.parametrize(
    'url',
    [
        None,
        'http://example.org',
        'javascript:alert(1)',
        '//example.org',
        'https://',
        'https://user:pass@example.org',
        'https://example.org\\@evil.org',
        'https://example.org/' + 'ä' * 500,
    ],
)
def test__publication__rejects_unsafe_links(browser: TestClient, bus: dict, url: str | None) -> None:
    assert (
        browser.put(_editor(bus), json={**SETTINGS, 'items': [{**LINK, 'access': 'public', 'url': url}]}).status_code
        == 422
    )


def test__publication__scoped_authority(browser: TestClient, bus: dict, requests_mock: Mocker) -> None:
    editor = _editor(bus)
    guest = _login(browser, requests_mock, 'guest', [])
    user = _user(browser, 'guest')['id']
    _prove(browser, requests_mock)
    _grant(browser, bus, user, 'booker')
    assert browser.get('/resources', headers=guest).headers['location'] == PAGE
    assert browser.get(editor, headers=guest).status_code == 403
    assert browser.put(editor, headers=guest, json=SETTINGS).status_code == 403
    _grant(browser, bus, user, 'manager')
    assert (
        browser.put(
            editor,
            headers=guest,
            json={**SETTINGS, 'items': [{**PUBLIC, 'access': 'public', 'url': 'https://example.org'}]},
        ).status_code
        == 422
    )
    assert browser.put(editor, headers=guest, json=SETTINGS).status_code == 204
    other = next(r for r in browser.get(RESOURCES).json()['resources'] if r['slug'] == 'draft')
    assert browser.put(_editor(other), headers=guest, json=SETTINGS).status_code == 403
    assert browser.get(_editor(other), headers=guest).status_code == 403
    assert browser.get(DISCOVERY, headers=guest).json() == [{'slug': 'sportbus', 'name': 'Bus'}]
    assert browser.get(INFO, headers=guest).json()['items'] == [PUBLIC, CONTACT, LINK]
    _grant(browser, other, user, 'manager')
    assert browser.get('/resources', headers=guest).status_code == 200
    assert (
        browser.put(f'{RESOURCES}/{bus["id"]}', json={**ACTIVE, 'state': 'inactive', 'version': 2}).status_code == 204
    )
    assert browser.get(INFO, headers=ANON).status_code == 404
    assert browser.get(DISCOVERY, headers=ANON).json() == []


def test__publication__owner_window_and_revocation(
    browser: TestClient, bus: dict, requests_mock: Mocker, tmp_path: Path
) -> None:
    owner = _login(browser, requests_mock, 'owner', [])
    user = _user(browser, 'owner')['id']
    _prove(browser, requests_mock)
    grant = _grant(browser, bus, user, 'booker')
    assert browser.put(_editor(bus), json=SETTINGS).status_code == 204
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3', autocommit=True)) as db:
        db.execute(
            """INSERT INTO booking_intervals(booking_id,resource_id,owner_id,start_utc,end_utc)
            VALUES ('live',?,?,unixepoch()+3600,unixepoch()+7200)""",
            (bus['id'], user),
        )
        assert browser.get(INFO, headers=owner).json()['items'] == [PUBLIC, CONTACT, OWNER, LINK]
        assert browser.get(INFO).json()['items'] == [PUBLIC, CONTACT, LINK]
        db.execute("UPDATE resources SET timezone='Europe/Berlin' WHERE id=?", (bus['id'],))
        db.execute('UPDATE booking_intervals SET start_utc=unixepoch()+86500,end_utc=unixepoch()+90000')
        assert OWNER not in browser.get(INFO, headers=owner).json()['items']
        db.execute('UPDATE booking_intervals SET start_utc=unixepoch()+86400')
        assert OWNER in browser.get(INFO, headers=owner).json()['items']
        db.execute('UPDATE booking_intervals SET owner_id=NULL')
        assert OWNER not in browser.get(INFO, headers=owner).json()['items']
        db.execute('UPDATE booking_intervals SET owner_id=?', (user,))
        assert browser.put(_editor(bus), json={**SETTINGS, 'version': 2, 'owner_hours': 0}).status_code == 204
        assert browser.get(INFO, headers=owner).json()['items'] == [PUBLIC, CONTACT, LINK]
        for end, cancelled, allowed in [(0, 0, False), (3600, 1, False), (3600, 0, True)]:
            db.execute(
                'UPDATE booking_intervals SET start_utc=unixepoch()-60,end_utc=unixepoch()+?,cancelled=?',
                (end, cancelled),
            )
            assert (OWNER in browser.get(INFO, headers=owner).json()['items']) is allowed
        assert browser.post(POLICY, json={**grant, 'remove': True}).status_code == 204
        assert browser.get(INFO, headers=owner).json()['items'] == [PUBLIC, LINK]
        assert browser.get(RESOURCES, headers=owner).status_code == 403
