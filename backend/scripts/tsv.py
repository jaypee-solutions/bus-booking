"""TSV Blaichach deployment tooling: initialization and the one-off legacy Sportbus migration.

Deployment only: this file is not part of the installed distribution. The extract and the reviewed
mapping stay outside the repository and are never copied into the database. Legacy rows are
identified by IDs derived from their stable legacy booking ID, and reports name only such IDs.
"""

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
import unicodedata

from collections import Counter
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, Self, cast
from uuid import NAMESPACE_URL, uuid4, uuid5

import sqlalchemy as sa

from email_validator import validate_email
from fastapi import HTTPException
from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from resource_booking.bookings import record_event
from resource_booking.fields import FieldInput
from resource_booking.intervals import LocalInterval
from resource_booking.maintenance import offline
from resource_booking.publication import InformationItem
from resource_booking.users import Actor, migrate

GROUPS = (
    'Fußball',
    'Schule',
    'Jugendhaus',
    'Turnen',
    'Gemeinde',
    'Ski/Kanu',
    'Tennis',
    'Tischtennis',
    'TSV',
    'Vorstandschaft',
)
ZONE = 'Europe/Berlin'
# The fixed baseline of the 2026-10-23 extract.
BASELINE = 40
_NAMESPACE = uuid5(NAMESPACE_URL, 'https://bus.tsv-blaichach.de/legacy')
_COLUMNS = {'id', 'von', 'bis', 'gebucht_von', 'fahrer', 'abteilung', 'hinweis', 'angelegt_am', 'benutzer_id'}
_INFORMATION = TypeAdapter(list[InformationItem])

type Kind = Literal['timed', 'open', 'all_day']


class Refused(Exception):
    """The command cannot run; the message never quotes input values."""


def _stable(kind: str, key: object) -> str:
    return str(uuid5(_NAMESPACE, f'{kind}:{key}'))


RESOURCE_ID = _stable('resource', 'sportbus')
DRIVER_ID = _stable('field', 'driver')


def booking_id(legacy_id: int) -> str:
    return _stable('booking', legacy_id)


def _name_key(name: str) -> str:
    return ' '.join(unicodedata.normalize('NFKC', name).casefold().split())


def _address(value: str) -> str:
    return validate_email(value.strip().lower(), check_deliverability=False).normalized


class Record(BaseModel):
    """The columns of the legacy extract that the migration uses."""

    id: int = Field(ge=1)
    von: str
    bis: str
    fahrer: str
    abteilung: str
    hinweis: str
    benutzer_id: int


class Candidate(BaseModel):
    """The reviewed address of one legacy user. Approval allows an invitation and ownership, no access."""

    model_config = ConfigDict(extra='forbid')
    email: Annotated[str, AfterValidator(_address)]
    approved: bool


class Resolution(BaseModel):
    """An explicit operator decision for one legacy booking."""

    model_config = ConfigDict(extra='forbid')
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    kind: Kind = 'timed'
    driver: str | None = None
    purpose: str | None = None
    cancelled: str | None = Field(default=None, min_length=1, max_length=2000)

    @model_validator(mode='after')
    def interval(self) -> Self:
        if (self.start is None) != (self.end is None) or (self.start and self.end and self.end <= self.start):
            raise ValueError('Provide a positive interval')
        return self


class Mapping(BaseModel):
    """Reviewed decisions: group spellings, candidate addresses and per-booking resolutions."""

    model_config = ConfigDict(extra='forbid')
    groups: dict[str, str]
    users: dict[int, Candidate]
    resolutions: dict[int, Resolution] = Field(default_factory=dict)


@dataclass(frozen=True)
class Problem:
    id: int | None
    problem: str
    detail: str | None = None


@dataclass(frozen=True)
class Planned:
    """One source record as it should exist on the Sportbus."""

    record: Record
    booking: str
    start: int
    end: int
    kind: Kind
    group_id: str
    group_active: bool
    driver: str
    purpose: str
    cancelled: str | None


