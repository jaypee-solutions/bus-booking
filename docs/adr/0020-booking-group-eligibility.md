# Separate current affiliation eligibility from booking history

[ADR 0002](0002-booking-groups.md) applies when the installation requires Booking Groups.
Start disabled with no groups. Disabling hides choices and linked labels but preserves setup and
history. Deactivating one group instead removes its assignments and defaults, so reactivation
cannot silently authorize former members. Administrators must assign them again.

Store a default on a membership, never on a separate user preference. Invitations keep their
memberships when claimed. Neither a membership nor a default confers resource access.

Reference the group by stable ID on the interval. Resolve the current name for linked displays.
At write time require one active group permitted for the owner when enabled. Ownerless records
have no membership to check and still require an active group. Authorization to create those
records remains a separate manager check. Preserve an unchanged historical link on edits; check
new selections against current eligibility. See [FR-64](../requirements/administration.md).
