"""Resource Booking application wiring and storage readiness."""

import sqlite3

from contextlib import closing

import sqlalchemy as sa

from fastapi import FastAPI, Response, status
from pydantic import DirectoryPath, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.exc import DBAPIError

from resource_booking.admin import PocketID, admin_router


class Settings(BaseSettings):
    """Runtime configuration supplied by the operator."""

    model_config = SettingsConfigDict(env_prefix='RESOURCE_BOOKING_')

    data_dir: DirectoryPath = Field(default=...)
    host: str = '127.0.0.1'
    port: int = Field(default=8000, ge=1, le=65535)
    pocket_id: PocketID | None = None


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
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    if settings.pocket_id is not None:
        app.include_router(admin_router(settings.pocket_id, engine))

    @app.get('/healthz')
    def health(response: Response) -> dict[str, str]:
        try:
            with engine.connect() as database:
                database.exec_driver_sql('BEGIN IMMEDIATE')
                if database.exec_driver_sql('PRAGMA journal_mode').scalar_one() == 'wal':
                    return {'status': 'healthy'}
        except DBAPIError:
            pass
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {'status': 'unhealthy'}

    return app
