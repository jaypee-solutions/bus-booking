# TSV Blaichach — Sportbus deployment

[Resource Booking PRD](../PRD.md) · [Legacy analysis](../../.okf/legacy-bus-module.md)

## R1 — launch profile

The club shares its Sportbus with TSV sections and approved outside organizations. School,
municipality and youth house are Booking Groups, not tenants. The Kreisjugendring bus is an
informational fallback only. Managing it would require separate authorization.

A fresh installation contains none of these records. Provide an explicit, idempotent TSV
initialization command separate from generic installation and legacy import. Re-running it must
not duplicate records, reset administrator edits or reactivate users, groups or public plans.
Keep the TSV command and importer in deployment tooling outside the generic distribution.
Store approved seeds and protected mappings with deployment inputs, never in the generic image.

- Provision one active Sportbus at `/resources/sportbus`. Open it directly without a picker.
  Never seed the test room, an external bus, fabricated contacts or outdated legacy copy.
- Enable Booking Groups (Nutzergruppen). Seed Fußball, Schule, Jugendhaus, Turnen, Gemeinde,
  Ski/Kanu, Tennis, Tischtennis, TSV and Vorstandschaft. Review the ten names before launch.
- Configure a required, restricted personal driver field, defaulting to the Booker's name when
  available. Require a multiline purpose. Driver and owner may differ. No driver account is needed.
- Publish the resource with occupancy by default. Allow only date, time and Nutzergruppe in
  anonymous occupancy, other Bookers' entries and conflict descriptions. No public custom fields,
  even after a template change. Turning the plan off retains the public information page.
- Use unrestricted availability, zero buffers, one-minute granularity, immediate confirmation,
  no quota, no duration or horizon limit and cancellation until start. Use German, `de-DE`,
  24-hour time, Monday week start and `Europe/Berlin`.
- Apply three-year retention from scheduled end for booking-linked personal data and from event
  time for standalone audit. Use [the erasure procedure](../requirements/privacy-and-retention.md).

### Sportbus acceptance baseline

| Original rule | Acceptance case |
|---|---|
| P1 | Reserve the Sportbus with start, end, one permitted Nutzergruppe, driver and purpose. |
| P2 | Accept `DD.MM.YYYY`; omitted year means current local year and two-digit year means 20xx. |
| P3 | An omitted end date uses the start date. |
| P4 | Missing end time, open end and 23:59 reach next local midnight. All-day starts at local midnight. |
| P5 | Reject Booker starts at or before commit time. Managers can make audited past corrections. |
| P6 | Require an active permitted group for a new trip, driver and purpose. Preserve an inactive group on an otherwise valid edit. |
| P7 | Adjacent bookings succeed; simultaneous competing writes cannot overlap. |
| P8 | Sort upcoming active entries by start and group the list by month. |
| P9 | Display exclusive open-end and all-day dates correctly over both DST transitions. Reject ambiguous and nonexistent explicit local times. |
| P10 | Owners edit or cancel only before start with current access. Authorized managers can correct or cancel any time. |
| P11 | Notify configured administrators of creation, edit and cancellation. Owners receive private confirmations and calendar updates. |
| P12 | Audit booking changes, cancellations and deletion decisions. Preserve history on revocation. |
| P13 | Administrators edit approved key-holder and Kreisjugendring fallback information with audit. Both remain visible without the plan. |
| P14 | Render plain text literally. Do not execute or interpret submitted markup. |

## R1 — migration and reconciliation

The quarantined PHP 7.4 CMS will not return. `CUSTOM_busregistrierung` and `CUSTOM_busliste`
used CMS content and links to menu 127. A removed link represented deletion. Do not migrate
unlinked rows as live reservations. Do not copy closed-interval collision logic, unchecked
check-then-insert, free-text groups, shared identities or public driver and purpose disclosure.
The old CMS menus, date picker and sender label are not compatibility requirements.

The 2026-10-22 dump had 186 linked bookings, seven distinct bookers and 16 group spellings.
The 2026-10-23 extract identified 40 current or future bookings **at extraction time**. Use this
fixed baseline, not a moving filter based on the day the import runs.

1. **FR-70.** Import the 40 reservations onto the Sportbus only. Normalize group spellings only
   through approved mappings. Review interval conversion, including open ends and DST.
2. **FR-71.** Review the 14 candidate email addresses from 20 legacy group members. Do not grant
   access automatically. After approval, use the invitation process and verified Pocket ID binding.
3. **FR-73.** Make repeat imports idempotent by stable legacy booking ID. Require reviewed legacy
   user-ID-to-email mapping and verified personal identity before assigning ownership. Legacy
   administrator IDs 1, 2 and 7 confer no privilege. Unmatched reservations remain managed by
   administrators and occupy their intervals.
   After invitation claim, an Organization Admin reviews the bound identity against the approved
   mapping and explicitly assigns ownership with audit. Claim alone never transfers a booking.
