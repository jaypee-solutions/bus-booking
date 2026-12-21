# Recover a form, never replay a booking

Key local drafts by authenticated account, resource and operation, including the booking ID on
edits. Keep the original 24-hour deadline across changes. A successful authorized read provides
the scope and applicable revisions; a changed revision blocks submission. The client must send
the scope with a recovered write so switching accounts in another tab cannot silently submit it
under the new session. This is a consistency check, not a substitute for authorization.

Require explicit review, then validate current rights, revisions, interval, fields and conflicts
under the writer lock. Update the reservation version, audit event and delivery intent together.
Cancellation releases the slot without removing history. See [ADR 0012](0012-transactional-outbox.md).

Browser storage is shared by the origin, not isolated from a person with access to the browser
profile. Do not store credentials. Use separate browser profiles on shared devices and sign out
explicitly to clear drafts across tabs.
