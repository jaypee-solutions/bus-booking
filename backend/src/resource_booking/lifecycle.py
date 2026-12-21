"""Change, cancel and manage retained reservations. Writes run under the scoped SQLite writer lock."""

import json
import time

from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict

from resource_booking.booking_groups import GroupChoices, GroupOption, group_choices
from resource_booking.bookings import (
    NewBooking,
    check_conflict,
    check_purpose,
    check_submission,
    insert_booking,
    record_event,
    require_future,
    store_answers,
)
from resource_booking.fields import Authorize, FieldView, Preview, Value, _fields, validate_fields, visible_fields
from resource_booking.intervals import LocalInterval
from resource_booking.users import Actor

type State = Literal['active', 'inactive', 'archived']


class HistoryResource(BaseModel):
    id: str
    name: str
    manager: bool
    state: State


class OwnerChoice(BaseModel):
    id: str
    label: str
    group_ids: list[str]
    default_id: str | None


class Reservation(BaseModel):
    id: str
    version: int
    start_utc: int
    end_utc: int
    timezone: str
    kind: Literal['timed', 'open', 'all_day']
    purpose: str
    group_id: str | None
    group: str | None
    owner_id: str | None
    owner: str | None
    cancelled: bool
    cancel_reason: str | None
    editable: bool
    reason_required: bool
    interval: LocalInterval
    fields: list[FieldView]
    values: dict[str, Value]


class ReservationPage(BaseModel):
    draft_scope: str
    timezone: str
    manager: bool
    state: State
    fields: list[FieldView]
    groups: GroupChoices
    owners: list[OwnerChoice]
    bookings: list[Reservation]


class Cancellation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    version: int
    reason: str = ''


class Edit(Cancellation):
    timezone: str
    interval: LocalInterval | None
    purpose: str
    group_id: str | None
    owner_id: str | None
    values: dict[str, Value]
    versions: dict[str, int]


class ManagedBooking(NewBooking):
    owner_id: str | None
    reason: str = ''


def _access(actor: Actor, resource: str) -> sa.Row:
    """Require a current grant. History stays readable on inactive and archived resources."""
    row = actor.db.exec_driver_sql(
        """SELECT coalesce(r.timezone,o.timezone) AS zone,r.state,(? OR coalesce(a.manager,0)) AS manager
        FROM resources r CROSS JOIN organization o
        LEFT JOIN resource_access a ON a.resource_id=r.id AND a.user_id=?
        WHERE r.id=? AND r.state!='draft' AND (? OR a.user_id IS NOT NULL)""",
        (actor.admin, actor.id, resource, actor.admin),
    ).first()
    if row is None:
        raise HTTPException(403, 'denied')
    return row


def _rows(actor: Actor, resource: str, manager: bool, booking: str | None = None) -> list[sa.Row]:
    return list(
        actor.db.exec_driver_sql(
            """SELECT b.booking_id AS id,d.version,b.start_utc,b.end_utc,d.timezone,d.kind,d.purpose,
            b.group_id AS linked_group,g.name AS group_name,o.groups_enabled,b.owner_id,
            coalesce(nullif(u.name,'') || ' · ','') || coalesce(u.email,u.id) AS owner,b.cancelled,d.cancel_reason
            FROM booking_intervals b JOIN bookings d USING(booking_id) CROSS JOIN organization o
            LEFT JOIN booking_group_labels g USING(booking_id) LEFT JOIN users u ON u.id=b.owner_id
            WHERE b.resource_id=? AND (? OR b.owner_id=?) AND (? IS NULL OR b.booking_id=?)
            ORDER BY b.start_utc,b.booking_id""",
            (resource, manager, actor.id, booking, booking),
        )
    )


def _answers(actor: Actor, bookings: list[str]) -> dict[str, list[sa.Row]]:
    """Load answers with the definition revision they were given under."""
    rows = actor.db.exec_driver_sql(
        """SELECT a.booking_id,a.field_id,a.version,a.value,v.definition,f.type_id IS NOT NULL AS inherited,
        v.definition->>'visibility'='administrative' OR
            (SELECT latest.definition->>'visibility' FROM field_versions latest
                WHERE latest.field_id=a.field_id ORDER BY version DESC LIMIT 1)='administrative' AS administrative
        FROM booking_answers a JOIN field_versions v USING(field_id,version)
        JOIN booking_fields f ON f.id=a.field_id
        WHERE a.booking_id IN (SELECT value FROM json_each(?)) ORDER BY f.rowid""",
        (json.dumps(bookings),),
    )
    result: dict[str, list[sa.Row]] = {booking: [] for booking in bookings}
    for row in rows:
        result[row.booking_id].append(row)
    return result


