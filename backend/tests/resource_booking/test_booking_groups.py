"""Exercise administrative changes, own choices and interval writes on one installation."""

import sqlite3

from contextlib import closing
from pathlib import Path

import pytest

from fastapi.testclient import TestClient
from requests_mock import Mocker

from tests.resource_booking.test_identity import ORIGIN, sign_in
from tests.resource_booking.test_permissions import ACTIVE, USERS, _login
from tests.resource_booking.test_resources import RESOURCES, create

pytest_plugins = ['tests.resource_booking.test_identity']
GROUPS = '/api/v1/booking-groups'
MINE = GROUPS + '/mine'
ENABLE = {'kind': 'configure', 'enabled': True}
EMPTY = {'enabled': False, 'groups': [], 'default_id': None}


@pytest.fixture
def admin(browser: TestClient, requests_mock: Mocker) -> TestClient:
    sign_in(browser, requests_mock)
    browser.headers.update({'Origin': ORIGIN})
    return browser


def _save(admin: TestClient, **change: object) -> dict:
    version = admin.get(GROUPS).json()['version']
    assert admin.post(GROUPS, json={'version': version, **change}).status_code == 204
    return admin.get(GROUPS).json()


def test__booking_groups__authorization(browser: TestClient, requests_mock: Mocker) -> None:
    body = {**ENABLE, 'version': 1}
    assert browser.get(MINE).status_code == 401
    assert browser.get(GROUPS).status_code == 401
    sign_in(browser, requests_mock)
    assert browser.post(GROUPS, json=body).status_code == 403
    browser.headers.update({'Origin': ORIGIN})
    guest = _login(browser, requests_mock, 'guest', [])
    assert browser.get(GROUPS, headers=guest).status_code == 403
    assert browser.post(GROUPS, json=body, headers=guest).status_code == 403
    assert browser.get(MINE, headers=guest).json() == EMPTY
    view = browser.get(GROUPS)
    assert view.headers['Cache-Control'] == 'no-store'
    assert view.json()['groups'] == []
    assert view.json()['enabled'] is False


def test__booking_groups__invalid_changes_are_atomic(admin: TestClient, tmp_path: Path) -> None:
    for name in ('  ', 'a\nb', 'x' * 121):
        assert admin.post(GROUPS, json={'version': 1, 'kind': 'create', 'name': name}).status_code == 422
    state = _save(admin, kind='create', name='  Straße West  ')
    (group,) = state['groups']
    assert group['name'] == 'Straße West'
    user = state['users'][0]['id']
    item = group['id']
    assignment = {'kind': 'assign', 'user_id': user, 'group_ids': [item], 'default_id': item}
    state = _save(admin, **assignment)
    assert admin.post(GROUPS, json={**ENABLE, 'version': 1}).json() == {'detail': 'changed'}
    for change, code in [
        ({'kind': 'create', 'name': 'STRASSE   WEST'}, 409),
        ({'kind': 'update', 'group_id': 'missing', 'name': 'Gäste', 'active': False}, 409),
        ({**assignment, 'user_id': 'missing'}, 409),
        ({**assignment, 'group_ids': [item, item]}, 422),
        ({**assignment, 'default_id': 'other'}, 422),
        ({**assignment, 'group_ids': [item, 'unknown']}, 422),
    ]:
        assert admin.post(GROUPS, json={**change, 'version': state['version']}).status_code == code
    assert admin.get(GROUPS).json() == state
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db:
        assert db.execute(
            "SELECT actor,target FROM user_audit WHERE action LIKE 'booking_group.%' ORDER BY rowid"
        ).fetchall() == [(user, item), (user, user)]


