---
type: Decision
title: Privacy and retention
description: Retention, erasure and backup reconciliation for booking data.
tags: [privacy, retention, erasure]
timestamp: "2026-12-20T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/PRD.md
    title: "Resource Booking product requirements"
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

[^prd]: Resource Booking product requirements
[^adr-0004]: Separate scheduled retention from privacy erasure
