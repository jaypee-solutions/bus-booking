"""A verified erasure removes one person everywhere and stays removed."""

from dataclasses import dataclass
from pathlib import Path
from unittest import mock

import pytest

from fastapi.testclient import TestClient
from requests_mock import Mocker

from resource_booking import erasure
from resource_booking.privacy import ledger_path, run_cleanup
from tests.resource_booking.test_booking_groups import ENABLE, _save
from tests.resource_booking.test_bookings import _body, _path
from tests.resource_booking.test_bookings import bus as bus_fixture
from tests.resource_booking.test_fields import DRIVER, FIELDS, _add
from tests.resource_booking.test_identity import sign_in
from tests.resource_booking.test_permissions import POLICY, USERS, _login, _prove, _user
from tests.resource_booking.test_privacy import dump, engine, markers, sql
from tests.resource_booking.test_publication import _editor, _grant
from tests.resource_booking.test_retention import _copy

pytest_plugins = ['tests.resource_booking.test_identity']
bus = bus_fixture
ERASURE = '/api/v1/privacy/erasure/'
ADDRESS = 'guest@example.org'
PERSONAL = (ADDRESS, 'Gast Person', 'Vereinsfahrt', 'Hat Fieber')
OFFICE = {'kind': 'contact', 'text': 'Office', 'url': None, 'access': 'public'}
OWN_CONTACT = {'kind': 'contact', 'text': f'Call {ADDRESS}', 'url': None, 'access': 'public'}


@dataclass
class Person:
    id: str
    version: int
    cookie: dict[str, str]
    future: str
    past: str
    seats: str


def _confirmation(browser: TestClient, user_id: str, **changes: object) -> dict:
    review = browser.get(ERASURE + user_id).json()
    matched = [item['key'] for item in review['contacts'] if item['matched']]
    return {
        'version': review['version'],
        'identity_verified': True,
        'contacts_reviewed': True,
        'remove_contacts': matched,
        **changes,
    }


def _erase(browser: TestClient, user_id: str) -> None:
    response = browser.post(ERASURE + user_id, json=_confirmation(browser, user_id))
    assert response.status_code == 204, response.text


def _mail_settings(browser: TestClient, bus: dict) -> None:
    organization = {'version': 1, 'sender': None, 'sender_name': '', 'managers': True, 'history_days': 90}
    addresses = ['Guest@example.org', 'office@example.org']
    path = '/api/v1/notifications'
    assert browser.put(f'{path}/settings', json={**organization, 'addresses': addresses}).status_code == 204
    override = {'managers': True, 'addresses': addresses}
    response = browser.put(f'{path}/resources/{bus["id"]}/settings', json={'version': 0, 'override': override})
    assert response.status_code == 204


@pytest.fixture
def person(browser: TestClient, requests_mock: Mocker, bus: dict, tmp_path: Path) -> Person:
    """A verified booker with a past and a future booking, published contact and extra mail address."""
    _prove(browser, requests_mock)
    cookie = _login(browser, requests_mock, 'guest', [])
    user_id = _user(browser, 'guest')['id']
    _grant(browser, bus, user_id, 'booker')
    fields = f'{FIELDS}/resource/{bus["id"]}'
    driver = _add(browser, fields, DRIVER)['id']
    seats = _add(browser, fields, {'kind': 'number', 'label': 'Plätze', 'personal': False})['id']
    bookings = []
    for start, end in (('10:00', '11:00'), ('12:00', '13:00')):
        body = {
            **_body(start_time=start, end_time=end),
            'purpose': 'Vereinsfahrt',
            'versions': {driver: 1, seats: 1},
            'values': {driver: 'Gast Person', seats: 9},
        }
        response = browser.post(_path(bus), headers=cookie, json=body)
        assert response.status_code == 201
        bookings.append(response.json()['id'])
    future, past = bookings
    sql(tmp_path, 'UPDATE booking_intervals SET start_utc=1,end_utc=3601 WHERE booking_id=?', past)
    publication = {'version': 1, 'visibility': 'private', 'owner_hours': 24, 'items': [OFFICE, OWN_CONTACT]}
    assert browser.put(_editor(bus), json=publication).status_code == 204
    _mail_settings(browser, bus)
    return Person(user_id, _user(browser, 'guest')['version'], cookie, future, past, seats)