def _form(answers: list[sa.Row], current: list[FieldView], manager: bool) -> tuple[list[FieldView], dict[str, Value]]:
    """Keep answered revisions. Fields added later are offered, but never required for an old reservation."""
    fields, values = [], {}
    for row in answers:
        if manager or not row.administrative:
            fields.append(
                FieldView(
                    **json.loads(row.definition),
                    id=row.field_id,
                    version=row.version,
                    inherited=bool(row.inherited),
                    approved=False,
                )
            )
            values[row.field_id] = json.loads(row.value)
    answered = {row.field_id for row in answers}
    fields.extend(
        item.model_copy(update={'required': False})
        for item in current
        if item.id not in answered and (manager or item.visibility != 'administrative')
    )
    return fields, values


def _prefill(row: sa.Row, zone: str) -> LocalInterval:
    tz = ZoneInfo(zone)
    # Open and all-day conventions only apply in the timezone the reservation was entered in.
    kind = row.kind if row.timezone == zone else 'timed'
    first = datetime.fromtimestamp(row.start_utc, tz)
    last = datetime.fromtimestamp(row.end_utc if kind == 'timed' else row.end_utc - 1, tz)
    return LocalInterval(
        start_date=first.strftime('%d.%m.%Y'),
        end_date=last.strftime('%d.%m.%Y'),
        start_time='' if kind == 'all_day' else first.strftime('%H:%M'),
        end_time=last.strftime('%H:%M') if kind == 'timed' else '',
        all_day=kind == 'all_day',
        open_end=kind == 'open',
    )


def _reservations(actor: Actor, resource: str, access: sa.Row, booking: str | None = None) -> list[Reservation]:
    manager = bool(access.manager)
    rows = _rows(actor, resource, manager, booking)
    answers = _answers(actor, [row.id for row in rows])
    writable = access.state != 'archived'
    current = _fields(actor.db, 'resource', resource) if writable else []
    now = time.time()
    result = []
    for row in rows:
        editable = writable and not row.cancelled and (manager or row.start_utc > now)
        fields, values = _form(answers[row.id], current if editable else [], manager)
        result.append(
            Reservation(
                id=row.id,
                version=row.version,
                start_utc=row.start_utc,
                end_utc=row.end_utc,
                timezone=row.timezone,
                kind=row.kind,
                purpose=row.purpose,
                group_id=row.linked_group if row.groups_enabled else None,
                group=row.group_name,
                owner_id=row.owner_id,
                owner=row.owner if manager else None,
                cancelled=row.cancelled,
                cancel_reason=row.cancel_reason if row.cancelled else None,
                editable=editable,
                reason_required=manager and (row.owner_id != actor.id or row.start_utc <= now),
                interval=_prefill(row, access.zone),
                fields=fields,
                values=values,
            )
        )
    return result


def _owners(actor: Actor, resource: str) -> list[OwnerChoice]:
    """Offer only bound accounts that can use this resource, plus the acting manager."""
    rows = actor.db.exec_driver_sql(
        """SELECT u.id,coalesce(nullif(u.name,'') || ' · ','') || coalesce(u.email,u.id) AS label,
        (SELECT json_group_array(group_id) FROM affiliations WHERE user_id=u.id) AS group_ids,
        (SELECT group_id FROM affiliations WHERE user_id=u.id AND is_default) AS default_id
        FROM users u WHERE u.enabled AND u.subject IS NOT NULL
            AND (u.id=? OR u.id IN (SELECT user_id FROM resource_access WHERE resource_id=?))
        ORDER BY label,u.id""",
        (actor.id, resource),
    )
    return [OwnerChoice(**{**row, 'group_ids': json.loads(row['group_ids'])}) for row in rows.mappings()]


def _page(actor: Actor, resource: str) -> ReservationPage:
    access = _access(actor, resource)
    groups = group_choices(actor)
    if access.manager and groups.enabled:
        rows = actor.db.exec_driver_sql('SELECT id,name FROM booking_groups WHERE active ORDER BY name_key')
        groups.groups = [GroupOption(id=row.id, name=row.name) for row in rows]
    return ReservationPage(
        draft_scope=actor.id,
        timezone=access.zone,
        manager=access.manager,
        state=access.state,
        fields=visible_fields(actor, resource, manager=True) if access.manager and access.state == 'active' else [],
        groups=groups,
        owners=_owners(actor, resource) if access.manager else [],
        bookings=_reservations(actor, resource, access),
    )


