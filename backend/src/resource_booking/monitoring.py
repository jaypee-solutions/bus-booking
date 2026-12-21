"""Privacy-safe logs, storage readiness and Prometheus metrics for one application process."""

import logging
import os
import re
import secrets
import threading
import time
import traceback

from collections import defaultdict
from collections.abc import Iterator
from copy import copy
from pathlib import Path
from typing import Literal

import sqlalchemy as sa

from fastapi import FastAPI, Request, Response
from pydantic import SecretStr
from pythonjsonlogger.core import LogData
from pythonjsonlogger.json import JsonFormatter
from sqlalchemy.exc import DBAPIError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_logger = logging.getLogger(__name__)

_REDACTIONS = (
    # Tracebacks and task reprs rendered into a message quote exception values.
    (re.compile(r'Traceback \(most recent call last\).*', re.DOTALL), 'Traceback omitted'),
    (re.compile(r'exception=.*', re.DOTALL), 'exception=[redacted]'),
    # credentials in a URL authority
    (re.compile(r'://[^/\s"\'@]+@'), '://[redacted]@'),
    # query strings, with or without a scheme and host, and URL fragments
    (re.compile(r'\?[^\s"\'<>)\]]+'), '?[redacted]'),
    (re.compile(r'(://[^\s"\'#]*)#[^\s"\'<>)\]]+'), r'\1#[redacted]'),
    (
        re.compile(
            r'([\w-]*(?:token|secret|password|cookie|session|authorization)["\']?\s*[=:]\s*)'
            r'(?:(?:bearer|basic)\s+)?["\']?[^\s,;"\']+',
            re.IGNORECASE,
        ),
        r'\1[redacted]',
    ),
    (re.compile(r'\b(bearer|basic)\s+[\w.~+/=-]{8,}', re.IGNORECASE), r'\1 [redacted]'),
    # JSON web tokens
    (re.compile(r'eyJ[\w-]+\.[\w-]+\.[\w-]*'), '[redacted]'),
    # email addresses, also percent-encoded in a path
    (re.compile(r'[\w.+-]+(?:@|%40)[\w-]+(?:\.[\w-]+)+'), '[redacted]'),
)
_LOG_FIELDS = (
    'asctime',
    'levelname',
    'name',
    'message',
    'exc_info',
    'stack_info',
    'method',
    'route',
    'status',
    'duration_ms',
)

_REQUESTS = 'resource_booking_http_requests_total'
_DURATION = 'resource_booking_http_request_duration_seconds'
_OUTBOX = 'resource_booking_outbox_messages_total'
_CLEANUP_RUNS = 'resource_booking_cleanup_runs_total'
_CLEANUP_REMOVED = 'resource_booking_cleanup_records_removed_total'
_FAMILIES = {
    _REQUESTS: ('counter', 'HTTP requests by route template.'),
    _DURATION: ('summary', 'Time spent serving HTTP requests.'),
    _OUTBOX: ('counter', 'Notification delivery attempts by outcome.'),
    _CLEANUP_RUNS: ('counter', 'Retention cleanup runs by outcome.'),
    _CLEANUP_REMOVED: ('counter', 'Records removed by retention cleanup.'),
}
# Any other method is client-controlled text and must not become a label.
_METHODS = frozenset({'DELETE', 'GET', 'HEAD', 'OPTIONS', 'PATCH', 'POST', 'PUT'})
_PROBES = frozenset({'/healthz', '/metrics'})

# Samples are keyed by (family, sample suffix, labels). Outcomes start at zero so that alerts see the first failure.
_samples: defaultdict[tuple[str, str, str], float] = defaultdict(
    float,
    {
        **{(_OUTBOX, '', f'{{outcome="{outcome}"}}'): 0 for outcome in ('delivered', 'retried', 'failed')},
        **{(_CLEANUP_RUNS, '', f'{{outcome="{outcome}"}}'): 0 for outcome in ('succeeded', 'failed')},
        (_CLEANUP_REMOVED, '', ''): 0,
    },
)
_lock = threading.Lock()
_started = time.time()


def _scrub(text: str) -> str:
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def _describe(error: BaseException | None, seen: set[int]) -> Iterator[str]:
    """Name exception types and code locations; messages and local values may carry personal data."""
    if error is None or id(error) in seen:
        return
    seen.add(id(error))
    yield from _describe(error.__cause__ or (None if error.__suppress_context__ else error.__context__), seen)
    for frame, line in traceback.walk_tb(error.__traceback__):
        yield f'{frame.f_code.co_filename}:{line} in {frame.f_code.co_name}'
    yield f'{type(error).__module__}.{type(error).__qualname__}'
    if isinstance(error, BaseExceptionGroup):
        for inner in error.exceptions:
            yield from _describe(inner, seen)


