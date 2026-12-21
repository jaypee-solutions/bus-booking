"""Storage readiness, metrics, redacted logs and the real service process."""

import json
import logging
import os
import socket
import sqlite3
import subprocess
import time

from collections import defaultdict
from collections.abc import Generator
from contextlib import closing
from pathlib import Path
from unittest import mock

import httpx2
import pytest
import sqlalchemy as sa

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from resource_booking import monitoring

AUTHORIZATION = {'Authorization': 'Bearer metrics-secret'}


@pytest.fixture(autouse=True)
def fresh_counters() -> Generator[None]:
    initial = defaultdict(float, {key: 0 for key in monitoring._samples if not key[2].startswith('{method=')})
    with mock.patch.object(monitoring, '_samples', initial):
        yield


@pytest.fixture
def database(tmp_path: Path) -> Path:
    path = tmp_path / 'volume' / 'bus-booking.sqlite3'
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as connection:
        connection.execute('PRAGMA journal_mode=WAL').fetchone()
        connection.execute('CREATE TABLE smoke (value TEXT)')
    return path


@pytest.fixture
def engine(database: Path) -> sa.Engine:
    return sa.create_engine(
        sa.URL.create('sqlite', database=database.as_uri(), query={'uri': 'true', 'mode': 'rw'}),
        poolclass=sa.pool.NullPool,
        connect_args={'timeout': 0},
    )


def monitored_client(engine: sa.Engine, token: str | None = 'metrics-secret') -> TestClient:
    app = FastAPI()
    router = APIRouter(prefix='/api/v1/things')

    @router.get('/{thing_id}')
    def thing(thing_id: str) -> str:
        if thing_id == 'broken':
            raise RuntimeError('member@example.org')
        return thing_id

    app.include_router(router)

    @app.get('/healthz')
    def health() -> str:
        return 'ok'

    monitoring.install_monitoring(app, engine, None if token is None else SecretStr(token))
    return TestClient(app, raise_server_exceptions=False)


def scrape(client: TestClient) -> dict[str, float]:
    response = client.get('/metrics', headers=AUTHORIZATION)
    assert response.status_code == 200
    return {
        series: float(value)
        for series, _, value in (line.rpartition(' ') for line in response.text.splitlines() if line[0] != '#')
    }


@pytest.mark.skipif(os.geteuid() == 0, reason='root ignores file permissions')
@pytest.mark.parametrize(
    ('protected', 'mode'),
    [
        # the database file is write-protected; SQLite would silently open it read-only
        ('bus-booking.sqlite3', 0o400),
        # the volume does not allow creating the WAL files
        ('.', 0o500),
    ],
)
def test__storage_ready__recovers_after_write_protection(
    database: Path, engine: sa.Engine, protected: str, mode: int
) -> None:
    path = database.parent / protected
    original = path.stat().st_mode
    path.chmod(mode)
    try:
        assert monitoring.storage_ready(engine) is False
    finally:
        path.chmod(original)
    assert monitoring.storage_ready(engine) is True
    with engine.begin() as connection:
        connection.exec_driver_sql("INSERT INTO smoke VALUES ('written')")


def test__storage_ready__recovers_after_lost_volume(database: Path, engine: sa.Engine) -> None:
    detached = database.parent.with_name('detached')
    database.parent.rename(detached)
    assert monitoring.storage_ready(engine) is False
    assert not database.parent.exists()
    detached.rename(database.parent)
    assert monitoring.storage_ready(engine) is True


def test__storage_ready__requires_wal(database: Path, engine: sa.Engine) -> None:
    with closing(sqlite3.connect(database)) as connection:
        connection.execute('PRAGMA journal_mode=DELETE').fetchone()
    assert monitoring.storage_ready(engine) is False


@pytest.mark.parametrize(
    ('token', 'headers', 'expected'),
    [
        # without a configured token there is no endpoint
        (None, AUTHORIZATION, 404),
        ('metrics-secret', {}, 401),
        ('metrics-secret', {'Authorization': 'Bearer wrong'}, 401),
        ('metrics-secret', {'Authorization': 'metrics-secret'}, 401),
        ('metrics-secret', AUTHORIZATION, 200),
    ],
)
def test__install_monitoring__protects_metrics(
    engine: sa.Engine, token: str | None, headers: dict[str, str], expected: int
) -> None:
    response = monitored_client(engine, token).get('/metrics', headers=headers)
    assert response.status_code == expected
    assert ('resource_booking' in response.text) is (expected == 200)
    assert 'set-cookie' not in response.headers


def test__install_monitoring__counts_requests_only(engine: sa.Engine) -> None:
    with monitored_client(engine) as client:
        samples = scrape(client)
    assert not any(series.startswith('resource_booking_http') for series in samples)


