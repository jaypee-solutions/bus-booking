"""SMTP transport, German mail copy and private iCalendar files."""

import smtplib
import ssl

from datetime import UTC, datetime
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate
from typing import Literal, Self
from zoneinfo import ZoneInfo

from email_validator import validate_email
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

type Kind = Literal['timed', 'open', 'all_day']
type Failure = Literal['connection', 'transient', 'rejected']

TEXT = {
    'subject': {
        'created': 'Buchung bestätigt',
        'updated': 'Buchung geändert',
        'cancelled': 'Buchung storniert',
        'access': 'Buchungszugriff entzogen',
        'suspend': 'Konto gesperrt',
        'reactivate': 'Konto wieder freigegeben',
        'erasure': 'Zeitraum wieder frei',
    },
    'owner': {
        'created': 'Deine Buchung ist bestätigt.',
        'updated': 'Deine Buchung wurde geändert.',
        'cancelled': 'Deine Buchung wurde storniert.',
    },
    'other': {
        'created': 'Es gibt eine neue Buchung.',
        'updated': 'Eine Buchung wurde geändert.',
        'cancelled': 'Eine Buchung wurde storniert.',
    },
    'access': 'Eine Person hat den Buchungszugriff verloren. Diese Buchungen bleiben bestehen, bitte prüfe sie:',
    'suspend': 'Dein Konto wurde gesperrt. Bei Rückfragen wende dich bitte an die Administration.',
    'reactivate': 'Dein Konto wurde wieder freigegeben.',
    'erasure': 'Nach einer Datenlöschung ist dieser Zeitraum wieder frei.',
    'resource': 'Ressource',
    'period': 'Zeitraum',
    'purpose': 'Zweck',
    'group': 'Nutzergruppe',
    'reason': 'Begründung',
    'changes': 'Geändert',
    'changed': {
        'interval': 'Zeitraum',
        'purpose': 'Zweck',
        'group': 'Nutzergruppe',
        'owner': 'Person',
        'fields': 'Zusatzangaben',
    },
    'previous': 'Bisheriger Zeitraum',
    'clock': 'Uhr',
    'until': 'bis',
    'all_day': 'ganztägig',
    'open': 'offenes Ende',
    'footer': 'Diese Nachricht wurde automatisch versendet.',
}


class SMTP(BaseModel):
    """Operator-controlled transport. Only these sender addresses may be used."""

    model_config = ConfigDict(extra='forbid')

    host: str = Field(min_length=1)
    port: int = Field(default=587, ge=1, le=65535)
    security: Literal['starttls', 'tls', 'none'] = 'starttls'
    username: str | None = Field(default=None, min_length=1)
    password: SecretStr | None = None
    timeout: float = Field(default=10, gt=0, le=60)
    senders: list[str] = Field(min_length=1)

    @field_validator('senders')
    @classmethod
    def addresses(cls, value: list[str]) -> list[str]:
        return [validate_email(sender, check_deliverability=False).normalized for sender in value]

    @model_validator(mode='after')
    def credentials(self) -> Self:
        if (self.username is None) != (self.password is None):
            raise ValueError('Username and password belong together')
        if self.username is not None and self.security == 'none':
            raise ValueError('Credentials require transport encryption')
        return self


class DeliveryError(Exception):
    """A classified failure without server text, which may repeat addresses."""

    def __init__(self, code: Failure) -> None:
        super().__init__(code)
        self.code: Failure = code


def _connect(config: SMTP) -> smtplib.SMTP:
    if config.security == 'tls':
        return smtplib.SMTP_SSL(config.host, config.port, timeout=config.timeout, context=ssl.create_default_context())
    return smtplib.SMTP(config.host, config.port, timeout=config.timeout)


def _class(code: int) -> Failure:
    return 'rejected' if code >= 500 else 'transient'


def send(config: SMTP, message: EmailMessage) -> None:
    """Hand one message to the relay. Never falls back to an unencrypted connection."""
    try:
        with _connect(config) as client:
            if config.security == 'starttls':
                client.starttls(context=ssl.create_default_context())
            if config.username is not None and config.password is not None:
                client.login(config.username, config.password.get_secret_value())
            client.send_message(message)
    except smtplib.SMTPRecipientsRefused as error:
        raise DeliveryError(_class(min(code for code, _ in error.recipients.values()))) from error
    except smtplib.SMTPAuthenticationError as error:
        # Credentials are fixed by the operator, so the message itself can still be delivered later.
        raise DeliveryError('connection') from error
    except smtplib.SMTPResponseException as error:
        raise DeliveryError(_class(error.smtp_code)) from error
    except OSError as error:
        raise DeliveryError('connection') from error


