"""Erase one verified person. The same scope is applied on request and again to any restored database."""

import hashlib
import json

from collections.abc import Iterable

import sqlalchemy as sa

from pydantic import BaseModel, ConfigDict

from resource_booking.notifications import erasure_notice
from resource_booking.publication import Kind
from resource_booking.retention import remove_accounts, scrub_bookings


class Erasure(BaseModel):
    """The minimum needed to find the person again in an older database: local IDs and digests."""

    model_config = ConfigDict(extra='forbid', strict=True)
    users: list[str]
    identities: list[str]
    addresses: list[str]
    bookings: list[str]
    contacts: list[str]
    by: str


class FreedSlot(BaseModel):
    resource: str
    start_utc: int
    end_utc: int


class ContactReview(BaseModel):
    key: str
    resource: str
    kind: Kind
    text: str
    url: str | None
    matched: bool


class ErasurePreview(BaseModel):
    user_id: str
    label: str
    version: int
    pending: bool
    slots: list[FreedSlot]
    bookings: int
    invitations: int
    grants: int
    notifications: int
    recipients: int
    contacts: list[ContactReview]


def _digest(*parts: str) -> str:
    return hashlib.sha256('\0'.join(parts).encode()).hexdigest()


def _address_digest(address: str) -> str:
    return _digest(address.casefold())


def _contact_key(item: dict) -> str:
    return _digest(item['text'], item['url'] or '')


def _ids(values: Iterable[str]) -> dict[str, object]:
    return {'ids': json.dumps(list(values))}


_IN_IDS = 'SELECT value FROM json_each(:ids)'
# Future reservations only: a started one is history and stays as ownerless occupancy.
_FUTURE = f'owner_id IN ({_IN_IDS}) AND NOT cancelled AND start_utc > unixepoch()'


def _addresses(db: sa.Connection, user: sa.Row) -> set[str]:
    verified = db.exec_driver_sql('SELECT email FROM verified_addresses WHERE user_id=?', (user.id,)).scalars()
    return {address.casefold() for address in (user.email, *verified) if address}


def _invitations(db: sa.Connection, digests: set[str]) -> list[str]:
    rows = db.exec_driver_sql('SELECT id,email FROM users WHERE subject IS NULL')
    return [row.id for row in rows if _address_digest(row.email) in digests]


def _recipient_lists(db: sa.Connection) -> list[tuple[str, str | None, list[str]]]:
    rows = db.exec_driver_sql(
        """SELECT 'mail_settings',NULL,addresses FROM mail_settings
        UNION ALL SELECT 'resource_mail_settings',resource_id,addresses FROM resource_mail_settings
        WHERE addresses IS NOT NULL"""
    )
    return [(table, key, json.loads(addresses)) for table, key, addresses in rows]


def _information(db: sa.Connection) -> list[tuple[str, str, list[dict]]]:
    rows = db.exec_driver_sql("SELECT id,name,information FROM resources WHERE information!='[]' ORDER BY name,id")
    return [(key, name, json.loads(information)) for key, name, information in rows]


def preview(db: sa.Connection, user: sa.Row) -> ErasurePreview:
    """Report what erasing this account affects, including free text only a person can judge."""
    addresses = _addresses(db, user)
    digests = {_address_digest(address) for address in addresses}
    users = {user.id, *_invitations(db, digests)}
    values = {**_ids(users), 'user': user.id}
    count = db.exec_driver_sql
    slots = db.exec_driver_sql(
        f"""SELECT r.name AS resource,b.start_utc,b.end_utc FROM booking_intervals b
        JOIN resources r ON r.id=b.resource_id WHERE {_FUTURE} ORDER BY b.start_utc,r.name""",
        values,
    )
    terms = {term.casefold() for term in (user.name, *addresses) if term}
    contacts = [
        ContactReview(
            key=_contact_key(item),
            resource=name,
            kind=item['kind'],
            text=item['text'],
            url=item['url'],
            matched=any(term in f'{item["text"]} {item["url"]}'.casefold() for term in terms),
        )
        for _, name, items in _information(db)
        for item in items
    ]
    return ErasurePreview(
        user_id=user.id,
        label=' · '.join(filter(None, (user.name, user.email))) or user.id,
        version=user.version,
        pending=user.subject is None,
        slots=[FreedSlot.model_validate(row, from_attributes=True) for row in slots],
        bookings=count('SELECT count(*) FROM booking_intervals WHERE owner_id=?', (user.id,)).scalar_one(),
        invitations=len(users) - (user.subject is not None),
        grants=count(
            """SELECT (SELECT count(*) FROM grants WHERE user_id=:user)
            + (SELECT count(*) FROM members WHERE user_id=:user)""",
            values,
        ).scalar_one(),
        notifications=count(
            """SELECT (SELECT count(*) FROM mail_deliveries WHERE subject_id=:user OR recipient=:user)
            + (SELECT count(*) FROM mail_events WHERE user_id=:user)""",
            values,
        ).scalar_one(),
        recipients=sum(
            address.casefold() in addresses for _, _, entries in _recipient_lists(db) for address in entries
        ),
        contacts=sorted(contacts, key=lambda contact: not contact.matched),
    )


def scope(db: sa.Connection, user: sa.Row, contacts: list[str], by: str) -> Erasure | None:
    """Freeze what to erase, or `None` if a chosen contact no longer exists."""
    if set(contacts) - {_contact_key(item) for _, _, items in _information(db) for item in items}:
        return None
    digests = {_address_digest(address) for address in _addresses(db, user)}
    owned = db.exec_driver_sql('SELECT booking_id FROM booking_intervals WHERE owner_id=?', (user.id,))
    return Erasure(
        users=list({user.id, *_invitations(db, digests)}),
        identities=[] if user.subject is None else [_digest(user.issuer, user.subject)],
        addresses=sorted(digests),
        bookings=list(owned.scalars()),
        contacts=contacts,
        by=by,
    )


