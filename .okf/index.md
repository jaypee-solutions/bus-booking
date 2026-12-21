---
okf_version: "0.3"
title: Resource Booking — Knowledge Bundle
description: >-
  Use this bundle when planning Resource Booking features, reviewing booking rules or preparing
  the migration from the legacy bus module.
---

# Resource Booking — Knowledge Bundle

* [Resource Booking](project.md) - Product scope, current foundation and first deployment.
* [Legacy bus module](legacy-bus-module.md) -
  how the old PHP bus booking worked, its data and its defects

# Decisions

* [decisions](decisions/index.md) - implementation-time decisions not captured (or not yet captured)
  as formal ADRs
* [Backend cutover](decisions/backend-cutover.md) - Upgrade without changing storage or OIDC.
* [Resource booking platform](decisions/resource-platform.md) -
  One organization per installation, exclusive resources and the React/FastAPI deployment.
* [Booking intervals](decisions/booking-intervals.md) -
  Half-open reservation intervals and local end-of-day semantics.
* [Booking groups](decisions/booking-groups.md) -
  Canonical affiliation for club sections and approved outside organizations.
* [Access and visibility](decisions/access-and-visibility.md) -
  Pocket ID for all users, local access grants and resource-scoped disclosure.
* [Privacy and retention](decisions/privacy-and-retention.md) -
  Retention, erasure and backup reconciliation for booking data.
* [Reservation storage](decisions/reservation-storage.md) -
  Atomic booking confirmation, duplicate protection and notification intent.
* [Launch and migration](decisions/launch-and-migration.md) -
  Sportbus-only launch scope and explicit migration cutover gates.

# Playbooks

* [Playbooks](playbooks/index.md) - repeatable operational how-tos for working on this project
