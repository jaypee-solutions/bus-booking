"""Read the retained audit trail. A Resource Manager only ever reads one assigned resource."""

import json

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date, datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import sqlalchemy as sa

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from resource_booking.users import Actor

type Authorize = Callable[[Request], AbstractContextManager[Actor]]
type Category = Literal['configuration', 'permission', 'booking', 'security', 'privacy']
type EntityKind = Literal['organization', 'type', 'resource', 'booking', 'user', 'group', 'booking_group']
_PAGE = 50

# One shape for every audit table. `detail` stays raw here; only whitelisted parts of it leave the server.
# Sequence numbers only order entries: exposing them would let managers count foreign events.
_AUDIT = """WITH audit AS (
    SELECT 0 AS source, rowid AS seq, occurred,
        CASE WHEN action LIKE 'privacy.%' THEN 'privacy' WHEN action LIKE 'booking_group.%' THEN 'configuration'
            WHEN action IN ('register','claim','email.changed') THEN 'security' ELSE 'permission' END AS category,
        CASE WHEN action LIKE 'booking_group.{%' THEN 'booking_group.' || (substr(action,15)->>'kind')
            ELSE action END AS action,
        CASE WHEN action LIKE 'booking_group.{%' THEN substr(action,15)
            WHEN action LIKE 'permission.%' THEN target END AS detail,
        actor, NULL AS owner,
        CASE WHEN action='permission.grant' THEN iif(target->>'user_id' IS NULL,'group','user')
            WHEN action IN ('permission.mapping','mapped.add','mapped.remove') THEN 'group'
            WHEN action LIKE 'booking_group.%' AND target='organization' THEN 'organization'
            WHEN action LIKE 'booking_group.%' AND target IN (SELECT id FROM booking_groups) THEN 'booking_group'
            ELSE 'user' END AS kind,
        CASE WHEN action='permission.grant' THEN coalesce(target->>'user_id',target->>'group_id')
            WHEN action='permission.member' THEN target->>'user_id'
            WHEN action='permission.mapping' THEN target->>'group_id'
            WHEN action!='permission.group' THEN target END AS entity,
        CASE WHEN action='permission.grant' THEN target->>'resource_id' END AS resource
    FROM user_audit
    UNION ALL
    SELECT 1, rowid, occurred, 'configuration',
        CASE WHEN instr(action,':') THEN substr(action,1,instr(action,':')-1) ELSE action END,
        CASE WHEN instr(action,':') THEN substr(action,instr(action,':')+1) END,
        actor, NULL,
        CASE WHEN target='organization' THEN 'organization'
            WHEN target IN (SELECT id FROM resource_types) THEN 'type' ELSE 'resource' END,
        target,
        CASE WHEN target!='organization' AND target NOT IN (SELECT id FROM resource_types) THEN target END
    FROM resource_audit
    UNION ALL
    SELECT 2, a.rowid, a.occurred, 'booking', a.action,
        json_object('version',a.version,'changes',a.changes,'reason',a.reason),
        a.actor_id, coalesce(a.owner_id,b.owner_id), 'booking', a.booking_id, b.resource_id
    FROM booking_audit a JOIN booking_intervals b USING(booking_id)
    UNION ALL
    SELECT 3, i.rowid, i.occurred, 'security', i.action, NULL, u.id, NULL, NULL, NULL, NULL
    FROM identity_audit i LEFT JOIN users u ON u.issuer=i.issuer AND u.subject=i.subject
), scoped AS (SELECT * FROM audit WHERE :resource IS NULL OR resource=:resource)
"""


class AuditFilter(BaseModel):
    resource_id: str | None = None
    category: Category | None = None
    action: str | None = None
    actor: str | None = None
    entity: str | None = None
    since: date | None = None
    until: date | None = Field(default=None, lt=date.max)
    offset: int = Field(default=0, ge=0, lt=2**31)


class AuditOption(BaseModel):
    id: str
    label: str


class AuditEntity(AuditOption):
    kind: EntityKind


