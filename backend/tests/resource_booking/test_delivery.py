"""Follow committed booking and access changes over HTTP into mail received by a real relay."""

import logging
import sqlite3
import threading

from contextlib import closing
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

import pytest
import sqlalchemy as sa

from fastapi.testclient import TestClient
from requests_mock import Mocker
from sqlalchemy.exc import OperationalError

from resource_booking import delivery
from resource_booking.delivery import delivery_worker, run_once
from resource_booking.notifications import erasure_notice
from tests.resource_booking.test_bookings import _body, _path
from tests.resource_booking.test_fields import DRIVER, FIELDS, _add
from tests.resource_booking.test_identity import ORIGIN, sign_in
from tests.resource_booking.test_lifecycle import _change, _find, _interval
from tests.resource_booking.test_mail import Relay, relay
from tests.resource_booking.test_permissions import ACTIVE, POLICY, USERS, _login, _prove, _user
from tests.resource_booking.test_publication import SETTINGS, _editor, _grant
from tests.resource_booking.test_resources import RESOURCES, create

__all__ = ['relay']

pytest_plugins = ['tests.resource_booking.test_identity']
ADMIN = 'admin@example.org'
COACH = 'coach@example.org'
GUEST = 'guest@example.org'
OFFICE = 'office@example.org'
SLOT = '10.06.2095 10:00 bis 11:00 Uhr (UTC)'


def _sql(tmp_path: Path, statement: str, *values: object) -> list[tuple]:
    with closing(sqlite3.connect(tmp_path / 'bus-booking.sqlite3')) as db, db:
        db.execute('PRAGMA foreign_keys=ON')
        return db.execute(statement, values).fetchall()


@pytest.fixture
def engine(tmp_path: Path) -> sa.Engine:
    return sa.create_engine(f'sqlite:///{tmp_path / "bus-booking.sqlite3"}', poolclass=sa.pool.NullPool)


@pytest.fixture
def world(browser: TestClient, requests_mock: Mocker, tmp_path: Path) -> dict:
    """An active bus with a Booker, a manager, a configured office address and a verified administrator."""
    browser.headers.update({'Origin': ORIGIN})
    sign_in(browser, requests_mock)
    bus = create(browser)
    assert browser.put(f'{RESOURCES}/{bus["id"]}', json=ACTIVE).status_code == 204
    guest = _login(browser, requests_mock, 'guest', [])
    coach = _login(browser, requests_mock, 'coach', [])
    ids = {name: _user(browser, name)['id'] for name in ('guest', 'coach')}
    _prove(browser, requests_mock)
    grant = _grant(browser, bus, ids['guest'], 'booker')
    coaching = _grant(browser, bus, ids['coach'], 'manager')
    _sql(tmp_path, 'UPDATE mail_settings SET addresses=?', f'["{OFFICE}"]')
    admin = next(user['id'] for user in browser.get(USERS).json() if user['id'] not in ids.values())
    _sql(tmp_path, 'UPDATE users SET email=? WHERE id=?', ADMIN, admin)
    return {
        'bus': bus,
        'path': _path(bus),
        'guest': guest,
        'coach': coach,
        'ids': {**ids, 'admin': admin},
        'grant': grant,
        'coaching': coaching,
    }


def _book(browser: TestClient, world: dict, **interval: object) -> str:
    response = browser.post(world['path'], headers=world['guest'], json=_body(**interval))
    assert response.status_code == 201
    return response.json()['id']


def _inbox(relay: Relay) -> dict[str, list[EmailMessage]]:
    """Take the received messages, grouped by recipient."""
    received: dict[str, list[EmailMessage]] = {}
    for message in relay.messages:
        received.setdefault(message['To'], []).append(message)
    relay.messages.clear()
    return received


def _text(message: EmailMessage) -> str:
    body = message.get_body(('plain',))
    assert body is not None
    return '\n'.join(body.get_content().splitlines())


def _calendar(message: EmailMessage) -> str:
    (attachment,) = message.iter_attachments()
    return attachment.get_content().replace('\r\n ', '')


def _states(tmp_path: Path) -> list[tuple]:
    return _sql(tmp_path, 'SELECT role,status,error,attempts FROM mail_deliveries ORDER BY rowid')