def test__install_monitoring__labels_requests_by_route_template(engine: sa.Engine) -> None:
    client = monitored_client(engine)
    client.get('/api/v1/things/member-4711?email=member@example.org')
    client.get('/api/v1/things/member-4712')
    client.get('/api/v1/things/broken')
    client.get('/private/member@example.org')
    client.request('PROPFIND', '/api/v1/things/member-4711')

    text = client.get('/metrics', headers=AUTHORIZATION).text
    assert 'member' not in text
    samples = scrape(client)
    route = 'route="/api/v1/things/{thing_id}"'
    assert samples[f'resource_booking_http_requests_total{{method="GET",{route},status="200"}}'] == 2
    assert samples[f'resource_booking_http_requests_total{{method="GET",{route},status="500"}}'] == 1
    assert samples[f'resource_booking_http_requests_total{{method="OTHER",{route},status="405"}}'] == 1
    assert samples['resource_booking_http_requests_total{method="GET",route="unmatched",status="404"}'] == 1
    assert samples[f'resource_booking_http_request_duration_seconds_count{{method="GET",{route}}}'] == 3
    assert samples[f'resource_booking_http_request_duration_seconds_sum{{method="GET",{route}}}'] > 0


def test__install_monitoring__logs_requests_without_identifiers(
    engine: sa.Engine, caplog: pytest.LogCaptureFixture
) -> None:
    client = monitored_client(engine)
    with caplog.at_level(logging.INFO, logger=monitoring.__name__):
        client.get('/healthz')
        client.get('/api/v1/things/member-4711?code=secret')

    [record] = [record for record in caplog.records if record.name == monitoring.__name__]
    logged = json.loads(monitoring.LogFormatter('%(message)s').format(record))
    assert logged.pop('duration_ms') >= 0
    assert logged == {
        'message': 'HTTP request',
        'method': 'GET',
        'route': '/api/v1/things/{thing_id}',
        'status': 200,
    }


def test__record_counters(engine: sa.Engine) -> None:
    client = monitored_client(engine)
    before = scrape(client)
    assert before['resource_booking_outbox_messages_total{outcome="failed"}'] == 0
    assert before['resource_booking_cleanup_runs_total{outcome="failed"}'] == 0

    monitoring.record_outbox('delivered', 3)
    monitoring.record_outbox('retried')
    monitoring.record_cleanup('succeeded', removed=5)
    monitoring.record_cleanup('failed')

    after = scrape(client)
    assert {series: value for series, value in after.items() if 'outbox' in series or 'cleanup' in series} == {
        'resource_booking_outbox_messages_total{outcome="delivered"}': 3,
        'resource_booking_outbox_messages_total{outcome="retried"}': 1,
        'resource_booking_outbox_messages_total{outcome="failed"}': 0,
        'resource_booking_cleanup_runs_total{outcome="succeeded"}': 1,
        'resource_booking_cleanup_runs_total{outcome="failed"}': 1,
        'resource_booking_cleanup_records_removed_total': 5,
    }


def test__install_monitoring__reports_storage_readiness(database: Path, engine: sa.Engine) -> None:
    client = monitored_client(engine)
    assert scrape(client)['resource_booking_storage_ready'] == 1
    database.unlink()
    assert scrape(client)['resource_booking_storage_ready'] == 0


def format_record(message: object, *args: object, extra: dict[str, object] | None = None) -> str:
    record = logging.getLogger('library').makeRecord(
        'library', logging.WARNING, __file__, 1, message, args, None, extra=extra
    )
    return monitoring.LogFormatter('%(levelname)s %(name)s %(message)s').format(record)


@pytest.mark.parametrize(
    ('message', 'secret'),
    [
        # URL errors from HTTP libraries carry the query with or without the host
        ('Retrying after connection broken by timeout: /token?code=s3cr3t', 's3cr3t'),
        ('404 Client Error for url: https://id.example.org/keys?kid=s3cr3t&x=1', 's3cr3t'),
        ('Cannot connect to smtp://mailer:s3cr3t@mail.example.org', 's3cr3t'),
        ('Unexpected redirect to https://app.example.org/#id_token_s3cr3t', 's3cr3t'),
        ('Authorization: Bearer s3cr3t', 's3cr3t'),
        ('rejected header Bearer s3cr3t-s3cr3t', 's3cr3t'),
        ('client_secret=s3cr3t', 's3cr3t'),
        ("{'password': 's3cr3t'}", 's3cr3t'),
        ('cookie: __Host-session=s3cr3t', 's3cr3t'),
        ('invalid eyJhbGci.eyJzdWIi.s3cr3t', 's3cr3t'),
        ('Recipient member@example.org refused', 'member'),
        ('GET /users/member%40example.org', 'member'),
        # Starlette hands Uvicorn a formatted startup traceback as the message
        ('Traceback (most recent call last):\n  File "x"\nValueError: s3cr3t', 's3cr3t'),
        ("Task exception was never retrieved\nfuture: <Task exception=ValueError('s3cr3t')>", 's3cr3t'),
    ],
)
def test__log_formatter__redacts_message(message: str, secret: str) -> None:
    logged = json.loads(format_record('%s', message))['message']
    assert secret not in logged
    assert 'redacted' in logged or 'omitted' in logged


