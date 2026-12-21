"""Organization-wide policy editing; resource access itself is evaluated on each request."""

import json

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Annotated, Literal
from uuid import uuid4

import sqlalchemy as sa

from fastapi import APIRouter, Body, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from resource_booking.users import Actor


class Choice(BaseModel):
    id: str
    label: str


class Principal(Choice):
    status: Literal['active', 'pending', 'suspended']


class StrictInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Membership(StrictInput):
    group_id: str
    user_id: str


class Member(Membership):
    source: Literal['manual', 'provider']


class Mapping(StrictInput):
    group_id: str
    provider: str = Field(min_length=1, max_length=255, pattern=r'\S')


class Grant(StrictInput):
    resource_id: str
    role: Literal['booker', 'manager']
    user_id: str | None
    group_id: str | None


class PermissionsView(BaseModel):
    users: list[Principal]
    groups: list[Choice]
    resources: list[Choice]
    members: list[Member]
    mappings: list[Mapping]
    grants: list[Grant]


class NewGroup(StrictInput):
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: Literal['group']
    name: str = Field(min_length=1, max_length=120)


class ChangeMember(Membership):
    kind: Literal['member']
    remove: bool


class ChangeMapping(Mapping):
    kind: Literal['mapping']
    remove: bool


class ChangeGrant(Grant):
    kind: Literal['grant']
    remove: bool


type Change = NewGroup | ChangeMember | ChangeMapping | ChangeGrant


def _audit(db: sa.Connection, actor: str, action: str, target: str) -> None:
    db.exec_driver_sql('INSERT INTO user_audit(actor,target,action) VALUES (?,?,?)', (actor, target, action))


def refresh_memberships(db: sa.Connection, user_id: str, groups: list[str]) -> None:
    previous = set(db.exec_driver_sql('SELECT group_id,provider FROM mapped_members WHERE user_id=?', (user_id,)))
    current = set(
        db.exec_driver_sql(
            'SELECT group_id,provider FROM mappings WHERE provider IN (SELECT value FROM json_each(?))',
            (json.dumps(groups),),
        )
    )
    for group, provider in previous - current:
        db.exec_driver_sql(
            'DELETE FROM mapped_members WHERE user_id=? AND group_id=? AND provider=?', (user_id, group, provider)
        )
        _audit(db, user_id, 'mapped.remove', group)
    for group, provider in current - previous:
        db.exec_driver_sql('INSERT INTO mapped_members VALUES (?,?,?)', (user_id, group, provider))
        _audit(db, user_id, 'mapped.add', group)


def has_access(db: sa.Connection, user_id: str, slug: str | None = None) -> bool:
    return (
        db.exec_driver_sql(
            'SELECT 1 FROM visible_resources WHERE user_id=? AND (? IS NULL OR slug=?) LIMIT 1', (user_id, slug, slug)
        ).first()
        is not None
    )


def _apply(db: sa.Connection, change: Change) -> None:
    if isinstance(change, NewGroup):
        db.exec_driver_sql(
            'INSERT INTO access_groups VALUES (?,?,?)', (str(uuid4()), change.name, change.name.casefold())
        )
        return
    if isinstance(change, ChangeMember):
        statement = (
            'DELETE FROM manual_members WHERE user_id=? AND group_id=?'
            if change.remove
            else 'INSERT INTO manual_members VALUES (?,?)'
        )
        values = (change.user_id, change.group_id)
    elif isinstance(change, ChangeMapping):
        statement = (
            'DELETE FROM mappings WHERE group_id=? AND provider=?'
            if change.remove
            else 'INSERT INTO mappings VALUES (?,?)'
        )
        values = (change.group_id, change.provider)
    else:
        statement = (
            'DELETE FROM grants WHERE resource_id=? AND role=? AND user_id IS ? AND group_id IS ?'
            if change.remove
            else 'INSERT INTO grants VALUES (?,?,?,?)'
        )
        values = (change.resource_id, change.role, change.user_id, change.group_id)
    if not db.exec_driver_sql(statement, values).rowcount:
        raise HTTPException(409, 'changed')


def permissions_router(authorize: Callable[[Request], AbstractContextManager[Actor]]) -> APIRouter:
    router = APIRouter(prefix='/api/v1/permissions')

    @router.get('')
    def permissions(request: Request, response: Response) -> PermissionsView:
        response.headers['Cache-Control'] = 'no-store'
        with authorize(request) as actor:
            query = actor.db.exec_driver_sql
            return PermissionsView.model_validate(
                {
                    'users': query(
                        """SELECT id,coalesce(nullif(name,'') || ' · ','') || coalesce(email,'') || ' · ' || id AS label,
                           CASE WHEN subject IS NULL THEN 'pending' WHEN enabled THEN 'active' ELSE 'suspended' END AS status
                           FROM users ORDER BY label"""
                    )
                    .mappings()
                    .all(),
                    'groups': query('SELECT id,name AS label FROM access_groups ORDER BY name_key').mappings().all(),
                    'resources': query("SELECT id,name || ' · ' || slug AS label FROM resources ORDER BY label")
                    .mappings()
                    .all(),
                    'members': query('SELECT * FROM members').mappings().all(),
                    'mappings': query('SELECT * FROM mappings').mappings().all(),
                    'grants': query('SELECT * FROM grants').mappings().all(),
                },
                from_attributes=True,
            )

    @router.post('', status_code=204)
    def update(request: Request, change: Annotated[Change, Body(discriminator='kind')]) -> None:
        with authorize(request) as actor:
            if not isinstance(change, NewGroup) and not change.remove and not actor.verified:
                raise HTTPException(403, 'proof')
            try:
                _apply(actor.db, change)
            except IntegrityError as error:
                raise HTTPException(409, 'invalid') from error
            _audit(actor.db, actor.id, 'permission.' + change.kind, change.model_dump_json())

    return router