class AuditChange(BaseModel):
    key: str
    value: str


class AuditEntry(BaseModel):
    occurred: int
    category: Category
    action: str
    actor: str | None
    owner: str | None
    entity: AuditEntity | None
    changes: list[AuditChange]


class AuditPage(BaseModel):
    timezone: str
    actors: list[AuditOption]
    actions: list[str]
    entities: list[AuditEntity]
    entries: list[AuditEntry]
    more: bool


def _authorize(actor: Actor, resource_id: str | None) -> None:
    if actor.admin:
        return
    if not actor.db.exec_driver_sql(
        'SELECT 1 FROM resource_access WHERE resource_id=? AND user_id=? AND manager', (resource_id, actor.id)
    ).first():
        raise HTTPException(403, 'denied', headers={'Cache-Control': 'no-store'})


def _names(actor: Actor) -> dict[str, str]:
    """Label every referenced ID. Only Organization Admins may tell accounts apart by address."""
    names = dict(
        actor.db.exec_driver_sql(
            """SELECT id,name FROM resources UNION ALL SELECT id,name FROM resource_types
            UNION ALL SELECT id,name FROM access_groups UNION ALL SELECT id,name FROM booking_groups"""
        ).all()
    )
    for user_id, name, email in actor.db.exec_driver_sql('SELECT id,name,email FROM users'):
        names[user_id] = ' · '.join(filter(None, (name, email if actor.admin else None))) or user_id
    return names


def _json_details(action: str, data: dict, names: dict[str, str]) -> dict[str, object]:
    """Select the safe parts of a stored permission or Booking Group change."""
    details: dict[str, object] = {key: data.get(key) for key in ('name', 'role', 'provider', 'enabled', 'active')}
    if action == 'permission.member':
        details['group'] = names.get(data['group_id']) or data['group_id']
    if 'remove' in data:
        details['operation'] = 'remove' if data['remove'] else 'add'
    if 'group_ids' in data:
        details['groups'] = ', '.join(names.get(key) or key for key in data['group_ids'])
    if default := data.get('default_id'):
        details['default'] = names.get(default) or default
    return details


def _resource_details(db: sa.Connection, action: str, detail: str, names: dict[str, str]) -> dict[str, object]:
    match action.split('.'):
        case ['field', _]:
            field_id, version = detail.rsplit(':', 1)
            label = db.exec_driver_sql(
                "SELECT definition->>'label' FROM field_versions WHERE field_id=? AND version=?",
                (field_id, int(version)),
            ).scalar_one_or_none()
            return {'field': label or field_id, 'version': version}
        case ['publication']:
            version, change, hours, items = detail.split(':', 3)
            return {'version': version, 'change': change, 'owner_hours': hours, 'items': items}
        case ['type', 'create']:
            return {'template': detail}
        case ['resource', 'create']:
            return {'type': names.get(detail, detail)}
        case ['configure' | 'state' | 'timezone']:
            # A resource without its own timezone inherits the organization default.
            return {'change': detail.replace('None', '–')}
        case _:
            return {}


def _booking_details(data: dict, local: ZoneInfo) -> dict[str, object]:
    """Show moved times. Other booking edits only record which part changed, not its personal content."""
    changed = json.loads(data['changes'] or '{}')
    details: dict[str, object] = {'version': data['version']}
    if interval := changed.get('interval'):
        for key, span in zip(('previous_interval', 'interval'), interval, strict=True):
            details[key] = ' – '.join(f'{datetime.fromtimestamp(moment, local):%d.%m.%Y %H:%M}' for moment in span)
    details.update({f'{key}_changed': True for key in ('purpose', 'group', 'owner', 'fields') if changed.get(key)})
    details['reason'] = data['reason']
    return details


