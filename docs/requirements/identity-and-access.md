# Identity and access

[Scope](../PRD.md) · [Glossary](../../GLOSSARY.md) · [Identity](../adr/0008-user-access.md)

## R1 — one sign-in for every user

**FR-60, FR-61.** Public information needs no account. Everyone else uses the same sign-in button
and a personal Pocket ID account. Authentication proves identity, not booking rights. A signed-in
user without a grant gets only public access and a clear denial for restricted operations
(“Kein Zugriff” in German). Never reveal protected data in the denial.

- Use OIDC authorization code with S256 PKCE, a confidential client, trusted HTTPS discovery,
  single-use browser-bound state and nonce. Verify signature, issuer, audience, authorized party,
  subject, nonce and expiry. Reject invalid claims. Use the pair `(issuer, sub)` as the stable key.
- Request `openid`, `email` and `groups` for identity, verified invitations and group mappings.
  Neither email, display name, shared mailboxes nor historic numeric IDs confer privileges.
- Pocket ID owns registration, credential recovery and sign-in methods. Ordinary users can choose
  passkeys or provider-issued email codes where enabled. Administrators must use passkeys.
  Verify the provider policy covers application administrators, not just Pocket ID operators.
  Do not infer the authentication method from group membership or passkey enrollment.
- **Retired FR-2–FR-5, FR-7 and FR-9:** no application login mail, magic links, password,
  credential store or token confirmation page. The old email-link lifetimes and quotas do not
  govern Pocket ID. Invitations are not login credentials.

## R1 — invitations and access

**FR-62.** An Organization Admin may add or paste addresses before first login. Trim and compare
addresses case-insensitively. Show invalid and duplicate entries before committing. A pending
invitation records proposed access, name, optional default Booking Group and administrative note.
It grants nothing until claimed. Administrators can withdraw unclaimed invitations.

On first sign-in require an exact normalized email match and `email_verified=true` to claim an
invitation. Bind it once, atomically, to the verified issuer and subject. Missing, ambiguous or
unverified matches grant nothing. Never relink an existing identity because an email changed or
was reused. An address change cannot move someone else's bookings or defeat a suspension.

| Role | Authority |
|---|---|
| Organization Admin | All resources, configuration, permissions, privacy operations and retained audit history. |
| Resource Manager | Assigned resources only: operational settings, information, bookings and scoped audit. Availability rules from R2. No grants, type changes or archival. |
| Booker | Reserve authorized resources and manage eligible own bookings. No access to others' private details. |

Roles accumulate. A visitor is not a role. Resource access can be granted directly or through
Access Groups. Combine grants by union, with no deny entries. Removing one source must not remove
access supplied by another. An Access Group may have manual members, mapped Pocket ID groups or
both. Recompute mapped membership on login, preserving manual assignments independently.
Booking Groups express affiliation, not access. See [administration](administration.md).

An operator configures a required Pocket ID administrator group in the environment. Exact group
membership supplies Organization Admin authority even after a local grant misconfiguration.
No setup wizard, shared administrator or recovery password. Protect the last administrator from
local removal or suspension. Test an independent recovery login before changing provider policy.
Count distinct enabled, bound users with effective Organization Admin authority, not invitations
or unverified provider members. A mapped administrator can be suspended only if another remains.
Provider membership changes take effect at next sign-in; current grants last at most until the
current ID token expires unless local revocation or signed logout ends access sooner.

**FR-10, FR-63.** Local suspension is an account-wide safety control, not a negative role grant.
It blocks access even after successful authentication and takes precedence over mapped privileges.
Revoke sessions immediately. Re-enabling requires a fresh login; old cookies stay invalid. A
resource grant change takes effect on the next operation, including direct API calls. Losing
access preserves future bookings and their attribution, removes management rights immediately
and notifies the responsible managers. Do not cancel or orphan the bookings.

## R1 — sessions and revocation

**FR-6, FR-8, FR-69.** Replace the separate one-hour Booker lifetime with provider-bound sessions
for all roles. Rotate opaque, random 256-bit session handles at login. Cookies are Secure,
HttpOnly and SameSite=Lax. Keep tokens server-side. End access at signed ID-token expiry,
local suspension, worker restart or logout. Do not replay an expired write after authentication.

Browser logout revokes local access before initiating Pocket ID logout and clears drafts. Signed
back-channel logout revokes matching provider sessions by session ID, by subject if no session ID
is given, or by both when present. Reject invalid signatures, audiences, events and nonces. Make
retries idempotent across restarts without persisting raw tokens. Test expiry, rotation, stale
cookies, provider key changes and both logout directions with controlled provider responses.

For privilege escalation or privacy erasure, require fresh provider authentication as the same
identity, then recheck authority. An existing session or a newly issued cookie alone is not proof
of fresh authentication.
Request `max_age=0` and validate signed `auth_time` against the start of the challenge. Fail
closed without evidence. Verify this flow against the deployed Pocket ID version before launch.
