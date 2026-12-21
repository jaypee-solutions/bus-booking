---
type: Decision
title: Reservation storage
description: SQLite booking confirmation, duplicate protection and notification intent.
tags: [sqlite, storage, booking]
timestamp: "2026-12-21T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/PRD.md
    title: "Resource Booking product requirements"
  - id: adr-0003
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0003-sqlite-overlap-control.md
    title: Serialize booking conflict checks in SQLite
  - id: confirmation
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0022-booking-confirmation.md
    title: Reject duplicate booking attempts without replaying private confirmations
---

# Reservation storage

SQLite WAL is the default. Serialize the resource-scoped conflict check, booking write, audit and
outbox intent in one `BEGIN IMMEDIATE` transaction. Retry delivery without rebooking. Application
commands own consistent backup and restore; infrastructure schedules and protects copies. R3
PostgreSQL support must preserve conflict guarantees.[^prd][^adr-0003]

Only a committed creation consumes the actor's request identifier. Reject repeats after checking
live access; fetch the owner's list rather than replaying private data. Recheck the future start
before commit. Save answers against immutable revisions, but apply current restrictions on read.
Use the [original timezone and end convention](booking-intervals.md) for confirmations.
The outbox references an audit event, not a saved email address.[^confirmation]

[^confirmation]: Reject duplicate booking attempts without replaying private confirmations
[^prd]: Resource Booking product requirements
[^adr-0003]: Serialize booking conflict checks in SQLite
