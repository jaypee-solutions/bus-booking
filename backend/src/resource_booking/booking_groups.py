"""Organization affiliations never grant resource access."""

import json
import unicodedata

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Annotated, Literal
from uuid import uuid4

import sqlalchemy as sa

from fastapi import APIRouter, Body, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from resource_booking.users import Actor

type Authorize = Callable[[Request], AbstractContextManager[Actor]]
Name = Annotated[str, Field(min_length=1, max_length=120, pattern=r'^[^\r\n\x00]+$')]


class GroupChange(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    version: int = Field(ge=1, lt=2**63)


class ConfigureGroups(GroupChange):
    kind: Literal['configure']
    enabled: bool


class CreateGroup(GroupChange):
    kind: Literal['create']
    name: Name


class UpdateGroup(GroupChange):
    kind: Literal['update']
    group_id: str
    name: Name
    active: bool


class AssignGroups(GroupChange):
    kind: Literal['assign']
    user_id: str
    group_ids: list[str]
    default_id: str | None


type Change = ConfigureGroups | CreateGroup | UpdateGroup | AssignGroups


class GroupOption(BaseModel):
    id: str
    name: str


class BookingGroup(GroupOption):
    active: bool


class AffiliatedUser(BaseModel):
    id: str
    label: str
    group_ids: list[str]
    default_id: str | None


class BookingGroupsView(BaseModel):
    enabled: bool
    version: int
    groups: list[BookingGroup]
    users: list[AffiliatedUser]


class GroupChoices(BaseModel):
    enabled: bool
    groups: list[GroupOption]
    default_id: str | None


def _directory(db: sa.Connection) -> BookingGroupsView:
    enabled, version = db.exec_driver_sql('SELECT groups_enabled,groups_version FROM organization').one()
    groups = [
        BookingGroup.model_validate(row, from_attributes=True)
        for row in db.exec_driver_sql('SELECT id,name,active FROM booking_groups ORDER BY name_key')
    ]
    users = {
        row.id: AffiliatedUser(id=row.id, label=row.label, group_ids=[], default_id=None)
        for row in db.exec_driver_sql(
            """SELECT id,coalesce(nullif(name,'') || ' · ','') || coalesce(email,'') || ' · ' || id AS label
        FROM users ORDER BY label"""
        )
    }
    for user_id, group_id, is_default in db.exec_driver_sql(
        'SELECT user_id,group_id,is_default FROM affiliations ORDER BY group_id'
    ):
        user = users[user_id]
        user.group_ids.append(group_id)
        if is_default:
            user.default_id = group_id
    return BookingGroupsView(enabled=enabled, version=version, groups=groups, users=list(users.values()))


def _assign(db: sa.Connection, change: AssignGroups) -> None:
    ids = change.group_ids
    if len(set(ids)) != len(ids) or (change.default_id is not None and change.default_id not in ids):
        raise HTTPException(422, 'invalid')
    if not db.exec_driver_sql('SELECT 1 FROM users WHERE id=?', (change.user_id,)).first():
        raise HTTPException(409, 'changed')
    db.exec_driver_sql('DELETE FROM affiliations WHERE user_id=?', (change.user_id,))
    inserted = db.exec_driver_sql(
        """INSERT INTO affiliations(user_id,group_id,is_default)
        SELECT ?,id,id IS ? FROM booking_groups WHERE active AND id IN (SELECT value FROM json_each(?))""",
        (change.user_id, change.default_id, json.dumps(ids)),
    )
    if inserted.rowcount != len(ids):
        raise HTTPException(422, 'invalid')


def _apply(actor: Actor, change: Change) -> None:
    db = actor.db
    if not db.exec_driver_sql(
        'UPDATE organization SET groups_version=groups_version+1 WHERE groups_version=?', (change.version,)
    ).rowcount:
        raise HTTPException(409, 'changed')
    if isinstance(change, ConfigureGroups):
        db.exec_driver_sql('UPDATE organization SET groups_enabled=?', (change.enabled,))
        target = 'organization'
    elif isinstance(change, AssignGroups):
        _assign(db, change)
        target = change.user_id
    else:
        key = ' '.join(unicodedata.normalize('NFKC', change.name).casefold().split())
        try:
            if isinstance(change, CreateGroup):
                target = str(uuid4())
                db.exec_driver_sql(
                    'INSERT INTO booking_groups(id,name,name_key) VALUES (?,?,?)', (target, change.name, key)
                )
            else:
                target = change.group_id
                if not db.exec_driver_sql(
                    'UPDATE booking_groups SET name=?,name_key=?,active=? WHERE id=?',
                    (change.name, key, change.active, target),
                ).rowcount:
                    raise HTTPException(409, 'changed')
                if not change.active:
                    db.exec_driver_sql('DELETE FROM affiliations WHERE group_id=?', (target,))
        except IntegrityError as error:
            raise HTTPException(409, 'duplicate') from error
    db.exec_driver_sql(
        'INSERT INTO user_audit(actor,target,action) VALUES (?,?,?)',
        (actor.id, target, 'booking_group.' + change.model_dump_json(exclude={'user_id', 'group_id'})),
    )


def booking_groups_router(authorize: Authorize, scoped: Authorize) -> APIRouter:
    router = APIRouter(prefix='/api/v1/booking-groups')

    @router.get('')
    def directory(request: Request, response: Response) -> BookingGroupsView:
        response.headers['Cache-Control'] = 'no-store'
        with authorize(request) as actor:
            actor.db.exec_driver_sql('BEGIN')
            return _directory(actor.db)

    @router.post('', status_code=204)
    def update(request: Request, change: Annotated[Change, Body(discriminator='kind')]) -> None:
        with authorize(request) as actor:
            _apply(actor, change)

    @router.get('/mine')
    def choices(request: Request, response: Response) -> GroupChoices:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            enabled = actor.db.exec_driver_sql('SELECT groups_enabled FROM organization').scalar_one()
            result = GroupChoices(enabled=enabled, groups=[], default_id=None)
            if enabled:
                for row in actor.db.exec_driver_sql(
                    """SELECT g.id,g.name,a.is_default FROM booking_groups g
                    JOIN affiliations a ON a.group_id=g.id WHERE a.user_id=? AND g.active ORDER BY g.name_key""",
                    (actor.id,),
                ):
                    result.groups.append(GroupOption(id=row.id, name=row.name))
                    if row.is_default:
                        result.default_id = row.id
            return result

    return router
