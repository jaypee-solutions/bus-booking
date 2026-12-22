# Resource Booking

Self-hosted resource reservations for one organization per installation. Sign in with Pocket ID
to book an authorized resource. See the [product plan](docs/PRD.md)
for booking workflows and the separate TSV deployment.

## Run locally

For a disposable installation with simulated Pocket ID, install `just`, `uv`, Node 24 (including
`npx`) and OpenSSL. Run `just dev` from the repository root. Open `https://127.0.0.1:8412`,
accept the local test certificate and sign in as `operators` to create a resource. Stop with
Ctrl-C to discard the database. No real Pocket ID client or global pnpm installation is needed.

Stop the simulator before running `just test` (pytest, Vitest and Playwright). Use `just test-all`
to include a Podman image smoke test, or `just test` followed by `just smoke docker` for Docker.
Run `just` to list individual commands.

For a persistent API-only installation:

```bash
mkdir -p .data
RESOURCE_BOOKING_DATA_DIR="$PWD/.data" uv run --directory backend resource_booking
```

Set `RESOURCE_BOOKING_DATA_DIR` to an existing writable directory. Startup creates or opens
`bus-booking.sqlite3` there and enables WAL. `RESOURCE_BOOKING_HOST` defaults to `127.0.0.1` and
`RESOURCE_BOOKING_PORT` to `8000`. Logs go to stdout as JSON.

`curl -i http://127.0.0.1:8000/healthz` returns 200 when SQLite can acquire the writer lock in
WAL mode, or 503 if storage is unavailable or busy. A failed probe never creates a new database.

## Run in a container

```bash
docker build -f Containerfile --target app-run -t resource-booking .
docker run --rm -p 127.0.0.1:8000:8000 -v resource-booking-data:/data resource-booking
```

Run one container with one worker. Reuse the same volume at `/data` across replacements.
Mount the whole directory, not just the database file: SQLite keeps WAL files alongside it.
For bind mounts, grant write access to the container user (UID 1000).

## German start page

The runtime image serves the React page at `/` and `/status`. The page checks `/api/v1/status`
on the same origin. A failed connection means the status is unknown, not a confirmed outage.
The independent `/healthz` probe remains available to operators.

For local development start the backend as above. In `frontend/`, use Node 24 and the pnpm
version pinned in `package.json`:

```bash
pnpm install --frozen-lockfile
pnpm dev                     # Vite proxies /api to the local backend
pnpm generate                # refresh client types from FastAPI using uv
pnpm check:api               # reject contract drift
pnpm typecheck && pnpm lint && pnpm test && pnpm build
pnpm exec playwright install chromium --only-shell
pnpm test:identity           # built client, temporary HTTPS server and controlled Pocket ID
pnpm smoke                   # against the running image on port 8000, or set BASE_URL
```

To serve a local production build without a container, set `RESOURCE_BOOKING_FRONTEND_DIR` to
the absolute path of `frontend/dist` before launching FastAPI. Omit it for an API-only process.

## Upgrade from Bus Booking

1. Update existing clones with
   `git remote set-url origin https://github.com/jaypee-solutions/resource-booking.git`
   or the equivalent SSH URL. Build from the repository root; the Python project is in `backend/`.
2. Stop the old worker. Back up the entire persistent directory, including SQLite sidecars.
   Keep the same writable directory or named volume, for example `-v bus-booking-data:/data`.
   **Do not use the fresh-install volume above.** An empty mount creates a new database.
3. Replace the `BUS_BOOKING_` prefix with `RESOURCE_BOOKING_` for `DATA_DIR`, `HOST`, `PORT` and
   `POCKET_ID` in service definitions and secret injection. Old names are not read. Use an
   absolute data path: `--directory backend` changes the working directory. Keep the filename,
   Pocket ID client, group and registered URLs unchanged. Add `admin_group` to the Pocket ID
   configuration and enable the `email` scope before starting the new version.
4. Replace `bus_booking` with `resource_booking` in start commands. Start one worker, verify
   `/healthz`, check the original data and sign in again. Test both logout directions.
   To roll back, stop the worker and restore the old image, command and configuration on the
   same volume. Startup adds account tables automatically. Older images do not enforce local
   suspension. Keep access closed until suspended accounts are blocked at the provider.

## Pocket ID sign-in

Without `RESOURCE_BOOKING_POCKET_ID`, the status page runs without sign-in. Supply this setting
as a secret JSON object with `issuer` (Pocket ID HTTPS origin), `origin` (application HTTPS
origin), `client_id`, `client_secret` and `admin_group` (exact group name). Use origins without
trailing slashes. Discovery must succeed at startup.

Register a confidential client with code flow, S256 PKCE, client secret basic, RS256 and scopes
`openid email groups`. Keep these paths under the public application origin:

- Callback: `/admin/callback`.
- Signed back-channel logout: `/admin/backchannel-logout`, reachable without a browser session.

Open `/` over HTTPS. Everyone uses **Mit Pocket ID anmelden**. Accounts without a grant see
**Kein Zugriff**. For TSV, set `admin_group` to `bus-booking-admins`. Verify Pocket ID requires
passkeys for these application administrators even when other users may use email codes.
Membership alone is not proof of a passkey.

