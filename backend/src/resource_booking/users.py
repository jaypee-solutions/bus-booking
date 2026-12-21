"""Local accounts and one-time verified invitations."""

import time

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import sqlalchemy as sa

from alembic import command
from alembic.config import Config
from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError


class Profile(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    name: str = Field(max_length=120)
    note: str = Field(max_length=1000)


class Invitations(Profile):
    addresses: list[str] = Field(min_length=1, max_length=100)


class Update(Profile):
    version: int
    enabled: bool


class User(Update):
    id: str
    email: str | None
    pending: bool
    admin: bool


@dataclass(frozen=True)
class Administrator:
    db: sa.Connection
    id: str
    verified: bool
    revoke: Callable[[str], None]


def migrate(engine: sa.Engine) -> None:
    config = Config()
    config.set_main_option('script_location', str(Path(__file__).with_name('migrations')))
    with engine.begin() as db:
        db.exec_driver_sql('BEGIN IMMEDIATE')
        config.attributes['connection'] = db
        command.upgrade(config, 'head')
        # A restarted worker cannot attest to a previous provider configuration.
        db.exec_driver_sql('UPDATE users SET admin_until=0 WHERE admin_until != 0')
        scrub_user_audit(db)


def scrub_user_audit(db: sa.Connection) -> None:
    db.exec_driver_sql(
        'UPDATE user_audit SET actor = NULL, target = NULL '
        "WHERE actor IS NOT NULL AND occurred <= unixepoch('now', '-3 years', 'floor')"
    )


def _audit(db: sa.Connection, actor: str, target: str, action: str) -> None:
    db.exec_driver_sql('INSERT INTO user_audit (actor, target, action) VALUES (?, ?, ?)', (actor, target, action))


def _address(value: str) -> str | None:
    try:
        return validate_email(value.strip().lower(), check_deliverability=False).normalized
    except EmailNotValidError:
        return None


def _known(db: sa.Connection, email: str) -> bool:
    return db.exec_driver_sql('SELECT 1 FROM verified_addresses WHERE email = ?', (email,)).first() is not None


def bind(db: sa.Connection, issuer: str, subject: str, verified_email: str | None, admin_until: int) -> str | None:
    """Only a new subject can claim. Retain observed address collisions without merging people."""
    email = _address(verified_email) if verified_email else None
    account = db.exec_driver_sql('SELECT * FROM users WHERE issuer = ? AND subject = ?', (issuer, subject)).first()
    if account is None:
        if email and not _known(db, email):
            account = db.exec_driver_sql('SELECT * FROM users WHERE email = ? AND subject IS NULL', (email,)).first()
        if account is None:
            user_id = str(uuid4())
            db.exec_driver_sql(
                'INSERT INTO users (id, issuer, subject, email, admin_until) VALUES (?, ?, ?, ?, ?)',
                (user_id, issuer, subject, email, admin_until),
            )
            _audit(db, user_id, user_id, 'register')
        else:
            user_id = account.id
            db.exec_driver_sql(
                'UPDATE users SET issuer=?, subject=?, admin_until=?, version=version+1 WHERE id=?',
                (issuer, subject, admin_until, user_id),
            )
            _audit(db, user_id, user_id, 'claim')
    else:
        user_id = account.id
        if not account.enabled:
            return None
        if bool(account.admin_until) != bool(admin_until):
            _audit(db, user_id, user_id, 'admin.mapped' if admin_until else 'admin.unmapped')
        if account.email != email:
            _audit(db, user_id, user_id, 'email.changed')
        db.exec_driver_sql(
            'UPDATE users SET admin_until=?, version=version+(email IS NOT ?), email=? WHERE id=?',
            (admin_until, email, email, user_id),
        )
    if email:
        db.exec_driver_sql('INSERT INTO verified_addresses VALUES (?, ?) ON CONFLICT DO NOTHING', (email, user_id))
    return user_id


def _invite(actor: Administrator, batch: Invitations) -> None:
    addresses: set[str] = set()
    errors: dict[int, str] = {}
    for index, value in enumerate(batch.addresses):
        email = _address(value)
        if not email:
            errors[index] = 'invalid'
        elif (
            email in addresses
            or _known(actor.db, email)
            or actor.db.exec_driver_sql('SELECT 1 FROM users WHERE subject IS NULL AND email=?', (email,)).first()
        ):
            errors[index] = 'duplicate'
        else:
            addresses.add(email)
    if errors:
        raise HTTPException(422, errors)
    for email in addresses:
        target = str(uuid4())
        actor.db.exec_driver_sql(
            'INSERT INTO users (id, email, name, note) VALUES (?, ?, ?, ?)', (target, email, batch.name, batch.note)
        )
        _audit(actor.db, actor.id, target, 'invite')


def _target(actor: Administrator, user_id: str, version: int) -> sa.Row:
    row = actor.db.exec_driver_sql('SELECT * FROM users WHERE id=? AND version=?', (user_id, version)).first()
    if row is None:
        raise HTTPException(409, 'changed')
    return row


def _protect_admin(actor: Administrator, target: sa.Row) -> None:
    if (
        target.id == actor.id
        and not actor.db.exec_driver_sql(
            'SELECT 1 FROM users WHERE enabled AND subject IS NOT NULL AND id != ? AND admin_until > ?',
            (target.id, time.time()),
        ).first()
    ):
        raise HTTPException(409, 'last_admin')


def users_router(authorize: Callable[[Request], AbstractContextManager[Administrator]]) -> APIRouter:
    router = APIRouter(prefix='/api/v1/users')

    @router.get('')
    def directory(request: Request, response: Response) -> list[User]:
        response.headers['Cache-Control'] = 'no-store'
        with authorize(request) as actor:
            rows = actor.db.exec_driver_sql(
                'SELECT id, email, name, note, enabled, version, subject IS NULL AS pending, admin_until > ? AS admin '
                'FROM users ORDER BY pending DESC, email, id',
                (time.time(),),
            )
            return [User.model_validate(row, from_attributes=True, strict=False) for row in rows]

    @router.post('', status_code=204)
    def invite(request: Request, batch: Invitations) -> None:
        with authorize(request) as actor:
            _invite(actor, batch)

    @router.put('/{user_id}', status_code=204)
    def update(request: Request, user_id: str, change: Update) -> None:
        with authorize(request) as actor:
            target = _target(actor, user_id, change.version)
            if target.enabled != change.enabled:
                if target.subject is None:
                    raise HTTPException(409, 'pending')
                if change.enabled and not actor.verified:
                    raise HTTPException(403, 'proof')
                if not change.enabled:
                    _protect_admin(actor, target)
                    actor.revoke(user_id)
                actor.db.exec_driver_sql(
                    'UPDATE users SET enabled=?, admin_until=0 WHERE id=?', (change.enabled, user_id)
                )
                _audit(actor.db, actor.id, user_id, 'reactivate' if change.enabled else 'suspend')
            for field in ('name', 'note'):
                if getattr(target, field) != getattr(change, field):
                    _audit(actor.db, actor.id, user_id, f'edit.{field}')
            actor.db.exec_driver_sql(
                'UPDATE users SET name=?, note=?, version=version+1 WHERE id=?', (change.name, change.note, user_id)
            )

    @router.delete('/{user_id}', status_code=204)
    def remove(request: Request, user_id: str, version: int) -> None:
        with authorize(request) as actor:
            target = _target(actor, user_id, version)
            _protect_admin(actor, target)
            if not target.enabled and not actor.verified:
                raise HTTPException(403, 'proof')
            try:
                actor.db.exec_driver_sql('DELETE FROM users WHERE id=?', (user_id,))
            except IntegrityError as error:
                raise HTTPException(409, 'referenced') from error
            actor.revoke(user_id)
            _audit(actor.db, actor.id, user_id, 'withdraw' if target.subject is None else 'delete')

    return router
