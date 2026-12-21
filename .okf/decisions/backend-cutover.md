---
type: Decision
title: Backend cutover
description: Upgrade the Python service without replacing the SQLite volume or OIDC registration.
tags: [deployment, sqlite, identity]
timestamp: "2026-12-21T00:00:00Z"
sources:
  - id: cutover
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0013-backend-cutover.md
    title: Keep storage and Pocket ID registration independent of the package rename
---

# Backend cutover

Run `resource_booking` from the backend uv project. Replace the old environment prefix with
`RESOURCE_BOOKING_` and use an absolute data directory. Keep the entire original volume, including
`bus-booking.sqlite3` and WAL sidecars. A healthy empty volume is not proof of data continuity.
Verify a known committed record after replacement. Keep the registered callback, logout routes
and administrator group unchanged.[^cutover]

[^cutover]: Keep storage and Pocket ID registration independent of the package rename
