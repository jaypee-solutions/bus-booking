# Bus Booking

Bus Booking is the TSV Blaichach Sportbus reservation service.

## Run locally

```bash
mkdir -p .data
BUS_BOOKING_DATA_DIR=.data uv run bus_booking
```

Set `BUS_BOOKING_DATA_DIR` to an existing writable directory. Startup creates or opens
`bus-booking.sqlite3` there and enables WAL. `BUS_BOOKING_HOST` defaults to `127.0.0.1` and
`BUS_BOOKING_PORT` to `8000`. Logs go to stdout as JSON.

`curl -i http://127.0.0.1:8000/healthz` returns 200 when SQLite can acquire the writer lock in
WAL mode, or 503 if storage is unavailable or busy. A failed probe never creates a new database.

## Run in a container

```bash
docker build -f Containerfile --target app-run -t bus-booking .
docker run --rm -p 127.0.0.1:8000:8000 -v bus-booking-data:/data bus-booking
```

Run one container with one worker. Reuse the same volume at `/data` across replacements.
Mount the whole directory, not just the database file: SQLite keeps WAL files alongside it.
For bind mounts, grant write access to the container user (UID 1000).

## Administrator sign-in

Without `BUS_BOOKING_POCKET_ID`, admin routes are disabled. Supply it as a secret JSON object
with `issuer` (Pocket ID HTTPS origin), `origin` (public application HTTPS origin), `client_id`
and `client_secret`. Use origins without trailing slashes. Discovery must succeed at startup.

Register a confidential Pocket ID client with:

- Authorization code, S256 PKCE, client secret basic, RS256 and scopes `openid groups`.
- Callback `https://bus.tsv-blaichach.de/admin/callback`.
- Back-channel logout `https://bus.tsv-blaichach.de/admin/backchannel-logout` with signed logout
  tokens. Allow the provider to reach this endpoint without a browser session.
- Personal accounts only. Nominate administrators through the exact `bus-booking-admins` group
  in the ID token's `groups` array. Verify the subject and passkey policy before launch.

Visit `/admin` through HTTPS. **Abmelden** clears local access and redirects to Pocket ID.
Sessions expire with the ID token, on signed provider logout or on process restart.
Keep callback and logout query strings out of proxy logs. Verify sign-in, rejection and both
logout directions against the real client before launch.

## Development

This project uses [uv](https://docs.astral.sh/uv/) for environments and dependencies. Run every
command through it — never a bare `python`, `pytest` or `ruff`.

```bash
uv sync                      # install dependencies and create .venv
uv run pytest --cov          # tests, behind a 100% branch coverage gate
uv run ruff format           # format
uv run ruff check --fix      # lint
uv run pyright               # type check
./scripts/run-all-checks.sh  # all of the above, in order
```

Git hooks are installed at generation time; `pre-commit run --all-files --hook-stage manual` runs
them on demand.

## Releasing

Pushing a tag triggers `.github/workflows/release.yaml`, which creates a GitHub release with
generated notes and publishes to PyPI with `uv build` / `uv publish`.

Publishing uses [PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/), so no API
token is stored in this repository. Before the first release, configure it once:

1. On PyPI, add a trusted publisher for the project: owner `jaypee-solutions`, repository
   `bus_booking`, workflow `release.yaml`, environment `pypi`.
2. In this repository's settings, create an environment named `pypi`.

Until that is done the `publish` job will fail while the GitHub release still succeeds.

## Agent instructions

Conventions for coding agents live in [AGENTS.md](AGENTS.md). Every tool-specific file
(`CLAUDE.md`, `.github/copilot-instructions.md`, `.cursor/rules/`, `.windsurfrules`,
`.clinerules`, `.junie/guidelines.md`) is a stub pointing at it.

`.okf/` holds an [Open Knowledge Format](https://github.com/open-knowledge-format) knowledge
bundle — durable project knowledge in markdown that both humans and agents read. Start at
`.okf/index.md`.

## Template updates

Generated from
[jaypee-solutions/python-template](https://github.com/jaypee-solutions/python-template) and tracked
via `.copier-answers.yml`. Pull later template improvements with:

```bash
uvx copier update --trust
```
