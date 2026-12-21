# Administration

[Scope](../PRD.md) · [Identity](identity-and-access.md) · [Privacy](privacy-and-retention.md)

## R1 — administration through the browser

Expose resources and types, users and permissions, Booking Groups, settings and the audit log
according to authority. All business configuration for a released feature is editable in the
frontend. Keep infrastructure, provider bootstrap, credentials and deployment settings outside it.
The server must reject unauthorized writes even if a user constructs the request manually.

| Operation | Organization Admin | Resource Manager |
|---|---|---|
| Types, inherited fields, resource creation and archival | All | No |
| Operational settings, descriptions, content and bookings | All | Assigned resources only |
| Availability rules and closures (R2) | All | Assigned resources only |
| Invitations, suspensions, permission grants, mappings and organization settings | All | No |
| Audit and notification status | All retained records | Records scoped to assigned resources only |
| Privacy erasure and retention policy | Yes | No |

**FR-62, FR-63.** List and manage invitations and users, including name, email, optional default
Booking Group, administrative note and status. Support individual and bulk invitation, activation,
suspension and reactivation. Show direct and inherited access so an administrator can tell why a
user still has a grant. Removing an invitation is not deleting an identity. Refuse ordinary
account deletion while any retained booking references the identity, even after cancellation.
Never cascade-delete bookings. Use the separate erasure workflow for a verified privacy request.

**FR-64.** Booking Groups are optional per installation. When enabled, require exactly one
per new reservation. Administrators curate unique names and assign permitted groups to users.
A Booker may select only active groups they are authorized to represent. Only preselect a default
if it is still eligible. No eligible choice means no new booking, not an unrestricted fallback.
Access Groups cannot stand in for these affiliations.

Renaming changes the displayed group name on all linked bookings without rewriting ownership.
Deactivation prevents new selection but never detaches history. An otherwise permitted edit may
retain its existing inactive group. A change to another group must pass current selection rules.
When groups are disabled, omit the selection and group disclosure without deleting old records.

**FR-1, FR-65.** Manage resource information, visibility, timezones, organization language,
notification recipients, permitted sender and defaults in the application. Keep the public listing
and occupancy controls distinct. The configured mail transport still controls authorized senders.
No arbitrary HTML or CSS. A fresh installation has no deployment-specific contacts or copy.

## R1 — accountability

**FR-66.** Audit configuration, access, invitation, mapping, security, booking and privacy changes.
Record actor, timestamp, action, affected entity and relevant changes, including override reasons.
Commit the audit record with the change. Never record secrets, raw tokens or unnecessary personal
text. Preserve attribution until [retention or erasure](privacy-and-retention.md) requires removal.
Resource-level audit must not expose unrelated identities, other resources or organization-wide
security events.

Require confirmation for individual destructive actions, typed confirmation for bulk deletion,
and fresh authentication for privilege escalation or erasure. Show the scope and consequences
before confirmation. Recheck authorization and last-administrator protection at commit.

## R2 — branding and exports

Configure organization name, logo, primary color, contact information and legal links. Default
to **Resource Booking**. Maintain accessible contrast. Do not allow arbitrary CSS or HTML.

**FR-67.** Allow Organization Admins to export CSV for a chosen period with retained details,
status and cancellation reasons. Protect against spreadsheet formula interpretation, preserve
anonymization and audit exports. This differs from a user's own personal data export.
