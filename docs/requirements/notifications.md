# Notifications and integrations

[Release scope](../PRD.md) · [Bookings](bookings.md) · [Disclosure](calendar-and-visibility.md)

## R1 — reliable delivery

**FR-28, FR-29, FR-52, FR-53.** Save notification intent in a persistent outbox in the same
transaction as the booking. A failed transaction sends nothing. Deliver after commit; a mail
failure must not cancel a reservation. Retry transient failures, expose status and failures to
authorized administrators, and allow audited manual retry without repeating the business change.
Use a stable event and recipient identity to avoid generating duplicate work on retries.

| Event | Required behavior |
|---|---|
| Creation | Confirm to the owner, if any, and notify configured operational recipients. |
| Edit | Notify operational recipients of the changes. Send the owner an updated confirmation, including manager corrections. |
| Cancellation | Notify the owner and operational recipients, with calendar cancellation where applicable. |
| Loss of booking access | Notify responsible managers about retained commitments. Do not silently cancel them. |
| Privacy erasure | Notify the responsible administrator of freed slots without identifying the person. Suppress stale queued personal mail. |

Organization defaults determine recipients. Allow resource-specific settings for owners,
Resource Managers and additional configured addresses. Additional recipients do not acquire
manager access. Minimize each message to the recipient's authorized purpose. Never send owner
mail for an ownerless or erased booking. A notification address is not proof of account ownership.

At delivery, resolve the owner's latest verified Pocket ID address recorded for the bound
identity, never the invitation or a queued address. Invalidate outdated addresses on claim
changes. Withhold private delivery without a verified destination or current access, including
after suspension. Surface delivery problems to authorized managers. Additional addresses without
a role receive only the event and permitted public occupancy, never private trip details or files.
Erasure replaces ordinary cancellation events with one non-identifying freed-slot notice.

Use channel-independent events. R1 delivers localized email with a private `.ics` attachment for
individual owner bookings. Include the resource and correct interval, preserve event identity
across changes, increment the revision and issue cancellations rather than creating duplicate
calendar entries. Do not include restricted access instructions or administrative fields.

Users cannot opt out of booking confirmations, changes, cancellations or security notices.
Mandatory delivery never overrides authorization. Pocket ID, not this outbox, delivers login codes.

## R2 — additional channels and subscriptions

- Offer preferences for reminders and informational notices only.

- Add an in-app inbox with the same access checks. Offer optional reminders, initially 24 hours
  before start, adjustable per user. Skip reminders when booked inside the window. Reschedule on
  edits and suppress on cancellation, loss of eligibility or erasure.
- Let Organization Admins preview localized templates using predefined variables. No arbitrary
  HTML, expressions or executable code. Keep safe defaults and enforce privacy before rendering.
- **FR-44:** provide revocable, scoped read-only iCalendar subscriptions. Personal feeds contain
  the user's own bookings, resource feeds contain privacy-filtered occupancy, and manager feeds
  contain authorized details for assigned resources. Include upcoming active entries only.
  Re-evaluate token validity, current rights and visibility on every request. Store token digests,
  not reusable secrets. Never log subscription URLs. Revocation cannot recall copies already saved.

## R3 — integrations

Add opt-in Web Push and administrator-configured outbound webhooks. Sign payloads, restrict
subscriptions to approved event types and recipients, minimize data, retry safely and record
delivery history. Do not send secrets to arbitrary destinations. External clients require a
separate scoped credential model. Bidirectional Google, Microsoft and CalDAV synchronization
remains out of scope; Resource Booking is the authoritative schedule.
