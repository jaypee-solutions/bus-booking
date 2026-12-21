# Keep the same local ID when an invitation is claimed

A pending invitation becomes a bound User in one serialized transaction. Only the first sign-in
of an issuer and subject can claim an unambiguous verified address. Remember verified addresses
for each retained account to detect reuse, not to authenticate. An email change never transfers
a profile. A stale withdrawal cannot delete the newly claimed account: claim changes its version.

Use the local ID for references. Reject deletion through restrictive foreign keys, including for
cancelled bookings. Suspension preserves the ID and revokes every session. Require fresh proof
before reactivation or deleting a suspended account: deletion could otherwise bypass suspension
when a mapped administrator signs in again.

Count another enabled administrator only with group evidence from this worker, bounded by signed
token expiry. This may require a second administrator to sign in again before the first can leave,
but avoids trusting a stale provider configuration. See [ADR 0008](0008-user-access.md).
