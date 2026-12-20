---
type: Project
title: Bus Booking
description: Resource booking platform launching with the TSV Blaichach Sportbus.
resource: https://github.com/jaypee-solutions/bus-booking
tags: [python]
timestamp: "2026-12-20T00:00:00Z"
sources:
  - id: repository
    resource: https://github.com/jaypee-solutions/bus-booking
    title: Bus Booking repository
  - id: prd
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md
    title: "Bus Booking: Product Requirements Document"
---

# Overview

Bus Booking is the first deployment of a [resource booking platform](decisions/resource-platform.md).
It replaces the TSV Blaichach CMS booking module. The Sportbus is the only launch resource.
Administrators use personal Pocket ID accounts; bookers will use one-time email links.[^prd]
The proposed platform requirements are in
[the PRD](https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md);
the behaviour of the old module is analysed in
[legacy bus module](https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md#21-the-old-module).

# Status

The service exposes `/healthz`, uses SQLite WAL and supports
[Pocket ID administrator access](decisions/access-and-visibility.md).[^repository]
See `README.md` for startup and provider configuration. Live identity verification remains a
launch prerequisite.[^prd]

# Sources of truth (not duplicated here)

- `AGENTS.md` — agent operating rules for this repository; read this first
- `README.md` — what the project is and how to run it

[^repository]: [Bus Booking repository](https://github.com/jaypee-solutions/bus-booking)
[^prd]: Bus Booking: Product Requirements Document
