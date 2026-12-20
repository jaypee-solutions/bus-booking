---
okf_version: "0.3"
title: Bus Booking — Knowledge Bundle
description: >-
  Use this bundle when planning Bus Booking features, reviewing booking rules or preparing
  the migration from the legacy bus module.
---

# Bus Booking — Knowledge Bundle

* [Bus Booking](project.md) - Resource booking platform launching with the TSV Blaichach Sportbus.
* [Legacy bus module](https://github.com/jaypee-solutions/bus-booking/blob/main/docs/PRD.md#21-the-old-module) -
  how the old PHP bus booking worked, its data and its defects

# Decisions

* [decisions](decisions/index.md) - implementation-time decisions not captured (or not yet captured)
  as formal ADRs
* [Resource booking platform](decisions/resource-platform.md) -
  One organization per installation, exclusive resources and the React/FastAPI deployment.
* [Booking intervals](decisions/booking-intervals.md) -
  Half-open reservation intervals and local end-of-day semantics.
* [Booking groups](decisions/booking-groups.md) -
  Canonical affiliation for club sections and approved outside organizations.
* [Access and visibility](decisions/access-and-visibility.md) -
  Role-based reservation visibility and individual administrator identity.
* [Privacy and retention](decisions/privacy-and-retention.md) -
  Retention, erasure and backup reconciliation for booking data.
* [Reservation storage](decisions/reservation-storage.md) -
  Intended SQLite write serialization and backup design.
* [Launch and migration](decisions/launch-and-migration.md) -
  Sportbus-only launch scope and explicit migration cutover gates.

# Playbooks

* [playbooks](playbooks/index.md) - repeatable operational how-tos for working on this project