def _require_owner(actor: Actor, resource: str, owner: str) -> None:
    if not any(choice.id == owner for choice in _owners(actor, resource)):
        raise HTTPException(422, {'owner_id': 'invalid'})


def _require_group(actor: Actor, group: str | None, owner: str | None) -> None:
    """Check a new selection against current eligibility of the owner, if there is one."""
    enabled = actor.db.exec_driver_sql('SELECT groups_enabled FROM organization').scalar_one()
    if not enabled:
        if group is None:
            return
    elif actor.db.exec_driver_sql(
        """SELECT 1 FROM booking_groups g WHERE g.id=? AND g.active AND (? IS NULL OR EXISTS(
            SELECT 1 FROM affiliations a WHERE a.user_id=? AND a.group_id=g.id))""",
        (group, owner, owner),
    ).first():
        return
    raise HTTPException(422, {'group_id': 'invalid'})


def _reason(value: str, *, required: bool) -> str:
    reason = value.strip()
    if len(reason) > 2000 or '\x00' in reason:
        raise HTTPException(422, {'reason': 'invalid'})
    if required and not reason:
        raise HTTPException(422, {'reason': 'required'})
    return reason


def _require_open(row: sa.Row) -> None:
    """A Booker may only change a reservation strictly before it starts."""
    if row.start_utc <= time.time():
        raise HTTPException(409, 'expired')


def _target(actor: Actor, resource: str, access: sa.Row, booking: str, version: int) -> sa.Row:
    rows = _rows(actor, resource, bool(access.manager), booking)
    if not rows:
        raise HTTPException(404, 'missing')
    (row,) = rows
    if row.version != version:
        raise HTTPException(409, 'changed')
    if row.cancelled:
        raise HTTPException(409, 'cancelled')
    if access.state == 'archived':
        raise HTTPException(409, 'archived')
    if not access.manager:
        _require_open(row)
    return row


def _edit(actor: Actor, resource: str, booking: str, data: Edit) -> Reservation:
    access = _access(actor, resource)
    manager = bool(access.manager)
    row = _target(actor, resource, access, booking, data.version)
    if data.timezone != access.zone:
        raise HTTPException(409, 'changed')
    check_purpose(data.purpose)
    owner = data.owner_id
    if owner != row.owner_id:
        if not manager:
            raise HTTPException(403, 'denied')
        if owner is not None:
            _require_owner(actor, resource, owner)

    group = data.group_id
    # A disabled selection is hidden from the form, so its absence keeps the historical link.
    if group is None and not row.groups_enabled:
        group = row.linked_group
    if group != row.linked_group or (owner != row.owner_id and row.groups_enabled):
        _require_group(actor, group, owner)

    start, end, kind, zone = row.start_utc, row.end_utc, row.kind, row.timezone
    if data.interval is not None:
        start, end, kind = data.interval.resolve(data.timezone)
        zone = data.timezone
    if not manager:
        require_future(start)
    override = manager and (row.owner_id != actor.id or owner != actor.id or min(row.start_utc, start) <= time.time())
    reason = _reason(data.reason, required=override)

    fields, values = _form(_answers(actor, [booking])[booking], _fields(actor.db, 'resource', resource), manager)
    if data.versions != {item.id: item.version for item in fields}:
        raise HTTPException(409, 'changed')
    errors = {key: 'invalid' for key in data.values.keys() - data.versions.keys()}
    for item in fields:
        if item.id not in data.values:
            if item.required:
                errors[item.id] = 'required'
        elif not item.accepts(data.values[item.id]):
            errors[item.id] = 'invalid'
    if errors:
        raise HTTPException(422, errors)

    purpose = data.purpose.strip()
    changes: dict[str, object] = {}
    if (start, end, kind, zone) != (row.start_utc, row.end_utc, row.kind, row.timezone):
        changes['interval'] = [[row.start_utc, row.end_utc], [start, end]]
    for key, changed in (
        ('purpose', purpose != row.purpose),
        ('group', group != row.linked_group),
        ('owner', owner != row.owner_id),
        ('fields', data.values != values),
    ):
        if changed:
            changes[key] = True

    if changes:
        check_conflict(actor, resource, access.zone, start, end, exclude=booking)
        query = actor.db.exec_driver_sql
        query(
            'UPDATE booking_intervals SET owner_id=?,group_id=?,start_utc=?,end_utc=? WHERE booking_id=?',
            (owner, group, start, end, booking),
        )
        query(
            'UPDATE bookings SET version=version+1,timezone=?,kind=?,purpose=? WHERE booking_id=?',
            (zone, kind, purpose, booking),
        )
        if 'fields' in changes:
            query(
                'DELETE FROM booking_answers WHERE booking_id=? AND field_id IN (SELECT value FROM json_each(?))',
                (booking, json.dumps(list(data.versions))),
            )
            store_answers(actor, booking, data.values, data.versions)
        record_event(
            actor,
            booking,
            'updated',
            owner,
            version=row.version + 1,
            reason=reason,
            changes=json.dumps(changes),
        )
    (saved,) = _reservations(actor, resource, access, booking)
    if not manager:
        _require_open(row)
        require_future(start)
    return saved