def _changes(db: sa.Connection, row: sa.RowMapping, names: dict[str, str], local: ZoneInfo) -> list[AuditChange]:
    action, detail = row['action'], row['detail']
    if detail is None:
        return []
    if row['category'] == 'booking':
        details = _booking_details(json.loads(detail), local)
    elif action.startswith(('permission.', 'booking_group.')):
        details = _json_details(action, json.loads(detail), names)
    else:
        details = _resource_details(db, action, detail, names)
    return [
        AuditChange(key=key, value=value if isinstance(value, str) else json.dumps(value))
        for key, value in details.items()
        if value is not None and value != ''
    ]


def _entity(row: sa.RowMapping, names: dict[str, str]) -> AuditEntity | None:
    key = row['entity']
    if key is None:
        return None
    # A booking has no name of its own; its resource identifies it for readers.
    named = row['resource'] if row['kind'] == 'booking' else key
    return AuditEntity(id=key, kind=row['kind'], label=names.get(named) or named)


def _page(actor: Actor, search: AuditFilter) -> AuditPage:
    query = actor.db.exec_driver_sql
    zone = query(
        'SELECT coalesce((SELECT timezone FROM resources WHERE id=?),timezone) FROM organization',
        (search.resource_id,),
    ).scalar_one()
    local = ZoneInfo(zone)
    parameters = {
        'resource': search.resource_id,
        'category': search.category,
        'action': search.action,
        'actor': search.actor,
        'entity': search.entity,
        'since': search.since and datetime.combine(search.since, time.min, local).timestamp(),
        'until': search.until and datetime.combine(search.until + timedelta(days=1), time.min, local).timestamp(),
        'limit': _PAGE + 1,
        'offset': search.offset,
    }
    rows = (
        query(
            _AUDIT
            + """SELECT * FROM scoped WHERE (:category IS NULL OR category=:category)
            AND (:action IS NULL OR action=:action) AND (:actor IS NULL OR actor=:actor)
            AND (:entity IS NULL OR entity=:entity OR resource=:entity)
            AND (:since IS NULL OR occurred>=:since) AND (:until IS NULL OR occurred<:until)
            ORDER BY occurred DESC,source,seq DESC LIMIT :limit OFFSET :offset""",
            parameters,
        )
        .mappings()
        .all()
    )
    names = _names(actor)
    # Offer filters for what this scope contains, never the whole directory.
    options = query(
        _AUDIT
        + """SELECT 'actor' AS choice,NULL AS kind,actor AS id FROM scoped WHERE actor IS NOT NULL
        UNION SELECT 'action',NULL,action FROM scoped
        UNION SELECT 'entity',kind,entity FROM scoped WHERE entity IS NOT NULL AND kind!='booking'
        UNION SELECT 'entity','resource',resource FROM scoped WHERE resource IS NOT NULL""",
        parameters,
    ).all()
    return AuditPage(
        timezone=zone,
        actors=sorted(
            (AuditOption(id=key, label=names.get(key) or key) for choice, _, key in options if choice == 'actor'),
            key=lambda option: option.label.casefold(),
        ),
        actions=sorted(key for choice, _, key in options if choice == 'action'),
        entities=sorted(
            (
                AuditEntity(id=key, kind=kind, label=names.get(key) or key)
                for choice, kind, key in options
                if choice == 'entity'
            ),
            key=lambda option: (option.kind, option.label.casefold()),
        ),
        entries=[
            AuditEntry(
                occurred=row['occurred'],
                category=row['category'],
                action=row['action'],
                actor=row['actor'] and names.get(row['actor'], row['actor']),
                owner=row['owner'] and names.get(row['owner'], row['owner']),
                entity=_entity(row, names),
                changes=_changes(actor.db, row, names, local),
            )
            for row in rows[:_PAGE]
        ],
        more=len(rows) > _PAGE,
    )


def audit_router(scoped: Authorize) -> APIRouter:
    router = APIRouter()

    @router.get('/api/v1/audit')
    def audit(request: Request, response: Response, search: Annotated[AuditFilter, Query()]) -> AuditPage:
        response.headers['Cache-Control'] = 'no-store'
        with scoped(request) as actor:
            _authorize(actor, search.resource_id)
            return _page(actor, search)

    return router
