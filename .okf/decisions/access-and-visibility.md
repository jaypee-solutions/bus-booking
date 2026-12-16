---
type: Decision
title: Access and visibility
description: Role-based reservation visibility and individual administrator identity.
tags: [access, privacy, visibility]
timestamp: "2026-10-23T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md
    title: "Bus Booking: Product Requirements Document"
  - id: adr-0001
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/adr/0001-public-plan-privacy.md
    title: Public occupancy plan exposes minimal information
---

# Access and visibility

Bookers see their own retained details and other bookings' interval and Nutzergruppe only;
administrators see all retained details. The anonymous plan follows the same minimal disclosure,
and administration uses named personal Authentik accounts rather than shared or legacy accounts.
See `docs/PRD.md` and `docs/adr/0001-public-plan-privacy.md`.[^prd][^adr-0001]

[^prd]: Bus Booking: Product Requirements Document
[^adr-0001]: Public occupancy plan exposes minimal information
