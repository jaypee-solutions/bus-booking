---
type: Decision
title: Booking groups
description: Canonical affiliation for club sections and approved outside organizations.
tags: [booking, groups, terminology]
timestamp: "2026-12-21T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/PRD.md
    title: "Resource Booking product requirements"
  - id: adr-0002
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0002-booking-groups.md
    title: Use Booking group / Nutzergruppe
  - id: eligibility
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0020-booking-group-eligibility.md
    title: Separate current affiliation eligibility from booking history
---

# Booking groups

Booking Groups are optional per installation, required at TSV. Where enabled, select one active
permitted group per new booking. A rename changes displayed names; deactivation prevents a new
assignment but allows retaining the original group on edit. Schools and community organizations
are affiliations, not departments. Access Groups grant [permissions](access-and-visibility.md)
independently.[^prd][^adr-0002]

Start empty and disabled. Disabling hides choices and labels but keeps assignments. Deactivation
clears that group's memberships and defaults, including those on invitations. Reactivation does
not restore them. Resolve display names by ID, never by copying a label to a booking.[^eligibility]

[^eligibility]: Separate current affiliation eligibility from booking history
[^prd]: Resource Booking product requirements
[^adr-0002]: Use Booking group / Nutzergruppe