def test__erasure__preview__lists_consequences_and_free_text(browser: TestClient, person: Person) -> None:
    response = browser.get(ERASURE + person.id)
    assert response.headers['cache-control'] == 'no-store'
    review = response.json()
    (own, office) = review.pop('contacts')
    assert (own['text'], own['matched'], office['text'], office['matched']) == (
        OWN_CONTACT['text'],
        True,
        'Office',
        False,
    )
    assert review == {
        'user_id': person.id,
        'label': ADDRESS,
        'version': person.version,
        'pending': False,
        'slots': [{'resource': 'Bus', 'start_utc': mock.ANY, 'end_utc': mock.ANY}],
        'bookings': 2,
        'invitations': 0,
        'grants': 1,
        'notifications': 0,
        'recipients': 2,
    }


def test__erasure__confirm__removes_the_person_and_frees_future_slots(
    browser: TestClient, bus: dict, person: Person, tmp_path: Path
) -> None:
    sql(
        tmp_path,
        """INSERT INTO mail_deliveries(id,event_id,kind,role,recipient,subject_id,booking_id) VALUES
        ('owner','e1','booking','owner',?1,?1,?2),('extra','e1','booking','extra','Guest@example.org',NULL,NULL),
        ('office','e1','booking','extra','office@example.org',NULL,NULL)""",
        person.id,
        person.past,
    )

    _erase(browser, person.id)

    remaining = dump(tmp_path)
    assert [value for value in (*PERSONAL, person.id, 'Guest@example.org') if value in remaining] == []
    assert browser.get('/api/v1/session', headers=person.cookie).json()['state'] == 'expired'
    assert [row['email'] for row in browser.get(USERS).json()] == [None]
    slots = 'SELECT booking_id,cancelled,owner_id,version FROM booking_intervals JOIN bookings USING(booking_id)'
    assert set(sql(tmp_path, slots)) == {(person.future, 1, None, 2), (person.past, 0, None, 1)}
    answers = 'SELECT field_id,value FROM booking_answers'
    assert sql(tmp_path, answers) == [(person.seats, '9'), (person.seats, '9')]
    # One nameless notice for the freed slot and no cancellation mail.
    ((admin,),) = sql(tmp_path, 'SELECT id FROM users')
    assert sql(tmp_path, 'SELECT kind,user_id,booking_id FROM mail_events') == [('erasure', admin, person.future)]
    assert sql(tmp_path, 'SELECT * FROM notification_outbox') == []
    assert sql(tmp_path, 'SELECT id FROM mail_deliveries') == [('office',)]
    assert sql(tmp_path, 'SELECT addresses FROM mail_settings') == [('["office@example.org"]',)]
    assert sql(tmp_path, 'SELECT addresses FROM resource_mail_settings') == [('["office@example.org"]',)]
    assert browser.get(_editor(bus)).json()['items'] == [OFFICE]

    (marker,) = markers(tmp_path)
    ledger = ledger_path(tmp_path).read_text()
    assert person.id in marker['change']['users']
    assert [value for value in (*PERSONAL, '"guest"') if value in ledger] == []
    (entry,) = browser.get('/api/v1/audit?category=privacy').json()['entries']
    assert (entry['action'], entry['entity'], entry['changes']) == ('privacy.erasure', None, [])
    history = browser.get(_path(bus) + '/history')
    assert [(item['owner'], item['purpose']) for item in history.json()['bookings']] == [(None, ''), (None, '')]
    assert browser.get('/api/v1/calendar').status_code == 200
    fields = browser.get(_path(bus)).json()['fields']
    free = {**_body(), 'versions': {item['id']: 1 for item in fields}, 'values': {fields[0]['id']: 'Neu'}}
    assert browser.post(_path(bus), json=free).status_code == 201
    repeat = {'version': 1, 'identity_verified': True, 'contacts_reviewed': True, 'remove_contacts': []}
    assert browser.post(ERASURE + person.id, json=repeat).status_code == 204
    assert browser.post(ERASURE + 'unknown', json=repeat).status_code == 404
    assert len(markers(tmp_path)) == 1


