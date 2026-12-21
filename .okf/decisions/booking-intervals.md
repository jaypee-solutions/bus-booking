---
type: Decision
title: Booking intervals
description: Half-open reservation intervals and local end-of-day semantics.
tags: [booking, intervals, time]
timestamp: "2026-12-20T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/PRD.md
    title: "Resource Booking product requirements"
---

# Booking intervals

Bookings occupy half-open intervals on one resource. Exact adjacency is allowed with zero
buffers. Interpret local times in the resource timezone, inherited from the organization unless
overridden. All-day, open-end and explicit 23:59 ends reach the next exclusive local midnight.
Reject ambiguous or nonexistent explicit times. Store UTC instants with timezone context.[^prd]

[^prd]: Resource Booking product requirements
