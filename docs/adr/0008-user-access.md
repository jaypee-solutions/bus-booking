# Use Pocket ID for everyone and authorize locally

Extend [ADR 0005](0005-pocket-id.md) to all users instead of operating a second credential and
session system for Bookers. Pocket ID handles passkeys and optional email codes; administrators
must use passkeys. The application never issues login links. The operator must verify the provider
can enforce the administrator policy before launch.

## Identity and authority

An invitation can be claimed once using a verified matching address. Bind to issuer and subject;
email changes never transfer access. A configured provider group bootstraps Organization Admins.
Local suspension overrides mapped permissions. Protect the last administrator.

Grant scoped roles directly and via Access Groups. Combine grants rather than resolving deny
rules. Refresh mapped memberships at login, preserve manual memberships and check effective
local access on every operation. This keeps fine-grained resource grants out of the identity
provider but requires local permission administration and auditing.

[Booking Groups](0002-booking-groups.md) represent affiliation, not authority. They remain
mandatory for TSV but are optional at the installation level. See the
[identity requirements](../requirements/identity-and-access.md).