def test__delivery__booking_journey(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine, tmp_path: Path
) -> None:
    config = relay.config()
    path = world['path']
    booking = _book(browser, world)

    run_once(engine, config)

    mails = _inbox(relay)
    assert sorted(mails) == [COACH, GUEST, OFFICE]
    ((owner,), (manager,), (office,)) = mails[GUEST], mails[COACH], mails[OFFICE]
    assert owner['Subject'] == 'Buchung bestätigt: Bus'
    assert f'Deine Buchung ist bestätigt.\n\nRessource: Bus\nZeitraum: {SLOT}\nZweck: Training\n' in _text(owner)
    calendar = _calendar(owner)
    for line in (
        f'UID:{booking}@resource-booking',
        'SEQUENCE:1',
        'METHOD:PUBLISH',
        'DTSTART:20950610T100000Z',
        'DTEND:20950610T110000Z',
        'SUMMARY:Bus',
        f'ATTENDEE:mailto:{GUEST}',
    ):
        assert f'{line}\r\n' in calendar
    assert f'Es gibt eine neue Buchung.\n\nRessource: Bus\nZeitraum: {SLOT}\nZweck: Training\n' in _text(manager)
    assert list(manager.iter_attachments()) == []
    # a private resource tells additional recipients nothing but the event
    assert _text(office).startswith('Es gibt eine neue Buchung.\n\nRessource: Bus\n\nDiese Nachricht')
    assert list(office.iter_attachments()) == []
    assert _sql(tmp_path, 'SELECT count(*) FROM notification_outbox') == [(0,)]
    run_once(engine, config)
    assert relay.messages == []

    # a rejected write commits neither booking nor mail
    assert browser.post(path, headers=world['guest'], json=_body()).status_code == 409
    run_once(engine, config)
    assert relay.messages == []

    item = _find(browser, path, booking, world['guest'])
    change = _change(item, purpose='Match', interval=_interval('12:00', '13:00'))
    assert browser.put(f'{path}/{booking}', headers=world['guest'], json=change).status_code == 200
    run_once(engine, config)

    mails = _inbox(relay)
    (owner,) = mails[GUEST]
    assert owner['Subject'] == 'Buchung geändert: Bus'
    assert f'Bisheriger Zeitraum: {SLOT}\nGeändert: ' in _text(owner)
    assert 'Zeitraum: 10.06.2095 12:00 bis 13:00 Uhr (UTC)\n' in _text(owner)
    assert 'SEQUENCE:2\r\n' in _calendar(owner)
    assert f'UID:{booking}@resource-booking\r\n' in _calendar(owner)
    assert 'Zweck: Match\n' in _text(mails[COACH][0])

    assert browser.post(f'{path}/{booking}/cancel', json={'version': 2, 'reason': 'Hallensperre'}).status_code == 200
    run_once(engine, config)

    mails = _inbox(relay)
    (owner,) = mails[GUEST]
    assert owner['Subject'] == 'Buchung storniert: Bus'
    assert 'Begründung: Hallensperre\n' in _text(owner)
    for line in ('METHOD:CANCEL', 'STATUS:CANCELLED', 'SEQUENCE:3', f'UID:{booking}@resource-booking'):
        assert f'{line}\r\n' in _calendar(owner)
    assert 'Begründung: Hallensperre\n' in _text(mails[COACH][0])
    assert 'Hallensperre' not in _text(mails[OFFICE][0])


def test__delivery__published_occupancy_and_local_recipients(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine, tmp_path: Path
) -> None:
    bus = world['bus']
    assert browser.put(_editor(bus), json=SETTINGS).status_code == 204
    template = f'{FIELDS}/type/{bus["type_id"]}'
    public = _add(browser, template, {**DRIVER, 'kind': 'checkbox', 'label': 'Helfer', 'visibility': 'public'})
    approval = {'version': 1, 'approved': True}
    assert browser.put(f'{RESOURCES}/{bus["id"]}/field-approval/{public["id"]}', json=approval).status_code == 204
    _sql(tmp_path, 'UPDATE organization SET groups_enabled=1')
    _sql(tmp_path, "INSERT INTO booking_groups VALUES ('team','Turnen','turnen',1)")
    _sql(tmp_path, "INSERT INTO affiliations VALUES (?,'team',1)", world['ids']['guest'])
    _sql(
        tmp_path,
        'INSERT INTO resource_mail_settings(resource_id,managers,addresses) VALUES (?,0,?)',
        bus['id'],
        f'["{OFFICE}"]',
    )
    body = {**_body(), 'group_id': 'team', 'versions': {public['id']: 1}, 'values': {public['id']: True}}
    assert browser.post(world['path'], headers=world['guest'], json=body).status_code == 201

    run_once(engine, relay.config())

    mails = _inbox(relay)
    assert sorted(mails) == [GUEST, OFFICE]
    assert f'Zeitraum: {SLOT}\nNutzergruppe: Turnen\nZweck: Training\n' in _text(mails[GUEST][0])
    office = _text(mails[OFFICE][0])
    assert f'Zeitraum: {SLOT}\nNutzergruppe: Turnen\nHelfer: Ja\n' in office
    assert 'Training' not in office