Before launch test sign-in, rejection, **Abmelden**, signed logout and **Identität erneut
bestätigen** with the real provider. Fresh verification requires `max_age=0` and a signed
`auth_time` for the same account. Without that proof the challenge fails. Sessions end at ID
token expiry, logout or worker restart. Use a dedicated origin: logout clears browser storage.
Keep callback and logout query strings out of proxy logs.

## Manage users

Organization Admins open **Benutzer verwalten**. Paste up to 100 addresses separated by
commas, semicolons or newlines. Correct all numbered errors before retrying. An invitation
sends no login email and grants no permissions. Set the name and internal note on the pending
entry. **Zurückziehen** withdraws an unclaimed invitation.

Only the first sign-in with a matching verified email can claim the invitation. Existing users
keep their local identity when their email changes. **Sperren** ends all sessions immediately.
To restore access, confirm your identity, reopen the list and choose **Freischalten**.
The user must sign in again. Before suspending yourself, have another administrator sign in.
Deleting a local account does not remove Pocket ID membership. Use suspension to block access.

## Manage Booking Groups

Open **Nutzergruppen verwalten** as an Organization Admin. Create groups, select a user or
pending invitation, check the permitted groups and optionally choose one as the default.
Save with **Zuordnung speichern**. This grants no resource access.

Groups start disabled and empty. Use **Pflicht aktivieren** after assigning memberships:
a Booker without an eligible group cannot make a new booking while the requirement is active.
Disabling hides affiliations without deleting them. Renaming updates linked displays.
Deactivating removes that group's assignments and defaults, not historical links. Reassign
members explicitly after reactivation.

## Delegate resource access

As an Organization Admin, choose **Identität erneut bestätigen**, then **Berechtigungen verwalten**.
Grant **Buchen** or **Verwalten** on one resource to a user or an Access Group. Invitations
take effect only once claimed. Add members manually or map an exact Pocket ID group name.
New mappings apply at next sign-in. Removing a mapping does not remove manual memberships.

Check all direct and inherited paths before revoking access. The last removal takes effect on
the next request. Under **Meine Ressourcen**, managers can change the assigned timezone and see
counts of retained commitments whose owners lost access. Revocation never cancels a booking.

## Manage resources

Open **Ressourcen verwalten** as an Organization Admin. Set **Sprache und Region** and
**Zeitzone** for the installation. German regional formats are available for Germany, Austria
and Switzerland. The initial timezone is UTC.

1. Choose **Fahrzeug**, **Raum**, **Gerät** or **Eigener Typ** and save an editable type name.
2. Create a resource with a permanent URL name such as `studio`. Bookmark `/resources/studio`.
   Renaming the type or resource preserves the address. Deletion never frees it for reuse.
3. Open the draft, optionally override the timezone, and select **Aktiv** to allow new bookings
   subject to permission. Activation does not publish the page or grant access.
4. Choose **Inaktiv** to stop new bookings without disturbing commitments. Archiving is final.
   Resolve current and future reservations first. Retained bookings prevent deletion.

## Publish resource information

On the resource page, open **Veröffentlichung verwalten** as an Organization Admin or assigned
Resource Manager. Add descriptions, locations, instructions, contacts and HTTPS links. Choose
who may read each item. Only active resources can appear publicly.

- **Privat** keeps the resource off the public start page.
- **Öffentlich gelistet** shows the name and public items, not occupancy.
- **Öffentlich gelistet mit Belegungsplan** also shows current and upcoming occupied intervals
  and applicable Booking Group names.

Use **Veröffentlichung speichern** and check `/resources/<slug>` in a signed-out browser.
Owner-only items need current access and an uncancelled booking. Set the lead time in hours
(default 24, zero for access from the start). Access ends at the booking's exclusive end.

## Configure booking fields

Open **Zusatzfelder** under a resource type to define fields shared by all its resources.
For example, add **Fahrer** as a required text field on the vehicle type. On a resource page,
open **Zusatzfelder** to add local fields or preview the form as a Booker or manager.
Inherited fields can only be edited on the type. **Eingaben prüfen** validates sample answers
without saving them or reserving the resource.

Use one choice per line for dropdowns. Text limits count characters; number limits are inclusive.
A required checkbox must be checked. Administrative fields appear only in the management preview.
Fields start restricted and personal. Public visibility also requires **Öffentlich freigeben**
on each resource, again after every edit. This does not publish an occupancy plan.

## Browse the calendar

Open **Kalender** to see available plans. Switch between **Monat**, **Woche**, **Tag** and
**Agenda**. Small screens start with the agenda. Signed-in filters follow your account.
**Nur meine Buchungen** hides other entries without making occupied time available.

Select a free hour in **Tag** or enter a range in **Zeitraum wählen**. Times use the resource's
timezone. Review the prefilled form before submitting. Selecting a time does not reserve it.

## Book a resource

