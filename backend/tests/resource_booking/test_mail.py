"""Exercise the SMTP boundary and iCalendar output against a relay on a real socket."""

import email
import socket
import socketserver
import ssl
import threading

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from email import policy
from email.message import EmailMessage
from pathlib import Path
from typing import cast
from unittest import mock

import pytest

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import ValidationError

from resource_booking import mail
from resource_booking.mail import SMTP, DeliveryError, calendar_file, compose, period, send

SENDER = 'bus@example.org'
START = int(datetime(2095, 6, 10, 10, tzinfo=UTC).timestamp())
HOUR = 3600


class _Session(socketserver.StreamRequestHandler):
    def reply(self, text: str) -> None:
        self.wfile.write(text.encode() + b'\r\n')

    def handle(self) -> None:
        relay = cast('Relay', self.server)
        self.reply('220 relay.example ready')
        while line := self.rfile.readline():
            relay.commands.append(line.decode().rstrip())
            verb = line.split()[0].decode().upper()
            if verb in relay.replies:
                self.reply(relay.replies[verb])
            elif verb == 'EHLO':
                plain = relay.tls is not None and not isinstance(self.connection, ssl.SSLSocket)
                features = ['relay.example', *(['STARTTLS'] if plain else []), 'AUTH PLAIN']
                for number, feature in enumerate(features, 1):
                    self.reply(f'250{" " if number == len(features) else "-"}{feature}')
            elif verb == 'STARTTLS' and relay.tls is not None:
                self.reply('220 go ahead')
                self.connection = relay.tls.wrap_socket(self.connection, server_side=True)
                self.rfile = self.connection.makefile('rb')
                self.wfile = self.connection.makefile('wb', buffering=0)
            elif verb == 'AUTH':
                self.reply('235 accepted')
            elif verb == 'DATA':
                self.reply('354 end with a dot')
                data = b''
                while (part := self.rfile.readline()) not in (b'.\r\n', b''):
                    data += part[1:] if part.startswith(b'.') else part
                relay.messages.append(email.message_from_bytes(data, policy=policy.default))
                self.reply('250 queued')
            elif verb == 'QUIT':
                self.reply('221 bye')
                return
            else:
                self.reply('250 ok')


class Relay(socketserver.ThreadingTCPServer):
    """A minimal SMTP server that records what it accepts; `replies` overrides commands by verb."""

    daemon_threads = True

    def __init__(self, tls: ssl.SSLContext | None = None) -> None:
        super().__init__(('127.0.0.1', 0), _Session)
        self.tls = tls
        self.replies: dict[str, str] = {}
        self.commands: list[str] = []
        self.messages: list[EmailMessage] = []

    def config(self, **changes: object) -> SMTP:
        values = {'host': '127.0.0.1', 'port': self.server_address[1], 'security': 'none', 'senders': [SENDER]}
        return SMTP.model_validate({**values, **changes})


@contextmanager
def serving(tls: ssl.SSLContext | None = None) -> Iterator[Relay]:
    with Relay(tls) as server:
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
        try:
            yield server
        finally:
            server.shutdown()


@pytest.fixture
def relay() -> Iterator[Relay]:
    with serving() as server:
        yield server


