---
type: Decision
title: Booking intervals
description: Half-open reservation intervals and local end-of-day semantics.
tags: [booking, intervals, time]
timestamp: "2026-10-23T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md
    title: "Bus Booking: Product Requirements Document"
---

# Booking intervals

Bookings occupy half-open intervals: exact end-to-start adjacency is allowed. An all-day, open-end,
or explicit 23:59 end reaches exclusive local midnight on the next day; ambiguous or nonexistent
explicit local times are rejected.[^prd]

[^prd]: Bus Booking: Product Requirements Document