def test__delivery__owner_changes_supersede_and_release(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine, tmp_path: Path
) -> None:
    path, ids = world['path'], world['ids']
    booking = _book(browser, world)
    item = _find(browser, path, booking, world['coach'])
    change = _change(item, owner_id=ids['coach'], interval=_interval('12:00', '13:00'), reason='Tausch')
    assert browser.put(f'{path}/{booking}', headers=world['coach'], json=change).status_code == 200

    run_once(engine, relay.config())

    mails = _inbox(relay)
    # the unsent confirmation is replaced; the former owner only releases what they held
    (former,) = mails[GUEST]
    assert former['Subject'] == 'Buchung storniert: Bus'
    assert f'Zeitraum: {SLOT}\n' in _text(former)
    assert 'Training' not in _text(former)
    assert 'Tausch' not in _text(former)
    assert 'DTSTART:20950610T100000Z\r\n' in _calendar(former)
    assert 'METHOD:CANCEL\r\n' in _calendar(former)
    # a manager who becomes owner gets the owner message, not a second manager copy
    assert [message['Subject'] for message in mails[COACH]] == ['Buchung bestätigt: Bus', 'Buchung geändert: Bus']
    assert 'METHOD:PUBLISH\r\n' in _calendar(mails[COACH][1])
    assert _sql(tmp_path, "SELECT status,error FROM mail_deliveries WHERE role='owner' AND status!='sent'") == [
        ('suppressed', 'superseded')
    ]


def test__delivery__ownerless_booking_has_no_owner_mail(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine
) -> None:
    body = {**_body(), 'owner_id': None}
    assert browser.post(f'{world["path"]}/managed', headers=world['coach'], json=body).status_code == 201

    run_once(engine, relay.config())

    assert sorted(_inbox(relay)) == [COACH, OFFICE]


def test__delivery__withholds_from_unauthorized_recipients(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine, tmp_path: Path
) -> None:
    ids = world['ids']
    _book(browser, world)
    _sql(tmp_path, 'DELETE FROM mail_events')
    config = relay.config()
    relay.replies['RCPT'] = '450 busy'
    run_once(engine, config)
    relay.replies.clear()

    def retry(statement: str, *values: object) -> list[tuple]:
        _sql(tmp_path, statement, *values)
        # only the booking mail is of interest, not the access notices these changes queue
        _sql(tmp_path, 'DELETE FROM mail_events')
        _sql(tmp_path, "UPDATE mail_deliveries SET status='pending',due=0")
        run_once(engine, config)
        return _sql(tmp_path, 'SELECT role,status,error FROM mail_deliveries ORDER BY role')

    # revoked access, outdated or unverified addresses and removed additional recipients
    _sql(tmp_path, "DELETE FROM grants WHERE role='booker'")
    _sql(tmp_path, "UPDATE mail_settings SET addresses='[]'")
    assert retry('UPDATE users SET email=NULL WHERE id=?', ids['coach']) == [
        ('extra', 'suppressed', 'removed'),
        ('manager', 'suppressed', 'unverified'),
        ('owner', 'suppressed', 'denied'),
    ]
    assert relay.messages == []
    _sql(tmp_path, "INSERT INTO grants VALUES (?,'booker',?,NULL)", world['bus']['id'], ids['guest'])
    _sql(tmp_path, "DELETE FROM grants WHERE role='manager'")
    _sql(tmp_path, 'UPDATE users SET email=? WHERE id=?', COACH, ids['coach'])
    assert retry('UPDATE users SET enabled=0 WHERE id=?', ids['guest']) == [
        ('extra', 'suppressed', 'removed'),
        ('manager', 'suppressed', 'denied'),
        ('owner', 'suppressed', 'denied'),
    ]
    assert retry('UPDATE users SET enabled=1,email=? WHERE id=?', 'new@example.org', ids['guest'])[2] == (
        'owner',
        'sent',
        None,
    )
    # the address is resolved at delivery, not when the event was queued
    assert list(_inbox(relay)) == ['new@example.org']


