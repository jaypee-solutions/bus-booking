# Filter the calendar after applying disclosure rules

Derive visible resources, entries and saved choices in one read transaction. Project only
permitted answers, checking both the original definition and current approval for the resource.
Apply the same rule to the public resource page. Never return an owner identifier in the plan.

Save signed-in filters by reference, not by display label. Resolve them against current access
on every read. Keep anonymous filters in memory. Only the view mode persists in browser storage.

Group and ownership filters narrow the display, not occupancy. Compute free slots from all
visible intervals on the bookable resource. A selected range is a local form prefill, not a hold;
[confirmation](0022-booking-confirmation.md) still checks current access and conflicts.
