---
type: Decision
title: Privacy and retention
description: Retention, erasure and backup reconciliation for booking data.
tags: [privacy, retention, erasure]
timestamp: "2026-12-21T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/PRD.md
    title: "Resource Booking product requirements"
  - id: recovery
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0024-offline-recovery.md
    title: Keep privacy decisions outside the SQLite rollback boundary
  - id: adr-0004
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0004-retention-and-erasure.md
    title: Separate scheduled retention from privacy erasure
---

# Privacy and retention

Retention is configurable by data class. Default to three years after scheduled end for booking
data and linked audit, and three years after event time for standalone audit. Visibility does not
remove personal-data status. Verified erasure cancels future bookings and scrubs personal details
sooner. Reconcile erasures before serving restored data. TSV backups rotate within 30 days.
[^prd][^adr-0004]

Write privacy markers before committing the database change. Protect the current ledger outside
the snapshot rotation. Restore only to a clean directory with the latest ledger, never directly
from the snapshot. Reject backups aged 30 days or more. Reapply missing markers and retention,
suppress stale mail and verify integrity before exposing restored data.[^recovery]

[^recovery]: Keep privacy decisions outside the SQLite rollback boundary
[^prd]: Resource Booking product requirements
[^adr-0004]: Separate scheduled retention from privacy erasure