Open an active resource under **Meine Ressourcen** and choose **Buchen**. Enter the purpose,
any required Nutzergruppe and the resource-specific fields. Use the displayed resource timezone.
Enter `DD.MM.YYYY` or `DD.MM.` for the current local year; `DD.MM.YY` means 20YY.
Leave the end date blank for the same day. Times use `HH:MM`.

**Ganztägig** covers whole local days. Select the open-end checkbox, leave the end time blank
or enter `23:59` to reserve through the end of the last day.
Other end times leave that exact minute free for the next
booking. Choose another time if the clock change skips or repeats the time you entered.

Choose **Verbindlich buchen**. A conflict keeps your entries; adjust the interval and submit
again. Confirmation appears immediately under **Buchen**. Check **Meine Buchungen** there
before retrying an uncertain submission. Email delivery is separate from confirmation.

## Change or cancel a booking

Open **Buchungsverlauf**. Before the start, an owner with current access can edit a booking or
confirm its cancellation. Managers can also correct past bookings, book for verified users or
leave ownership empty. Give a reason for overrides. A cancelled booking remains in the history.

Unfinished forms stay in this browser profile for up to 24 hours. After signing in again, open
the same resource and form. Review the entries and submit explicitly. If a revision changed,
discard the old draft and start again. On a shared device use separate browser profiles and
sign out when finished. Signing out clears drafts across tabs.

## Delivery and monitoring

Set `RESOURCE_BOOKING_SMTP` to a JSON object in protected runtime configuration, for example
`{"host":"smtp.example.org","port":587,"security":"starttls","senders":["office@example.org"]}`.
Use `tls` for implicit TLS. Supply `username` and `password` together over encrypted transport.
Without SMTP, events remain queued. Review pending work before enabling transport.

Under **Benachrichtigungen**, choose a permitted sender, delivery history period and recipients.
Resource Managers can override recipients on their resources. Owners receive private calendar
updates. Check failed deliveries and use **Erneut senden** after correcting the cause.
A lost SMTP acknowledgement can result in duplicate mail, not a duplicate reservation.
Use **Änderungsprotokoll** for filtered audit history; managers see only their own scope.

Set a random `RESOURCE_BOOKING_METRICS_TOKEN` to enable `/metrics`. Restrict it to your monitoring
network and send the token as a Bearer credential over TLS. Monitor storage readiness, request
failures, contention, outbox failures and cleanup. Inspect JSON logs on stdout. Do not log request
queries, credentials or message contents at the reverse proxy.

## Privacy and recovery

Under **Datenschutz**, review the retention periods before importing. Defaults: three years from
scheduled end for booking details, three years from the event for other audit, 90 days for sign-in
and delivery history, 30 days for invitations and 35 days for recovery markers. Cleanup runs at
startup and hourly. For erasure, verify the person, review contacts and freed slots, confirm your
identity again and enter the requested confirmation. Remove associated external mapping and
migration inputs under the same policy. Existing backups age out; erasure is reapplied on restore.

Use absolute paths and the service account. Start the installation once before backing it up.
Schedule a protected nightly snapshot, encrypt it off site and rotate within 30 days. Replicate
the latest `privacy/ledger.json` separately after each change. Treat it as sensitive data.

```bash
uv run --directory backend python -m resource_booking.backup backup "$DATA" "$SNAPSHOT"
# Stop the old service and secure the latest ledger before restoring.
uv run --directory backend python -m resource_booking.backup restore "$SNAPSHOT" "$NEW_DATA" \
  --ledger "$LATEST_LEDGER"
```

Both destinations must be new or empty directories with existing parents, not mount points.
Use a snapshot younger than 30 days. Never substitute its ledger for the latest protected copy.
Keep traffic closed on failure. After successful restoration point `RESOURCE_BOOKING_DATA_DIR`
at the new directory, start one worker and check health, expected occupancy, erasures and mail
status before reopening. Restored pending mail is suppressed; reconcile it manually.
Rehearse within a one-day recovery window and verify at most 24 hours of data loss.

For Sportbus provisioning, see the [TSV deployment procedure](docs/deployments/tsv-blaichach.md).

## Development

This project uses [uv](https://docs.astral.sh/uv/) for environments and dependencies. Run every
command through it — never a bare `python`, `pytest` or `ruff`.

```bash
cd backend
uv sync --locked             # install dependencies and create .venv
uv run pytest --cov          # tests, behind a 100% branch coverage gate
uv run ruff format           # format
uv run ruff check --fix      # lint
uv run pyright               # type check
../scripts/run-all-checks.sh # all of the above, in order
```

From the repository root, install or refresh hooks after migration with
`uv run --directory backend pre-commit install`. Use
`uv run --directory backend pre-commit run --all-files --hook-stage manual` to run them on demand.

## Releasing

Pushing a tag triggers `.github/workflows/release.yaml`, which creates a GitHub release with
generated notes and publishes to PyPI with `uv build` / `uv publish` from `backend/`.

Publishing uses [PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/), so no API
token is stored in this repository. Before the first release, configure it once:

1. On PyPI, configure the `resource-booking` project: owner `jaypee-solutions`, repository
   `resource-booking`, workflow `release.yaml`, environment `pypi`.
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
