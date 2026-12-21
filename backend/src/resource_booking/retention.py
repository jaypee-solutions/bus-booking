"""Scheduled retention: every data class has its own clock; occupancy statistics outlive the people."""

import json

from collections.abc import Sequence

import sqlalchemy as sa

from pydantic import BaseModel, ConfigDict, Field


class RetentionPolicy(BaseModel):
    """Retention clocks chosen by an Organization Admin."""

    model_config = ConfigDict(extra='forbid', strict=True)
    version: int = Field(ge=1, lt=2**63)
    booking_years: int = Field(ge=1, le=10)
    audit_years: int = Field(ge=1, le=10)
    authentication_days: int = Field(ge=1, le=1095)
    invitation_days: int = Field(ge=1, le=365)
    # Erasure markers must outlive every restorable copy; backups rotate within 30 days.
    marker_days: int = Field(ge=30, le=365)


def read_policy(db: sa.Connection) -> RetentionPolicy:
    row = db.exec_driver_sql(
        """SELECT version,booking_years,audit_years,authentication_days,invitation_days,marker_days
        FROM retention_policy"""
    ).one()
    return RetentionPolicy.model_validate(row, from_attributes=True)


def store_policy(db: sa.Connection, policy: RetentionPolicy) -> None:
    db.exec_driver_sql(
        """UPDATE retention_policy SET version=:version,booking_years=:booking_years,audit_years=:audit_years,
        authentication_days=:authentication_days,invitation_days=:invitation_days,marker_days=:marker_days""",
        policy.model_dump(),
    )


def _run(db: sa.Connection, statements: Sequence[str], values: dict[str, object]) -> int:
    return sum(db.exec_driver_sql(statement, values).rowcount for statement in statements)


def scrub_bookings(db: sa.Connection, selection: str, values: dict[str, object]) -> int:
    """Remove owner and personal text from the selected bookings; interval, status and group remain.

    `selection` is a trusted SQL query for booking IDs that must not depend on the owner links it removes.
    A field counts as personal if any of its versions was free text or was not declared non-personal.
    """
    return _run(
        db,
        (
            f'UPDATE booking_intervals SET owner_id=NULL WHERE owner_id IS NOT NULL AND booking_id IN ({selection})',
            f"""UPDATE bookings SET purpose='',cancel_reason=''
                WHERE (purpose!='' OR cancel_reason!='') AND booking_id IN ({selection})""",
            f"""DELETE FROM booking_answers WHERE booking_id IN ({selection}) AND field_id IN (
                SELECT field_id FROM field_versions
                WHERE definition->>'personal' IS NOT 0 OR definition->>'kind' IN ('text','multiline'))""",
            f"UPDATE booking_audit SET reason='' WHERE reason!='' AND booking_id IN ({selection})",
        ),
        values,
    )


def remove_accounts(db: sa.Connection, user_ids: Sequence[str]) -> int:
    """Delete accounts and everything only they own, also on connections without foreign key enforcement."""
    tables = ('grants', 'manual_members', 'mapped_members', 'affiliations', 'verified_addresses', 'calendar_filters')
    selection = 'SELECT value FROM json_each(:users)'
    return _run(
        db,
        [f'DELETE FROM {table} WHERE user_id IN ({selection})' for table in (*tables, 'mail_events')]
        + [f'DELETE FROM users WHERE id IN ({selection})'],
        {'users': json.dumps(list(user_ids))},
    )


def expire_invitations(db: sa.Connection) -> int:
    """Withdraw overdue invitations. Sign-in calls this first so that none can be claimed before cleanup runs."""
    expired = (
        db.exec_driver_sql(
            """SELECT id FROM users WHERE subject IS NULL
            AND invited <= unixepoch() - 86400 * (SELECT invitation_days FROM retention_policy)"""
        )
        .scalars()
        .all()
    )
    if not expired:
        return 0
    removed = remove_accounts(db, expired)
    db.exec_driver_sql(
        "INSERT INTO user_audit(action) SELECT 'invitation.expired' FROM json_each(?)", (json.dumps(list(expired)),)
    )
    return removed


def apply_retention(db: sa.Connection) -> int:
    """Anonymize everything past its clock and return the number of changed records. Safe to repeat."""
    policy = read_policy(db)
    values: dict[str, object] = {
        'booking': f'-{policy.booking_years} years',
        'audit': f'-{policy.audit_years} years',
        'authentication': policy.authentication_days * 86400,
    }
    ended = "SELECT booking_id FROM booking_intervals WHERE end_utc <= unixepoch('now', :booking, 'floor')"
    audited = "occurred <= unixepoch('now', :audit, 'floor')"
    removed = expire_invitations(db) + scrub_bookings(db, ended, values)
    return removed + _run(
        db,
        (
            f'UPDATE bookings SET actor_id=NULL WHERE actor_id IS NOT NULL AND booking_id IN ({ended})',
            f"""UPDATE booking_audit SET actor_id=NULL,owner_id=NULL
                WHERE (actor_id IS NOT NULL OR owner_id IS NOT NULL) AND booking_id IN ({ended})""",
            f"""DELETE FROM notification_outbox
                WHERE event_id IN (SELECT event_id FROM booking_audit WHERE booking_id IN ({ended}))""",
            f'DELETE FROM mail_events WHERE booking_id IN ({ended})',
            f"""DELETE FROM mail_deliveries WHERE booking_id IN ({ended})
                OR created <= unixepoch() - 86400 * (SELECT history_days FROM mail_settings)""",
            f"""UPDATE user_audit SET actor=NULL,target=NULL
                WHERE (actor IS NOT NULL OR target IS NOT NULL) AND {audited}""",
            f'UPDATE resource_audit SET actor=NULL WHERE actor IS NOT NULL AND {audited}',
            """UPDATE identity_audit SET issuer=NULL,subject=NULL
                WHERE subject IS NOT NULL AND occurred <= unixepoch() - :authentication""",
        ),
        values,
    )