class LogFormatter(JsonFormatter):
    """One JSON object per record, restricted to known fields and scrubbed of private values."""

    def format(self, record: logging.LogRecord) -> str:
        """Reduce exceptions passed as the message or as its arguments to their type name."""
        args = record.args
        if isinstance(record.msg, BaseException):
            record = copy(record)
            record.msg = type(record.msg).__name__
        elif isinstance(args, tuple) and any(isinstance(arg, BaseException) for arg in args):
            record = copy(record)
            record.args = tuple(type(arg).__name__ if isinstance(arg, BaseException) else arg for arg in args)
        return super().format(record)

    def formatException(self, ei) -> str:
        return '\n'.join(_describe(ei[1], set()))

    def process_log_record(self, log_data: LogData) -> LogData:
        """Drop unknown fields, which libraries fill with arbitrary objects, and scrub the text of the others."""
        return {
            key: _scrub(value) if isinstance(value := log_data[key], str) else value
            for key in _LOG_FIELDS
            if key in log_data
        }


def _add(family: str, suffix: str, labels: str, amount: float) -> None:
    with _lock:
        _samples[family, suffix, labels] += amount


def record_outbox(outcome: Literal['delivered', 'retried', 'failed'], count: int = 1) -> None:
    """Count notification delivery attempts; `failed` means delivery was given up."""
    _add(_OUTBOX, '', f'{{outcome="{outcome}"}}', count)


def record_cleanup(outcome: Literal['succeeded', 'failed'], removed: int = 0) -> None:
    """Count one retention cleanup run and the records it removed."""
    _add(_CLEANUP_RUNS, '', f'{{outcome="{outcome}"}}', 1)
    _add(_CLEANUP_REMOVED, '', '', removed)


def storage_ready(engine: sa.Engine) -> bool:
    """Whether the existing on-volume database accepts a write transaction in WAL mode."""
    # SQLite silently opens a write-protected database read-only and creates write-protected WAL files, which keep the
    # database unwritable after the permissions are restored. Refuse before opening it.
    if not os.access(Path.from_uri(str(engine.url.database)), os.W_OK):
        return False
    try:
        with engine.connect() as database:
            database.exec_driver_sql('BEGIN IMMEDIATE')
            return database.exec_driver_sql('PRAGMA journal_mode').scalar_one() == 'wal'
    except DBAPIError:
        return False


class _RequestMonitor:
    """Count and log requests by route template; never by path, query, header or client."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        status = 500
        started = time.perf_counter()

        async def observe(message: Message) -> None:
            nonlocal status
            if message['type'] == 'http.response.start':
                status = message['status']
            await send(message)

        try:
            await self.app(scope, receive, observe)
        finally:
            duration = time.perf_counter() - started
            method = scope['method'] if scope['method'] in _METHODS else 'OTHER'
            route = getattr(scope.get('route'), 'path_format', 'unmatched')
            labels = f'{{method="{method}",route="{route}"}}'
            _add(_REQUESTS, '', f'{{method="{method}",route="{route}",status="{status}"}}', 1)
            _add(_DURATION, '_count', labels, 1)
            _add(_DURATION, '_sum', labels, duration)
            # Successful probes arrive every few seconds and say nothing.
            if status >= 400 or route not in _PROBES:
                _logger.info(
                    'HTTP request',
                    extra={
                        'method': method,
                        'route': route,
                        'status': status,
                        'duration_ms': round(duration * 1000, 1),
                    },
                )


def _render(engine: sa.Engine) -> str:
    with _lock:
        samples = sorted(_samples.items())
    lines = []
    for family, (kind, description) in _FAMILIES.items():
        lines += [f'# HELP {family} {description}', f'# TYPE {family} {kind}']
        lines += [f'{name}{suffix}{labels} {value}' for (name, suffix, labels), value in samples if name == family]
    for name, description, value in (
        ('resource_booking_storage_ready', 'Whether the database is writable.', int(storage_ready(engine))),
        ('process_start_time_seconds', 'Start time of the process since the Unix epoch.', _started),
    ):
        lines += [f'# HELP {name} {description}', f'# TYPE {name} gauge', f'{name} {value}']
    return '\n'.join(lines) + '\n'


def install_monitoring(app: FastAPI, engine: sa.Engine, metrics_token: SecretStr | None) -> None:
    """Observe every request and, if the operator configured a token, serve `/metrics` to its bearer."""
    app.add_middleware(_RequestMonitor)
    if metrics_token is None:
        return
    expected = f'Bearer {metrics_token.get_secret_value()}'.encode()

    @app.get('/metrics', include_in_schema=False)
    def metrics(request: Request) -> Response:
        if not secrets.compare_digest(request.headers.get('authorization', '').encode(), expected):
            return Response(status_code=401, headers={'WWW-Authenticate': 'Bearer', 'Cache-Control': 'no-store'})
        return Response(
            _render(engine),
            media_type='text/plain; version=0.0.4',
            headers={'Cache-Control': 'no-store'},
        )
