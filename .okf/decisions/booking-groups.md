---
type: Decision
title: Booking groups
description: Canonical affiliation for club sections and approved outside organizations.
tags: [booking, groups, terminology]
timestamp: "2026-10-23T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md
    title: "Bus Booking: Product Requirements Document"
  - id: adr-0002
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/adr/0002-booking-groups.md
    title: Use Booking group / Nutzergruppe
---

# Booking groups

Use Booking group / Nutzergruppe for TSV sections and approved outside organizations. New bookings
select exactly one active group; deactivation prevents new selections without detaching the group
from history. This avoids misclassifying schools and community organizations as TSV departments.
See `docs/PRD.md` and `docs/adr/0002-booking-groups.md`.[^prd][^adr-0002]

[^prd]: Bus Booking: Product Requirements Document
[^adr-0002]: Use Booking group / Nutzergruppe
