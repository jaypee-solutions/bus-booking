"""Service readiness and real-process restart checks."""

import os
import socket
import sqlite3
import subprocess
import time

from collections.abc import Generator
from contextlib import closing, contextmanager
from pathlib import Path

import httpx2
import pytest

from fastapi.testclient import TestClient
from pydantic import ValidationError

from resource_booking.application import Settings, create_app
from resource_booking.maintenance import offline


def test__settings__rejects_missing_volume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('RESOURCE_BOOKING_DATA_DIR', str(tmp_path / 'missing'))
    with pytest.raises(ValidationError, match='data_dir'):
        Settings()


def test__offline__excludes_other_operators(tmp_path: Path) -> None:
    with offline(tmp_path), pytest.raises(RuntimeError, match='Installation in use'), offline(tmp_path):
        pytest.fail('Two writers acquired the same installation')


def test__application__public_availability(tmp_path: Path) -> None:
    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        response = client.get('/api/v1/status')
        assert response.status_code == 200
        assert response.json() == {'status': 'healthy'}
        assert response.headers['cache-control'] == 'no-store'
        (tmp_path / 'bus-booking.sqlite3').unlink()
        unavailable = client.get('/api/v1/status')
        assert unavailable.status_code == 503
        assert unavailable.json() == {'status': 'unhealthy'}


def test__application__browser_routes(tmp_path: Path) -> None:
    site = tmp_path / 'site'
    assets = site / 'assets'
    assets.mkdir(parents=True)
    (site / 'index.html').write_text('<main>Resource Booking</main>')
    (assets / 'app.js').write_text('export {}')
    with TestClient(create_app(Settings(data_dir=tmp_path, frontend_dir=site, pocket_id=None))) as client:
        assert client.get('/').text == '<main>Resource Booking</main>'
        assert client.get('/status').text == '<main>Resource Booking</main>'
        assert client.get('/api/v1/session').json() == {'state': 'disabled', 'verified': False}
        assert client.get('/login').status_code == 404
        assert client.get('/assets/app.js').text == 'export {}'
        assert client.get('/healthz').json() == {'status': 'healthy'}
        assert client.post('/api/v1/status').status_code == 405


@pytest.mark.parametrize(
    'path', ['/api/v1/missing', '/admin/callback', '/admin/backchannel-logout', '/assets/missing.js']
)
def test__application__missing_routes_are_not_browser_pages(tmp_path: Path, path: str) -> None:
    (tmp_path / 'assets').mkdir()
    (tmp_path / 'index.html').write_text('<main>Resource Booking</main>')
    with TestClient(create_app(Settings(data_dir=tmp_path, frontend_dir=tmp_path, pocket_id=None))) as client:
        assert client.get(path, headers={'Accept': 'text/html'}).status_code == 404


def test__application__health_tracks_storage(tmp_path: Path) -> None:
    path = tmp_path / 'bus-booking.sqlite3'
    with TestClient(create_app(Settings(data_dir=tmp_path))) as client:
        assert client.get('/healthz').status_code == 200
        with closing(sqlite3.connect(path)) as database:
            database.execute('BEGIN IMMEDIATE')
            assert client.get('/healthz').status_code == 503
            database.rollback()
            database.execute('PRAGMA journal_mode=DELETE')
            assert client.get('/healthz').status_code == 503
            database.execute('PRAGMA journal_mode=WAL')
            assert client.get('/healthz').status_code == 200

        path.unlink()
        response = client.get('/healthz')
        assert response.status_code == 503
        assert response.json() == {'status': 'unhealthy'}
        assert not path.exists()


@contextmanager
def running_service(directory: Path) -> Generator[None]:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    env = {
        **os.environ,
        'RESOURCE_BOOKING_DATA_DIR': str(directory),
        'RESOURCE_BOOKING_HOST': '127.0.0.1',
        'RESOURCE_BOOKING_PORT': str(port),
    }
    env.pop('RESOURCE_BOOKING_POCKET_ID', None)
    with subprocess.Popen(['resource_booking'], env=env) as process:
        try:
            deadline = time.monotonic() + 10
            with httpx2.Client(trust_env=False) as client:
                while True:
                    assert process.poll() is None, 'Service exited during startup'
                    try:
                        response = client.get(f'http://127.0.0.1:{port}/healthz')
                    except httpx2.ConnectError:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(0.05)
                    else:
                        assert response.status_code == 200
                        assert response.json() == {'status': 'healthy'}
                        break
            yield
        finally:
            process.terminate()
            process.wait(timeout=5)


def test__application__restart_preserves_committed_state(tmp_path: Path) -> None:
    path = tmp_path / 'bus-booking.sqlite3'
    with running_service(tmp_path), closing(sqlite3.connect(path)) as database:
        assert database.execute('PRAGMA journal_mode').fetchone() == ('wal',)
        assert database.execute('SELECT * FROM identity_audit').fetchall() == []
        database.execute('CREATE TABLE smoke (value TEXT)')
        database.execute("INSERT INTO smoke VALUES ('committed')")
        database.commit()

    with running_service(tmp_path), closing(sqlite3.connect(path)) as database:
        assert database.execute('PRAGMA journal_mode').fetchone() == ('wal',)
        assert database.execute('SELECT value FROM smoke').fetchall() == [('committed',)]
