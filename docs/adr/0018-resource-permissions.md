# Resolve resource permissions on each operation

Keep direct grants, manual memberships and exact Pocket ID mappings separate. Refresh mapped
memberships on successful login. Removing a mapping immediately removes its contribution, even
from an existing session. Adding a mapping waits for the next login. Require fresh administrator
proof to add any grant, membership or mapping, including grants proposed for invitations.

Resolve the union against the enabled, bound account in the same transaction as the resource
operation. This costs a lookup but avoids stale grants in sessions. A Booker sees active assigned
resources. A Resource Manager can also maintain the assigned timezone, not the resource name,
lifecycle, type or permissions. Organization Admins remain independent of these grants.

Keep ownership separate from grants. Show managers and administrators a count of ongoing and
future non-cancelled commitments whose owners no longer have access. Compute it from current
access so redundant grants and restored access need no reconciliation. Never show it to Bookers.
See [ADR 0008](0008-user-access.md) and [notification requirements](../requirements/notifications.md).
