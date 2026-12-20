# Privacy and retention

[Release scope](../PRD.md) · [Visibility](calendar-and-visibility.md) · [Operations](operations.md)

## R1 — data minimization and retention

Link the privacy notice on the start page. Treat contact details, owner and actor identifiers,
driver, purpose, notes, cancellation reasons and free text as personal information. Mark each
custom field independently as personal or non-personal, defaulting to personal. Visibility is not
consent to indefinite storage. Renaming, reclassifying or removing a field must not bypass cleanup
of historical versions.

Organization Admins configure retention by data class. Separate the following clocks:

| Record | Rule |
|---|---|
| Bookings and linked audit | Default three years after scheduled end, including imported and cancelled reservations. |
| Standalone audit | Default three years after the event. Remove personal changes and actor identifiers. |
| Notifications and delivery history | Separate bounded policy; never keep identifying copies past the related personal-data deadline. |
| Authentication and invitation data | Separate expiry and cleanup policy. Expired credentials cannot be used, even before cleanup. |

Anonymization retains resource, interval, status and non-personal classifications for statistics.
Scrub owner links, contact details, personal custom values, driver, purpose, free text, `made_by`,
matching audit identifiers and identifying payloads. Treat free text as personal even if a field
was misclassified. Never store raw secrets in logs, audit, exports or telemetry. Confirm cleanup
is repeatable and applies equally to legacy data and inactive resources.

## R1 — erasure is not suspension

1. An Organization Admin verifies the request, previews affected records and future bookings,
   authenticates freshly as the same administrator and explicitly confirms the operation.
2. Revoke local sessions and grants, invalidate invitations and outstanding access, cancel future
   reservations and free the slots. Scrub personal references in all retained records without
   destroying non-personal history. Protect the last administrator by transferring authority first.
3. Remove identifying queued messages and derived copies. Notify the responsible administrator
   of released slots without identifying the person. Audit the operation without retaining the
   erased identity. Coordinate any separate provider-side action with the identity operator.
4. Keep the minimum protected reconciliation markers outside the database rollback boundary.
   Reapply erasures and overdue retention before restored data can be served. Never claim immediate
   deletion from existing backups. Test a restore from before an erasure.
   Keep markers until no restorable copy can reintroduce the data, then retire them.
   Include resource information, published contacts and retained migration mappings in the review.

Ordinary access revocation leaves reservations intact. Ordinary account deletion cannot remove
referenced identities. Neither is a substitute for this workflow.

## R2 — exports and files

Provide a machine-readable self-service export of the requesting user's retained profile,
bookings and personal information. Exclude other people's data and administrative-only material.
Apply current authorization and audit the export. Do not expose it through a public asset URL.

Validate resource images and logos by content and file type, bound uploads, strip metadata and
store outside the public asset tree on persistent local storage. Authorize protected downloads
on every request, including the booking-owner time window. Apply erasure, backup and restoration
rules to files and derived images as well as database rows.

## R3 — storage option

An S3-compatible file store must preserve the same privacy, expiry, authorization and restore
semantics as local storage. Private objects must not become public through storage URLs.
