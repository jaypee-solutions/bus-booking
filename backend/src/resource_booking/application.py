"""Resource Booking application wiring and storage readiness."""

import sqlite3

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from typing import Literal

import sqlalchemy as sa

from fastapi import FastAPI, Response, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, DirectoryPath, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from resource_booking.delivery import delivery_worker
from resource_booking.identity import PocketID, identity_router
from resource_booking.mail import SMTP
from resource_booking.monitoring import install_monitoring, storage_ready
from resource_booking.privacy import cleanup_worker


class Settings(BaseSettings):
    """Runtime configuration supplied by the operator."""

    model_config = SettingsConfigDict(env_prefix='RESOURCE_BOOKING_')

    data_dir: DirectoryPath = Field(default=...)
    host: str = '127.0.0.1'
    port: int = Field(default=8000, ge=1, le=65535)
    pocket_id: PocketID | None = None
    frontend_dir: DirectoryPath | None = None
    metrics_token: SecretStr | None = Field(default=None, min_length=1)
    smtp: SMTP | None = None


class ServiceHealth(BaseModel):
    """Public service availability without operator diagnostics."""

    status: Literal['healthy', 'unhealthy']


def create_app(settings: Settings) -> FastAPI:
    """Initialize the volume once and probe the existing database on every request."""
    # Keep the on-volume name stable so upgrades never open a second, empty database.
    path = settings.data_dir.resolve() / 'bus-booking.sqlite3'
    with closing(sqlite3.connect(path)) as connection:
        connection.execute('PRAGMA journal_mode=WAL').fetchone()

    # Reopen by name so a lost mount cannot be hidden by a cached connection or a new file.
    engine = sa.create_engine(
        sa.URL.create('sqlite', database=path.as_uri(), query={'uri': 'true', 'mode': 'rw'}),
        poolclass=sa.pool.NullPool,
        connect_args={'timeout': 1},
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        with cleanup_worker(engine, settings.data_dir), delivery_worker(engine, settings.smtp):
            yield

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.include_router(
        identity_router(settings.pocket_id, engine, settings.frontend_dir, settings.smtp, settings.data_dir)
    )
    install_monitoring(app, engine, settings.metrics_token)

    @app.get('/healthz', include_in_schema=False)
    @app.get('/api/v1/status', responses={503: {'model': ServiceHealth}})
    def health(response: Response) -> ServiceHealth:
        response.headers['Cache-Control'] = 'no-store'
        if storage_ready(engine):
            return ServiceHealth(status='healthy')
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ServiceHealth(status='unhealthy')

    if settings.frontend_dir is not None:
        site = settings.frontend_dir
        app.mount('/assets', StaticFiles(directory=site / 'assets'))

        # Register browser routes explicitly: unknown API and identity URLs must stay errors.
        @app.get('/', include_in_schema=False)
        @app.get('/status', include_in_schema=False)
        @app.get('/calendar', include_in_schema=False)
        @app.get('/bookings', include_in_schema=False)
        def start_page() -> FileResponse:
            return FileResponse(site / 'index.html', headers={'Cache-Control': 'no-cache'})

    return app
