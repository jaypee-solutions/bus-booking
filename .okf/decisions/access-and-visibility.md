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

Managers operate only their assigned resources. [Booking Groups](booking-groups.md) describe
affiliation, not permissions. Enforce private, listed and listed-with-occupancy visibility on the
server. Public custom fields need separate field and resource approval. TSV keeps the stricter
interval-and-group-only plan. Visibility never overrides [retention](privacy-and-retention.md).
[^disclosure]

[^identity]: Use Pocket ID for everyone and authorize locally
[^proof]: Bind fresh proof to the original browser session
[^disclosure]: Separate public listing, field disclosure and personal-data retention
