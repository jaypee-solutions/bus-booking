"""Turn committed events into one delivery per recipient and send them with bounded retries.

Addresses, access and content are resolved when a message is sent, never when it is queued.
"""

import json
import logging
import threading

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Literal
from uuid import uuid4

import sqlalchemy as sa

from resource_booking.mail import SMTP, TEXT, DeliveryError, calendar_file, compose, period, send
from resource_booking.monitoring import record_outbox
from resource_booking.notifications import recipients

_logger = logging.getLogger(__name__)

_BACKOFF = (60, 300, 1800, 7200, 43200)
# A claimed delivery becomes due again if its worker died before recording the outcome.
_LEASE = 300


class _Withheld(Exception):
    """This recipient must not receive the message now; the status shows why."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class _Claim:
    id: str
    attempts: int
    message: EmailMessage


@contextmanager
def _writing(engine: sa.Engine) -> Generator[sa.Connection]:
    with engine.begin() as db:
        db.exec_driver_sql('PRAGMA foreign_keys=ON')
        db.exec_driver_sql('BEGIN IMMEDIATE')
        yield db


def _queue(
    db: sa.Connection,
    event: str,
    kind: str,
    role: str,
    recipient: str,
    *,
    subject: str | None,
    booking: str | None,
    resource: str | None,
) -> None:
    db.exec_driver_sql(
        """INSERT INTO mail_deliveries(id,event_id,kind,role,recipient,subject_id,booking_id,resource_id)
        VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(event_id,role,recipient) DO NOTHING""",
        (str(uuid4()), event, kind, role, recipient, subject, booking, resource),
    )


def _managers(db: sa.Connection, resource: str) -> list[str]:
    return list(
        db.exec_driver_sql('SELECT user_id FROM resource_access WHERE resource_id=? AND manager', (resource,)).scalars()
    )


def _queue_bookings(db: sa.Connection) -> None:
    events = db.exec_driver_sql(
        """SELECT o.event_id,a.booking_id,a.owner_id,p.owner_id AS former,b.resource_id
        FROM notification_outbox o JOIN booking_audit a USING(event_id) JOIN booking_intervals b USING(booking_id)
        LEFT JOIN booking_audit p ON p.booking_id=a.booking_id AND p.version=a.version-1
        ORDER BY o.rowid"""
    ).all()
    for event, booking, owner, former, resource in events:
        config = recipients(db, resource)
        owners = {user for user in (owner, former) if user is not None}
        for user in owners:
            # The newer event carries the current state, so an unsent older one would only repeat it.
            db.exec_driver_sql(
                """UPDATE mail_deliveries SET status='suppressed',error='superseded',updated=unixepoch()
                WHERE booking_id=? AND role='owner' AND recipient=? AND status IN ('pending','failed')""",
                (booking, user),
            )
        targets = [('owner', user) for user in owners]
        if config.managers:
            targets += [('manager', user) for user in _managers(db, resource) if user not in owners]
        targets += [('extra', address) for address in config.addresses]
        for role, recipient in targets:
            _queue(db, event, 'booking', role, recipient, subject=owner, booking=booking, resource=resource)
        db.exec_driver_sql('DELETE FROM notification_outbox WHERE event_id=?', (event,))


def _queue_others(db: sa.Connection) -> None:
    events = db.exec_driver_sql(
        'SELECT event_id,kind,user_id,resource_id,booking_id FROM mail_events ORDER BY rowid'
    ).all()
    for event, kind, user, resource, booking in events:
        if kind == 'access':
            for manager in _managers(db, resource):
                _queue(db, event, kind, 'manager', manager, subject=user, booking=None, resource=resource)
        elif kind == 'erasure':
            _queue(db, event, kind, 'admin', user, subject=None, booking=booking, resource=resource)
        else:
            _queue(db, event, kind, 'user', user, subject=user, booking=None, resource=None)
        db.exec_driver_sql('DELETE FROM mail_events WHERE event_id=?', (event,))


def _address(db: sa.Connection, user: str, *, suspended: bool = False) -> str:
    """The latest verified address of a bound identity. Only security notices reach suspended accounts."""
    row = db.exec_driver_sql('SELECT email,enabled FROM users WHERE id=? AND subject IS NOT NULL', (user,)).first()
    if row is None or row.email is None:
        raise _Withheld('unverified')
    if not row.enabled and not suspended:
        raise _Withheld('denied')
    return row.email


def _require_access(db: sa.Connection, user: str, resource: str, *, manager: bool = False) -> None:
    if not db.exec_driver_sql(
        """SELECT 1 FROM users u WHERE u.id=? AND (u.admin_until>unixepoch() OR EXISTS(
            SELECT 1 FROM resource_access a WHERE a.user_id=u.id AND a.resource_id=? AND a.manager>=?))""",
        (user, resource, manager),
    ).first():
        raise _Withheld('denied')


def _field(name: str, value: object) -> str:
    return f'{TEXT[name]}: {value}'


def _public_answers(db: sa.Connection, booking: str) -> list[str]:
    rows = db.exec_driver_sql('SELECT label,value FROM calendar_answers WHERE booking_id=? AND published', (booking,))
    lines = []
    for label, value in rows:
        answer = json.loads(value)
        lines.append(f'{label}: {("Nein", "Ja")[answer] if isinstance(answer, bool) else answer}')
    return lines


def _booking_mail(db: sa.Connection, delivery: sa.Row, sender: str) -> tuple[str, str, list[str], str | None]:
    row = db.exec_driver_sql(
        """SELECT b.owner_id,b.cancelled,b.start_utc,b.end_utc,d.timezone,d.kind,d.purpose,d.version,
        r.name AS resource,r.visibility,r.state,g.name AS group_name,a.action,a.changes,a.reason,a.occurred
        FROM booking_intervals b JOIN bookings d USING(booking_id) JOIN resources r ON r.id=b.resource_id
        JOIN booking_audit a ON a.booking_id=b.booking_id AND a.event_id=?
        LEFT JOIN booking_group_labels g USING(booking_id) WHERE b.booking_id=?""",
        (delivery.event_id, delivery.booking_id),
    ).one()
    start, end, kind = row.start_utc, row.end_utc, row.kind
    changes = json.loads(row.changes) if row.changes else {}
    # The audit summary records the interval as [old, new].
    previous = changes['interval'][0] if 'interval' in changes else None
    calendar = None
    if delivery.role == 'owner':
        address = _address(db, delivery.recipient)
        _require_access(db, delivery.recipient, delivery.resource_id)
        holder = delivery.recipient == row.owner_id
        # A former owner only learns that the slot they held is gone, never what it became.
        action = 'cancelled' if row.cancelled or not holder else row.action
        if not holder and previous:
            start, end, kind = *previous, 'timed'
        calendar = calendar_file(
            booking=delivery.booking_id,
            sequence=row.version,
            stamp=row.occurred,
            start=start,
            end=end,
            zone=row.timezone,
            kind=kind,
            summary=row.resource,
            organizer=sender,
            attendee=address,
            cancelled=action == 'cancelled',
        )
        intro, details = TEXT['owner'][action], holder
    elif delivery.role == 'manager':
        address = _address(db, delivery.recipient)
        _require_access(db, delivery.recipient, delivery.resource_id, manager=True)
        action, intro, details = row.action, TEXT['other'][row.action], True
    else:
        address = delivery.recipient
        if address not in recipients(db, delivery.resource_id).addresses:
            raise _Withheld('removed')
        action, intro, details = row.action, TEXT['other'][row.action], False
    lines = [intro, '', _field('resource', row.resource)]
    public = delivery.role == 'extra' and row.visibility == 'occupancy' and row.state == 'active'
    if delivery.role == 'owner' or details or public:
        lines.append(_field('period', period(start, end, row.timezone, kind)))
    if (details or public) and row.group_name:
        lines.append(_field('group', row.group_name))
    if public:
        lines += _public_answers(db, delivery.booking_id)
    if details:
        lines.append(_field('purpose', row.purpose))
        if previous:
            lines.append(_field('previous', period(previous[0], previous[1], row.timezone, 'timed')))
        if changes:
            lines.append(_field('changes', ', '.join(TEXT['changed'][key] for key in changes)))
        if row.reason:
            lines.append(_field('reason', row.reason))
    return address, f'{TEXT["subject"][action]}: {row.resource}', lines, calendar


def _slot(db: sa.Connection, condition: str, values: tuple[object, ...]) -> list[str]:
    rows = db.exec_driver_sql(
        """SELECT b.start_utc,b.end_utc,
        coalesce(d.timezone,r.timezone,(SELECT timezone FROM organization)) AS zone,coalesce(d.kind,'timed') AS kind
        FROM booking_intervals b JOIN resources r ON r.id=b.resource_id LEFT JOIN bookings d USING(booking_id)
        WHERE """
        + condition
        + ' ORDER BY b.start_utc',
        values,
    )
    return [_field('period', period(*row)) for row in rows]


def _access_mail(db: sa.Connection, delivery: sa.Row, resource: str) -> tuple[str, list[str]]:
    address = _address(db, delivery.recipient)
    _require_access(db, delivery.recipient, delivery.resource_id, manager=True)
    retained = _slot(
        db,
        """b.owner_id=? AND b.resource_id=? AND NOT b.cancelled AND b.end_utc>unixepoch()
        AND NOT EXISTS(SELECT 1 FROM resource_access a WHERE a.user_id=b.owner_id AND a.resource_id=b.resource_id)""",
        (delivery.subject_id, delivery.resource_id),
    )
    if not retained:
        raise _Withheld('resolved')
    return address, [TEXT['access'], '', _field('resource', resource), *retained]


def _render(db: sa.Connection, config: SMTP, delivery: sa.Row) -> EmailMessage:
    settings = db.exec_driver_sql('SELECT sender,sender_name FROM mail_settings').one()
    sender = settings.sender if settings.sender in config.senders else config.senders[0]
    resource = db.exec_driver_sql('SELECT name FROM resources WHERE id=?', (delivery.resource_id,)).scalar_one_or_none()
    calendar = None
    if delivery.kind == 'booking':
        address, subject, lines, calendar = _booking_mail(db, delivery, sender)
    else:
        subject = TEXT['subject'][delivery.kind]
        if resource is not None:
            subject = f'{subject}: {resource}'
        if delivery.kind == 'access':
            address, lines = _access_mail(db, delivery, resource or '')
        elif delivery.kind == 'erasure':
            address = _address(db, delivery.recipient)
            lines = [
                TEXT['erasure'],
                '',
                _field('resource', resource),
                *_slot(db, 'b.booking_id=?', (delivery.booking_id,)),
            ]
        else:
            address = _address(db, delivery.recipient, suspended=True)
            lines = [TEXT[delivery.kind]]
    return compose(
        sender=sender,
        sender_name=settings.sender_name,
        recipient=address,
        subject=subject,
        body='\n'.join(lines),
        key=delivery.id,
        calendar=calendar,
    )


def _claim(engine: sa.Engine, config: SMTP) -> _Claim | None:
    """Reserve the next due delivery. Withheld ones are recorded and skipped."""
    with _writing(engine) as db:
        while delivery := db.exec_driver_sql(
            """SELECT * FROM mail_deliveries WHERE status IN ('pending','sending') AND due<=unixepoch()
            ORDER BY due,rowid LIMIT 1"""
        ).first():
            try:
                message = _render(db, config, delivery)
            except _Withheld as withheld:
                db.exec_driver_sql(
                    "UPDATE mail_deliveries SET status='suppressed',error=?,updated=unixepoch() WHERE id=?",
                    (withheld.code, delivery.id),
                )
                continue
            db.exec_driver_sql(
                """UPDATE mail_deliveries SET status='sending',attempts=attempts+1,due=unixepoch()+?,
                updated=unixepoch() WHERE id=?""",
                (_LEASE, delivery.id),
            )
            return _Claim(delivery.id, delivery.attempts + 1, message)
    return None


def _attempt(engine: sa.Engine, config: SMTP, claim: _Claim) -> None:
    status, error, delay = 'sent', None, 0
    outcome: Literal['delivered', 'retried', 'failed'] = 'delivered'
    try:
        send(config, claim.message)
    except DeliveryError as failure:
        error = failure.code
        if error == 'rejected' or claim.attempts > len(_BACKOFF):
            status, outcome = 'failed', 'failed'
        else:
            status, outcome, delay = 'pending', 'retried', _BACKOFF[claim.attempts - 1]
        _logger.warning('Notification delivery failed: %s', error)
    record_outbox(outcome)
    with _writing(engine) as db:
        db.exec_driver_sql(
            """UPDATE mail_deliveries SET status=?,error=?,due=unixepoch()+?,updated=unixepoch()
            WHERE id=? AND status='sending' AND attempts=?""",
            (status, error, delay, claim.id, claim.attempts),
        )


def run_once(engine: sa.Engine, config: SMTP, stop: threading.Event | None = None) -> None:
    """Queue committed events, expire delivery history and attempt every due delivery once."""
    with _writing(engine) as db:
        _queue_bookings(db)
        _queue_others(db)
        db.exec_driver_sql(
            'DELETE FROM mail_deliveries WHERE created<=unixepoch()-86400*(SELECT history_days FROM mail_settings)'
        )
    while not (stop and stop.is_set()) and (claim := _claim(engine, config)):
        _attempt(engine, config, claim)


@contextmanager
def delivery_worker(engine: sa.Engine, config: SMTP | None, *, interval: float = 5) -> Generator[None]:
    """Deliver in a background thread while the application runs. Without SMTP, events stay queued."""
    if config is None:
        yield
        return
    stop = threading.Event()

    def work() -> None:
        while not stop.is_set():
            try:
                run_once(engine, config, stop)
            except Exception:  # the worker must survive storage outages
                # The application's log formatter omits exception messages, which may quote personal data.
                _logger.exception('Notification delivery pass failed')
            stop.wait(interval)

    thread = threading.Thread(target=work, name='mail-delivery', daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(config.timeout)
