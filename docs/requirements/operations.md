# Architecture and operations

[Scope](../PRD.md) · [UI](calendar-and-visibility.md) · [Privacy](privacy-and-retention.md)

## R1 — one deployable application

Target a monorepo named `resource-booking`. Move existing code, tests and tooling together after
approval. Retain the working identity, storage, health and container foundation. This is the target
layout, not a description of today's checkout.

```text
backend/
  src/resource_booking/
  tests/
  pyproject.toml
  uv.lock
frontend/
  src/
  tests/
  package.json
  pnpm-lock.yaml
docs/
.okf/
Containerfile
```

Use Python 3.14+, `uv` and FastAPI for a modular monolith organized by identity, authorization,
resources, bookings, notifications, administration and privacy. No separate services or message
broker. Use SQLAlchemy 2 and Alembic. Default to one worker and SQLite WAL on a persistent
volume. Isolate locking in the storage layer and serialize booking checks and writes with
`BEGIN IMMEDIATE`. Run the outbox and cleanup jobs in process.

Use `pnpm` to manage the [React frontend](calendar-and-visibility.md). Build static assets with
Vite in a separate image stage. Serve them and the API from one non-root runtime image on one
origin. No production Node process or Vite server. The backend remains authoritative for access,
validation, privacy, transactions and notifications. Generate TypeScript client types from the
FastAPI OpenAPI schema and fail CI on drift. Version JSON routes under `/api/v1` from R1.
Do not issue third-party API credentials in R1.

Keep `/healthz` and Pocket ID login, callback and logout routes server-owned. Maintain the
existing callback and back-channel URLs during migration. A page refresh must load the correct
frontend route; unknown API or identity paths must never return the frontend shell as HTTP 200.
Use secure opaque cookies and CSRF protection for browser writes. Validate signed provider events
separately. Never expose client secrets, provider tokens or unauthorized fields to React.
Distinguish expiry, validation, denial and conflict responses; never silently resubmit a write.

Environment configuration supplies the database and volume, trusted origin, OIDC issuer, client,
bootstrap group, SMTP transport, secrets and deployment settings. Keep business configuration in
the application. Use locked dependencies, vulnerability scanning and dependency updates.

## R1 — operation and recovery

- Preserve `/healthz` and its 200/503 storage behavior. Distinguish process liveness from
  readiness to serve traffic. Gate readiness on usable storage, migrations and completed restore
  reconciliation. Do not restart a healthy process for a transient mail failure.
- Emit structured logs to stdout and expose protected Prometheus-compatible metrics. Measure
  request failures, contention, outbox failures and cleanup without personal labels. Redact
  credentials and sensitive URLs at the application and proxy. No analytics or tracking cookies.
- Provide application commands for consistent SQLite-safe backup and restore, including state
  committed in WAL. Do not rely on copying the live database file. Infrastructure schedules,
  encrypts, rotates and transfers backups off site. Reconcile erasure and retention before opening
  traffic. Prove restoration into a clean installation.

## R1 — independent quality gates

| Layer | Required evidence |
|---|---|
| Python domain | pytest for policy, field rules, local dates, DST, retention and lifecycle. Ruff, Pyright and 100% backend branch coverage. |
| FastAPI integration | pytest and HTTPX with real temporary SQLite, independent writers, controlled Pocket ID and SMTP. Check authorization and payloads, not just rendered controls. |
| Frontend | TypeScript checks, lint, production build, Vitest and Testing Library. Require measured branch coverage for permission, form and expiry behavior; block uncovered critical branches and coverage regressions. |
| Browser | Mandatory Playwright journeys through the packaged frontend and API: sign-in, rejection, logout, booking, collision, edit, cancellation, administration and privacy, including mobile and keyboard operation. |
| Packaging | Start the real image, check health, commit data, replace the container on the same volume and verify persistence. Test route refresh, API errors and backup recovery. |

Run backend and frontend checks independently and integrate both before release. Use conventional
commits and PR titles. Separate automated provider simulations from live deployment sign-off.

## R2 — file recovery

Extend backup and restore to include uploads and their database references consistently. Verify
that restored private images still enforce authorization before declaring readiness.

## R3 — additional deployment and API options

Support PostgreSQL with equivalent transactional exclusion and concurrency tests. Add
S3-compatible storage, scoped revocable external API credentials, Web Push and signed webhooks.
Apply the same authorization and disclosure rules to every client. Keep the default self-hosted
installation usable without these integrations.
