---
type: Project
title: Bus Booking
description: Standalone web application for reserving the TSV Blaichach Sportbus.
resource: https://github.com/jaypee-solutions/bus-booking
tags: [python]
timestamp: "2026-10-23T00:00:00Z"
sources:
  - id: repository
    resource: https://github.com/jaypee-solutions/bus-booking
    title: Bus Booking repository
  - id: prd
    resource: https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md
    title: "Bus Booking: Product Requirements Document"
---

# Overview

Bus Booking replaces the bus reservation module of the in-house CMS of TSV Blaichach with a
standalone German-language web application. Administrators use named Authentik accounts; bookers
authenticate with one-time email links.[^prd] The reviewed requirements are in
[the PRD](https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md);
the behaviour of the old module is analysed in
[legacy bus module](https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md#21-the-old-module).

# Status

The PRD is reviewed; launch prerequisites remain outstanding.[^prd] The code is still the generated
template; nothing is implemented.[^repository]

# Sources of truth (not duplicated here)

- `AGENTS.md` — agent operating rules for this repository; read this first
- `README.md` — what the project is and how to run it

[^repository]: [Bus Booking repository](https://github.com/jaypee-solutions/bus-booking)
[^prd]: Bus Booking: Product Requirements Document