def period(start: int, end: int, zone: str, kind: Kind) -> str:
    """Describe a half-open interval as people entered it: open and all-day ends name the last occupied day."""
    tz = ZoneInfo(zone)
    first, last = datetime.fromtimestamp(start, tz), datetime.fromtimestamp(end if kind == 'timed' else end - 1, tz)
    day, final = f'{first:%d.%m.%Y}', f'{last:%d.%m.%Y}'
    until, clock = TEXT['until'], TEXT['clock']
    if kind == 'all_day':
        text = day if day == final else f'{day} {until} {final}'
        text += f', {TEXT["all_day"]}'
    elif kind == 'open':
        text = f'{day} {first:%H:%M} {clock} {until} {final}, {TEXT["open"]}'
    elif day == final:
        text = f'{day} {first:%H:%M} {until} {last:%H:%M} {clock}'
    else:
        text = f'{day} {first:%H:%M} {clock} {until} {final} {last:%H:%M} {clock}'
    return f'{text} ({zone})'


def _escape(value: str) -> str:
    return value.replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,').replace('\r', '').replace('\n', '\\n')


def _fold(line: str) -> str:
    """Limit content lines to 75 octets without splitting a character."""
    parts, size = [''], 0
    for character in line:
        width = len(character.encode())
        if size + width > 75:
            parts.append('')
            size = 1
        parts[-1] += character
        size += width
    return '\r\n '.join(parts)


def _instant(value: int) -> str:
    return datetime.fromtimestamp(value, UTC).strftime('%Y%m%dT%H%M%SZ')


def calendar_file(
    *,
    booking: str,
    sequence: int,
    stamp: int,
    start: int,
    end: int,
    zone: str,
    kind: Kind,
    summary: str,
    organizer: str,
    attendee: str,
    cancelled: bool,
) -> str:
    """One event per booking: a stable UID plus a growing sequence replaces or removes the earlier entry."""
    if kind == 'all_day':
        tz = ZoneInfo(zone)
        times = [
            f'DTSTART;VALUE=DATE:{datetime.fromtimestamp(start, tz):%Y%m%d}',
            f'DTEND;VALUE=DATE:{datetime.fromtimestamp(end, tz):%Y%m%d}',
        ]
    else:
        times = [f'DTSTART:{_instant(start)}', f'DTEND:{_instant(end)}']
    lines = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//Resource Booking//DE',
        f'METHOD:{"CANCEL" if cancelled else "PUBLISH"}',
        'BEGIN:VEVENT',
        f'UID:{booking}@resource-booking',
        f'SEQUENCE:{sequence}',
        f'DTSTAMP:{_instant(stamp)}',
        *times,
        f'SUMMARY:{_escape(summary)}',
        f'STATUS:{"CANCELLED" if cancelled else "CONFIRMED"}',
        'CLASS:PRIVATE',
        f'ORGANIZER:mailto:{organizer}',
        f'ATTENDEE:mailto:{attendee}',
        'END:VEVENT',
        'END:VCALENDAR',
    ]
    return ''.join(_fold(line) + '\r\n' for line in lines)


def _single_line(value: str) -> str:
    """Header values must not contain line breaks."""
    return ' '.join(value.split())


def compose(
    *, sender: str, sender_name: str, recipient: str, subject: str, body: str, key: str, calendar: str | None
) -> EmailMessage:
    """Build a message whose identity stays the same across retries."""
    message = EmailMessage()
    message['From'] = Address(_single_line(sender_name), addr_spec=sender)
    message['To'] = recipient
    message['Subject'] = _single_line(subject)
    message['Date'] = formatdate()
    message['Message-ID'] = f'<{key}@{sender.rpartition("@")[2]}>'
    message['Auto-Submitted'] = 'auto-generated'
    message['Content-Language'] = 'de'
    message.set_content(f'{body}\n\n{TEXT["footer"]}\n')
    if calendar is not None:
        method = 'CANCEL' if '\r\nMETHOD:CANCEL\r\n' in calendar else 'PUBLISH'
        message.add_attachment(
            calendar.encode(),
            maintype='text',
            subtype='calendar',
            filename='buchung.ics',
            params={'method': method, 'charset': 'utf-8'},
        )
    return message
