# Resources

[Release scope](../PRD.md) · [Terminology](../../GLOSSARY.md) · [Bookings](bookings.md)

## R1 — independently bookable items

**FR-R1.** A resource is one vehicle, room, piece of equipment or other exclusive item. Its
stable ID is independent of its name and human-readable URL. Keep `/resources/sportbus` working
through a rename. Do not reassign an old URL to another item. An unknown resource never falls
back to the only one. Authorization applies to deep links, assets and API requests alike.

Start with no live inventory. Organization Admins create and configure types and resources.
Provide editable starting templates for vehicles, rooms and equipment, not a closed list of
built-in types. A template is not a live resource. A type defines behavior; a category is only
for navigation. With one available resource, omit the picker and open it directly.

| Resource state | Discovery and booking behavior |
|---|---|
| Draft | Administrative setup only. No public page or bookings. |
| Active | Discoverable according to visibility. New bookings require a grant. |
| Inactive | No new bookings. Preserve existing reservations, access to eligible history and management of existing commitments. |
| Archived | History only. Resolve ongoing and future commitments before archival. |

Never delete a referenced resource. Renaming, deactivation and archival do not rewrite history.
Only Organization Admins may archive. Resource Managers can maintain assigned resources' operational
settings and descriptions, not permissions or type definitions. Their authority extends to
availability rules when those arrive in R2.

## R1 — booking fields

**FR-R2.** A type supplies additional booking fields. A resource inherits them and can add fields,
but cannot replace or weaken inherited definitions. Support text, multiline text, number,
checkbox and dropdown, each required or optional. Define labels, allowed values and validation
on the server. Reject unknown, unauthorized and invalid values even when submitted directly.

Each definition has a stable identity and version. Retain the applicable definition, labels,
choices and submitted values with each booking. A rename, removal or change in requirements must
not corrupt an old reservation or make an unrelated edit impossible. New bookings use current
rules. Retaining history does not override stricter current privacy restrictions or erasure.

| Example type | Example fields | Acceptance case |
|---|---|---|
| Vehicle | Driver, destination | Require a driver when configured; a driver need not own the booking. |
| Room | Participant count | No driver input. Reject a submitted vehicle-only field. Count does not allocate capacity. |
| Equipment | Intended use | A resource can add a field without changing other items of the type. |

These are examples, not mandatory fields on every resource. Field visibility and personal-data
classification are independent; see [visibility](calendar-and-visibility.md) and
[retention](privacy-and-retention.md). A Booker must never be required to supply a field they
cannot access. Apply manager-only requirements to manager input, not Booker submissions.

## R1 — information and timezone

Each resource inherits the organization's timezone unless overridden. Interpret rules in the
resource timezone, show differences explicitly and keep existing reservation instants stable.
Store structured descriptions, location, instructions, contacts and safe external links as
applicable. Render text literally, never as administrator-supplied HTML. Each item is public,
restricted to authorized users or limited to confirmed booking owners. Public means subject to
the resource's own visibility. The owner window defaults to 24 hours before start through the
exclusive end, configurable per resource. Cancellation or access loss revokes it immediately.

## R2 — categories and availability

Categories organize resources independently of type. For example, a location can group both a
room and a vehicle. Categories never grant access. Support category filters and protected images.

Weekly opening hours, holiday exceptions, maintenance and individual closures constrain the
otherwise unrestricted schedule. Reject a closure overlapping an existing occupied interval;
show affected bookings only to authorized managers. Require explicit resolution before retrying.
No automatic cancellation. Recheck conflicts on save, including concurrent reservations.

Resolve each policy from organization default to type default to resource override. The most
specific configured value wins. Show its source and let editors return to inheritance. An
explicitly unrestricted value is distinct from inheriting a restriction.

| Policy | Initial default |
|---|---|
| Minimum and maximum duration | Unrestricted, subject to a positive interval |
| Minimum advance notice and maximum horizon | None beyond future start for Bookers |
| Cancellation deadline | Booking start |
| Buffer before and after | Zero |
| Slot granularity | One minute |

Apply changes to new bookings and relevant edits, not retrospectively. Respect required buffers
when checking occupied time. A manager can override a policy only with a recorded reason, never
a real overlap or an invalid interval. See [booking invariants](bookings.md).
