"""Self-service reservations. The scoped write context holds the SQLite writer lock until commit."""

import json
import time

from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from resource_booking.booking_groups import GroupChoices, group_choices
from resource_booking.fields import Authorize, FieldView, Preview, Value, validate_fields, visible_fields
from resource_booking.intervals import LocalInterval
from resource_booking.users import Actor


class NewBooking(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    request_id: UUID = Field(strict=False)
    timezone: str
    interval: LocalInterval
    purpose: str
    group_id: str | None
    values: dict[str, Value]
    versions: dict[str, int]


class Answer(BaseModel):
    label: str
    value: Value


class BookingView(BaseModel):
    id: str
    start_utc: int
    end_utc: int
    timezone: str
    kind: Literal['timed', 'open', 'all_day']
    purpose: str
    group: str | None
    answers: list[Answer]


class BookingPage(BaseModel):
    timezone: str
    fields: list[FieldView]
    groups: GroupChoices
    bookings: list[BookingView]


def _zone(actor: Actor, resource: str) -> str:
    zone = actor.db.exec_driver_sql(
        """SELECT coalesce(timezone,(SELECT timezone FROM organization)) FROM resources
        WHERE id=? AND state='active' AND (? OR EXISTS(
            SELECT 1 FROM resource_access WHERE resource_id=resources.id AND user_id=?))""",
        (resource, actor.admin, actor.id),
    ).scalar_one_or_none()
    if zone is None:
        raise HTTPException(403, 'denied')
    return zone


def _owned(actor: Actor, resource: str, booking: str | None = None) -> list[BookingView]:
    rows = actor.db.exec_driver_sql(
        """SELECT b.booking_id AS id,b.start_utc,b.end_utc,d.timezone,d.kind,d.purpose,g.name AS 'group',
        (SELECT json_group_array(json_object('label',v.definition->>'label','value',json(a.value)))
            FROM booking_answers a JOIN field_versions v USING(field_id,version)
            WHERE a.booking_id=b.booking_id AND v.definition->>'visibility'!='administrative'
            AND (SELECT latest.definition->>'visibility' FROM field_versions latest
                WHERE latest.field_id=a.field_id ORDER BY version DESC LIMIT 1)!='administrative') AS answers
        FROM booking_intervals b JOIN bookings d USING(booking_id) LEFT JOIN booking_group_labels g USING(booking_id)
        WHERE b.owner_id=? AND b.resource_id=? AND NOT b.cancelled AND (? IS NULL OR b.booking_id=?)
        ORDER BY b.start_utc""",
        (actor.id, resource, booking, booking),
    )
    return [BookingView(**{**row, 'answers': json.loads(row['answers'])}) for row in rows.mappings()]


def _validate(actor: Actor, resource: str, data: NewBooking) -> None:
    if data.timezone != _zone(actor, resource):
        raise HTTPException(409, 'changed')
    if actor.db.exec_driver_sql(
        'SELECT 1 FROM bookings WHERE actor_id=? AND request_id=?', (actor.id, str(data.request_id))
    ).first():
        raise HTTPException(409, 'duplicate')
    if not data.purpose.strip() or len(data.purpose) > 2000 or '\x00' in data.purpose:
        raise HTTPException(422, {'purpose': 'invalid'})
    choices = group_choices(actor)
    if choices.enabled:
        if not any(group.id == data.group_id for group in choices.groups):
            raise HTTPException(422, {'group_id': 'invalid'})
    elif data.group_id is not None:
        raise HTTPException(422, {'group_id': 'invalid'})
    validate_fields(actor, resource, Preview(manager=False, values=data.values, versions=data.versions))


def _require_future(start: int) -> None:
    if start <= time.time():
        raise HTTPException(422, {'start_date': 'future'})


def _reserve(actor: Actor, resource: str, data: NewBooking) -> BookingView:
    _validate(actor, resource, data)
    start, end, kind = data.interval.resolve(data.timezone)
    _require_future(start)
    query = actor.db.exec_driver_sql
    conflict = (
        query(
            """SELECT start_utc,end_utc,g.name AS 'group',CASE WHEN d.timezone=? THEN d.kind ELSE 'timed' END AS kind
        FROM booking_intervals b LEFT JOIN bookings d USING(booking_id)
        LEFT JOIN booking_group_labels g USING(booking_id)
        WHERE resource_id=? AND NOT cancelled AND start_utc<? AND end_utc>? ORDER BY start_utc LIMIT 1""",
            (data.timezone, resource, end, start),
        )
        .mappings()
        .first()
    )
    if conflict:
        raise HTTPException(409, dict(conflict), headers={'Cache-Control': 'no-store'})
    booking = str(uuid4())
    query(
        'INSERT INTO booking_intervals(booking_id,resource_id,owner_id,group_id,start_utc,end_utc) VALUES (?,?,?,?,?,?)',
        (booking, resource, actor.id, data.group_id, start, end),
    )
    query(
        'INSERT INTO bookings(booking_id,actor_id,request_id,timezone,kind,purpose) VALUES (?,?,?,?,?,?)',
        (booking, actor.id, str(data.request_id), data.timezone, kind, data.purpose.strip()),
    )
    for key, value in data.values.items():
        query(
            'INSERT INTO booking_answers(booking_id,field_id,version,value) VALUES (?,?,?,?)',
            (booking, key, data.versions[key], json.dumps(value)),
        )
    event = str(uuid4())
    query(
        "INSERT INTO booking_audit(event_id,booking_id,actor_id,action) VALUES (?,?,?,'created')",
        (event, booking, actor.id),
    )
    query('INSERT INTO notification_outbox(event_id) VALUES (?)', (event,))
    (confirmation,) = _owned(actor, resource, booking)
    _require_future(start)
    return confirmation


def bookings_router(scoped: Authorize) -> APIRouter:
    router = APIRouter(prefix='/api/v1/resources/{resource_id}/bookings')

    @router.get('')
    def mine(request: Request, response: Response, resource_id: str) -> BookingPage:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            return BookingPage(
                timezone=_zone(actor, resource_id),
                fields=visible_fields(actor, resource_id, manager=False),
                groups=group_choices(actor),
                bookings=_owned(actor, resource_id),
            )

    @router.post('', status_code=201)
    def create(request: Request, response: Response, resource_id: str, data: NewBooking) -> BookingView:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            return _reserve(actor, resource_id, data)

    return router
