---
type: Project
title: Resource Booking
description: Self-hosted exclusive reservations, first deployed for the TSV Blaichach Sportbus.
tags: [resource, booking, platform]
timestamp: "2026-12-20T00:00:00Z"
sources:
  - id: prd
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md
    title: Resource Booking product requirements
  - id: deployment
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/deployments/tsv-blaichach.md
    title: TSV Blaichach deployment
---

# Resource Booking

The [platform](decisions/resource-platform.md) serves one organization per installation. The
product requirements index owns the R1–R3 release boundaries. Domain terms live in `GLOSSARY.md`.
The target repository and package names are `resource-booking` and `resource_booking`.[^prd]

The existing service provides SQLite WAL, health reporting and Pocket ID administrator access.
The target extends [Pocket ID to all users](decisions/access-and-visibility.md), not application
login links. The React application and repository migration are planned, not deployed.[^prd]

TSV's [Sportbus launch](decisions/launch-and-migration.md) uses a separate initialization and
migration procedure. See the [legacy module](legacy-bus-module.md) for historical behavior.
Production verification is separate from application tests.[^deployment]

[^prd]: Resource Booking product requirements
[^deployment]: TSV Blaichach deployment
