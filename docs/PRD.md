# Resource Booking — product requirements

**Revised 2026-12-20 · Owner: Jan-Peter Alten · Awaiting review**

Resource Booking lets an organization share vehicles, rooms and equipment. A person can find
an available resource, reserve it and manage the reservation without calling an administrator.
Managers can correct bookings and publish information without exposing private details.

One installation serves **one organization**. One booking reserves **one whole resource** for
an interval. A room and a vehicle can be booked at the same time. Two bookings cannot occupy the
same vehicle at the same time, even if they belong to different Booking Groups.

[TSV Blaichach](deployments/tsv-blaichach.md) launches with one Sportbus. That is a deployment
choice, not a limit on the platform. A new installation contains no TSV data. Other organizations
deploy independently. See the [glossary](../GLOSSARY.md) for the common vocabulary.

## Release contract

This document owns scope and release priorities. The linked requirements define behavior and
acceptance criteria. Each section carries its release; later releases add to earlier ones. Old
`FR-*` references identify the original behavior, not a second set of priorities. The deployment
profile owns local policy and migration gates. It cannot weaken platform privacy or safety rules.

| Area | R1 · Production foundation | R2 · General resource management | R3 · Advanced workflows and integrations |
|---|---|---|---|
| [Identity and access](requirements/identity-and-access.md) | Pocket ID for everyone, invitations, scoped roles and Access Groups | — | — |
| [Resources](requirements/resources.md) | Types, resources, versioned fields, lifecycle, instructions and stable URLs | Categories, images, availability rules, closures and advanced policies | — |
| [Bookings](requirements/bookings.md) | Exclusive reservations, edits, cancellations, corrections and drafts | Policy enforcement, slot suggestions and duplication | Approvals and recurring bookings |
| [Calendar and visibility](requirements/calendar-and-visibility.md) | Accessible React UI, unified calendar, agenda, privacy and German localization | Category filters, English, print and installable PWA | — |
| [Notifications](requirements/notifications.md) | Reliable email, preferences, private calendar attachments and retries | In-app notifications, reminders, templates and subscriptions | Web Push and outbound webhooks |
| [Administration](requirements/administration.md) | Business settings, groups, permissions and audit | Branding and administrative exports | — |
| [Privacy and retention](requirements/privacy-and-retention.md) | Configurable retention, anonymization, erasure and restore safeguards | Self-service data export and protected uploads | — |
| [Operations](requirements/operations.md) | Modular monolith, versioned API, SQLite, one image, monitoring and backup tools | File backup and restore | External API clients, PostgreSQL and S3-compatible storage |
| [TSV deployment](deployments/tsv-blaichach.md) | Provisioning, legacy migration and Sportbus cutover | Optional read-only historical import | — |

R1 must work without any R2 or R3 feature. Release assignments are delivery targets, not claims
of current support. Do not build hypothetical provider abstractions just to reserve space for R3.

## Boundaries

- No shared multi-tenant service, shared inventory across installations, resource bundles,
  pooled quantities or partial-capacity allocation. A participant count is information, not stock.
- No payments, deposits, physical key tracking, mileage or fuel logs, website replacement,
  native mobile apps or offline booking. Calendar subscriptions are not a second booking system.
- Keep organization-specific configuration, branding, migration inputs and infrastructure out of
  the generic distribution. Design for eventual open-source use; no license or publication
  decision is made here.

## R1 acceptance gates

1. Start a blank installation. An administrator can configure it through the browser without
   editing application code. A second installation cannot see its data or permissions.
2. Test a vehicle and a room. Both can be booked for the same interval. Two concurrent requests
   for either one commit at most one reservation. The room needs no driver or vehicle details.
3. Exercise anonymous, authenticated but unassigned, Booker, Resource Manager and Organization
   Admin access through both the browser and direct API calls. Verify denials, scoped access,
   revocation and payload minimization, including missing permissions after sign-in.
4. Exercise booking, correction, cancellation, delivery failure, retry, retention, erasure and
   restore. Confirm attributable changes without retaining erased personal data.
5. Run the packaged frontend and API on one origin. Verify keyboard and mobile journeys,
   same-origin sessions, provider logout and the quality gates in the operations requirements.
6. Pass the separate TSV migration and live-service checks before opening the Sportbus service.

## Delivery sequence

The existing FastAPI service, SQLite WAL, health reporting and Pocket ID administrator flow are
working foundations from issues #2 and #3. Keep them and their tests. Generalize the existing
identity flow and replace the temporary administrator HTML with React rather than starting over.

After approval and merge of this specification:

1. Rename the existing repository to `resource-booking`, preserving history, issues and PRs.
   Coordinate remotes, CI, packaging and deployment references. Migrate to the monorepo and
   `resource_booking` Python package described in [operations](requirements/operations.md).
2. Preserve completed issues as history. Supersede the old roadmap and outstanding #4–#11 with
   a new epic and dependency-ordered vertical slices. Link replacements to their predecessors.
3. Establish the design system and validate an interactive prototype before business screens.
4. Deliver R1 through feature PRs with end-to-end acceptance checks, then complete TSV cutover.

This revision changes documentation only. It does not rename the repository, change the tracker,
provision infrastructure or authorize deployment.
