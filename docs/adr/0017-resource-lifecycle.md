# Reserve resource URLs permanently and archive without rewriting history

Choose a short URL name when creating a resource. Keep it independent of the editable display
name and the internal ID. Reserve it even after deletion so a bookmark never points to another
resource. Unknown links fail rather than opening the only available item.

New resources are private drafts. Only active resources accept new bookings, subject to access.
Inactivation preserves commitments. Reject archival or a return to draft while a non-cancelled
interval ends in the future. Archival is final and read-only; any retained interval, including a
cancelled one, prevents deletion. Serialize these decisions with writes under [ADR 0003](0003-sqlite-overlap-control.md).

A blank installation starts with German (`de-DE`) and UTC, not the TSV deployment settings.
Store an absent timezone override as inheritance, not as a copy of the current default. Changes
to the effective timezone never shift stored UTC intervals.
