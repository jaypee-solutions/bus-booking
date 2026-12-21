"""Versioned booking forms, inherited definitions and resource-specific publication consent."""

import json
import math
import unicodedata

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Annotated, Literal, Self
from uuid import uuid4

import sqlalchemy as sa

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from resource_booking.users import Actor

type Scope = Literal['type', 'resource']
type Authorize = Callable[[Request], AbstractContextManager[Actor]]
type Value = str | int | float | bool
Label = Annotated[str, Field(min_length=1, max_length=120, pattern=r'^[^\r\n\x00]+$')]


def _key(label: str) -> str:
    return ' '.join(unicodedata.normalize('NFKC', label).casefold().split())


class FieldInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True, allow_inf_nan=False)
    label: Label
    kind: Literal['text', 'multiline', 'number', 'checkbox', 'dropdown']
    required: bool = False
    personal: bool = True
    visibility: Literal['restricted', 'administrative', 'public'] = 'restricted'
    choices: list[Label] = Field(default_factory=list, max_length=100)
    minimum: float | None = None
    maximum: float | None = None

    @model_validator(mode='after')
    def consistent(self) -> Self:
        if bool(self.choices) != (self.kind == 'dropdown') or len({_key(c) for c in self.choices}) != len(self.choices):
            raise ValueError('Provide distinct choices for dropdowns only')
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError('Inverted bounds')
        for bound in (self.minimum, self.maximum):
            if bound is None or self.kind == 'number':
                continue
            if self.kind not in ('text', 'multiline') or not bound.is_integer() or not 0 <= bound <= 10000:
                raise ValueError('Invalid length constraint')
        if self.kind in ('text', 'multiline') and self.maximum == 0:
            raise ValueError('Empty field')
        return self

    def accepts(self, value: Value) -> bool:
        if self.kind == 'checkbox':
            return isinstance(value, bool) and (value or not self.required)
        if self.kind == 'dropdown':
            return value in self.choices
        if self.kind == 'number':
            if isinstance(value, (bool, str)) or (isinstance(value, float) and not math.isfinite(value)):
                return False
            size = value
        else:
            if not isinstance(value, str) or not value.strip() or len(value) > 10000 or '\x00' in value:
                return False
            if self.kind == 'text' and ('\n' in value or '\r' in value):
                return False
            size = len(value)
        return (self.minimum is None or self.minimum <= size) and (self.maximum is None or size <= self.maximum)


class FieldUpdate(FieldInput):
    version: int = Field(ge=1)


class FieldView(FieldUpdate):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
    id: str
    inherited: bool
    approved: bool