@pytest.fixture
def certificate(tmp_path: Path) -> tuple[ssl.SSLContext, ssl.SSLContext]:
    """Server and trusting client contexts for a self-signed relay certificate."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'relay.example')])
    now = datetime.now(UTC)
    signed = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    public = signed.public_bytes(serialization.Encoding.PEM)
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    path = tmp_path / 'relay.pem'
    path.write_bytes(private + public)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(path)
    return server, ssl.create_default_context(cadata=public.decode())


def _message(calendar: str | None = None) -> EmailMessage:
    return compose(
        sender=SENDER,
        sender_name='Verein\nBuchung',
        recipient='guest@example.org',
        subject='Buchung bestätigt:\r\nSportbus',
        body='.Punkt am Zeilenanfang',
        key='delivery-1',
        calendar=calendar,
    )


def _calendar(*, cancelled: bool = False, **changes: object) -> str:
    values = {
        'booking': 'b-1',
        'sequence': 2,
        'stamp': START - HOUR,
        'start': START,
        'end': START + HOUR,
        'zone': 'Europe/Berlin',
        'kind': 'timed',
        'summary': 'Sportbus',
        'organizer': SENDER,
        'attendee': 'guest@example.org',
        'cancelled': cancelled,
    }
    return calendar_file(**{**values, **changes})


def test__send__delivers_private_calendar(relay: Relay) -> None:
    send(relay.config(), _message(_calendar()))

    (message,) = relay.messages
    assert message['From'] == 'Verein Buchung <bus@example.org>'
    assert message['To'] == 'guest@example.org'
    assert message['Subject'] == 'Buchung bestätigt: Sportbus'
    assert message['Message-ID'] == '<delivery-1@example.org>'
    assert message['Auto-Submitted'] == 'auto-generated'
    body = message.get_body(('plain',))
    assert body is not None
    assert body.get_content().splitlines()[:2] == ['.Punkt am Zeilenanfang', '']
    (attachment,) = message.iter_attachments()
    assert attachment.get_content_type() == 'text/calendar'
    assert attachment.get_filename() == 'buchung.ics'
    assert attachment['Content-Type'].params['method'] == 'PUBLISH'
    assert 'UID:b-1@resource-booking' in attachment.get_content()


def test__send__starttls_authenticates_only_after_encryption(
    certificate: tuple[ssl.SSLContext, ssl.SSLContext],
) -> None:
    server_tls, client_tls = certificate
    with serving(server_tls) as relay, mock.patch.object(mail.ssl, 'create_default_context', return_value=client_tls):
        config = relay.config(host='localhost', security='starttls', username='bus', password='secret')
        send(config, _message())
        verbs = [command.split()[0].upper() for command in relay.commands]
        assert verbs.index('STARTTLS') < verbs.index('AUTH')
        assert len(relay.messages) == 1

        relay.replies['AUTH'] = '535 bad credentials'
        with pytest.raises(DeliveryError) as error:
            send(config, _message())
        assert error.value.code == 'connection'


def test__send__never_downgrades_to_plaintext(relay: Relay) -> None:
    with pytest.raises(DeliveryError) as error:
        send(relay.config(security='starttls', username='bus', password='secret'), _message())
    assert error.value.code == 'connection'
    assert [command.split()[0].upper() for command in relay.commands] == ['EHLO', 'QUIT']


@pytest.mark.parametrize(
    ('replies', 'code'),
    [
        # a permanent recipient refusal will never succeed
        ({'RCPT': '550 unknown mailbox'}, 'rejected'),
        # a busy mailbox is worth another attempt
        ({'RCPT': '450 busy'}, 'transient'),
        ({'DATA': '451 try later'}, 'transient'),
        ({'DATA': '554 refused'}, 'rejected'),
        ({'MAIL': '553 sender not permitted'}, 'rejected'),
    ],
)
def test__send__classifies_relay_refusals(relay: Relay, replies: dict[str, str], code: str) -> None:
    relay.replies = replies
    with pytest.raises(DeliveryError) as error:
        send(relay.config(), _message())
    assert error.value.code == code
    assert relay.messages == []


@pytest.mark.parametrize('security', ['none', 'tls'])
def test__send__reports_connection_failures(relay: Relay, security: str) -> None:
    with socket.socket() as unused:
        unused.bind(('127.0.0.1', 0))
        port = unused.getsockname()[1]
    # implicit TLS against a plaintext relay fails in the handshake
    changes = {'port': port} if security == 'none' else {'security': 'tls'}
    relay.replies = {'EHLO': '421 not speaking TLS'}
    with pytest.raises(DeliveryError) as error:
        send(relay.config(**changes, timeout=1), _message())
    assert error.value.code == 'connection'


@pytest.mark.parametrize(
    'changes',
    [
        {'username': 'bus'},
        {'password': 'secret'},
        # credentials must never cross an unencrypted connection
        {'username': 'bus', 'password': 'secret', 'security': 'none'},
        {'senders': []},
        {'senders': ['not an address']},
        {'unknown': True},
    ],
)
def test__smtp__rejects_unsafe_configuration(changes: dict) -> None:
    with pytest.raises(ValidationError):
        SMTP.model_validate({'host': 'relay', 'senders': [SENDER], **changes})


@pytest.mark.parametrize(
    ('start', 'end', 'kind', 'expected'),
    [
        (START, START + HOUR, 'timed', '10.06.2095 12:00 bis 13:00 Uhr'),
        (START, START + 24 * HOUR, 'timed', '10.06.2095 12:00 Uhr bis 11.06.2095 12:00 Uhr'),
        # an open end runs to local midnight, which still belongs to the last day
        (START, START + 12 * HOUR, 'open', '10.06.2095 12:00 Uhr bis 10.06.2095, offenes Ende'),
        (START - 12 * HOUR, START + 12 * HOUR, 'all_day', '10.06.2095, ganztägig'),
        (START - 12 * HOUR, START + 36 * HOUR, 'all_day', '10.06.2095 bis 11.06.2095, ganztägig'),
    ],
)
def test__period(start: int, end: int, kind: mail.Kind, expected: str) -> None:
    assert period(start, end, 'Europe/Berlin', kind) == f'{expected} (Europe/Berlin)'


def test__calendar_file__publishes_utc_instants() -> None:
    assert _calendar().split('\r\n') == [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//Resource Booking//DE',
        'METHOD:PUBLISH',
        'BEGIN:VEVENT',
        'UID:b-1@resource-booking',
        'SEQUENCE:2',
        'DTSTAMP:20950610T090000Z',
        'DTSTART:20950610T100000Z',
        'DTEND:20950610T110000Z',
        'SUMMARY:Sportbus',
        'STATUS:CONFIRMED',
        'CLASS:PRIVATE',
        'ORGANIZER:mailto:bus@example.org',
        'ATTENDEE:mailto:guest@example.org',
        'END:VEVENT',
        'END:VCALENDAR',
        '',
    ]


def test__calendar_file__cancels_local_days_and_escapes_text() -> None:
    summary = 'Raum, Süd; "A\\B"\r\n' + 'ü' * 80
    text = _calendar(cancelled=True, start=START - 12 * HOUR, end=START + 36 * HOUR, kind='all_day', summary=summary)

    assert all(len(line.encode()) <= 75 for line in text.split('\r\n'))
    unfolded = text.replace('\r\n ', '')
    assert 'METHOD:CANCEL\r\n' in unfolded
    assert 'STATUS:CANCELLED\r\n' in unfolded
    assert 'DTSTART;VALUE=DATE:20950610\r\nDTEND;VALUE=DATE:20950612\r\n' in unfolded
    assert f'SUMMARY:Raum\\, Süd\\; "A\\\\B"\\n{"ü" * 80}\r\n' in unfolded
    (attachment,) = _message(text).iter_attachments()
    assert attachment['Content-Type'].params['method'] == 'CANCEL'
