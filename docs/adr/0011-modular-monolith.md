# Evolve the existing service into a modular monolith

Keep one independently deployed application per organization. Preserve the service and identity
foundation instead of rewriting it. A single repository holds a Python backend managed by `uv`
and a TypeScript frontend managed by `pnpm`, with independent quality gates and one image.

Separate identity, authorization, resources, bookings, notifications, administration and privacy
by business responsibility within FastAPI. Use a typed OpenAPI contract under `/api/v1`.
Versioning now avoids a second interface when external clients arrive; it does not grant external
access today. See [the browser decision](0007-react-fastapi.md).

Default to SQLite WAL and one worker. Keep [write serialization](0003-sqlite-overlap-control.md)
inside persistence. Adopt SQLAlchemy and Alembic without requiring a second database, message
broker or orchestration platform. The trade-off is limited horizontal scale; add PostgreSQL only
with equivalent contention guarantees in R3.
