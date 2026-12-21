# Bookings

[Release scope](../PRD.md) · [Resources](resources.md) · [Notifications](notifications.md)

## R1 — create and confirm

**FR-20, FR-21, FR-R4.** A booking has a stable identity, exactly one resource, a positive
interval, purpose, optional owner, applicable Booking Group and versioned custom values. Capture
the actor separately from the owner. Show inline errors in the user's language. Resolve the
resource, active grants, applicable affiliation and current field rules on the server. Do not
let a submitted resource ID transfer an existing booking. A duplicate is a new reservation.

**FR-22, FR-23, FR-24.** R1 confirms a valid booking immediately, without approval. Use the
server clock at commit: a Booker's start must be strictly in the future. Check availability
and write the booking, audit event and notification intents in one transaction. With SQLite,
acquire the writer lock with `BEGIN IMMEDIATE` before the authoritative read. A calendar view
or earlier availability query is never a reservation.

Two occupied intervals conflict exactly when their resource IDs match and
`start < other.end` and `other.start < end`. Use half-open intervals `[start, end)`.
Exclude the booking being edited. Adjacent intervals are valid with zero buffers. Cancelled
bookings do not block availability. Never permit a double booking, even for an administrator.

On conflict, retain the draft and show only the permitted interval and, where applicable,
Booking Group. Do not disclose owner, purpose, driver, hidden field values or any additional
identity. For simultaneous submissions to the same resource at most one succeeds. The identical
interval on a different resource can succeed. Test both outcomes with independent connections.

## R1 — dates, time and drafts

**FR-30.** Enter and display times in the resource timezone. Keep UTC instants and timezone
context. Label timezone differences; never silently reinterpret a time in the browser's zone.
A missing end date means the start date. All-day means local midnight through the next local
midnight, including 23- and 25-hour days. An omitted end time, explicit open end or 23:59 end
occupies through the next local midnight. Other explicit times are literal exclusive endpoints.
Reject ambiguous or nonexistent explicit local times and explain how to choose a valid time.
Display open-end and all-day dates without adding a spurious day to the displayed reservation.

**FR-11.** On session expiry, preserve an unfinished form locally for at most 24 hours across
same-origin tabs. Bind it to the same authenticated identity and resource. Never store credentials.
Restore only after checking current access; require review, explicit resubmission and fresh
validation, including conflicts. Clear on logout, successful save, explicit discard or expiry.
A different account or resource cannot see or submit the draft.

## R1 — editing, cancellation and ownership

**FR-50–FR-54, FR-68.** A Booker may edit or cancel an owned booking only with current resource
access and strictly before its original start. Recheck both the original and proposed times on
save. Require cancellation confirmation, allow a reason, retain cancelled history and free the
interval. Repeat validation and conflict checks for edits. Email failure never reverses a save.

Resource Managers for the resource and Organization Admins may correct, edit or cancel started
and past bookings. Require a reason for overrides and audit them. Managers can book on behalf of
another person or leave ownership empty. An ownerless booking occupies time normally, has no
owner mail and stays manager-controlled until verified assignment. Never infer ownership from a
name, custom field or unverified address. Notify the owner of manager edits or cancellation.

## R2 — convenience and policies

**FR-27, FR-31.** Allow duplicating an authorized booking as a draft. Revalidate it under current
rules. A conflict may offer the next free slot of the same duration, not a hold. Apply the
[effective policies](resources.md) to new reservations and edits of affected values.

## R3 — approval and series

For approval-enabled resources, submit as Pending instead of Confirmed. Pending and Confirmed
both block availability. A manager may approve or reject Pending; withdrawal changes Pending to
Cancelled. Confirmed can become Cancelled. Rejected and Cancelled are terminal and do not occupy
time. Completion is derived from the end instant; do not rewrite past Confirmed records.

**FR-26.** Preview weekly or fortnightly same-weekday recurrences in resource-local time, ending
by date or occurrence count. Show per-occurrence conflicts and allow skip or abort. Recheck and
save selected instances atomically; any new conflict aborts the selection for review. Each
occurrence remains individually editable and follows normal approval, privacy and audit rules.
