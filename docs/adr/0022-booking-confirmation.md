# Reject duplicate booking attempts without replaying private confirmations

A create request carries a random identifier. Reuse it for an unchanged retry after an uncertain
response. Store it with the actor, separately from booking identity and ownership. Only a commit
consumes it. After checking current access, reject an already committed attempt and have the
Booker check their own list. Replaying a cached response could disclose data after a permission
or field policy change. A different request identifier still requires the full interval check.

Under the [SQLite writer lock](0003-sqlite-overlap-control.md), validate the active resource,
timezone, affiliation and visible field revisions. Check the clock before revealing a conflict
and again immediately before commit. Record the occupied interval, answers, creation audit and
[notification intent](0012-transactional-outbox.md) together. The outbox references the event,
not a copy of the owner's address or answers. Delivery is separate from confirmation.

Keep the original timezone and end convention alongside UTC instants. Display the last occupied
local date for open and all-day ends. A plan in a different timezone shows the actual instants
rather than implying the reservation still ends at local midnight.