@pytest.mark.parametrize(
    ('changes', 'status'),
    [
        # the request was not verified
        ({'identity_verified': False}, 422),
        # published contacts were not reviewed
        ({'contacts_reviewed': False}, 422),
        # the account changed after the preview
        ({'version': 99}, 409),
        # a chosen contact changed after the preview
        ({'remove_contacts': ['gone']}, 409),
    ],
)
def test__erasure__confirm__rejects_without_effect(
    browser: TestClient, person: Person, tmp_path: Path, changes: dict, status: int
) -> None:
    confirmation = _confirmation(browser, person.id, **changes)
    assert browser.post(ERASURE + person.id, json=confirmation).status_code == status
    assert sql(tmp_path, 'SELECT count(*) FROM booking_intervals WHERE owner_id=?', person.id) == [(2,)]
    assert markers(tmp_path) == []


def test__erasure__confirm__requires_an_administrator_with_fresh_proof(
    browser: TestClient, person: Person, requests_mock: Mocker, tmp_path: Path
) -> None:
    confirmation = _confirmation(browser, person.id)
    assert browser.get(ERASURE + person.id, headers=person.cookie).status_code == 403
    assert browser.post(ERASURE + person.id, headers=person.cookie, json=confirmation).status_code == 403
    assert browser.get(ERASURE + 'unknown').status_code == 404
    # A new sign-in is not the fresh authentication that the erasure requires.
    sign_in(browser, requests_mock)
    assert browser.post(ERASURE + person.id, json=confirmation).json() == {'detail': 'proof'}
    assert markers(tmp_path) == []


def test__erasure__confirm__protects_the_last_administrator(
    browser: TestClient, bus: dict, requests_mock: Mocker, tmp_path: Path
) -> None:
    _prove(browser, requests_mock)
    ((admin,),) = sql(tmp_path, 'SELECT id FROM users')
    assert browser.get(ERASURE + admin).json() == {'detail': 'last_admin'}
    confirmation = {'version': 1, 'identity_verified': True, 'contacts_reviewed': True, 'remove_contacts': []}
    ((confirmation['version'],),) = sql(tmp_path, 'SELECT version FROM users')
    assert browser.post(ERASURE + admin, json=confirmation).json() == {'detail': 'last_admin'}

    _login(browser, requests_mock, 'boss', ['operators'])
    other = _user(browser, 'boss')['id']
    assert browser.post(_path(bus), json=_body()).status_code == 201
    _erase(browser, admin)

    assert browser.get('/api/v1/session').json()['state'] == 'expired'
    assert sql(tmp_path, 'SELECT id FROM users') == [(other,)]
    assert admin not in dump(tmp_path)
    assert sql(tmp_path, 'SELECT user_id FROM mail_events') == [(other,)]
    assert sql(tmp_path, "SELECT actor FROM user_audit WHERE action='privacy.erasure'") == [(None,)]
    assert sql(tmp_path, "SELECT DISTINCT subject FROM identity_audit WHERE subject='person-42'") == []


def test__erasure__confirm__scrubs_only_the_erased_managers_part(
    browser: TestClient, bus: dict, person: Person, requests_mock: Mocker, tmp_path: Path
) -> None:
    coach = _login(browser, requests_mock, 'coach', [])
    coach_id = _user(browser, 'coach')['id']
    _grant(browser, bus, coach_id, 'manager')
    managed = {**_body(start_time='14:00', end_time='15:00'), 'owner_id': person.id, 'reason': 'Hat Fieber'}
    managed['versions'] = {item['id']: 1 for item in browser.get(_path(bus) + '/history').json()['fields']}
    managed['values'] = dict(zip(managed['versions'], ('Gast Person', 2), strict=True))
    response = browser.post(f'{_path(bus)}/managed', headers=coach, json=managed)
    assert response.status_code == 201, response.text
    booking = response.json()['id']

    _erase(browser, coach_id)

    row = 'SELECT owner_id,actor_id,purpose FROM booking_intervals JOIN bookings USING(booking_id) WHERE booking_id=?'
    assert sql(tmp_path, row, booking) == [(person.id, None, 'Training')]
    events = 'SELECT actor_id,reason FROM booking_audit WHERE booking_id=?'
    assert sql(tmp_path, events, booking) == [(None, '')]
    assert coach_id not in dump(tmp_path)