def test__booking_groups__invitation_and_default(admin: TestClient, requests_mock: Mocker) -> None:
    assert admin.post(USERS, json={'addresses': ['guest@example.org'], 'name': 'Guest', 'note': ''}).status_code == 204
    _save(admin, kind='create', name='Club')
    state = _save(admin, kind='create', name='School')
    club, school = [group['id'] for group in state['groups']]
    user = next(row['id'] for row in state['users'] if 'guest@example.org' in row['label'])
    assignment = {'kind': 'assign', 'user_id': user, 'group_ids': [club, school], 'default_id': school}
    _save(admin, **assignment)
    guest = _login(admin, requests_mock, 'guest', [])
    assert admin.get(MINE, headers=guest).json() == EMPTY
    _save(admin, **ENABLE)
    assert admin.get(MINE).json() == {**EMPTY, 'enabled': True}
    assert admin.get(RESOURCES, headers=guest).status_code == 403
    assert admin.get('/api/v1/session', headers=guest).json()['state'] == 'unassigned'
    choices = admin.get(MINE, headers=guest)
    assert choices.headers['cache-control'] == 'no-store'
    assert choices.json() == {
        'enabled': True,
        'groups': [{'id': club, 'name': 'Club'}, {'id': school, 'name': 'School'}],
        'default_id': school,
    }
    update = {'kind': 'update', 'group_id': school, 'name': 'School'}
    state = _save(admin, **update, active=False)
    assert admin.post(GROUPS, json={**assignment, 'version': state['version']}).status_code == 422
    _save(admin, **update, active=True)
    assert admin.get(MINE, headers=guest).json() == {
        'enabled': True,
        'groups': [{'id': club, 'name': 'Club'}],
        'default_id': None,
    }
    _save(admin, kind='assign', user_id=user, group_ids=[], default_id=None)
    assert admin.get(MINE, headers=guest).json() == {**EMPTY, 'enabled': True}


def test__booking_groups__interval_selection_and_history(admin: TestClient, tmp_path: Path) -> None:
    bus = create(admin)
    assert admin.put(f'{RESOURCES}/{bus["id"]}', json=ACTIVE).status_code == 204
    _save(admin, kind='create', name='Club')
    state = _save(admin, kind='create', name='School')
    club, school = [group['id'] for group in state['groups']]
    owner = state['users'][0]['id']
    insert = """INSERT INTO booking_intervals(booking_id,resource_id,owner_id,group_id,start_utc,end_utc)
              VALUES (?,?,?,?,unixepoch()+60,unixepoch()+600)"""
    label = "SELECT name FROM booking_group_labels WHERE booking_id='linked'"
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3', autocommit=True)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute(insert, ('ungrouped', bus['id'], owner, None))
        with pytest.raises(sqlite3.IntegrityError, match='invalid booking group'):
            db.execute(insert, ('hidden', bus['id'], owner, club))
        _save(admin, **ENABLE)
        for invalid in (None, '', club):
            with pytest.raises(sqlite3.IntegrityError, match='invalid booking group'):
                db.execute(insert, ('invalid', bus['id'], owner, invalid))
        _save(admin, kind='assign', user_id=owner, group_ids=[club], default_id=None)
        db.execute(insert, ('linked', bus['id'], owner, club))
        _save(admin, kind='update', group_id=club, name='Team', active=True)
        assert db.execute(label).fetchall() == [('Team',)]
        _save(admin, kind='update', group_id=club, name='Team', active=False)
        db.execute("UPDATE booking_intervals SET group_id=?,end_utc=end_utc+60 WHERE booking_id='linked'", (club,))
        with pytest.raises(sqlite3.IntegrityError, match='invalid booking group'):
            db.execute(insert, ('inactive', bus['id'], None, club))
        change = "UPDATE booking_intervals SET group_id=? WHERE booking_id='linked'"
        with pytest.raises(sqlite3.IntegrityError, match='invalid booking group'):
            db.execute(change, (school,))
        _save(admin, kind='configure', enabled=False)
        assert db.execute(label).fetchall() == []
        with pytest.raises(sqlite3.IntegrityError, match='invalid booking group'):
            db.execute(change, (None,))
        _save(admin, **ENABLE)
        assert db.execute(label).fetchall() == [('Team',)]
        _save(admin, kind='assign', user_id=owner, group_ids=[school], default_id=None)
        db.execute(change, (school,))
        assert db.execute(label).fetchall() == [('School',)]