4. Report unmatched owners, unknown groups, invalid times and overlapping active intervals. Resolve
   every unmapped group, invalid interval and conflict explicitly before cutover. Never discard,
   merge or silently accept overlapping trips. Reconcile all 40 source records and resulting
   occupancy after rerunning the import.
5. Establish a booking freeze and reconcile entries and manual changes since extraction. Protect
   the source extract and old-site backup outside the repository; apply approved retention and
   erasure controls. Never make these inputs part of an image or generic seed.

### Offline commands

Run from the repository root as the service user, with the service stopped and ingress closed.
Use an existing private data directory. Keep inputs and reports outside Git, mode `0600`.
Use absolute paths. This command is absent from the generic runtime image.

```bash
umask 077
export RESOURCE_BOOKING_DATA_DIR="$DATA"
tsv() { uv run --directory backend python scripts/tsv.py "$@"; }
tsv init --information "$APPROVED_PUBLIC_ITEMS"
inputs=(--extract "$EXTRACT" --mapping "$MAPPING")
tsv review "${inputs[@]}"
tsv import "${inputs[@]}"
tsv import "${inputs[@]}"
tsv reconcile "${inputs[@]}"
```

Omit `--information` if no public items are approved. Otherwise provide a JSON array with
`kind`, `access` set to `public`, `text` and nullable HTTPS `url`. The CSV is UTF-8, semicolon
separated, with the original nine headers. The mapping JSON contains `groups` (exact spelling to
approved group), `users` (legacy ID to `email` and boolean `approved`) and optional `resolutions`
(booking ID to reviewed corrections). Include all 14 candidates, even rejected ones. Supply
explicit offset-aware `start` and `end` together for ambiguous legacy intervals. Review missing
driver and purpose reports; never invent personal details.

Stop on any nonzero exit: `1` reports blockers or differences; `2` means the command could not
run. Require 40 matches, no new rows on the second import and independent review of every
additional booking and unassigned owner. Do not change the expected count for launch.

For a reviewed assignment, allow restricted sign-in first. Invite the person, confirm the verified
binding, assign access and eligible groups, and sign in as the reviewing administrator. Stop the
service again before the administrator authorization expires. Use the reviewed local IDs:

```bash
tsv assign "${inputs[@]}" --legacy-user "$LEGACY_ID" --user "$USER_ID" --actor "$ADMIN_ID"
tsv reconcile "${inputs[@]}"
```

Before cutover, take a [protected snapshot](../../README.md#privacy-and-recovery). On failure
keep traffic closed, restore into a clean directory with the latest ledger, reconcile all changes
since the freeze and repeat acceptance. Never reactivate the quarantined CMS.

## R1 — operator sign-off

These are prerequisites, not claims about live infrastructure. The product owner records evidence.

- Provision the single container behind Traefik on ax51 through the external AX41 Ansible role.
  Verify DNS and TLS at `https://bus.tsv-blaichach.de/`, same-origin frontend and API, writable
  persistent SQLite storage, health and readiness. Expected load is below ten requests per minute.
- Register the Pocket ID client with the existing `/admin/callback` and `/admin/backchannel-logout`
  paths and `openid email groups` scopes. In `RESOURCE_BOOKING_POCKET_ID`, set `admin_group`
  to `bus-booking-admins`. Verify group, email and subject claims, nominate personal
  administrators and test fresh proof, passkey enforcement, user choice of email codes, invitation
  matching, denial, suspension, recovery, expiry and both logout directions. No app login links.
- Authorize `bus@tsv-blaichach.de` through `mail.alten.de` for notifications, not administration.
  Verify SPF, DKIM, DMARC alignment and actual recipient delivery, including owner changes,
  calendar attachments and failed-delivery recovery.
- Record approved expiry and cleanup periods for invitations, authentication data, delivery
  records and migration inputs before import. Verify fresh authentication for sensitive actions.
- Approve public content, group and identity mappings, and occupancy reconciliation. Exercise
  public-plan privacy, resource-scoped drafts, mobile and keyboard use. Confirm only one resource.
- Run nightly protected backups, encrypted off site, retained at most 30 days. Demonstrate a
  restore with erasure reconciliation and retention cleanup before serving requests. Target at
  most 24 hours of data loss and one day to restore service.
- Announce the standalone URL directly by email after sign-off. No old-site redirect or club-site
  link is required. Target zero double bookings and at least 80% of bookings without a phone call
  during the first month.

## R2 — optional history

**FR-72.** If approved, import the earlier 146 linked rows as read-only history for statistics.
Apply the same identity checks and retention rules. This is not a launch dependency.