def test__log_formatter__keeps_ordinary_message_and_known_fields() -> None:
    assert json.loads(format_record('Started %s', 'worker', extra={'payload': 'member'})) == {
        'levelname': 'WARNING',
        'name': 'library',
        'message': 'Started worker',
    }


@pytest.mark.parametrize(
    ('message', 'args', 'expected'),
    [
        (ValueError('s3cr3t'), (), 'ValueError'),
        ('Delivery failed: %s %s', (OSError('s3cr3t'), 2), 'Delivery failed: OSError 2'),
    ],
)
def test__log_formatter__names_exception_values(message: object, args: tuple[object, ...], expected: str) -> None:
    assert json.loads(format_record(message, *args))['message'] == expected


def raise_nested() -> None:
    try:
        raise KeyError('member-cause')
    except KeyError as error:
        raise ExceptionGroup('member-group', [ValueError('member-inner')]) from error


def format_error(error: BaseException | None) -> dict[str, str]:
    exc_info = (type(error), error, error.__traceback__) if error else (None, None, None)
    record = logging.getLogger('library').makeRecord('library', logging.ERROR, __file__, 1, 'Failed', (), exc_info)
    return json.loads(monitoring.LogFormatter('%(message)s').format(record))


def test__log_formatter__reports_exception_types_and_locations_only() -> None:
    with pytest.raises(ExceptionGroup) as caught:
        raise_nested()
    logged = format_error(caught.value)

    assert 'member' not in logged['exc_info']
    assert logged['exc_info'].splitlines()[-1] == 'builtins.ValueError'
    assert 'builtins.KeyError' in logged['exc_info']
    assert 'builtins.ExceptionGroup' in logged['exc_info']
    assert f'{__file__}:' in logged['exc_info']
    assert 'in raise_nested' in logged['exc_info']


def test__log_formatter__tolerates_missing_exception() -> None:
    assert format_error(None)['message'] == 'Failed'


def service_environment(directory: Path, **variables: str) -> dict[str, str]:
    inherited = {key: value for key, value in os.environ.items() if not key.startswith('RESOURCE_BOOKING_')}
    return {**inherited, 'RESOURCE_BOOKING_DATA_DIR': str(directory), **variables}


def test__service__single_worker_logs_structured_stdout_without_queries(tmp_path: Path) -> None:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    # An inherited worker count must not fork the single SQLite writer.
    environment = service_environment(tmp_path, RESOURCE_BOOKING_PORT=str(port), WEB_CONCURRENCY='4')
    with subprocess.Popen(['resource_booking'], env=environment, stdout=subprocess.PIPE, text=True) as process:
        try:
            deadline = time.monotonic() + 10
            with httpx2.Client(base_url=f'http://127.0.0.1:{port}', trust_env=False) as client:
                while True:
                    assert process.poll() is None, 'Service exited during startup'
                    try:
                        response = client.get('/missing?token=s3cr3t&email=erika@example.org')
                    except httpx2.ConnectError:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(0.05)
                    else:
                        break
                assert response.status_code == 404
                assert 'set-cookie' not in response.headers
        finally:
            process.terminate()
        output, _ = process.communicate(timeout=5)

    assert 's3cr3t' not in output
    assert 'erika' not in output
    records = [json.loads(line) for line in output.splitlines()]
    assert [r['message'] for r in records if r['message'].startswith('Started server process')] == [
        f'Started server process [{process.pid}]'
    ]


@pytest.mark.parametrize(
    ('variables', 'field'),
    [
        # a rejected value
        ({'RESOURCE_BOOKING_POCKET_ID': '{"client_secret": "s3cr3t"}'}, 'pocket_id.issuer'),
        # a value that cannot be parsed at all
        ({'RESOURCE_BOOKING_POCKET_ID': '{s3cr3t'}, 'pocket_id'),
    ],
)
def test__service__invalid_configuration_names_fields_without_values(
    tmp_path: Path, variables: dict[str, str], field: str
) -> None:
    result = subprocess.run(
        ['resource_booking'],
        env=service_environment(tmp_path, **variables),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 1
    assert 's3cr3t' not in result.stdout + result.stderr
    [record] = [json.loads(line) for line in result.stdout.splitlines()]
    assert record['message'].startswith('Invalid configuration: ')
    assert field in record['message']


def test__service__startup_failure_is_structured(tmp_path: Path) -> None:
    (tmp_path / 'bus-booking.sqlite3').mkdir()
    result = subprocess.run(
        ['resource_booking'],
        env=service_environment(tmp_path),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 1
    assert result.stderr == ''
    [record] = [json.loads(line) for line in result.stdout.splitlines()]
    assert record['message'] == 'Service failed'
    assert record['exc_info'].splitlines()[-1] == 'sqlite3.OperationalError'
