---
type: Decision
title: Access and visibility
description: Pocket ID identities, local grants and resource-scoped disclosure.
tags: [access, privacy, identity]
timestamp: "2026-12-20T00:00:00Z"
sources:
  - id: identity
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0008-user-access.md
    title: Use Pocket ID for everyone and authorize locally
  - id: disclosure
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/adr/0010-disclosure-and-retention.md
    title: Separate public listing, field disclosure and personal-data retention
---

# Access and visibility

Pocket ID owns sign-in, email codes and passkeys. Bind invitations once by verified email, then
use issuer and subject. Require administrator passkeys. A configured provider group bootstraps
Organization Admins. Resource grants are additive; local suspension blocks access. Browser and
signed back-channel logout apply to all users.[^identity]

Managers operate only their assigned resources. [Booking Groups](booking-groups.md) describe
affiliation, not permissions. Enforce private, listed and listed-with-occupancy visibility on the
server. Public custom fields need separate field and resource approval. TSV keeps the stricter
interval-and-group-only plan. Visibility never overrides [retention](privacy-and-retention.md).
[^disclosure]

[^identity]: Use Pocket ID for everyone and authorize locally
[^disclosure]: Separate public listing, field disclosure and personal-data retention