def test__delivery__retries_recovers_and_gives_up(
    browser: TestClient,
    world: dict,
    relay: Relay,
    engine: sa.Engine,
    *,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _sql(tmp_path, "UPDATE mail_settings SET addresses='[]',managers=0,sender='gone@example.org'")
    _book(browser, world)
    config = relay.config()
    relay.replies['DATA'] = '451 try later'
    with mock.patch.object(delivery, 'record_outbox') as mock_record_outbox:
        for attempt in range(1, 7):
            run_once(engine, config)
            # nothing is attempted again before the backoff has passed
            run_once(engine, config)
            expected = ('pending', attempt) if attempt < 6 else ('failed', 6)
            assert _sql(tmp_path, 'SELECT status,attempts FROM mail_deliveries') == [expected]
            _sql(tmp_path, 'UPDATE mail_deliveries SET due=0')
    assert mock_record_outbox.call_args_list == [mock.call('retried')] * 5 + [mock.call('failed')]
    assert GUEST not in caplog.text

    relay.replies['DATA'] = '554 refused'
    _sql(tmp_path, "UPDATE mail_deliveries SET status='pending',attempts=0")
    run_once(engine, config)
    assert _states(tmp_path) == [('owner', 'failed', 'rejected', 1)]

    # a worker that died mid-send leaves a lease that expires; the message keeps its identity
    relay.replies.clear()
    _sql(tmp_path, "UPDATE mail_deliveries SET status='sending',due=unixepoch()+60")
    run_once(engine, config)
    assert relay.messages == []
    _sql(tmp_path, 'UPDATE mail_deliveries SET due=0')
    with mock.patch.object(delivery, 'record_outbox') as mock_record_outbox:
        run_once(engine, config)
    mock_record_outbox.assert_called_once_with('delivered')
    ((key,),) = _sql(tmp_path, 'SELECT id FROM mail_deliveries')
    (message,) = relay.messages
    assert message['Message-ID'] == f'<{key}@example.org>'
    # a saved sender the operator no longer permits is never used
    assert message['From'] == 'bus@example.org'
    assert _states(tmp_path) == [('owner', 'sent', None, 2)]


def test__delivery__access_loss(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine, *, tmp_path: Path, requests_mock: Mocker
) -> None:
    ids = world['ids']
    config = relay.config()
    _sql(tmp_path, "UPDATE mail_settings SET addresses='[]'")
    _book(browser, world)
    run_once(engine, config)
    relay.messages.clear()
    assert browser.post(POLICY, json={'kind': 'group', 'name': 'Riders'}).status_code == 204
    group = browser.get(POLICY).json()['groups'][0]['id']
    _prove(browser, requests_mock)
    member = {'kind': 'member', 'group_id': group, 'user_id': ids['guest'], 'remove': False}
    group_grant = {**world['grant'], 'user_id': None, 'group_id': group}
    for addition in (member, group_grant):
        assert browser.post(POLICY, json=addition).status_code == 204

    def change(**policy: object) -> list[str]:
        assert browser.post(POLICY, json=policy).status_code == 204
        run_once(engine, config)
        _sql(tmp_path, 'UPDATE users SET email=? WHERE id=?', COACH, ids['coach'])
        return [_text(message) for message in _inbox(relay).get(COACH, [])]

    def lost(texts: list[str]) -> bool:
        return [text.splitlines()[0] for text in texts] == [
            'Eine Person hat den Buchungszugriff verloren. Diese Buchungen bleiben bestehen, bitte prüfe sie:'
        ] and f'Zeitraum: {SLOT}' in texts[0]

    # another grant path keeps the access, so nothing happened yet
    assert change(**{**world['grant'], 'remove': True}) == []
    assert lost(change(**{**member, 'remove': True}))
    assert change(**member) == []
    assert lost(change(**{**group_grant, 'remove': True}))
    assert change(**group_grant) == []

    mapping = {'kind': 'mapping', 'group_id': group, 'provider': 'riders', 'remove': False}
    assert browser.post(POLICY, json=mapping).status_code == 204
    _sql(tmp_path, "INSERT INTO mapped_members VALUES (?,?,'riders')", ids['guest'], group)
    assert change(**{**member, 'remove': True}) == []
    assert lost(change(**{**mapping, 'remove': True}))

    # access regained before delivery needs no action
    assert browser.post(POLICY, json=member).status_code == 204
    assert browser.post(POLICY, json={**member, 'remove': True}).status_code == 204
    assert browser.post(POLICY, json=member).status_code == 204
    run_once(engine, config)
    assert relay.messages == []
    assert _sql(tmp_path, "SELECT status,error FROM mail_deliveries WHERE kind='access' AND status!='sent'") == [
        ('suppressed', 'resolved')
    ]


def test__delivery__suspension_notices(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine, *, tmp_path: Path, requests_mock: Mocker
) -> None:
    _sql(tmp_path, "UPDATE mail_settings SET addresses='[]'")
    _book(browser, world)
    config = relay.config()
    run_once(engine, config)
    relay.messages.clear()
    user = _user(browser, 'guest')
    update = {key: user[key] for key in ('name', 'note', 'version')}
    assert browser.put(f'{USERS}/{user["id"]}', json={**update, 'enabled': False}).status_code == 204

    run_once(engine, config)

    mails = _inbox(relay)
    (notice,) = mails[GUEST]
    assert notice['Subject'] == 'Konto gesperrt'
    assert 'Bus' not in _text(notice)
    (loss,) = mails[COACH]
    assert loss['Subject'] == 'Buchungszugriff entzogen: Bus'

    _prove(browser, requests_mock)
    update['version'] = _user(browser, 'guest')['version']
    assert browser.put(f'{USERS}/{user["id"]}', json={**update, 'enabled': True}).status_code == 204
    run_once(engine, config)
    assert [message['Subject'] for message in _inbox(relay)[GUEST]] == ['Konto wieder freigegeben']


def test__delivery__erasure_reports_only_the_freed_slot(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine, tmp_path: Path
) -> None:
    ids = world['ids']
    booking = _book(browser, world)
    config = relay.config()
    relay.replies['RCPT'] = '450 busy'
    run_once(engine, config)
    relay.replies.clear()
    cancel = {'version': 1, 'reason': 'Datenlöschung'}
    assert browser.post(f'{world["path"]}/{booking}/cancel', json=cancel).status_code == 200

    with engine.begin() as db:
        erasure_notice(db, user_id=ids['guest'], administrator_id=ids['admin'], booking_ids=[booking])
    _sql(tmp_path, 'UPDATE mail_deliveries SET due=0')
    run_once(engine, config)

    ((address, (message,)),) = _inbox(relay).items()
    assert address == ADMIN
    assert message['Subject'] == 'Zeitraum wieder frei: Bus'
    assert f'Ressource: Bus\nZeitraum: {SLOT}\n' in _text(message)
    assert 'Training' not in _text(message)
    assert list(message.iter_attachments()) == []
    assert _states(tmp_path) == [('admin', 'sent', None, 1)]


def test__delivery__history_expires(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine, tmp_path: Path
) -> None:
    _book(browser, world)
    stop = threading.Event()
    stop.set()
    # a stopping worker queues committed events but sends nothing
    run_once(engine, relay.config(), stop)
    assert {status for _, status, _, _ in _states(tmp_path)} == {'pending'}
    _sql(tmp_path, 'UPDATE mail_deliveries SET created=unixepoch()-91*86400')
    run_once(engine, relay.config(), stop)
    assert _states(tmp_path) == []
    assert relay.messages == []


def test__delivery_worker__delivers_in_background(
    browser: TestClient, world: dict, relay: Relay, engine: sa.Engine
) -> None:
    _book(browser, world)
    done = threading.Event()
    with (
        mock.patch.object(delivery, 'record_outbox', side_effect=lambda _: len(relay.messages) == 3 and done.set()),
        delivery_worker(engine, relay.config(), interval=0.01),
    ):
        assert done.wait(10)
    assert sorted(_inbox(relay)) == [COACH, GUEST, OFFICE]


def test__delivery_worker__survives_storage_outages(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    broken = sa.create_engine(f'sqlite:///{tmp_path}/missing/database')
    failed = threading.Event()
    calls = []

    def fail(*_: object) -> None:
        calls.append(None)
        if len(calls) == 2:
            failed.set()
        raise OperationalError('SELECT 1', {}, OSError())

    with (
        mock.patch.object(delivery, 'run_once', side_effect=fail),
        caplog.at_level(logging.ERROR),
        Relay() as server,
        delivery_worker(broken, server.config(), interval=0.01),
    ):
        assert failed.wait(10)
    assert 'Notification delivery pass failed' in caplog.text


def test__delivery_worker__without_transport_does_nothing(engine: sa.Engine) -> None:
    before = threading.active_count()
    with delivery_worker(engine, None):
        assert threading.active_count() == before