class Approval(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    version: int
    approved: bool


class Preview(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    manager: bool
    values: dict[str, Value]
    versions: dict[str, int]


def _target(db: sa.Connection, scope: Scope, target: str) -> str:
    if scope == 'type':
        if not db.exec_driver_sql('SELECT 1 FROM resource_types WHERE id=?', (target,)).first():
            raise HTTPException(404, 'missing')
        return target
    row = db.exec_driver_sql('SELECT type_id,state FROM resources WHERE id=?', (target,)).first()
    if row is None:
        raise HTTPException(404, 'missing')
    if row.state == 'archived':
        raise HTTPException(409, 'archived')
    return row.type_id


def _fields(db: sa.Connection, scope: Scope, target: str) -> list[FieldView]:
    type_id = _target(db, scope, target)
    resource = target if scope == 'resource' else None
    rows = db.exec_driver_sql(
        """SELECT f.id,f.version,f.type_id,v.definition,a.resource_id AS approved
        FROM booking_fields f JOIN field_versions v ON v.field_id=f.id AND v.version=f.version
        LEFT JOIN field_approvals a ON a.field_id=f.id AND a.version=f.version AND a.resource_id=?
        WHERE (f.type_id=? OR f.resource_id=?) AND f.label_key IS NOT NULL ORDER BY f.rowid""",
        (resource, type_id, resource),
    )
    return [
        FieldView(
            **json.loads(row.definition),
            id=row.id,
            version=row.version,
            inherited=resource is not None and row.type_id is not None,
            approved=row.approved is not None,
        )
        for row in rows
    ]


def _audit(actor: Actor, target: str, action: str, field_id: str, version: int) -> None:
    actor.db.exec_driver_sql(
        'INSERT INTO resource_audit(actor,target,action) VALUES (?,?,?)',
        (actor.id, target, f'field.{action}:{field_id}:{version}'),
    )


def _save(actor: Actor, scope: Scope, target: str, definition: FieldInput, field_id: str) -> None:
    db = actor.db
    type_id = _target(db, scope, target)
    resource = target if scope == 'resource' else None
    key = _key(definition.label)
    # Also check existing additions on every child before introducing an inherited label.
    if db.exec_driver_sql(
        """SELECT 1 FROM booking_fields f WHERE label_key=? AND id IS NOT ? AND
        (type_id=? OR resource_id=? OR (? IS NULL AND resource_id IN (SELECT id FROM resources WHERE type_id=?))) LIMIT 1""",
        (key, field_id, type_id, resource, resource, type_id),
    ).first():
        raise HTTPException(409, 'duplicate')
    if isinstance(definition, FieldUpdate):
        version = definition.version + 1
        _change(db, scope, target, field_id, definition.version, key=key)
    else:
        version = 1
        db.exec_driver_sql(
            'INSERT INTO booking_fields(id,type_id,resource_id,version,label_key) VALUES (?,?,?,?,?)',
            (field_id, type_id if resource is None else None, resource, version, key),
        )
    db.exec_driver_sql(
        'INSERT INTO field_versions VALUES (?,?,?)',
        (field_id, version, definition.model_dump_json(exclude={'version'})),
    )
    _audit(actor, target, 'save', field_id, version)


def _change(db: sa.Connection, scope: Scope, target: str, field_id: str, version: int, *, key: str | None) -> None:
    changed = db.exec_driver_sql(
        """UPDATE booking_fields SET label_key=?,version=version+1
        WHERE id=? AND version=? AND label_key IS NOT NULL AND (type_id=? OR resource_id=?)""",
        (key, field_id, version, target if scope == 'type' else None, target if scope == 'resource' else None),
    )
    if not changed.rowcount:
        raise HTTPException(409, 'changed')
    db.exec_driver_sql('DELETE FROM field_approvals WHERE field_id=?', (field_id,))


def visible_fields(actor: Actor, resource: str, manager: bool) -> list[FieldView]:
    if not actor.admin:
        access = actor.db.exec_driver_sql(
            'SELECT manager FROM visible_resources WHERE user_id=? AND resource_id=?', (actor.id, resource)
        ).first()
        if not access or (manager and not access.manager):
            raise HTTPException(403, 'denied')
    shown = []
    for item in _fields(actor.db, 'resource', resource):
        if not manager and item.visibility == 'administrative':
            continue
        if item.visibility == 'public' and not item.approved:
            item.visibility = 'restricted'
        shown.append(item)
    return shown


def validate_fields(actor: Actor, resource: str, submission: Preview) -> None:
    fields = visible_fields(actor, resource, submission.manager)
    if submission.versions != {item.id: item.version for item in fields}:
        raise HTTPException(409, 'changed')
    errors = {key: 'invalid' for key in submission.values.keys() - submission.versions.keys()}
    for item in fields:
        if item.id not in submission.values:
            if item.required:
                errors[item.id] = 'required'
        elif not item.accepts(submission.values[item.id]):
            errors[item.id] = 'invalid'
    if errors:
        raise HTTPException(422, errors)


def fields_router(authorize: Authorize, scoped: Authorize) -> APIRouter:
    router = APIRouter(prefix='/api/v1')
    path = '/fields/{scope}/{target_id}'

    @router.get(path)
    def definitions(request: Request, response: Response, scope: Scope, target_id: str) -> list[FieldView]:
        response.headers['Cache-Control'] = 'no-store'
        with authorize(request) as actor:
            return _fields(actor.db, scope, target_id)

    @router.post(path, status_code=204)
    def create(request: Request, scope: Scope, target_id: str, definition: FieldInput) -> None:
        with authorize(request) as actor:
            _save(actor, scope, target_id, definition, str(uuid4()))

    @router.put(path + '/{field_id}', status_code=204)
    def edit(request: Request, scope: Scope, target_id: str, field_id: str, definition: FieldUpdate) -> None:
        with authorize(request) as actor:
            _save(actor, scope, target_id, definition, field_id)

    @router.delete(path + '/{field_id}', status_code=204)
    def remove(request: Request, scope: Scope, target_id: str, field_id: str, version: int) -> None:
        with authorize(request) as actor:
            _target(actor.db, scope, target_id)
            _change(actor.db, scope, target_id, field_id, version, key=None)
            _audit(actor, target_id, 'remove', field_id, version)

    @router.put('/resources/{resource_id}/field-approval/{field_id}', status_code=204)
    def approve(request: Request, resource_id: str, field_id: str, change: Approval) -> None:
        with authorize(request) as actor:
            fields = _fields(actor.db, 'resource', resource_id)
            if not any(
                item.id == field_id and item.visibility == 'public' and item.version == change.version
                for item in fields
            ):
                raise HTTPException(409, 'changed')
            if change.approved:
                if not actor.db.exec_driver_sql(
                    'SELECT allow_public_fields FROM resources WHERE id=?', (resource_id,)
                ).scalar_one():
                    raise HTTPException(403, 'denied')
                actor.db.exec_driver_sql(
                    'INSERT OR IGNORE INTO field_approvals VALUES (?,?,?)', (resource_id, field_id, change.version)
                )
            else:
                actor.db.exec_driver_sql(
                    'DELETE FROM field_approvals WHERE resource_id=? AND field_id=?', (resource_id, field_id)
                )
            _audit(actor, resource_id, 'approve' if change.approved else 'revoke', field_id, change.version)

    @router.get('/resources/{resource_id}/field-preview')
    def form(request: Request, response: Response, resource_id: str, manager: bool = False) -> list[FieldView]:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            return visible_fields(actor, resource_id, manager)

    @router.post('/resources/{resource_id}/field-preview', status_code=204)
    def preview(request: Request, resource_id: str, submission: Preview) -> None:
        with scoped(request) as actor:
            validate_fields(actor, resource_id, submission)

    return router