def _protected(path: Path) -> Path:
    """Personal inputs must be private files outside any source checkout."""
    path = path.resolve()
    if not path.is_file():
        raise Refused(f'{path.name}: no such file')
    if path.stat().st_mode & 0o077:
        raise Refused(f'{path.name}: accessible to other accounts, restrict it with chmod 600')
    if any((parent / '.git').exists() for parent in path.parents):
        raise Refused(f'{path.name}: inside a source checkout, move it outside')
    return path


def _invalid(name: str, error: ValidationError) -> Refused:
    # Pydantic messages quote the rejected input: name the locations only.
    places = ', '.join(sorted({'.'.join(map(str, detail['loc'])) or 'document' for detail in error.errors()}))
    return Refused(f'{name}: invalid at {places}')


def read_extract(path: Path) -> list[Record]:
    with _protected(path).open(encoding='utf-8-sig', newline='') as file:
        reader = csv.DictReader(file, delimiter=';')
        try:
            if set(reader.fieldnames or ()) != _COLUMNS:
                raise Refused('extract: unexpected columns')
            return [Record.model_validate(row) for row in reader]
        except ValidationError as error:
            raise _invalid(f'extract line {reader.line_num}', error) from None
        except (UnicodeDecodeError, csv.Error) as error:
            raise Refused(f'extract: unreadable ({type(error).__name__})') from None


def read_mapping(path: Path) -> Mapping:
    try:
        return Mapping.model_validate_json(_protected(path).read_bytes())
    except ValidationError as error:
        raise _invalid('mapping', error) from None


def _interval(record: Record, resolution: Resolution | None) -> tuple[int, int, Kind]:
    """Convert the legacy closed local interval; 23:59 reaches the next local midnight."""
    if resolution and resolution.start and resolution.end:
        return int(resolution.start.timestamp()), int(resolution.end.timestamp()), resolution.kind
    start, end = datetime.fromisoformat(record.von), datetime.fromisoformat(record.bis)
    start_time, end_time = start.strftime('%H:%M'), end.strftime('%H:%M')
    return LocalInterval(
        start_date=start.strftime('%d.%m.%Y'),
        end_date=end.strftime('%d.%m.%Y'),
        start_time=start_time,
        end_time=end_time,
        all_day=(start_time, end_time) == ('00:00', '23:59'),
        open_end=False,
    ).resolve(ZONE)


def _text(value: str) -> str:
    """The old module stored line breaks as markup."""
    return re.sub(r'<br\s*/?>\r?\n?', '\n', value).strip()


def _driver_field(db: sa.Connection) -> tuple[int, FieldInput] | None:
    row = db.exec_driver_sql(
        """SELECT f.version,v.definition FROM booking_fields f
        JOIN field_versions v ON v.field_id=f.id AND v.version=f.version
        WHERE f.id=? AND f.label_key IS NOT NULL""",
        (DRIVER_ID,),
    ).first()
    return None if row is None else (row.version, FieldInput.model_validate_json(row.definition))


def _group(db: sa.Connection, name: str) -> sa.Row | None:
    """Prefer the seeded ID so that an administrator may rename a Nutzergruppe."""
    return db.exec_driver_sql(
        'SELECT id,active FROM booking_groups WHERE id=? OR name_key=? ORDER BY id!=? LIMIT 1',
        (_stable('group', name), _name_key(name), _stable('group', name)),
    ).first()


