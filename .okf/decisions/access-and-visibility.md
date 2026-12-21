---
type: Decision
title: Access and visibility
description: Pocket ID identities, local grants and resource-scoped disclosure.
tags: [access, privacy, identity]
timestamp: "2026-12-21T00:00:00Z"
sources:
  - id: identity
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0008-user-access.md
    title: Use Pocket ID for everyone and authorize locally
  - id: proof
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0015-session-proof.md
    title: Bind fresh proof to the original browser session
  - id: binding
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0016-invitation-binding.md
    title: Keep the same local ID when an invitation is claimed
  - id: permissions
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0018-resource-permissions.md
    title: Resolve resource permissions on each operation
  - id: publication
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0021-resource-publication.md
    title: Use the same resource URL for visitors and authorized users
  - id: calendar
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0023-calendar-projection.md
    title: Filter the calendar after applying disclosure rules
  - id: disclosure
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0010-disclosure-and-retention.md
    title: Separate public listing, field disclosure and personal-data retention
---

# Access and visibility

Pocket ID owns sign-in, email codes and passkeys. Bind invitations once by verified email, then
use issuer and subject. Require administrator passkeys. A configured provider group bootstraps
Organization Admins. Resource grants are additive; local suspension blocks access. Browser and
signed back-channel logout apply to all users.[^identity]

Configure `admin_group` explicitly in `RESOURCE_BOOKING_POCKET_ID` and enable `openid email groups`.
The shared entry is `/`; the registered `/admin/callback` and `/admin/backchannel-logout` remain.
Verify provider passkey enforcement separately. A fresh challenge requires the original live
session, the same issuer and subject, current group authority and signed `auth_time` at or after
the challenge. A new cookie alone is not evidence.[^proof]

Only a new subject can claim an unambiguous invitation. Keep its local ID for restrictive
references. A changed address cannot relink a user. Suspension ends every session; restoring
access requires fresh administrator proof and a new user login. Have another administrator
sign in before self-suspension: evidence does not survive worker restart or token expiry.[^binding]

Check direct and Access Group grants on each request. Require fresh administrator proof for
additions. Refresh exact Pocket ID mappings at login, independently of manual membership.
Removing the last path immediately blocks access without cancelling commitments. Managers see
the affected count, not a list of unrelated identities.[^permissions]

Managers operate only their assigned resources. [Booking Groups](booking-groups.md) describe
affiliation, not permissions. Enforce private, listed and listed-with-occupancy visibility on the
server. Public custom fields need separate field and resource approval. TSV keeps the stricter
interval-and-group-only plan. Visibility never overrides [retention](privacy-and-retention.md).
[^disclosure]

Discovery shows active listings plus accessible active resources. Unknown and inaccessible
resource links both return 404. Hide the plan without hiding public items. Owner-only information
requires current access and an uncancelled booking on that resource, from the configured lead
time (default 24 hours) until the exclusive end. Never cache viewer responses.[^publication]

Resolve calendar filters against live permissions. Filtering by group or owner never frees a
slot. Check field revision approval before returning a public answer on either plan.[^calendar]

[^calendar]: Filter the calendar after applying disclosure rules
[^publication]: Use the same resource URL for visitors and authorized users
[^identity]: Use Pocket ID for everyone and authorize locally
[^binding]: Keep the same local ID when an invitation is claimed
[^proof]: Bind fresh proof to the original browser session
[^permissions]: Resolve resource permissions on each operation
[^disclosure]: Separate public listing, field disclosure and personal-data retention
