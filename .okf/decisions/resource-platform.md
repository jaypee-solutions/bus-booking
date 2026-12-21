---
type: Decision
title: Resource booking platform
description: Resource boundaries, Sportbus launch scope and browser deployment.
tags: [resource, frontend, deployment]
timestamp: "2026-12-21T00:00:00Z"
sources:
  - id: resources
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0006-exclusive-resources.md
    title: Reserve one exclusive resource per booking
  - id: frontend
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0007-react-fastapi.md
    title: Build the browser interface separately and deploy it with FastAPI
  - id: fields
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0019-booking-field-revisions.md
    title: Bind disclosure approval to a resource and field revision
  - id: lifecycle
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0017-resource-lifecycle.md
    title: Reserve resource URLs permanently and archive without rewriting history
  - id: prototype
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0014-prototype-boundary.md
    title: Keep booking simulations outside the deployed application
---

# Resource booking platform

One installation serves one organization. Each booking exclusively reserves one resource.
Overlaps conflict only within that resource. The [first deployment](launch-and-migration.md)
provisions only the Sportbus; a room is a test case, not launch inventory.[^resources]

Reserve each `/resources/{slug}` permanently, including after deletion. Only active resources
allow new reservations. Inactivation retains commitments; archival is final and requires no
ongoing or future commitments. Even cancelled intervals prevent deletion. A missing timezone
override follows the organization default without shifting stored UTC instants.[^lifecycle]

Resource Types supply versioned fields. Resources may add fields but cannot override them.
Check label collisions in both directions. Keep old revisions for historical answers; validate
new input against the current role-visible set. Public eligibility needs separate resource
approval for each revision. Never store preview answers.[^fields]

Category is navigation only. Resource settings override inherited type and organization policy
defaults. Never retroactively invalidate an existing booking.

Build the React and TypeScript frontend with Vite and pnpm. Serve it with the FastAPI
modular monolith under one origin, one image and a typed `/api/v1` contract. Enforce
[visibility](access-and-visibility.md) on the server. Keep separate quality gates for frontend
and backend and test their integration with Playwright.[^frontend]

Run `pnpm generate` in `frontend/` after changing the versioned API. FastAPI exports its schema
with temporary storage and without provider credentials. `pnpm check:api` detects stale client
types. Register browser paths explicitly: never return the start page for unknown API, asset or
identity paths. Run `pnpm smoke` against the runtime image, not the Vite server.[^frontend]

Review booking interactions on `prototype/21-booking`, not in the production image. In its
`frontend/` directory, install with `pnpm install --frozen-lockfile`, run `pnpm prototype` and
use `pnpm test:prototype` in another terminal. Share tokens and native controls, never mock
access grants or confirmations in the real client. Keep human approval separate from automated
keyboard, simulated touch and accessibility results.[^prototype]

The [product requirements](../project.md) distinguish the R1 production foundation, R2 general
resource management and R3 integrations and advanced workflows. Do not treat later capabilities
as launch dependencies.

[^resources]: Reserve one exclusive resource per booking
[^lifecycle]: Reserve resource URLs permanently and archive without rewriting history
[^fields]: Bind disclosure approval to a resource and field revision
[^frontend]: Build the browser interface separately and deploy it with FastAPI
[^prototype]: Keep booking simulations outside the deployed application
