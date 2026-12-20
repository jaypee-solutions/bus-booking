# Use Pocket ID for administrator access

Authentik is no longer available. Pocket ID supplies personal OIDC subjects and the
`bus-booking-admins` group. Use authorization code with S256 PKCE rather than local passwords
or the legacy administrator IDs.

## Consequences

The single worker holds login attempts and sessions in memory. SQLite keeps only hashed logout
event IDs and expiry times to prevent replay across restarts. This keeps provider tokens off disk
but requires sign-in after a restart. The signed ID token
sets the expiry. Browser logout revokes local access before redirecting to Pocket ID; signed
back-channel logout revokes the matching provider session or all sessions for that subject when
no session ID is present. Provision and verify both directions before launch.
