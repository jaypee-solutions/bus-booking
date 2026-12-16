---
type: Decision
title: Privacy and retention
description: Retention, erasure and backup reconciliation for booking data.
tags: [privacy, retention, erasure]
timestamp: "2026-10-23T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md
    title: "Bus Booking: Product Requirements Document"
  - id: adr-0004
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/adr/0004-retention-and-erasure.md
    title: Separate scheduled retention from privacy erasure
---

# Privacy and retention

Booking-linked personal data and matching audit identifiers are scrubbed three years after
scheduled trip end; a distinct erasure path cancels future bookings and scrubs retained personal
details sooner. Backups rotate for at most 30 days, and erasures are reconciled before restored data
is served.[^prd][^adr-0004]

[^prd]: Bus Booking: Product Requirements Document
[^adr-0004]: Separate scheduled retention from privacy erasure
