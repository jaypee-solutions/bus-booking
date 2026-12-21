"""Exercise the TSV deployment tooling with strictly synthetic inputs."""

import csv
import json
import os
import sqlite3

from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa

from fastapi.testclient import TestClient

from resource_booking.application import Settings, create_app
from resource_booking.maintenance import offline
from resource_booking.users import bind
from scripts import tsv

ISSUER = 'https://id.example.test'
COLUMNS = ('id', 'von', 'bis', 'gebucht_von', 'fahrer', 'abteilung', 'hinweis', 'angelegt_am', 'benutzer_id')
MAPPING = {
    'groups': {'Fussball': 'Fußball', 'Turnabteilung': 'Turnen'},
    'users': {
        '11': {'email': ' Alex@Example.Org ', 'approved': True},
        '12': {'email': 'robin@example.org', 'approved': False},
    },
}


def _row(key: int, start: str, end: str, **changes: str) -> dict[str, str]:
    return {
        'id': str(key),
        'von': start,
        'bis': end,
        'gebucht_von': 'Alex Example',
        'fahrer': 'Kim Driver',
        'abteilung': 'Fussball',
        'hinweis': 'Away game<br />\r\nbring balls',
        'angelegt_am': '2026-09-01 10:00:00',
        'benutzer_id': '11',
    } | changes


ROWS = [
    _row(101, '2095-06-10 10:00:00', '2095-06-10 12:00:00'),
    # end 23:59 is the legacy open end
    _row(102, '2095-06-11 10:00:00', '2095-06-11 23:59:00', abteilung='Turnabteilung', benutzer_id='12'),
    # missing times were stored as the whole day
    _row(103, '2095-06-12 00:00:00', '2095-06-13 23:59:00', benutzer_id='13', fahrer='', hinweis=''),
]


def _berlin(value: str) -> int:
    return int(datetime.fromisoformat(value).replace(tzinfo=ZoneInfo('Europe/Berlin')).timestamp())


def _private(path: Path, content: str) -> Path:
    path.write_text(content, encoding='utf-8')
    path.chmod(0o600)
    return path


def _extract(directory: Path, rows: list[dict[str, str]], columns: tuple[str, ...] = COLUMNS) -> Path:
    path = directory / 'extract.csv'
    with path.open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, columns, delimiter=';', extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    path.chmod(0o600)
    return path


