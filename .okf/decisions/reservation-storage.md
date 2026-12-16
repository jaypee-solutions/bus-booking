---
type: Decision
title: Reservation storage
description: Intended SQLite write serialization and backup design.
tags: [sqlite, storage, booking]
timestamp: "2026-10-23T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md
    title: "Bus Booking: Product Requirements Document"
  - id: adr-0003
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/adr/0003-sqlite-overlap-control.md
    title: Serialize booking conflict checks in SQLite
---

# Reservation storage

The intended design uses SQLite in WAL mode on a persistent volume, with overlap checks and saves
serialized in `BEGIN IMMEDIATE` transactions. SQLite-safe backups and tested restore are required;
this describes a design, not deployed infrastructure.[^prd][^adr-0003]

[^prd]: Bus Booking: Product Requirements Document
[^adr-0003]: Serialize booking conflict checks in SQLite