def plan(db: sa.Connection, records: list[Record], mapping: Mapping) -> tuple[list[Planned], list[Problem]]:
    """Convert every source record, reporting those which need a decision."""
    driver_field = _driver_field(db)
    planned, problems = [], []
    for record in records:
        resolution = mapping.resolutions.get(record.id)
        errors = []
        interval = group = None
        try:
            interval = _interval(record, resolution)
        except HTTPException as error:
            details = cast(dict[str, str], error.detail)
            errors.append(Problem(record.id, 'invalid_time', ','.join(f'{k}:{v}' for k, v in details.items())))
        except ValueError:
            errors.append(Problem(record.id, 'invalid_time', 'format'))
        spelling = record.abteilung.strip()
        name = mapping.groups.get(spelling)
        if name is None or (group := _group(db, name)) is None:
            errors.append(Problem(record.id, 'unknown_group', spelling))
        driver = record.fahrer if resolution is None or resolution.driver is None else resolution.driver
        driver = driver.strip()
        if driver and (driver_field is None or not driver_field[1].accepts(driver)):
            errors.append(Problem(record.id, 'invalid_driver'))
        purpose = record.hinweis if resolution is None or resolution.purpose is None else resolution.purpose
        purpose = _text(purpose)
        if len(purpose) > 2000 or '\x00' in purpose:
            errors.append(Problem(record.id, 'invalid_purpose'))
        problems += errors
        if not errors and interval and group:
            planned.append(
                Planned(
                    record=record,
                    booking=booking_id(record.id),
                    start=interval[0],
                    end=interval[1],
                    kind=interval[2],
                    group_id=group.id,
                    group_active=bool(group.active),
                    driver=driver,
                    purpose=purpose,
                    cancelled=resolution.cancelled if resolution else None,
                )
            )
    return planned, problems


def _count_problems(records: list[Record], expected: int) -> list[Problem]:
    problems = [Problem(key, 'duplicate_id') for key, n in Counter(r.id for r in records).items() if n > 1]
    if len(records) != expected:
        problems.append(Problem(None, 'record_count', f'{len(records)} instead of {expected}'))
    return problems


def _existing(db: sa.Connection) -> set[str]:
    rows = db.exec_driver_sql('SELECT booking_id FROM booking_intervals WHERE resource_id=?', (RESOURCE_ID,))
    return set(rows.scalars())


def _conflicts(db: sa.Connection, pending: list[Planned], legacy: dict[str, int]) -> list[Problem]:
    """Find overlaps of new reservations with stored ones and with each other."""
    active = [item for item in pending if not item.cancelled]
    problems = []
    occupied = db.exec_driver_sql(
        'SELECT booking_id,start_utc,end_utc FROM booking_intervals WHERE resource_id=? AND NOT cancelled',
        (RESOURCE_ID,),
    ).all()
    for index, item in enumerate(active):
        others = [(row.booking_id, row.start_utc, row.end_utc) for row in occupied]
        others += [(other.booking, other.start, other.end) for other in active[index + 1 :]]
        problems += [
            Problem(item.record.id, 'overlap', str(legacy.get(other, other)))
            for other, start, end in others
            if other != item.booking and start < item.end and end > item.start
        ]
    return problems


def analyze(
    db: sa.Connection, records: list[Record], mapping: Mapping, expected: int
) -> tuple[list[Planned], list[Problem]]:
    """Return the reservations still to import and everything that blocks importing them."""
    planned, problems = plan(db, records, mapping)
    existing = _existing(db)
    # A stored booking is never rewritten, so its source values cannot block a repeated import.
    problems = [p for p in problems if p.id is None or booking_id(p.id) not in existing]
    pending = [item for item in planned if item.booking not in existing]
    problems += _count_problems(records, expected)
    problems += [Problem(i.record.id, 'unknown_group', 'inactive') for i in pending if not i.group_active]
    problems += _conflicts(db, pending, {booking_id(record.id): record.id for record in records})
    if pending:
        enabled = db.exec_driver_sql('SELECT groups_enabled FROM organization').scalar_one()
        state = db.exec_driver_sql('SELECT state FROM resources WHERE id=?', (RESOURCE_ID,)).scalar_one_or_none()
        if not enabled:
            problems.append(Problem(None, 'groups_disabled'))
        if state != 'active':
            problems.append(Problem(None, 'resource_unavailable'))
    return pending, problems