def test__erasure__confirm__invalidates_invitations_and_keeps_inactive_group_history(
    browser: TestClient, bus: dict, requests_mock: Mocker, tmp_path: Path
) -> None:
    _prove(browser, requests_mock)
    state = _save(browser, kind='create', name='Team')
    group = state['groups'][0]['id']
    _save(browser, **ENABLE)
    _save(browser, kind='assign', user_id=state['users'][0]['id'], group_ids=[group], default_id=group)
    assert browser.post(_path(bus), json={**_body(), 'group_id': group}).status_code == 201
    sql(tmp_path, 'UPDATE booking_groups SET active=0')
    assert browser.post(USERS, json={'addresses': [ADDRESS], 'name': 'Gast Person', 'note': ''}).status_code == 204
    invited = _user(browser, 'guest')['id']
    review = browser.get(ERASURE + invited).json()
    assert (review['pending'], review['invitations'], review['slots']) == (True, 1, [])

    _erase(browser, invited)
    assert [value for value in (ADDRESS, 'Gast Person', invited) if value in dump(tmp_path)] == []

    _login(browser, requests_mock, 'boss', ['operators'])
    ((admin,),) = sql(tmp_path, "SELECT id FROM users WHERE subject='person-42'")
    _erase(browser, admin)
    assert sql(tmp_path, 'SELECT owner_id,group_id,cancelled FROM booking_intervals') == [(None, group, 1)]


def test__erasure__run_cleanup__reapplies_after_a_restore(
    browser: TestClient, person: Person, requests_mock: Mocker, tmp_path: Path
) -> None:
    database, backup = tmp_path / 'bus-booking.sqlite3', tmp_path / 'backup.sqlite3'
    _copy(database, backup)
    _erase(browser, person.id)
    _copy(backup, database)
    assert person.id in dump(tmp_path)

    run_cleanup(engine(tmp_path), tmp_path)

    restored = dump(tmp_path)
    assert [value for value in (*PERSONAL, person.id) if value in restored] == []
    assert sql(tmp_path, "SELECT count(*) FROM mail_events WHERE kind='erasure'") == [(1,)]
    run_cleanup(engine(tmp_path), tmp_path)
    assert dump(tmp_path) == restored
    # Signing in again afterwards creates a new account that later runs leave alone.
    _login(browser, requests_mock, 'guest', [])
    run_cleanup(engine(tmp_path), tmp_path)
    assert _user(browser, 'guest')['id'] != person.id


def test__erasure__run_cleanup__finds_the_person_under_another_account(
    browser: TestClient, person: Person, requests_mock: Mocker, tmp_path: Path
) -> None:
    _erase(browser, person.id)
    _login(browser, requests_mock, 'guest', [])
    assert browser.post(USERS, json={'addresses': ['x@example.org'], 'name': '', 'note': ''}).status_code == 204
    sql(tmp_path, "UPDATE users SET email=? WHERE email='x@example.org'", ADDRESS)
    sql(tmp_path, 'DELETE FROM privacy_markers')

    run_cleanup(engine(tmp_path), tmp_path)

    assert [row['email'] for row in browser.get(USERS).json()] == [None]
    assert ADDRESS not in dump(tmp_path)


def test__erasure__confirm__completes_after_an_interrupted_commit(
    browser: TestClient, person: Person, tmp_path: Path
) -> None:
    confirmation = _confirmation(browser, person.id)
    interruption = mock.patch.object(erasure, 'erasure_notice', side_effect=RuntimeError('power lost'))
    with interruption, pytest.raises(RuntimeError):
        browser.post(ERASURE + person.id, json=confirmation)
    assert sql(tmp_path, 'SELECT count(*) FROM booking_intervals WHERE owner_id=?', person.id) == [(2,)]
    assert len(markers(tmp_path)) == 1

    run_cleanup(engine(tmp_path), tmp_path)

    assert person.id not in dump(tmp_path)


def test__erasure__confirm__changes_nothing_if_the_ledger_cannot_be_written(
    browser: TestClient, person: Person, tmp_path: Path
) -> None:
    confirmation = _confirmation(browser, person.id)
    with mock.patch.object(Path, 'replace', side_effect=OSError('disk full')), pytest.raises(OSError):
        browser.post(ERASURE + person.id, json=confirmation)
    assert sql(tmp_path, 'SELECT count(*) FROM booking_intervals WHERE owner_id=?', person.id) == [(2,)]
    assert [path.name for path in (tmp_path / 'privacy').glob('tmp*')] == []
    assert markers(tmp_path) == []
    assert browser.get(POLICY, headers=person.cookie).status_code == 403
    assert browser.get('/api/v1/session', headers=person.cookie).json()['state'] == 'assigned'
