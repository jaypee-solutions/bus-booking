# Model differences between resources as versioned configuration

A driver is a vehicle-specific field, not a column required by every booking. Resource Types
supply versioned fields; a resource may add fields but not override inherited definitions.
Preserve the version used when booking so a changed label or removed option cannot rewrite history.
Apply current disclosure and erasure rules even to historical data.

Categories organize navigation only. For configurable policies, resolve organization, type and
resource settings in increasing order of precedence. New policies do not invalidate existing
commitments. Managers may override business rules with an audited reason, never an invalid
interval or overlapping occupancy.

This supersedes the global-field interpretation of the original Sportbus form. It adds validation
and history work but avoids separate booking implementations for each resource type.