def _cancel(actor: Actor, resource: str, booking: str, data: Cancellation) -> Reservation:
    access = _access(actor, resource)
    row = _target(actor, resource, access, booking, data.version)
    override = bool(access.manager) and (row.owner_id != actor.id or row.start_utc <= time.time())
    reason = _reason(data.reason, required=override)
    query = actor.db.exec_driver_sql
    query('UPDATE booking_intervals SET cancelled=1 WHERE booking_id=?', (booking,))
    query('UPDATE bookings SET version=version+1,cancel_reason=? WHERE booking_id=?', (reason, booking))
    record_event(actor, booking, 'cancelled', row.owner_id, version=row.version + 1, reason=reason)
    (saved,) = _reservations(actor, resource, access, booking)
    if not access.manager:
        _require_open(row)
    return saved


def _create(actor: Actor, resource: str, data: ManagedBooking) -> Reservation:
    access = _access(actor, resource)
    if not access.manager or access.state != 'active':
        raise HTTPException(403, 'denied')
    check_submission(actor, data, access.zone)
    if data.owner_id is not None:
        _require_owner(actor, resource, data.owner_id)
    _require_group(actor, data.group_id, data.owner_id)
    validate_fields(actor, resource, Preview(manager=True, values=data.values, versions=data.versions))
    start, end, kind = data.interval.resolve(data.timezone)
    reason = _reason(data.reason, required=start <= time.time())
    check_conflict(actor, resource, access.zone, start, end)
    booking = insert_booking(actor, resource, data, owner=data.owner_id, start=start, end=end, kind=kind, reason=reason)
    (saved,) = _reservations(actor, resource, access, booking)
    return saved


def lifecycle_router(scoped: Authorize) -> APIRouter:
    router = APIRouter(prefix='/api/v1')
    bookings = '/resources/{resource_id}/bookings'

    @router.get('/booking-history/resources')
    def resources(request: Request, response: Response) -> list[HistoryResource]:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            rows = actor.db.exec_driver_sql(
                """SELECT r.id,r.name,(? OR coalesce(a.manager,0)) AS manager,r.state FROM resources r
                LEFT JOIN resource_access a ON a.resource_id=r.id AND a.user_id=?
                WHERE r.state!='draft' AND (? OR a.user_id IS NOT NULL) ORDER BY r.name,r.slug""",
                (actor.admin, actor.id, actor.admin),
            )
            return [HistoryResource.model_validate(row) for row in rows.mappings()]

    @router.get(bookings + '/history')
    def history(request: Request, response: Response, resource_id: str) -> ReservationPage:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            return _page(actor, resource_id)

    @router.post(bookings + '/managed', status_code=201)
    def create(request: Request, response: Response, resource_id: str, data: ManagedBooking) -> Reservation:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            return _create(actor, resource_id, data)

    @router.put(bookings + '/{booking_id}')
    def edit(request: Request, response: Response, resource_id: str, booking_id: str, data: Edit) -> Reservation:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            return _edit(actor, resource_id, booking_id, data)

    @router.post(bookings + '/{booking_id}/cancel')
    def cancel(
        request: Request, response: Response, resource_id: str, booking_id: str, data: Cancellation
    ) -> Reservation:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            return _cancel(actor, resource_id, booking_id, data)

    return router
