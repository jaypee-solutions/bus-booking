---
type: Project
title: Resource Booking
description: Self-hosted exclusive reservations, first deployed for the TSV Blaichach Sportbus.
tags: [resource, booking, platform]
timestamp: "2026-12-21T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/PRD.md
    title: Resource Booking product requirements
  - id: deployment
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/deployments/tsv-blaichach.md
    title: TSV Blaichach deployment
---

# Resource Booking

The [platform](decisions/resource-platform.md) serves one organization per installation. The
product requirements index owns the R1–R3 release boundaries. Domain terms live in `GLOSSARY.md`.
The `resource-booking` repository contains the `resource_booking` package in `backend/`.[^prd]

The service provides SQLite WAL, health reporting and
[Pocket ID for all users](decisions/access-and-visibility.md), not application login links.[^prd]
The German React client supports invitations, suspension, scoped resource permissions,
resource administration, booking field previews, [Booking Groups](decisions/booking-groups.md),
resource publication, visitor discovery and organization defaults through versioned APIs.
Bookers can [reserve an authorized resource](decisions/reservation-storage.md) and see their
own confirmations, recover drafts and manage eligible reservations. Managers can correct
bookings within scope. Delivery runs after commit. Use the scoped audit, protected metrics and
[privacy recovery procedure](decisions/privacy-and-retention.md) for operations.
See the [backend cutover](decisions/backend-cutover.md) before upgrading an installation.

TSV's [Sportbus launch](decisions/launch-and-migration.md) uses a separate initialization and
migration procedure. See the [legacy module](legacy-bus-module.md) for historical behavior.
Production verification is separate from application tests.[^deployment]

[^prd]: Resource Booking product requirements
[^deployment]: TSV Blaichach deployment