def _cancel(db: sa.Connection, users: set[str], actor: str | None) -> list[str]:
    """Free future slots with an audit entry naming nobody but the administrator, and no booking mail."""
    values = _ids(users)
    freed = list(db.exec_driver_sql(f'SELECT booking_id FROM booking_intervals WHERE {_FUTURE}', values).scalars())
    values = {**_ids(freed), 'actor': actor}
    for statement in (
        f'UPDATE booking_intervals SET cancelled=1 WHERE booking_id IN ({_IN_IDS})',
        f'UPDATE bookings SET version=version+1 WHERE booking_id IN ({_IN_IDS})',
        f"""INSERT INTO booking_audit(event_id,booking_id,actor_id,action,version)
            SELECT lower(hex(randomblob(16))),booking_id,:actor,'cancelled',version
            FROM bookings WHERE booking_id IN ({_IN_IDS})""",
    ):
        db.exec_driver_sql(statement, values)
    return freed


def _remove_identifiers(db: sa.Connection, users: set[str], identities: set[str]) -> None:
    values = _ids(users)
    for statement in (
        f'UPDATE bookings SET actor_id=NULL WHERE actor_id IN ({_IN_IDS})',
        f"UPDATE booking_audit SET actor_id=NULL,reason='' WHERE actor_id IN ({_IN_IDS})",
        f"UPDATE booking_audit SET owner_id=NULL,reason='' WHERE owner_id IN ({_IN_IDS})",
        f'UPDATE user_audit SET actor=NULL WHERE actor IN ({_IN_IDS})',
        f'UPDATE user_audit SET target=NULL WHERE target IN ({_IN_IDS})',
        # Permission events keep their resource, group and role; CASE avoids parsing plain-ID targets as JSON.
        f"""UPDATE user_audit SET target=json_remove(target,'$.user_id')
            WHERE CASE WHEN action LIKE 'permission.%' THEN target->>'user_id' END IN ({_IN_IDS})""",
        f'UPDATE resource_audit SET actor=NULL WHERE actor IN ({_IN_IDS})',
    ):
        db.exec_driver_sql(statement, values)
    pairs = db.exec_driver_sql('SELECT DISTINCT issuer,subject FROM identity_audit WHERE subject IS NOT NULL').all()
    for issuer, subject in pairs:
        if _digest(issuer, subject) in identities:
            db.exec_driver_sql(
                'UPDATE identity_audit SET issuer=NULL,subject=NULL WHERE issuer=? AND subject=?', (issuer, subject)
            )


def _remove_contacts(db: sa.Connection, addresses: set[str], contacts: set[str]) -> None:
    for resource, _, items in _information(db):
        kept = [item for item in items if _contact_key(item) not in contacts]
        if len(kept) != len(items):
            db.exec_driver_sql(
                'UPDATE resources SET information=?,publication_version=publication_version+1 WHERE id=?',
                (json.dumps(kept), resource),
            )
    for table, resource, entries in _recipient_lists(db):
        kept = [address for address in entries if _address_digest(address) not in addresses]
        if len(kept) != len(entries):
            condition, key = ('id=?', 1) if resource is None else ('resource_id=?', resource)
            db.exec_driver_sql(
                f'UPDATE {table} SET addresses=?,version=version+1 WHERE {condition}', (json.dumps(kept), key)
            )
    for row in db.exec_driver_sql("SELECT id,recipient FROM mail_deliveries WHERE role='extra'").all():
        if _address_digest(row.recipient) in addresses:
            db.exec_driver_sql('DELETE FROM mail_deliveries WHERE id=?', (row.id,))


def erase(db: sa.Connection, erasure: Erasure) -> set[str]:
    """Apply one erasure inside the caller's write transaction and return the erased account IDs.

    An older restored database may know the person under another account or still hold the invitation,
    hence the digest matches. Accounts that merely share an address belong to other people and stay.
    """
    identities, addresses = set(erasure.identities), set(erasure.addresses)
    accounts = db.exec_driver_sql('SELECT id,issuer,subject FROM users WHERE subject IS NOT NULL')
    users = {
        *erasure.users,
        *(row.id for row in accounts if _digest(row.issuer, row.subject) in identities),
        *_invitations(db, addresses),
    }
    by = db.exec_driver_sql('SELECT id FROM users WHERE id=?', (erasure.by,)).scalar_one_or_none()
    values = {**_ids(users), 'bookings': json.dumps(erasure.bookings)}
    # A restored booking may not name its later owner yet, but must never lose another person's details.
    bookings = list(
        db.exec_driver_sql(
            f"""SELECT booking_id FROM booking_intervals WHERE owner_id IN ({_IN_IDS})
            OR (owner_id IS NULL AND booking_id IN (SELECT value FROM json_each(:bookings)))""",
            values,
        ).scalars()
    )
    freed = _cancel(db, users, by)
    for table in ('grants', 'manual_members', 'mapped_members'):
        db.exec_driver_sql(f'DELETE FROM {table} WHERE user_id IN ({_IN_IDS})', values)
    # Without a responsible administrator there is nobody to tell, but queued mail must still go.
    notify = freed if by else []
    for user in users:
        erasure_notice(db, user_id=user, administrator_id=by or '', booking_ids=notify)
        notify = []
    scrub_bookings(db, _IN_IDS, _ids(bookings))
    _remove_identifiers(db, users, identities)
    _remove_contacts(db, addresses, set(erasure.contacts))
    remove_accounts(db, list(users))
    return users