def _candidate(db: sa.Connection, candidate: Candidate | None) -> dict[str, object]:
    """Describe whether a legacy user's approved address belongs to a verified personal identity."""
    if candidate is None:
        return {'state': 'no_mapping'}
    if not candidate.approved:
        return {'state': 'rejected'}
    rows = db.exec_driver_sql(
        'SELECT id,enabled,subject IS NOT NULL AS bound FROM users WHERE email=?', (candidate.email,)
    ).all()
    bound = [row.id for row in rows if row.bound and row.enabled]
    if len(bound) == 1:
        return {'state': 'bound', 'user_id': bound[0]}
    if bound:
        return {'state': 'ambiguous'}
    if any(not row.bound for row in rows):
        return {'state': 'invited'}
    return {'state': 'suspended' if rows else 'not_invited'}


def _owners(db: sa.Connection, records: list[Record], mapping: Mapping) -> dict[int, dict[str, object]]:
    """Every legacy user with the identity state and the source bookings that nobody owns yet."""
    owned = set(db.exec_driver_sql('SELECT booking_id FROM booking_intervals WHERE owner_id IS NOT NULL').scalars())
    result = {}
    for legacy_user in sorted({*mapping.users, *(record.benutzer_id for record in records)}):
        result[legacy_user] = _candidate(db, mapping.users.get(legacy_user)) | {
            'unassigned': [r.id for r in records if r.benutzer_id == legacy_user and booking_id(r.id) not in owned]
        }
    return result


def _missing_values(pending: list[Planned]) -> dict[str, list[int]]:
    return {
        'missing_driver': [item.record.id for item in pending if not item.driver],
        'missing_purpose': [item.record.id for item in pending if not item.purpose],
    }


def review(db: sa.Connection, records: list[Record], mapping: Mapping, expected: int) -> tuple[bool, dict]:
    pending, problems = analyze(db, records, mapping, expected)
    return not problems, {
        'records': len(records),
        'pending': [item.record.id for item in pending],
        'blockers': [vars(problem) for problem in problems],
        'owners': _owners(db, records, mapping),
        **_missing_values(pending),
    }


def _insert(db: sa.Connection, item: Planned, driver_version: int | None) -> None:
    """Store one ownerless reservation. Importing informs nobody."""
    query = db.exec_driver_sql
    query(
        """INSERT INTO booking_intervals(booking_id,resource_id,group_id,start_utc,end_utc,cancelled)
        VALUES (?,?,?,?,?,?)""",
        (item.booking, RESOURCE_ID, item.group_id, item.start, item.end, item.cancelled is not None),
    )
    query(
        """INSERT INTO bookings(booking_id,request_id,timezone,kind,purpose,cancel_reason)
        VALUES (?,?,?,?,?,?)""",
        (item.booking, _stable('request', item.record.id), ZONE, item.kind, item.purpose, item.cancelled or ''),
    )
    if item.driver:
        query(
            'INSERT INTO booking_answers(booking_id,field_id,version,value) VALUES (?,?,?,?)',
            (item.booking, DRIVER_ID, driver_version, json.dumps(item.driver)),
        )
    query(
        "INSERT INTO booking_audit(event_id,booking_id,action,reason) VALUES (?,?,?,'legacy import')",
        (str(uuid4()), item.booking, 'cancelled' if item.cancelled else 'created'),
    )


def import_bookings(db: sa.Connection, records: list[Record], mapping: Mapping, expected: int) -> tuple[bool, dict]:
    """Import everything or nothing; already imported legacy IDs stay as they are."""
    pending, problems = analyze(db, records, mapping, expected)
    if not problems:
        field = _driver_field(db)
        for item in pending:
            _insert(db, item, field and field[0])
    return not problems, {
        'records': len(records),
        'created': [] if problems else [item.record.id for item in pending],
        'blockers': [vars(problem) for problem in problems],
        **_missing_values(pending),
    }


