# Bind disclosure approval to a resource and field revision

Extend [ADR 0009](0009-resource-configuration.md) with immutable, numbered definitions. Retiring a
field removes it from new forms, not from history. A booking references the field ID and version
alongside its answer. Never resolve a historical answer by label or apply a new choice list to it.
Reject normalized label collisions in both directions, including a type change that would shadow
an existing resource addition. This requires resolving collisions before changing a shared type.

Default to restricted visibility and personal data independently. Public eligibility requires a
separate approval on each resource. Editing or retiring a definition invalidates approvals, even
for a label change: a new meaning must not inherit consent. Approval does not enable occupancy
or override stricter current privacy rules. See [ADR 0010](0010-disclosure-and-retention.md).

Validate the complete set of visible revisions on submission. A Booker never supplies administrative
fields; require them only in manager mode after checking authority. Preview validates without
saving answers or making a reservation.
