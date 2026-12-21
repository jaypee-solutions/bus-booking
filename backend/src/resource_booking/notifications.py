"""Recipient settings, delivery status, manual recovery and the erasure notice."""

import json

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from typing import Literal

import sqlalchemy as sa

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from resource_booking.mail import SMTP
from resource_booking.users import Actor


class Recipients(BaseModel):
    """Who else hears about a booking. Owner mail is mandatory and therefore not a choice."""

    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    managers: bool
    addresses: list[str] = Field(max_length=20)


class OrganizationMail(Recipients):
    version: int
    sender: str | None = Field(max_length=254)
    sender_name: str = Field(max_length=120)
    history_days: int = Field(ge=1, le=1095)


class ResourceChange(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    version: int
    override: Recipients | None


class ResourceMail(ResourceChange):
    id: str
    name: str


class MailSettings(BaseModel):
    admin: bool
    transport: bool
    senders: list[str]
    organization: OrganizationMail | None
    resources: list[ResourceMail]


type ErrorCode = Literal[
    'connection', 'transient', 'rejected', 'unverified', 'denied', 'superseded', 'removed', 'resolved', 'restored'
]


class Delivery(BaseModel):
    id: str
    event: Literal['created', 'updated', 'cancelled', 'access', 'suspend', 'reactivate', 'erasure']
    resource_id: str | None
    resource: str | None
    start_utc: int | None
    end_utc: int | None
    timezone: str | None
    role: Literal['owner', 'manager', 'extra', 'user', 'admin']
    recipient: str | None
    status: Literal['pending', 'sending', 'sent', 'failed', 'suppressed']
    attempts: int
    error: ErrorCode | None
    updated: int


def recipients(db: sa.Connection, resource_id: str) -> Recipients:
    """The resource's own choice, otherwise the organization default."""
    managers, addresses = db.exec_driver_sql(
        """SELECT coalesce(r.managers,s.managers),coalesce(r.addresses,s.addresses) FROM mail_settings s
        LEFT JOIN resource_mail_settings r ON r.resource_id=?""",
        (resource_id,),
    ).one()
    return Recipients(managers=bool(managers), addresses=json.loads(addresses))


def erasure_notice(db: sa.Connection, *, user_id: str, administrator_id: str, booking_ids: Sequence[str]) -> None:
    """Drop all mail about an erased person and report freed slots without naming them.

    Call inside the erasure transaction after cancelling bookings and revoking grants, but before the
    owner links are removed. `booking_ids` are the future bookings whose slots the erasure freed.
    """
    values = {'user': user_id, 'admin': administrator_id, 'freed': json.dumps(list(booking_ids))}
    bookings = """SELECT booking_id FROM booking_intervals WHERE owner_id=:user
        UNION SELECT value FROM json_each(:freed)"""
    for statement in (
        f"""DELETE FROM mail_deliveries WHERE subject_id=:user OR (role!='extra' AND recipient=:user)
            OR booking_id IN ({bookings})""",
        'DELETE FROM mail_events WHERE user_id=:user',
        f"""DELETE FROM notification_outbox WHERE event_id IN
            (SELECT event_id FROM booking_audit WHERE booking_id IN ({bookings}))""",
        """INSERT INTO mail_events(kind,user_id,resource_id,booking_id)
            SELECT 'erasure',:admin,resource_id,booking_id FROM booking_intervals
            WHERE booking_id IN (SELECT value FROM json_each(:freed))""",
    ):
        db.execute(sa.text(statement), values)


def _addresses(values: list[str]) -> list[str]:
    try:
        return list(
            dict.fromkeys(validate_email(value, check_deliverability=False).normalized for value in values if value)
        )
    except EmailNotValidError:
        raise HTTPException(422, {'addresses': 'invalid'}) from None


def _manages(actor: Actor, resource_id: str | None) -> bool:
    return (
        actor.admin
        or actor.db.exec_driver_sql(
            'SELECT 1 FROM resource_access WHERE resource_id=? AND user_id=? AND manager', (resource_id, actor.id)
        ).first()
        is not None
    )


def _require_operator(actor: Actor) -> None:
    if (
        not actor.admin
        and not actor.db.exec_driver_sql(
            'SELECT 1 FROM resource_access WHERE user_id=? AND manager LIMIT 1', (actor.id,)
        ).first()
    ):
        raise HTTPException(403, 'denied')


def _audit(actor: Actor, target: str, action: str) -> None:
    actor.db.exec_driver_sql(
        'INSERT INTO resource_audit(actor,target,action) VALUES (?,?,?)', (actor.id, target, action)
    )


def _settings(actor: Actor, smtp: SMTP | None) -> MailSettings:
    organization = None
    if actor.admin:
        row = actor.db.exec_driver_sql('SELECT * FROM mail_settings').mappings().one()
        organization = OrganizationMail(
            version=row['version'],
            sender=row['sender'],
            sender_name=row['sender_name'],
            managers=bool(row['managers']),
            addresses=json.loads(row['addresses']),
            history_days=row['history_days'],
        )
    rows = actor.db.exec_driver_sql(
        """SELECT r.id,r.name,coalesce(m.version,0),m.managers,m.addresses FROM resources r
        LEFT JOIN resource_mail_settings m ON m.resource_id=r.id
        WHERE r.state!='archived' AND (? OR EXISTS(SELECT 1 FROM resource_access a
            WHERE a.resource_id=r.id AND a.user_id=? AND a.manager)) ORDER BY r.name,r.id""",
        (actor.admin, actor.id),
    )
    return MailSettings(
        admin=actor.admin,
        transport=smtp is not None,
        senders=smtp.senders if smtp is not None and actor.admin else [],
        organization=organization,
        resources=[
            ResourceMail(
                id=key,
                name=name,
                version=version,
                override=None
                if managers is None
                else Recipients(managers=bool(managers), addresses=json.loads(addresses)),
            )
            for key, name, version, managers, addresses in rows
        ],
    )


def notifications_router(scoped: Callable[[Request], AbstractContextManager[Actor]], smtp: SMTP | None) -> APIRouter:
    router = APIRouter(prefix='/api/v1/notifications')

    @router.get('/settings')
    def settings(request: Request, response: Response) -> MailSettings:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            _require_operator(actor)
            return _settings(actor, smtp)

    @router.put('/settings', status_code=204)
    def configure(request: Request, change: OrganizationMail) -> None:
        with scoped(request) as actor:
            if not actor.admin:
                raise HTTPException(403, 'denied')
            if change.sender is not None and (smtp is None or change.sender not in smtp.senders):
                raise HTTPException(422, {'sender': 'invalid'})
            addresses = _addresses(change.addresses)
            result = actor.db.exec_driver_sql(
                """UPDATE mail_settings SET sender=?,sender_name=?,managers=?,addresses=?,history_days=?,
                version=version+1 WHERE version=?""",
                (
                    change.sender,
                    change.sender_name,
                    change.managers,
                    json.dumps(addresses),
                    change.history_days,
                    change.version,
                ),
            )
            if not result.rowcount:
                raise HTTPException(409, 'changed')
            _audit(
                actor,
                'organization',
                f'mail.configure:managers={change.managers:d},addresses={len(addresses)},'
                f'history_days={change.history_days}',
            )

    @router.put('/resources/{resource_id}/settings', status_code=204)
    def configure_resource(request: Request, resource_id: str, change: ResourceChange) -> None:
        with scoped(request) as actor:
            if not _manages(actor, resource_id):
                raise HTTPException(403, 'denied')
            row = actor.db.exec_driver_sql(
                """SELECT coalesce(m.version,0) FROM resources r
                LEFT JOIN resource_mail_settings m ON m.resource_id=r.id WHERE r.id=? AND r.state!='archived'""",
                (resource_id,),
            ).first()
            if row is None or row[0] != change.version:
                raise HTTPException(409, 'changed')
            override = change.override
            addresses = None if override is None else _addresses(override.addresses)
            actor.db.exec_driver_sql(
                """INSERT INTO resource_mail_settings(resource_id,managers,addresses) VALUES (?,?,?)
                ON CONFLICT(resource_id) DO UPDATE SET
                managers=excluded.managers,addresses=excluded.addresses,version=version+1""",
                (
                    resource_id,
                    None if override is None else override.managers,
                    None if addresses is None else json.dumps(addresses),
                ),
            )
            summary = (
                'inherit' if override is None else f'managers={override.managers:d},addresses={len(addresses or [])}'
            )
            _audit(actor, resource_id, f'mail.configure:{summary}')

    @router.get('/deliveries')
    def deliveries(request: Request, response: Response) -> list[Delivery]:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            _require_operator(actor)
            rows = actor.db.exec_driver_sql(
                """SELECT d.id,CASE WHEN d.kind='booking' THEN a.action ELSE d.kind END AS event,
                d.resource_id,r.name AS resource,b.start_utc,b.end_utc,k.timezone,d.role,
                CASE WHEN d.role='extra' THEN d.recipient WHEN ? THEN u.email END AS recipient,
                d.status,d.attempts,d.error,d.updated
                FROM mail_deliveries d LEFT JOIN resources r ON r.id=d.resource_id
                LEFT JOIN booking_intervals b ON b.booking_id=d.booking_id
                LEFT JOIN bookings k ON k.booking_id=d.booking_id
                LEFT JOIN booking_audit a ON a.event_id=d.event_id
                LEFT JOIN users u ON u.id=d.recipient
                WHERE ? OR EXISTS(SELECT 1 FROM resource_access m
                    WHERE m.resource_id=d.resource_id AND m.user_id=? AND m.manager)
                ORDER BY d.created DESC,d.rowid DESC LIMIT 200""",
                (actor.admin, actor.admin, actor.id),
            )
            return [Delivery.model_validate(row, from_attributes=True) for row in rows]

    @router.post('/deliveries/{delivery_id}/retry', status_code=204)
    def retry(request: Request, delivery_id: str) -> None:
        with scoped(request) as actor:
            _require_operator(actor)
            row = actor.db.exec_driver_sql(
                'SELECT resource_id,status FROM mail_deliveries WHERE id=?', (delivery_id,)
            ).first()
            if row is not None and not _manages(actor, row.resource_id):
                raise HTTPException(403, 'denied')
            if row is None or row.status not in ('failed', 'suppressed'):
                raise HTTPException(409, 'changed')
            actor.db.exec_driver_sql(
                """UPDATE mail_deliveries SET status='pending',attempts=0,error=NULL,due=unixepoch(),
                updated=unixepoch() WHERE id=?""",
                (delivery_id,),
            )
            _audit(actor, row.resource_id or 'organization', f'mail.retry:{delivery_id}')

    return router