def _require_admin(db: sa.Connection, user_id: str) -> None:
    """The latest recorded sign-in of the acting account must have been as Organization Admin."""
    action = db.exec_driver_sql(
        """SELECT a.action FROM users u JOIN identity_audit a ON a.issuer=u.issuer AND a.subject=u.subject
        WHERE u.id=? AND u.enabled AND u.admin_until>unixepoch() AND a.action IN
            ('login.admin','login.assigned','login.unassigned','reauthenticate','reauthenticate.denied')
        ORDER BY a.rowid DESC LIMIT 1""",
        (user_id,),
    ).scalar_one_or_none()
    if action not in ('login.admin', 'reauthenticate'):
        raise Refused('actor: not a signed-in Organization Admin, sign in again first')


def assign(
    db: sa.Connection,
    records: list[Record],
    mapping: Mapping,
    *,
    legacy_user: int,
    user_id: str,
    actor_id: str,
) -> tuple[bool, dict]:
    """Give one reviewed and verified person their imported bookings, audited under the acting admin."""
    _require_admin(db, actor_id)
    candidate = mapping.users.get(legacy_user)
    if candidate is None or not candidate.approved:
        raise Refused('legacy user: no approved candidate address')
    if _candidate(db, candidate).get('user_id') != user_id:
        raise Refused('user: not a verified, enabled identity with the approved address')
    if (
        user_id != actor_id
        and not db.exec_driver_sql(
            'SELECT 1 FROM resource_access WHERE user_id=? AND resource_id=?', (user_id, RESOURCE_ID)
        ).first()
    ):
        raise Refused('user: has no access to the Sportbus')
    enabled = db.exec_driver_sql('SELECT groups_enabled FROM organization').scalar_one()
    bookings, problems = [], []
    for record in records:
        if record.benutzer_id != legacy_user:
            continue
        row = db.exec_driver_sql(
            """SELECT b.booking_id,b.group_id,g.name,g.active,d.version,
            EXISTS(SELECT 1 FROM affiliations a WHERE a.user_id=? AND a.group_id=b.group_id) AS affiliated
            FROM booking_intervals b JOIN bookings d USING(booking_id) LEFT JOIN booking_groups g ON g.id=b.group_id
            WHERE b.booking_id=? AND b.owner_id IS NULL AND NOT b.cancelled""",
            (user_id, booking_id(record.id)),
        ).first()
        if row is None:
            continue
        if enabled and not (row.active and row.affiliated):
            problems.append(Problem(record.id, 'affiliation', row.name))
        bookings.append((record.id, row))
    if not problems:
        actor = Actor(db, actor_id, verified=False, revoke=lambda _: None, admin=True)
        for _, row in bookings:
            db.exec_driver_sql('UPDATE booking_intervals SET owner_id=? WHERE booking_id=?', (user_id, row.booking_id))
            db.exec_driver_sql('UPDATE bookings SET version=version+1 WHERE booking_id=?', (row.booking_id,))
            record_event(
                actor,
                row.booking_id,
                'updated',
                user_id,
                version=row.version + 1,
                reason='legacy ownership review',
                changes=json.dumps({'owner': True}),
            )
    return not problems, {
        'assigned': [] if problems else [legacy_id for legacy_id, _ in bookings],
        'blockers': [vars(problem) for problem in problems],
    }


def _differences(db: sa.Connection, item: Planned) -> list[str] | None:
    """Name the parts in which the stored booking differs from its source, or `None` if it is missing."""
    row = db.exec_driver_sql(
        """SELECT b.start_utc,b.end_utc,b.group_id,b.cancelled,d.kind,d.purpose,
        (SELECT value FROM booking_answers WHERE booking_id=b.booking_id AND field_id=?) AS driver
        FROM booking_intervals b JOIN bookings d USING(booking_id) WHERE b.booking_id=? AND b.resource_id=?""",
        (DRIVER_ID, item.booking, RESOURCE_ID),
    ).first()
    if row is None:
        return None
    compared = {
        'interval': (row.start_utc, row.end_utc, row.kind) != (item.start, item.end, item.kind),
        'group': row.group_id != item.group_id,
        'cancelled': bool(row.cancelled) != (item.cancelled is not None),
        'purpose': row.purpose != item.purpose,
        'driver': (json.loads(row.driver) if row.driver else '') != item.driver,
    }
    return [name for name, differs in compared.items() if differs]