class Deployment:
    """A data volume with its protected inputs and the command line around them."""

    def __init__(self, root: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.data = root / 'data'
        self.inputs = root / 'inputs'
        self.data.mkdir()
        self.inputs.mkdir()
        self.capsys = capsys

    def run(self, *argv: str) -> tuple[int, dict]:
        code = tsv.main([*argv, '--data-dir', str(self.data)])
        output = self.capsys.readouterr().out
        return code, json.loads(output) if output else {}

    def init(self, *argv: str) -> None:
        assert self.run('init', *argv) == (0, {'initialized': True})

    def legacy(
        self,
        command: str,
        *argv: str,
        rows: list[dict[str, str]] = ROWS,
        mapping: dict = MAPPING,
        expected: int | None = None,
    ) -> tuple[int, dict]:
        extract = _extract(self.inputs, rows)
        reviewed = _private(self.inputs / 'mapping.json', json.dumps(mapping))
        return self.run(
            command,
            '--extract',
            str(extract),
            '--mapping',
            str(reviewed),
            '--expect',
            str(len(rows) if expected is None else expected),
            *argv,
        )

    def query(self, statement: str, *values: object) -> list[tuple]:
        with closing(sqlite3.connect(self.data / 'bus-booking.sqlite3')) as db, db:
            return db.execute(statement, values).fetchall()

    def sign_in(self, subject: str, email: str, *, action: str = 'login.assigned') -> str:
        """Record what a real sign-in leaves behind: the bound account and its audit entry."""
        engine = sa.create_engine(f'sqlite:///{self.data / "bus-booking.sqlite3"}')
        with engine.begin() as db:
            expiry = db.exec_driver_sql('SELECT unixepoch()+300').scalar_one() if action == 'login.admin' else 0
            user_id = bind(db, ISSUER, subject, email, expiry)
            db.exec_driver_sql(
                'INSERT INTO identity_audit(action,issuer,subject) VALUES (?,?,?)', (action, ISSUER, subject)
            )
        engine.dispose()
        assert user_id is not None
        return user_id


@pytest.fixture
def deployment(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Deployment:
    return Deployment(tmp_path, capsys)


@pytest.fixture
def ready(deployment: Deployment) -> Deployment:
    deployment.init()
    return deployment


def test__tsv__init__seeds_launch_configuration(deployment: Deployment) -> None:
    deployment.init()

    assert deployment.query('SELECT language,timezone,groups_enabled FROM organization') == [
        ('de-DE', 'Europe/Berlin', 1)
    ]
    assert deployment.query('SELECT slug,name,state,visibility,allow_public_fields FROM resources') == [
        ('sportbus', 'Sportbus', 'active', 'occupancy', 0)
    ]
    assert sorted(name for (name,) in deployment.query('SELECT name FROM booking_groups')) == sorted(tsv.GROUPS)
    ((definition, from_user),) = deployment.query(
        'SELECT v.definition,f.default_from_user FROM booking_fields f JOIN field_versions v ON v.field_id=f.id'
    )
    assert from_user == 1
    assert {key: json.loads(definition)[key] for key in ('label', 'required', 'personal', 'visibility')} == {
        'label': 'Fahrer',
        'required': True,
        'personal': True,
        'visibility': 'restricted',
    }
    assert deployment.query('SELECT count(*) FROM users') == [(0,)]
    assert deployment.query('SELECT count(*) FROM booking_intervals') == [(0,)]


def test__tsv__init__keeps_administrator_edits(ready: Deployment) -> None:
    ready.query("UPDATE booking_groups SET name='Kicker',name_key='kicker',active=0 WHERE name='Fußball'")
    ready.query("UPDATE resources SET visibility='private',state='inactive'")

    assert ready.run('init') == (0, {'initialized': False})

    assert ready.query("SELECT active FROM booking_groups WHERE name='Kicker'") == [(0,)]
    assert ready.query('SELECT count(*) FROM booking_groups') == [(len(tsv.GROUPS),)]
    assert ready.query('SELECT state,visibility FROM resources') == [('inactive', 'private')]


def test__tsv__init__reuses_existing_type_and_group(deployment: Deployment) -> None:
    deployment.init()
    for table in ('tsv_deployment', 'field_versions', 'booking_fields', 'resources', 'resource_urls'):
        deployment.query(f'DELETE FROM {table}')

    deployment.init()

    assert deployment.query('SELECT count(*) FROM resource_types') == [(1,)]
    assert deployment.query('SELECT count(*) FROM booking_groups') == [(len(tsv.GROUPS),)]


def test__tsv__init__refuses_taken_url(deployment: Deployment, capsys: pytest.CaptureFixture[str]) -> None:
    deployment.init()
    deployment.query('DELETE FROM tsv_deployment')

    assert deployment.run('init') == (2, {})


def test__tsv__init__publishes_approved_information(deployment: Deployment) -> None:
    items = [{'kind': 'contact', 'access': 'public', 'text': 'Key holder: Sam Sample', 'url': None}]
    information = _private(deployment.inputs / 'information.json', json.dumps(items))

    deployment.init('--information', str(information))

    ((stored,),) = deployment.query('SELECT information FROM resources')
    assert json.loads(stored) == items


@pytest.mark.parametrize(
    'content',
    [
        # launch information must stay visible without a sign-in
        json.dumps([{'kind': 'contact', 'access': 'authorized', 'text': 'Sam Sample', 'url': None}]),
        json.dumps([{'kind': 'contact', 'access': 'public', 'text': '', 'url': None}]),
    ],
)
def test__tsv__init__rejects_unapproved_information(deployment: Deployment, content: str) -> None:
    information = _private(deployment.inputs / 'information.json', content)

    assert deployment.run('init', '--information', str(information)) == (2, {})
    assert not (deployment.data / 'bus-booking.sqlite3').exists()


def test__tsv__main__refuses_while_service_holds_the_lock(deployment: Deployment) -> None:
    with offline(deployment.data):
        assert deployment.run('init') == (2, {})

    assert not (deployment.data / 'bus-booking.sqlite3').exists()


def test__tsv__main__requires_data_directory(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as error:
        tsv.main(['init', '--data-dir', str(tmp_path / 'missing')])

    assert error.value.code == 2


@pytest.mark.parametrize(
    'problem',
    ['shared', 'checkout', 'missing'],
)
def test__tsv__import__protects_inputs(ready: Deployment, capsys: pytest.CaptureFixture[str], problem: str) -> None:
    extract = _extract(ready.inputs, ROWS)
    mapping = _private(ready.inputs / 'mapping.json', json.dumps(MAPPING))
    if problem == 'shared':
        extract.chmod(0o640)
    elif problem == 'checkout':
        (ready.inputs / '.git').mkdir()
    else:
        os.remove(extract)

    assert ready.run('import', '--extract', str(extract), '--mapping', str(mapping)) == (2, {})
    assert ready.query('SELECT count(*) FROM booking_intervals') == [(0,)]


@pytest.mark.parametrize(
    ('rows', 'columns', 'mapping'),
    [
        # a column is missing
        (ROWS, COLUMNS[1:], json.dumps(MAPPING)),
        # a value of the wrong type
        ([_row(0, '', '', benutzer_id='Alex Example')], COLUMNS, json.dumps(MAPPING)),
        # an address that is none
        (ROWS, COLUMNS, json.dumps(MAPPING | {'users': {'11': {'email': 'Alex Example', 'approved': True}}})),
        # half an interval
        (ROWS, COLUMNS, json.dumps(MAPPING | {'resolutions': {'101': {'start': '2095-06-10T10:00:00Z'}}})),
    ],
)
def test__tsv__import__rejects_invalid_inputs_without_quoting_them(
    ready: Deployment,
    capsys: pytest.CaptureFixture[str],
    rows: list[dict[str, str]],
    columns: tuple[str, ...],
    mapping: str,
) -> None:
    extract = _extract(ready.inputs, rows, columns)
    reviewed = _private(ready.inputs / 'mapping.json', mapping)

    assert (
        tsv.main(['import', '--data-dir', str(ready.data), '--extract', str(extract), '--mapping', str(reviewed)]) == 2
    )

    output = capsys.readouterr()
    assert output.out == ''
    assert 'Alex' not in output.err


def test__tsv__import__rejects_unreadable_extract(ready: Deployment) -> None:
    extract = ready.inputs / 'extract.csv'
    extract.write_bytes(b'\xff\xfe\x00')
    extract.chmod(0o600)
    mapping = _private(ready.inputs / 'mapping.json', json.dumps(MAPPING))

    assert ready.run('import', '--extract', str(extract), '--mapping', str(mapping)) == (2, {})


def test__tsv__import__requires_initialized_database(
    deployment: Deployment, capsys: pytest.CaptureFixture[str]
) -> None:
    assert deployment.legacy('import') == (2, {})

    deployment.query('CREATE TABLE unrelated (id)')

    assert deployment.legacy('review') == (2, {})


def test__tsv__reconcile__fixed_baseline(ready: Deployment) -> None:
    rows = [_row(i, f'2095-06-{i:02} 09:00:00', f'2095-06-{i:02} 10:00:00') for i in range(1, 21)]
    rows.extend(_row(i + 20, f'2095-07-{i:02} 09:00:00', f'2095-07-{i:02} 10:00:00') for i in range(1, 21))
    mapping = MAPPING | {
        'users': {str(i): {'email': f'candidate{i}@example.org', 'approved': False} for i in range(1, 15)}
    }
    assert set(ready.legacy('review', rows=rows, mapping=mapping)[1]['owners']) == set(mapping['users'])
    assert ready.legacy('import', rows=rows, mapping=mapping)[1]['created'] == list(range(1, 41))
    assert ready.legacy('import', rows=rows, mapping=mapping)[1]['created'] == []
    code, report = ready.legacy('reconcile', rows=rows, mapping=mapping)
    assert (code, report['matched'], report['unassigned']) == (0, 40, list(range(1, 41)))
    assert ready.query('SELECT id FROM users') == []


def test__tsv__import__converts_intervals_and_stays_idempotent(ready: Deployment) -> None:
    report = {
        'records': 3,
        'created': [101, 102, 103],
        'blockers': [],
        'missing_driver': [103],
        'missing_purpose': [103],
    }
    assert ready.legacy('import') == (0, report)
    assert ready.legacy('import') == (0, report | {'created': [], 'missing_driver': [], 'missing_purpose': []})

    assert ready.query(
        """SELECT b.booking_id,b.start_utc,b.end_utc,b.owner_id,d.kind,d.purpose,g.name,a.value
        FROM booking_intervals b JOIN bookings d USING(booking_id) JOIN booking_groups g ON g.id=b.group_id
        LEFT JOIN booking_answers a USING(booking_id) ORDER BY b.start_utc"""
    ) == [
        (
            tsv.booking_id(101),
            _berlin('2095-06-10 10:00'),
            _berlin('2095-06-10 12:00'),
            None,
            'timed',
            'Away game\nbring balls',
            'Fußball',
            '"Kim Driver"',
        ),
        (
            tsv.booking_id(102),
            _berlin('2095-06-11 10:00'),
            _berlin('2095-06-12 00:00'),
            None,
            'open',
            'Away game\nbring balls',
            'Turnen',
            '"Kim Driver"',
        ),
        (
            tsv.booking_id(103),
            _berlin('2095-06-12 00:00'),
            _berlin('2095-06-14 00:00'),
            None,
            'all_day',
            '',
            'Fußball',
            None,
        ),
    ]
    # importing informs nobody
    assert ready.query('SELECT count(*) FROM notification_outbox') == [(0,)]


def test__tsv__import__keeps_no_mapping_data(ready: Deployment) -> None:
    assert ready.legacy('import')[0] == 0

    with closing(sqlite3.connect(ready.data / 'bus-booking.sqlite3')) as db:
        dump = '\n'.join(db.iterdump())

    for personal in ('example.org', 'Alex Example', 'Turnabteilung'):
        assert personal not in dump.casefold() and personal not in dump


def test__tsv__import__publishes_only_time_and_group(ready: Deployment) -> None:
    assert ready.legacy('import')[0] == 0

    with TestClient(create_app(Settings(data_dir=ready.data)), base_url='https://testserver') as visitor:
        response = visitor.get('/api/v1/discovery/sportbus')

    assert response.json()['occupancy'][0] == {
        'answers': [],
        'kind': 'timed',
        'start_utc': _berlin('2095-06-10 10:00'),
        'end_utc': _berlin('2095-06-10 12:00'),
        'group': 'Fußball',
    }
    assert 'Kim' not in response.text and 'Away' not in response.text


@pytest.mark.parametrize(
    ('change', 'blocker'),
    [
        # spellings are normalized through the approved mapping only
        ({'abteilung': 'Fußball'}, {'id': 101, 'problem': 'unknown_group', 'detail': 'Fußball'}),
        # the spring forward night has no 02:30
        (
            {'von': '2095-03-27 02:30:00', 'bis': '2095-03-27 04:00:00'},
            {'id': 101, 'problem': 'invalid_time', 'detail': 'start_time:nonexistent'},
        ),
        # the fall back night has two 02:30
        (
            {'von': '2095-10-30 01:00:00', 'bis': '2095-10-30 02:30:00'},
            {'id': 101, 'problem': 'invalid_time', 'detail': 'end_time:ambiguous'},
        ),
        ({'von': '2095-06-10 14:00:00'}, {'id': 101, 'problem': 'invalid_time', 'detail': 'end_time:order'}),
        ({'von': 'soon'}, {'id': 101, 'problem': 'invalid_time', 'detail': 'format'}),
        ({'hinweis': 'x' * 2001}, {'id': 101, 'problem': 'invalid_purpose', 'detail': None}),
        ({'fahrer': 'x' * 10001}, {'id': 101, 'problem': 'invalid_driver', 'detail': None}),
    ],
)
def test__tsv__import__blocks_unresolved_records(ready: Deployment, change: dict[str, str], blocker: dict) -> None:
    code, report = ready.legacy('import', rows=[ROWS[0] | change, ROWS[1]])

    assert (code, report['created'], report['blockers']) == (1, [], [blocker])
    assert ready.query('SELECT count(*) FROM booking_intervals') == [(0,)]


def test__tsv__import__blocks_overlaps_and_wrong_record_count(ready: Deployment) -> None:
    rows = [ROWS[0], _row(104, '2095-06-10 11:00:00', '2095-06-10 13:00:00'), ROWS[0]]

    code, report = ready.legacy('import', rows=rows, expected=40)

    assert (code, report['created']) == (1, [])
    assert report['blockers'][:2] == [
        {'id': 101, 'problem': 'duplicate_id', 'detail': None},
        {'id': None, 'problem': 'record_count', 'detail': '3 instead of 40'},
    ]
    assert {'id': 101, 'problem': 'overlap', 'detail': '104'} in report['blockers']


def test__tsv__import__blocks_overlap_with_stored_reservation(ready: Deployment) -> None:
    assert ready.legacy('import')[0] == 0

    code, report = ready.legacy('import', rows=[*ROWS, _row(104, '2095-06-10 11:00:00', '2095-06-10 13:00:00')])

    assert (code, report['blockers']) == (1, [{'id': 104, 'problem': 'overlap', 'detail': '101'}])


@pytest.mark.parametrize(
    ('statement', 'blocker'),
    [
        ("UPDATE resources SET state='inactive'", {'id': None, 'problem': 'resource_unavailable', 'detail': None}),
        ('UPDATE organization SET groups_enabled=0', {'id': None, 'problem': 'groups_disabled', 'detail': None}),
        (
            "UPDATE booking_groups SET active=0 WHERE name='Turnen'",
            {'id': 102, 'problem': 'unknown_group', 'detail': 'inactive'},
        ),
        ('UPDATE booking_fields SET label_key=NULL', {'id': 101, 'problem': 'invalid_driver', 'detail': None}),
    ],
)
def test__tsv__import__respects_administrator_edits(ready: Deployment, statement: str, blocker: dict) -> None:
    ready.query(statement)

    code, report = ready.legacy('import')

    assert code == 1
    assert blocker in report['blockers']
    assert ready.query('SELECT count(*) FROM booking_intervals') == [(0,)]


def test__tsv__import__applies_resolutions(ready: Deployment) -> None:
    rows = [ROWS[0] | {'von': 'broken', 'fahrer': ''}, ROWS[1]]
    mapping = MAPPING | {
        'resolutions': {
            '101': {
                'start': '2095-10-30T02:30:00+02:00',
                'end': '2095-10-30T02:30:00+01:00',
                'driver': 'Sam Sample',
                'purpose': 'Night shift',
            },
            '102': {'cancelled': 'Removed during the booking freeze'},
        }
    }

    assert ready.legacy('import', rows=rows, mapping=mapping)[0] == 0

    assert ready.query(
        """SELECT b.end_utc-b.start_utc,b.cancelled,d.purpose,d.cancel_reason,a.value,e.action
        FROM booking_intervals b JOIN bookings d USING(booking_id) JOIN booking_answers a USING(booking_id)
        JOIN booking_audit e USING(booking_id) ORDER BY b.cancelled"""
    ) == [
        (3600, 0, 'Night shift', '', '"Sam Sample"', 'created'),
        (
            _berlin('2095-06-12 00:00') - _berlin('2095-06-11 10:00'),
            1,
            'Away game\nbring balls',
            'Removed during the booking freeze',
            '"Kim Driver"',
            'cancelled',
        ),
    ]
    assert ready.legacy('reconcile', rows=rows, mapping=mapping)[0] == 0


def test__tsv__review__reports_identity_states_without_writing(ready: Deployment) -> None:
    users = {
        str(key): {'email': f'{name}@example.org', 'approved': True}
        for key, name in (
            (11, 'alex'),
            (13, 'invited'),
            (14, 'absent'),
            (15, 'twice'),
            (16, 'suspended'),
        )
    }
    mapping = MAPPING | {'users': MAPPING['users'] | users}
    alex = ready.sign_in('alex', 'alex@example.org')
    ready.sign_in('first', 'twice@example.org')
    ready.sign_in('second', 'twice@example.org')
    ready.sign_in('suspended', 'suspended@example.org')
    ready.query("UPDATE users SET enabled=0 WHERE subject='suspended'")
    ready.query("INSERT INTO users(id,email) VALUES ('pending','invited@example.org')")
    rows = [*ROWS, _row(104, '2095-07-01 10:00:00', '2095-07-01 11:00:00', benutzer_id='99')]

    code, report = ready.legacy('review', rows=rows, mapping=mapping)

    assert code == 0
    assert report['pending'] == [101, 102, 103, 104]
    assert report['owners'] == {
        '11': {'state': 'bound', 'user_id': alex, 'unassigned': [101]},
        '12': {'state': 'rejected', 'unassigned': [102]},
        '13': {'state': 'invited', 'unassigned': [103]},
        '14': {'state': 'not_invited', 'unassigned': []},
        '15': {'state': 'ambiguous', 'unassigned': []},
        '16': {'state': 'suspended', 'unassigned': []},
        '99': {'state': 'no_mapping', 'unassigned': [104]},
    }
    assert ready.query('SELECT count(*) FROM booking_intervals') == [(0,)]


@pytest.fixture
def imported(ready: Deployment) -> dict:
    """Imported bookings, a signed-in admin and the invited person after claiming their invitation."""
    assert ready.legacy('import')[0] == 0
    admin = ready.sign_in('admin', 'admin@example.org', action='login.admin')
    alex = ready.sign_in('alex', 'alex@example.org')
    return {'deployment': ready, 'admin': admin, 'alex': alex}


def _assign(state: dict, *, legacy_user: int = 11, user: str | None = None, actor: str | None = None) -> tuple:
    return state['deployment'].legacy(
        'assign',
        '--legacy-user',
        str(legacy_user),
        '--user',
        user or state['alex'],
        '--actor',
        actor or state['admin'],
    )


def _eligible(state: dict, *, groups: tuple[str, ...] = ('Fußball',)) -> None:
    deployment = state['deployment']
    deployment.query(
        "INSERT INTO grants VALUES (?,'booker',?,NULL)",
        tsv.RESOURCE_ID,
        state['alex'],
    )
    for name in groups:
        deployment.query('INSERT INTO affiliations SELECT ?,id,0 FROM booking_groups WHERE name=?', state['alex'], name)


def test__tsv__assign__transfers_ownership_with_audit_once(imported: dict) -> None:
    deployment, admin, alex = imported['deployment'], imported['admin'], imported['alex']
    _eligible(imported)
    # claiming the invitation alone never transfers a booking
    assert deployment.query('SELECT count(*) FROM booking_intervals WHERE owner_id IS NOT NULL') == [(0,)]

    assert _assign(imported) == (0, {'assigned': [101], 'blockers': []})
    assert _assign(imported) == (0, {'assigned': [], 'blockers': []})

    assert deployment.query(
        'SELECT booking_id,owner_id FROM booking_intervals WHERE owner_id IS NOT NULL ORDER BY start_utc'
    ) == [(tsv.booking_id(101), alex)]
    assert deployment.query(
        """SELECT a.actor_id,a.owner_id,a.version,a.reason,a.changes FROM booking_audit a
            JOIN notification_outbox USING(event_id)"""
    ) == [(admin, alex, 2, 'legacy ownership review', '{"owner": true}')]
    code, report = deployment.legacy('reconcile')
    assert (code, report['unassigned']) == (0, [102, 103])


def test__tsv__assign__lets_an_admin_take_their_own_bookings(imported: dict) -> None:
    deployment = imported['deployment']
    deployment.query('UPDATE organization SET groups_enabled=0')
    mapping = MAPPING | {'users': {'11': {'email': 'admin@example.org', 'approved': True}}}

    code, report = deployment.legacy(
        'assign', '--legacy-user', '11', '--user', imported['admin'], '--actor', imported['admin'], mapping=mapping
    )

    assert (code, report['assigned']) == (0, [101])


def test__tsv__assign__requires_affiliation_for_every_booking(imported: dict) -> None:
    _eligible(imported, groups=())

    assert _assign(imported) == (
        1,
        {
            'assigned': [],
            'blockers': [
                {'id': 101, 'problem': 'affiliation', 'detail': 'Fußball'},
            ],
        },
    )
    assert imported['deployment'].query('SELECT count(*) FROM booking_intervals WHERE owner_id IS NOT NULL') == [(0,)]


@pytest.mark.parametrize('actor_action', ['login.assigned', 'reauthenticate.denied'])
def test__tsv__assign__requires_signed_in_admin(imported: dict, actor_action: str) -> None:
    _eligible(imported)
    imported['deployment'].sign_in('admin', 'admin@example.org', action=actor_action)

    assert _assign(imported) == (2, {})


@pytest.mark.parametrize(
    'legacy_user',
    [
        # the candidate address was rejected
        12,
        # nobody reviewed this legacy user
        13,
    ],
)
def test__tsv__assign__requires_approved_candidate(imported: dict, legacy_user: int) -> None:
    _eligible(imported)

    assert _assign(imported, legacy_user=legacy_user) == (2, {})


def test__tsv__assign__refuses_ambiguous_verified_addresses(imported: dict) -> None:
    _eligible(imported)
    imported['deployment'].sign_in('second', 'alex@example.org')
    assert _assign(imported) == (2, {})


def test__tsv__assign__requires_identity_matching_the_mapping(imported: dict) -> None:
    _eligible(imported)

    assert _assign(imported, user=imported['admin']) == (2, {})


def test__tsv__assign__requires_resource_access(imported: dict) -> None:
    assert _assign(imported) == (2, {})


def test__tsv__reconcile__reports_differences(ready: Deployment) -> None:
    rows = [*ROWS, _row(104, '2095-07-01 10:00:00', '2095-07-01 11:00:00')]
    assert ready.legacy('import')[0] == 0
    ready.query('UPDATE booking_intervals SET start_utc=start_utc+60 WHERE booking_id=?', tsv.booking_id(101))
    ready.query('UPDATE booking_answers SET value=\'"Other"\' WHERE booking_id=?', tsv.booking_id(102))
    # a manual entry that collides with an imported one
    ready.query(
        """INSERT INTO booking_intervals(booking_id,resource_id,group_id,start_utc,end_utc)
        SELECT 'manual',resource_id,group_id,start_utc,end_utc FROM booking_intervals WHERE booking_id=?""",
        tsv.booking_id(103),
    )
    rows.append(_row(105, 'broken', 'broken'))

    code, report = ready.legacy('reconcile', rows=rows)

    assert code == 1
    assert report == {
        'records': 5,
        'matched': 1,
        'missing': [104],
        'differences': {'101': ['interval'], '102': ['driver']},
        'unresolved': [{'id': 105, 'problem': 'invalid_time', 'detail': 'format'}],
        'overlaps': [[103, 'manual']] if tsv.booking_id(103) < 'manual' else [['manual', 103]],
        'other_bookings': ['manual'],
        'unassigned': [101, 102, 103],
    }


def test__tsv__import__keeps_renamed_group(ready: Deployment) -> None:
    ready.query("UPDATE booking_groups SET name='Kicker',name_key='kicker' WHERE name='Fußball'")

    assert ready.legacy('import')[0] == 0

    assert ready.query(
        'SELECT DISTINCT g.name FROM booking_intervals b JOIN booking_groups g ON g.id=b.group_id ORDER BY g.name'
    ) == [('Kicker',), ('Turnen',)]
