"""Organization defaults, editable Resource Types and private installation inventory."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4
from zoneinfo import available_timezones

import sqlalchemy as sa

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from resource_booking.users import Actor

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
    manageable: bool
    access_losses: int


class Inventory(BaseModel):
    admin: bool
    organization: Organization
    types: list[ResourceType]
    resources: list[Resource]
    timezones: list[str]


def scrub_resource_audit(db: sa.Connection) -> None:
    db.exec_driver_sql(
        'UPDATE resource_audit SET actor=NULL WHERE actor IS NOT NULL '
        "AND occurred <= unixepoch('now','-3 years','floor')"
    )


def _audit(actor: Actor, target: str, action: str) -> None:
    actor.db.exec_driver_sql(
        'INSERT INTO resource_audit(actor,target,action) VALUES (?,?,?)', (actor.id, target, action)
    )


def _inventory(actor: Actor, slug: str | None) -> Inventory:
    db = actor.db
    organization = Organization.model_validate(
        db.exec_driver_sql('SELECT * FROM organization').one(), from_attributes=True
    )
    resources = db.exec_driver_sql(
        """
        SELECT r.*, t.name AS type_name, coalesce(r.timezone, ?) AS effective_timezone,
               r.state='active' AS bookable, (? OR a.manager) AS manageable, coalesce(l.total,0) AS access_losses
        FROM resources r JOIN resource_types t ON t.id=r.type_id
        LEFT JOIN visible_resources a ON a.resource_id=r.id AND a.user_id=?
        LEFT JOIN access_losses l ON l.resource_id=r.id AND (? OR a.manager)
        WHERE (? OR a.user_id IS NOT NULL)
          AND (? IS NULL OR r.slug=?) ORDER BY r.name,r.slug
    """,
        (organization.timezone, actor.admin, actor.id, actor.admin, actor.admin, slug, slug),
    )
    items = [Resource.model_validate(row, from_attributes=True, strict=False) for row in resources]
    if not items and not actor.admin:
        raise HTTPException(403, 'denied')
    if slug is not None and not items:
        raise HTTPException(404, 'missing')
    types = db.exec_driver_sql('SELECT * FROM resource_types ORDER BY name_key') if actor.admin and slug is None else ()
    return Inventory(
        admin=actor.admin,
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
    authorize: Callable[[Request], AbstractContextManager[Actor]],
    site: Path | None,
    scoped: Callable[[Request], AbstractContextManager[Actor]],
) -> APIRouter:
    router = APIRouter()
    if site is not None:
        index = site / 'index.html'

        @router.get('/resources', include_in_schema=False)
        def page(request: Request) -> Response:
            with scoped(request) as actor:
                if not actor.admin:
                    slugs = (
                        actor.db.exec_driver_sql(
                            'SELECT slug FROM visible_resources WHERE user_id=? LIMIT 2', (actor.id,)
                        )
                        .scalars()
                        .all()
                    )
                    if not slugs:
                        raise HTTPException(403, 'denied')
                    if len(slugs) == 1:
                        return RedirectResponse(f'/resources/{slugs[0]}', headers={'Cache-Control': 'no-store'})
                return FileResponse(index, headers={'Cache-Control': 'no-store'})

    @router.get('/api/v1/resources')
    def inventory(request: Request, response: Response, slug: str | None = None) -> Inventory:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            return _inventory(actor, slug)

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
        with scoped(request) as actor:
            if (
                not actor.admin
                and not actor.db.exec_driver_sql(
                    'SELECT 1 FROM resource_access WHERE resource_id=? AND user_id=? AND manager',
                    (resource_id, actor.id),
                ).first()
            ):
                raise HTTPException(403, 'denied')
            previous = _editable(actor.db, resource_id, change.version)
            if not actor.admin and (change.name != previous.name or change.state != previous.state):
                raise HTTPException(403, 'denied')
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