def reconcile(db: sa.Connection, records: list[Record], mapping: Mapping, expected: int) -> tuple[bool, dict]:
    """Compare every source record and the resulting occupancy with the database."""
    planned, problems = plan(db, records, mapping)
    problems += _count_problems(records, expected)
    missing, differences, matched = [], {}, 0
    for item in planned:
        found = _differences(db, item)
        if found is None:
            missing.append(item.record.id)
        elif found:
            differences[item.record.id] = found
        else:
            matched += 1
    legacy = {booking_id(record.id): record.id for record in records}
    overlaps = db.exec_driver_sql(
        """SELECT a.booking_id,b.booking_id FROM booking_intervals a JOIN booking_intervals b
        ON b.resource_id=a.resource_id AND b.booking_id>a.booking_id AND b.start_utc<a.end_utc AND b.end_utc>a.start_utc
        WHERE a.resource_id=? AND NOT a.cancelled AND NOT b.cancelled""",
        (RESOURCE_ID,),
    ).all()
    unassigned = db.exec_driver_sql(
        'SELECT booking_id FROM booking_intervals WHERE resource_id=? AND owner_id IS NULL', (RESOURCE_ID,)
    ).scalars()
    return not (problems or missing or differences or overlaps), {
        'records': len(records),
        'matched': matched,
        'missing': missing,
        'differences': differences,
        'unresolved': [vars(problem) for problem in problems],
        'overlaps': [[legacy.get(first, first), legacy.get(second, second)] for first, second in overlaps],
        # Reservations entered here after the extraction, to compare with the manual changes of the freeze.
        'other_bookings': sorted(_existing(db) - legacy.keys()),
        'unassigned': sorted(legacy[key] for key in unassigned if key in legacy),
    }


def initialize(db: sa.Connection, information: list[InformationItem]) -> bool:
    """Seed the approved launch configuration once. Later administrator edits are never touched."""
    query = db.exec_driver_sql
    query(
        """CREATE TABLE IF NOT EXISTS tsv_deployment (
        id INTEGER PRIMARY KEY CHECK(id=1), initialized INTEGER NOT NULL DEFAULT (unixepoch()))"""
    )
    if query('SELECT 1 FROM tsv_deployment').first():
        return False
    if query("SELECT 1 FROM resource_urls WHERE slug='sportbus'").first():
        raise Refused('init: the resource URL sportbus is already taken')
    query(
        """UPDATE organization SET language='de-DE',timezone=?,groups_enabled=1,
        version=version+1,groups_version=groups_version+1""",
        (ZONE,),
    )
    type_id = query("SELECT id FROM resource_types WHERE name_key='fahrzeug'").scalar_one_or_none()
    if type_id is None:
        type_id = _stable('type', 'vehicle')
        query(
            "INSERT INTO resource_types(id,name,name_key,template) VALUES (?,'Fahrzeug','fahrzeug','vehicle')",
            (type_id,),
        )
    query("INSERT INTO resource_urls VALUES ('sportbus')")
    query(
        """INSERT INTO resources(id,slug,type_id,name,state,visibility,information,allow_public_fields)
        VALUES (?,'sportbus',?,'Sportbus','active','occupancy',?,0)""",
        (RESOURCE_ID, type_id, json.dumps([item.model_dump() for item in information])),
    )
    driver = FieldInput(label='Fahrer', kind='text', required=True, personal=True, visibility='restricted')
    query(
        """INSERT INTO booking_fields(id,resource_id,version,label_key,default_from_user)
        VALUES (?,?,1,'fahrer',1)""",
        (DRIVER_ID, RESOURCE_ID),
    )
    query('INSERT INTO field_versions VALUES (?,1,?)', (DRIVER_ID, driver.model_dump_json()))
    for name in GROUPS:
        query(
            'INSERT OR IGNORE INTO booking_groups(id,name,name_key) VALUES (?,?,?)',
            (_stable('group', name), name, _name_key(name)),
        )
    query("INSERT INTO resource_audit(target,action) VALUES (?,'tsv.init')", (RESOURCE_ID,))
    query('INSERT INTO tsv_deployment(id) VALUES (1)')
    return True


