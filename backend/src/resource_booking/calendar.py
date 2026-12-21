"""One read snapshot for the calendar, its available filters and the viewer's saved choices."""

import json

from collections.abc import Callable
from contextlib import AbstractContextManager

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict

from resource_booking.publication import Authorize, Listing, Occupied, Viewer


class CalendarResource(Listing):
    timezone: str
    resource_id: str | None


class CalendarEntry(Occupied):
    slug: str
    mine: bool
    purpose: str | None


class CalendarFilters(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    resource: str | None
    group: str | None
    mine: bool


class CalendarPage(BaseModel):
    resources: list[CalendarResource]
    entries: list[CalendarEntry]
    filters: CalendarFilters | None


# A grant on an inactive resource preserves history, not permission to make new bookings.
_SCOPE = """WITH scope AS (
    SELECT r.id,r.slug,r.name,coalesce(r.timezone,o.timezone) AS zone,
        (:admin OR a.user_id IS NOT NULL) AS granted,(:admin OR coalesce(a.manager,0)) AS managed,
        r.state='active' AS active
    FROM resources r CROSS JOIN organization o
    LEFT JOIN resource_access a ON a.resource_id=r.id AND a.user_id=:user
    WHERE r.state!='draft' AND (:admin OR a.user_id IS NOT NULL OR (r.state='active' AND r.visibility='occupancy'))
), visible AS (
    SELECT s.slug,s.zone,s.managed,b.booking_id,b.group_id,b.start_utc,b.end_utc,
        (s.granted AND b.owner_id IS :user AND :user IS NOT NULL) AS mine
    FROM scope s JOIN booking_intervals b ON b.resource_id=s.id
    WHERE NOT b.cancelled AND (s.managed OR (s.granted AND b.owner_id=:user) OR (s.active AND b.end_utc>unixepoch()))
) """


def _calendar(viewer: Viewer) -> CalendarPage:
    query = viewer.db.exec_driver_sql
    params = {'user': viewer.user_id, 'admin': viewer.admin}
    resources = query(
        _SCOPE
        + """SELECT slug,name,zone AS timezone,
        CASE WHEN active AND granted THEN id END AS resource_id FROM scope ORDER BY name,slug""",
        params,
    )
    entries = query(
        _SCOPE
        + """SELECT v.slug,v.start_utc,v.end_utc,g.name AS 'group',v.mine,
        CASE WHEN d.timezone=v.zone THEN d.kind ELSE 'timed' END AS kind,
        CASE WHEN v.managed OR v.mine THEN d.purpose END AS purpose,
        (SELECT json_group_array(json_object('label',a.label,'value',json(a.value)))
            FROM calendar_answers a WHERE a.booking_id=v.booking_id
            AND (v.managed OR (v.mine AND a.owner_visible) OR a.published)) AS answers
        FROM visible v LEFT JOIN bookings d USING(booking_id) LEFT JOIN booking_group_labels g USING(booking_id)
        ORDER BY v.start_utc,v.slug""",
        params,
    )
    filters = None
    if viewer.user_id:
        row = query(
            _SCOPE
            + """SELECT s.slug,g.name,f.mine FROM calendar_filters f
            LEFT JOIN scope s ON s.id=f.resource_id
            LEFT JOIN booking_groups g ON g.id=f.group_id AND (SELECT groups_enabled FROM organization)
                AND EXISTS (SELECT 1 FROM visible v WHERE v.group_id=g.id)
            WHERE f.user_id=:user""",
            params,
        ).first()
        filters = (
            CalendarFilters(resource=row.slug, group=row.name, mine=bool(row.mine))
            if row
            else CalendarFilters(resource=None, group=None, mine=False)
        )
    return CalendarPage(
        resources=[CalendarResource.model_validate(item) for item in resources.mappings()],
        entries=[CalendarEntry(**{**item, 'answers': json.loads(item['answers'])}) for item in entries.mappings()],
        filters=filters,
    )


def calendar_router(scoped: Authorize, read: Callable[[Request], AbstractContextManager[Viewer]]) -> APIRouter:
    router = APIRouter(prefix='/api/v1/calendar')

    @router.get('')
    def calendar(request: Request, response: Response) -> CalendarPage:
        response.headers.update({'Cache-Control': 'private, no-store', 'Vary': 'Cookie'})
        with read(request) as viewer:
            return _calendar(viewer)

    @router.put('/filters', status_code=204)
    def remember(request: Request, filters: CalendarFilters) -> None:
        with scoped(request) as actor:
            params = {'user': actor.id, 'admin': actor.admin, **filters.model_dump()}
            row = actor.db.exec_driver_sql(
                _SCOPE
                + """SELECT
                (SELECT id FROM scope WHERE slug=:resource) AS resource_id,
                (SELECT g.id FROM visible v JOIN booking_groups g ON g.id=v.group_id
                 WHERE (SELECT groups_enabled FROM organization) AND g.name=:group LIMIT 1) AS group_id""",
                params,
            ).one()
            if (filters.resource is not None and row.resource_id is None) or (
                filters.group is not None and row.group_id is None
            ):
                raise HTTPException(409, 'changed')
            actor.db.exec_driver_sql(
                """INSERT INTO calendar_filters(user_id,resource_id,group_id,mine) VALUES (?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET resource_id=excluded.resource_id,group_id=excluded.group_id,mine=excluded.mine""",
                (actor.id, row.resource_id, row.group_id, filters.mine),
            )

    return router
