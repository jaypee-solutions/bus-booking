"""Organization defaults, editable Resource Types and private installation inventory."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4
from zoneinfo import available_timezones

import sqlalchemy as sa

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from resource_booking.users import Administrator

_ZONES = sorted(available_timezones() - {'localtime', 'posixrules'})


def _zone(value: str) -> str:
    if value not in _ZONES:
        raise ValueError('Unknown timezone')
    return value


Timezone = Annotated[str, AfterValidator(_zone)]
Name = Annotated[str, Field(min_length=1, max_length=120)]
Slug = Annotated[str, Field(max_length=80, pattern=r'^[a-z0-9]+(-[a-z0-9]+)*$')]


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, strict=True)


class Organization(Input):
    language: Literal['de-DE', 'de-AT', 'de-CH']
    timezone: Timezone
    version: int


class NewType(Input):
    name: Name
    template: Literal['vehicle', 'room', 'equipment', 'custom']


class Rename(Input):
    name: Name
    version: int


class ResourceType(NewType):
    id: str
    version: int


class NewResource(Input):
    name: Name
    type_id: str
    slug: Slug


class ResourceChange(Rename):
    timezone: Timezone | None
    state: Literal['draft', 'active', 'inactive', 'archived']


class Resource(ResourceChange):
    id: str
    type_id: str
    type_name: str
    slug: str
    effective_timezone: str
    bookable: bool


class Inventory(BaseModel):
    organization: Organization
    types: list[ResourceType]
    resources: list[Resource]
    timezones: list[str]


def scrub_resource_audit(db: sa.Connection) -> None:
    db.exec_driver_sql(
        'UPDATE resource_audit SET actor=NULL WHERE actor IS NOT NULL '
        "AND occurred <= unixepoch('now','-3 years','floor')"
    )


def _audit(actor: Administrator, target: str, action: str) -> None:
    actor.db.exec_driver_sql(
        'INSERT INTO resource_audit(actor,target,action) VALUES (?,?,?)', (actor.id, target, action)
    )


def _inventory(db: sa.Connection, slug: str | None) -> Inventory:
    organization = Organization.model_validate(
        db.exec_driver_sql('SELECT * FROM organization').one(), from_attributes=True
    )
    select = (
        'SELECT r.*, t.name AS type_name, coalesce(r.timezone, ?) AS effective_timezone, '
        "r.state='active' AS bookable FROM resources r JOIN resource_types t ON t.id=r.type_id "
    )
    if slug is None:
        resources = db.exec_driver_sql(select + 'ORDER BY r.name,r.slug', (organization.timezone,))
    else:
        resources = db.exec_driver_sql(select + 'WHERE r.slug=?', (organization.timezone, slug))
    items = [Resource.model_validate(row, from_attributes=True, strict=False) for row in resources]
    if slug is not None and not items:
        raise HTTPException(404, 'missing')
    types = db.exec_driver_sql('SELECT * FROM resource_types ORDER BY name_key') if slug is None else ()
    return Inventory(
        organization=organization,
        types=[ResourceType.model_validate(row, from_attributes=True) for row in types],
        resources=items,
        timezones=_ZONES,
    )


def _current(row: sa.Row | None, version: int) -> sa.Row:
    if row is None:
        raise HTTPException(404, 'missing')
    if row.version != version:
        raise HTTPException(409, 'changed')
    return row


def _editable(db: sa.Connection, resource_id: str, version: int) -> sa.Row:
    row = _current(db.exec_driver_sql('SELECT * FROM resources WHERE id=?', (resource_id,)).first(), version)
    if row.state == 'archived':
        raise HTTPException(409, 'archived')
    return row


def resources_router(
    authorize: Callable[[Request], AbstractContextManager[Administrator]], site: Path | None
) -> APIRouter:
    router = APIRouter()
    if site is not None:
        index = site / 'index.html'

        @router.get('/resources', include_in_schema=False)
        @router.get('/resources/{slug}', include_in_schema=False)
        def page(request: Request, slug: str | None = None) -> FileResponse:
            with authorize(request) as actor:
                if (
                    slug is not None
                    and not actor.db.exec_driver_sql('SELECT 1 FROM resources WHERE slug=?', (slug,)).first()
                ):
                    raise HTTPException(404, 'missing')
                return FileResponse(index, headers={'Cache-Control': 'no-store'})

    @router.get('/api/v1/resources')
    def inventory(request: Request, response: Response, slug: str | None = None) -> Inventory:
        response.headers['Cache-Control'] = 'no-store'
        with authorize(request) as actor:
            return _inventory(actor.db, slug)

    @router.put('/api/v1/organization', status_code=204)
    def configure(request: Request, settings: Organization) -> None:
        with authorize(request) as actor:
            previous = _current(actor.db.exec_driver_sql('SELECT * FROM organization').one(), settings.version)
            actor.db.exec_driver_sql(
                'UPDATE organization SET language=?,timezone=?,version=version+1',
                (settings.language, settings.timezone),
            )
            _audit(
                actor,
                'organization',
                f'configure:{previous.language}/{previous.timezone}->{settings.language}/{settings.timezone}',
            )

    @router.post('/api/v1/resource-types', status_code=204)
    def add_type(request: Request, definition: NewType) -> None:
        with authorize(request) as actor:
            key = str(uuid4())
            try:
                actor.db.exec_driver_sql(
                    'INSERT INTO resource_types(id,name,name_key,template) VALUES (?,?,?,?)',
                    (key, definition.name, definition.name.casefold(), definition.template),
                )
            except IntegrityError as error:
                raise HTTPException(409, 'duplicate_type') from error
            _audit(actor, key, f'type.create:{definition.template}')

    @router.put('/api/v1/resource-types/{type_id}', status_code=204)
    def rename_type(request: Request, type_id: str, change: Rename) -> None:
        with authorize(request) as actor:
            _current(
                actor.db.exec_driver_sql('SELECT version FROM resource_types WHERE id=?', (type_id,)).first(),
                change.version,
            )
            try:
                actor.db.exec_driver_sql(
                    'UPDATE resource_types SET name=?,name_key=?,version=version+1 WHERE id=?',
                    (change.name, change.name.casefold(), type_id),
                )
            except IntegrityError as error:
                raise HTTPException(409, 'duplicate_type') from error
            _audit(actor, type_id, 'type.rename')

    @router.post('/api/v1/resources', status_code=204)
    def create(request: Request, item: NewResource) -> None:
        with authorize(request) as actor:
            if not actor.db.exec_driver_sql('SELECT 1 FROM resource_types WHERE id=?', (item.type_id,)).first():
                raise HTTPException(404, 'missing')
            try:
                actor.db.exec_driver_sql('INSERT INTO resource_urls VALUES (?)', (item.slug,))
            except IntegrityError as error:
                raise HTTPException(409, 'reserved') from error
            key = str(uuid4())
            actor.db.exec_driver_sql(
                "INSERT INTO resources(id,slug,type_id,name,state) VALUES (?,?,?,?,'draft')",
                (key, item.slug, item.type_id, item.name),
            )
            _audit(actor, key, f'resource.create:{item.type_id}')

    @router.put('/api/v1/resources/{resource_id}', status_code=204)
    def edit(request: Request, resource_id: str, change: ResourceChange) -> None:
        with authorize(request) as actor:
            previous = _editable(actor.db, resource_id, change.version)
            if (
                change.state in ('archived', 'draft')
                and actor.db.exec_driver_sql(
                    'SELECT 1 FROM booking_intervals WHERE resource_id=? AND cancelled=0 AND end_utc>unixepoch()',
                    (resource_id,),
                ).first()
            ):
                raise HTTPException(409, 'commitments')
            actor.db.exec_driver_sql(
                'UPDATE resources SET name=?,state=?,timezone=?,version=version+1 WHERE id=?',
                (change.name, change.state, change.timezone, resource_id),
            )
            if change.name != previous.name:
                _audit(actor, resource_id, 'resource.rename')
            if change.state != previous.state:
                _audit(actor, resource_id, f'state:{previous.state}->{change.state}')
            if change.timezone != previous.timezone:
                _audit(actor, resource_id, f'timezone:{previous.timezone}->{change.timezone}')

    @router.delete('/api/v1/resources/{resource_id}', status_code=204)
    def delete(request: Request, resource_id: str, version: int) -> None:
        with authorize(request) as actor:
            _editable(actor.db, resource_id, version)
            try:
                actor.db.exec_driver_sql('DELETE FROM resources WHERE id=?', (resource_id,))
            except IntegrityError as error:
                raise HTTPException(409, 'referenced') from error
            _audit(actor, resource_id, 'resource.delete')

    return router