def _read_information(path: Path) -> list[InformationItem]:
    """Approved public content, such as key holders and the Kreisjugendring fallback."""
    try:
        items = _INFORMATION.validate_json(_protected(path).read_bytes())
    except ValidationError as error:
        raise _invalid('information', error) from None
    if any(item.access != 'public' for item in items):
        raise Refused('information: every launch item must be public')
    return items


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name, help_text in (
        ('init', 'seed a fresh installation once'),
        ('review', 'report blockers and identity states without writing'),
        ('import', 'import the extract as ownerless reservations'),
        ('assign', 'assign bookings to one verified identity'),
        ('reconcile', 'compare the extract with the stored occupancy'),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument('--data-dir', type=Path, default=os.environ.get('RESOURCE_BOOKING_DATA_DIR'))
        if name == 'init':
            command.add_argument('--information', type=Path, help='approved public information (JSON)')
            continue
        command.add_argument('--extract', type=Path, required=True, help='legacy CSV extract')
        command.add_argument('--mapping', type=Path, required=True, help='reviewed mapping (JSON)')
        command.add_argument('--expect', type=int, default=BASELINE, help='number of source records')
        if name == 'assign':
            command.add_argument('--legacy-user', type=int, required=True)
            command.add_argument('--user', required=True, help='local ID of the verified account')
            command.add_argument('--actor', required=True, help='local ID of the reviewing Organization Admin')
    return parser


def _run(args: argparse.Namespace, data_dir: Path) -> tuple[bool, dict]:
    path = data_dir.resolve() / 'bus-booking.sqlite3'
    create = args.command == 'init'
    information = _read_information(args.information) if create and args.information else []
    records = mapping = None
    if not create:
        records, mapping = read_extract(args.extract), read_mapping(args.mapping)
        if not path.is_file():
            raise Refused('database: missing, run init first')
    else:
        with closing(sqlite3.connect(path)) as connection:
            connection.execute('PRAGMA journal_mode=WAL').fetchone()
    engine = sa.create_engine(
        sa.URL.create('sqlite', database=path.as_uri(), query={'uri': 'true', 'mode': 'rw'}),
        poolclass=sa.pool.NullPool,
    )
    if create:
        migrate(engine)
    with engine.begin() as db:
        db.exec_driver_sql('PRAGMA foreign_keys=ON')
        db.exec_driver_sql('BEGIN' if args.command in ('review', 'reconcile') else 'BEGIN IMMEDIATE')
        if create:
            return True, {'initialized': initialize(db, information)}
        assert records is not None and mapping is not None
        if not db.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE name='tsv_deployment'").first():
            raise Refused('database: not initialized, run init first')
        match args.command:
            case 'review':
                return review(db, records, mapping, args.expect)
            case 'import':
                return import_bookings(db, records, mapping, args.expect)
            case 'reconcile':
                return reconcile(db, records, mapping, args.expect)
            case _:
                return assign(
                    db, records, mapping, legacy_user=args.legacy_user, user_id=args.user, actor_id=args.actor
                )


def main(argv: Sequence[str] | None = None) -> int:
    """Print a JSON report; exit 1 on open blockers or differences, 2 if the command cannot run."""
    parser = _parser()
    args = parser.parse_args(argv)
    if args.data_dir is None or not args.data_dir.is_dir():
        parser.error('--data-dir or RESOURCE_BOOKING_DATA_DIR must name an existing directory')
    try:
        # The service holds the same lock, so nothing is read or written while it runs.
        with offline(args.data_dir):
            ok, report = _run(args, args.data_dir)
    except (Refused, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
