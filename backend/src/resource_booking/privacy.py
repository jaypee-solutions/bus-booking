"""Privacy operations and the erasure ledger that survives a rolled back or restored database.

Every change is written to `<data_dir>/privacy/ledger.json` before the database commits it, and the
database records which markers it holds. A crash in between, or a restore of an older backup, leaves a
marker unrecorded so that `run_cleanup` applies it again before anything is served.
"""

import json
import logging
import os
import tempfile
import threading
import time

from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Literal
from uuid import uuid4

import sqlalchemy as sa

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from resource_booking.erasure import Erasure, ErasurePreview, erase, preview, scope
from resource_booking.monitoring import record_cleanup
from resource_booking.retention import RetentionPolicy, apply_retention, read_policy, store_policy
from resource_booking.users import Actor

_logger = logging.getLogger(__name__)


class Marker(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    id: str
    at: int
    change: Erasure | RetentionPolicy


_LEDGER = TypeAdapter(list[Marker])


class RetentionView(RetentionPolicy):
    # Owned by the notification settings; shown here so that every clock is visible in one place.
    notification_days: int


class ErasureConfirmation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    version: int
    identity_verified: Literal[True]
    contacts_reviewed: Literal[True]
    remove_contacts: list[str] = Field(max_length=1000)


def ledger_path(data_dir: Path) -> Path:
    return data_dir / 'privacy' / 'ledger.json'


def _read(path: Path) -> list[Marker]:
    """A damaged ledger raises: serving without it could bring erased people back."""
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return []
    return _LEDGER.validate_json(content)


def _sync(directory: Path) -> None:
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write(path: Path, markers: list[Marker]) -> None:
    """Replace the ledger atomically and durably; a power loss keeps either the old or the new one."""
    try:
        path.parent.mkdir(mode=0o700)
    except FileExistsError:
        pass
    else:
        _sync(path.parent.parent)
    descriptor, name = tempfile.mkstemp(dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'wb') as file:
            file.write(_LEDGER.dump_json(markers))
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    _sync(path.parent)


def _apply(db: sa.Connection, marker: Marker) -> set[str]:
    users: set[str] = set()
    if isinstance(marker.change, RetentionPolicy):
        store_policy(db, marker.change)
    else:
        users = erase(db, marker.change)
    db.exec_driver_sql('INSERT INTO privacy_markers (id) VALUES (?)', (marker.id,))
    return users


def _record(db: sa.Connection, path: Path, change: Erasure | RetentionPolicy) -> set[str]:
    """Write ahead: once a marker is durable, the change happens even if this transaction is lost."""
    marker = Marker(id=str(uuid4()), at=int(time.time()), change=change)
    _write(path, [*_read(path), marker])
    return _apply(db, marker)


def _reconcile(db: sa.Connection, path: Path) -> None:
    """Apply missing markers, then retire those that no restorable copy predates."""
    markers = _read(path)
    applied = set(db.exec_driver_sql('SELECT id FROM privacy_markers').scalars())
    if applied and not path.exists():
        raise RuntimeError('Missing privacy ledger')
    missing = [marker for marker in markers if marker.id not in applied]
    for marker in missing:
        _apply(db, marker)
    if missing:
        _logger.warning('Reapplied %d privacy markers', len(missing))
    horizon = time.time() - read_policy(db).marker_days * 86400
    # A marker applied just now stays until that is committed.
    kept = [marker for marker in markers if marker.at > horizon or marker.id not in applied]
    # The file exists from the first run on, so that a backup never has to guess whether one is missing.
    if len(kept) < len(markers) or not path.exists():
        _write(path, kept)
    db.exec_driver_sql(
        'DELETE FROM privacy_markers WHERE id NOT IN (SELECT value FROM json_each(?))',
        (json.dumps([marker.id for marker in kept]),),
    )


def merge_ledger(data_dir: Path, source: Path) -> None:
    """Add the markers of a backed up ledger copy without forgetting newer ones. The service must be stopped."""
    path = ledger_path(data_dir)
    markers = {marker.id: marker for marker in (*_LEDGER.validate_json(source.read_bytes()), *_read(path))}
    _write(path, sorted(markers.values(), key=lambda marker: marker.at))


def run_cleanup(engine: sa.Engine, data_dir: Path) -> None:
    """Reconcile with the ledger and apply retention in one repeatable write transaction."""
    try:
        with engine.begin() as db:
            db.exec_driver_sql('PRAGMA foreign_keys=ON')
            db.exec_driver_sql('BEGIN IMMEDIATE')
            _reconcile(db, ledger_path(data_dir))
            removed = apply_retention(db)
    except Exception:
        record_cleanup('failed')
        raise
    record_cleanup('succeeded', removed=removed)


@contextmanager
def cleanup_worker(engine: sa.Engine, data_dir: Path, *, interval: float = 3600) -> Generator[None]:
    """Clean up before serving, failing closed, and then periodically in the background."""
    run_cleanup(engine, data_dir)
    stop = threading.Event()

    def repeat() -> None:
        while not stop.wait(interval):
            try:
                run_cleanup(engine, data_dir)
            except Exception:
                _logger.exception('Retention cleanup failed')

    thread = threading.Thread(target=repeat, name='cleanup', daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def _audit(db: sa.Connection, actor: str | None, action: str) -> None:
    db.exec_driver_sql('INSERT INTO user_audit(actor,action) VALUES (?,?)', (actor, action))


def _account(actor: Actor, user_id: str) -> sa.Row | None:
    return actor.db.exec_driver_sql('SELECT * FROM users WHERE id=?', (user_id,)).first()


def _responsible(actor: Actor, user_id: str) -> str:
    """The acting administrator, or another one if they erase themselves; the last one has to stay."""
    if user_id != actor.id:
        return actor.id
    other = actor.db.exec_driver_sql(
        """SELECT id FROM users WHERE enabled AND subject IS NOT NULL AND id!=? AND admin_until>unixepoch()
        ORDER BY id LIMIT 1""",
        (user_id,),
    ).scalar_one_or_none()
    if other is None:
        raise HTTPException(409, 'last_admin')
    return other


def _erase(actor: Actor, path: Path, user_id: str, confirmation: ErasureConfirmation) -> None:
    if not actor.verified:
        raise HTTPException(403, 'proof')
    user = _account(actor, user_id)
    if user is None:
        # Repeating a completed request succeeds.
        if not any(isinstance(m.change, Erasure) and user_id in m.change.users for m in _read(path)):
            raise HTTPException(404, 'missing')
        return
    if user.version != confirmation.version:
        raise HTTPException(409, 'changed')
    erasure = scope(actor.db, user, confirmation.remove_contacts, _responsible(actor, user_id))
    if erasure is None:
        raise HTTPException(409, 'changed')
    erased = _record(actor.db, path, erasure)
    _audit(actor.db, None if actor.id in erased else actor.id, 'privacy.erasure')
    for account in erased:
        actor.revoke(account)


def privacy_router(authorize: Callable[[Request], AbstractContextManager[Actor]], data_dir: Path) -> APIRouter:
    """`authorize` must admit Organization Admins only and hold the write lock for writes."""
    router = APIRouter(prefix='/api/v1/privacy')
    path = ledger_path(data_dir)

    @router.get('/retention')
    def retention(request: Request, response: Response) -> RetentionView:
        response.headers['Cache-Control'] = 'no-store'
        with authorize(request) as actor:
            days = actor.db.exec_driver_sql('SELECT history_days FROM mail_settings').scalar_one()
            return RetentionView(**read_policy(actor.db).model_dump(), notification_days=days)

    @router.put('/retention', status_code=204)
    def configure(request: Request, change: RetentionPolicy) -> None:
        with authorize(request) as actor:
            if read_policy(actor.db).version != change.version:
                raise HTTPException(409, 'changed')
            _record(actor.db, path, change.model_copy(update={'version': change.version + 1}))
            _audit(actor.db, actor.id, 'privacy.retention')

    @router.get('/erasure/{user_id}')
    def review(request: Request, response: Response, user_id: str) -> ErasurePreview:
        response.headers['Cache-Control'] = 'no-store'
        with authorize(request) as actor:
            user = _account(actor, user_id)
            if user is None:
                raise HTTPException(404, 'missing')
            _responsible(actor, user_id)
            return preview(actor.db, user)

    @router.post('/erasure/{user_id}', status_code=204)
    def confirm(request: Request, user_id: str, confirmation: ErasureConfirmation) -> None:
        with authorize(request) as actor:
            _erase(actor, path, user_id, confirmation)

    return router
