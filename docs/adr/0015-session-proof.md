# Bind fresh proof to the original browser session

Keep one Pocket ID client and the registered callback and signed logout paths. Replace the
administrator-only login page with a shared React account panel. Only expose session state and
a verification indicator to the browser. The service keeps opaque handles and tokens in memory.
SQLite records the actor by issuer and subject for security changes, not email or raw tokens.

Ordinary login never establishes fresh proof, even if the ID token contains `auth_time`. For
sensitive administration, request `max_age=0` and require signed evidence from the challenge
start through token issuance. Recheck the live handle, identity and configured group before
rotation. Bound the evidence to five minutes from challenge start and to the session lifetime.
A browser indicator is not authorization. Recheck authority and freshness on the server for
sensitive operations; never automatically repeat a write after authentication.

Provider versions without this evidence cannot confirm identity for escalation. Verify this
and the administrator passkey policy separately before deployment. See the
[identity requirements](../requirements/identity-and-access.md).
