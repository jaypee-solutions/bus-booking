---
type: Decision
title: Reservation storage
description: Intended SQLite write serialization and backup design.
tags: [sqlite, storage, booking]
timestamp: "2026-12-20T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/PRD.md
    title: "Resource Booking product requirements"
  - id: adr-0003
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0003-sqlite-overlap-control.md
    title: Serialize booking conflict checks in SQLite
---

# Reservation storage

SQLite WAL is the default. Serialize the resource-scoped conflict check, booking write, audit and
outbox intent in one `BEGIN IMMEDIATE` transaction. Retry delivery without rebooking. Application
commands own consistent backup and restore; infrastructure schedules and protects copies. R3
PostgreSQL support must preserve conflict guarantees.[^prd][^adr-0003]

[^prd]: Resource Booking product requirements
[^adr-0003]: Serialize booking conflict checks in SQLite
