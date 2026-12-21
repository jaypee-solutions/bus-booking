"""Project resource information for the current viewer, never the browser cache."""

import json

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Self

import sqlalchemy as sa

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from resource_booking.bookings import Answer
from resource_booking.users import Actor

_PRIVATE = {'Cache-Control': 'private, no-store', 'Vary': 'Cookie'}
type Authorize = Callable[[Request], AbstractContextManager[Actor]]
type Kind = Literal['description', 'location', 'instructions', 'contact', 'link']


@dataclass(frozen=True)
class Viewer:
    db: sa.Connection
    user_id: str | None
    admin: bool


class InformationItem(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    kind: Kind
    access: Literal['public', 'authorized', 'owner']
    text: str = Field(min_length=1, max_length=2000)
    url: Annotated[str, Field(max_length=2048)] | None

    @model_validator(mode='after')
    def safe_link(self) -> Self:
        if self.kind == 'link':
            if not self.url or not self.url.lower().startswith('https://') or '\\' in self.url:
                raise ValueError('HTTPS link required')
            link = HttpUrl(self.url)
            if link.username or link.password or len(str(link)) > 2048:
                raise ValueError('Invalid link')
            self.url = str(link)
        elif self.url is not None:
            raise ValueError('Unexpected URL')
        return self


class Publication(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    version: int = Field(ge=1, lt=2**63)
    visibility: Literal['private', 'listed', 'occupancy']
    owner_hours: int = Field(ge=0, le=8760)
    items: list[InformationItem] = Field(max_length=50)


class Listing(BaseModel):
    slug: str
    name: str


class DisplayItem(BaseModel):
    kind: Kind
    text: str
    url: str | None


class Occupied(BaseModel):
    answers: list[Answer]
    kind: Literal['timed', 'open', 'all_day']
    start_utc: int
    end_utc: int
    group: str | None


class ResourceInformation(Listing):
    assigned: bool
    timezone: str
    items: list[DisplayItem]
    occupancy: list[Occupied] | None


def _settings(actor: Actor, resource_id: str) -> sa.Row:
    row = actor.db.exec_driver_sql(
        """SELECT publication_version,visibility,owner_hours,information FROM resources
        WHERE id=? AND state!='archived' AND (? OR EXISTS(SELECT 1 FROM resource_access
        WHERE user_id=? AND resource_id=resources.id AND manager))""",
        (resource_id, actor.admin, actor.id),
    ).first()
    if row is None:
        raise HTTPException(403, 'denied', headers=_PRIVATE)
    return row


_VISIBLE = """FROM resources r LEFT JOIN visible_resources a ON a.resource_id=r.id AND a.user_id=?
    WHERE (? OR a.user_id IS NOT NULL OR (r.state='active' AND r.visibility IN ('listed','occupancy')))"""


def _lookup(viewer: Viewer, slug: str) -> sa.Row:
    row = viewer.db.exec_driver_sql(
        """SELECT r.id,r.slug,r.name,r.visibility,r.state,r.owner_hours,
        coalesce(r.timezone,(SELECT timezone FROM organization)) AS zone,a.user_id IS NOT NULL AS granted """
        + _VISIBLE
        + ' AND r.slug=?',
        (viewer.user_id, viewer.admin, slug),
    ).first()
    if row is None:
        raise HTTPException(404, 'missing', headers=_PRIVATE)
    return row


def _information(viewer: Viewer, row: sa.Row) -> ResourceInformation:
    assigned = viewer.admin or bool(row.granted)
    query = viewer.db.exec_driver_sql
    items = query(
        """SELECT value->>'kind' AS kind,value->>'text' AS text,value->>'url' AS url
        FROM resources r,json_each(r.information) WHERE r.id=? AND
        (value->>'access'='public' OR (value->>'access'='authorized' AND ?)
        OR (value->>'access'='owner' AND ? AND EXISTS (
            SELECT 1 FROM booking_intervals b WHERE b.resource_id=r.id AND b.owner_id=? AND NOT b.cancelled
            AND b.start_utc<=unixepoch()+r.owner_hours*3600 AND b.end_utc>unixepoch())))
        ORDER BY key""",
        (row.id, assigned, assigned, viewer.user_id),
    )
    occupancy = None
    if row.visibility == 'occupancy' and row.state == 'active':
        occupancy = [
            Occupied(start_utc=start, end_utc=end, group=group, kind=kind, answers=json.loads(answers))
            for start, end, group, kind, answers in query(
                """
            SELECT b.start_utc,b.end_utc,g.name,CASE WHEN d.timezone=? THEN d.kind ELSE 'timed' END,
            (SELECT json_group_array(json_object('label',a.label,'value',json(a.value)))
                FROM calendar_answers a WHERE a.booking_id=b.booking_id AND a.published)
            FROM booking_intervals b LEFT JOIN bookings d USING(booking_id)
            LEFT JOIN booking_group_labels g USING(booking_id)
            WHERE b.resource_id=? AND NOT b.cancelled AND b.end_utc>unixepoch() ORDER BY b.start_utc""",
                (row.zone, row.id),
            )
        ]
    return ResourceInformation(
        slug=row.slug,
        name=row.name,
        assigned=assigned,
        timezone=row.zone,
        items=[DisplayItem.model_validate(item, from_attributes=True) for item in items],
        occupancy=occupancy,
    )


def publication_router(
    scoped: Authorize, read: Callable[[Request], AbstractContextManager[Viewer]], site: Path | None
) -> APIRouter:
    router = APIRouter()
    path = '/api/v1/resources/{resource_id}/publication'

    @router.get(path)
    def settings(request: Request, response: Response, resource_id: str) -> Publication:
        response.headers.update(_PRIVATE)
        with scoped(request) as actor:
            row = _settings(actor, resource_id)
            return Publication(
                version=row.publication_version,
                visibility=row.visibility,
                owner_hours=row.owner_hours,
                items=json.loads(row.information),
            )

    @router.put(path, status_code=204)
    def publish(request: Request, resource_id: str, change: Publication) -> None:
        with scoped(request) as actor:
            row = _settings(actor, resource_id)
            if change.version != row.publication_version:
                raise HTTPException(409, 'changed')
            items = [item.model_dump() for item in change.items]
            actor.db.exec_driver_sql(
                """UPDATE resources SET publication_version=publication_version+1,
                visibility=?,owner_hours=?,information=? WHERE id=?""",
                (change.visibility, change.owner_hours, json.dumps(items), resource_id),
            )
            summary = ','.join(f'{item.kind}:{item.access}' for item in change.items)
            actor.db.exec_driver_sql(
                'INSERT INTO resource_audit(actor,target,action) VALUES (?,?,?)',
                (
                    actor.id,
                    resource_id,
                    f'publication:{change.version + 1}:{row.visibility}->{change.visibility}:{change.owner_hours}:{summary}',
                ),
            )

    @router.get('/api/v1/discovery')
    def discover(request: Request, response: Response) -> list[Listing]:
        response.headers.update(_PRIVATE)
        with read(request) as viewer:
            rows = viewer.db.exec_driver_sql(
                'SELECT r.slug,r.name ' + _VISIBLE + " AND r.state='active' ORDER BY r.name,r.slug",
                (viewer.user_id, viewer.admin),
            )
            return [Listing(slug=slug, name=name) for slug, name in rows]

    @router.get('/api/v1/discovery/{slug}')
    def information(request: Request, response: Response, slug: str) -> ResourceInformation:
        response.headers.update(_PRIVATE)
        with read(request) as viewer:
            return _information(viewer, _lookup(viewer, slug))

    if site is not None:

        @router.get('/resources/{slug}', include_in_schema=False)
        def page(request: Request, slug: str) -> FileResponse:
            with read(request) as viewer:
                _lookup(viewer, slug)
                return FileResponse(site / 'index.html', headers=_PRIVATE)

    return router
