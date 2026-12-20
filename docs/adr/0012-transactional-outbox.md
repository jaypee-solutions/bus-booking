# Commit notification intent with booking changes

A failed email must not undo a booking or leave a committed change with no delivery record.
Write the business change, audit and channel-independent notification intent in one transaction.
Deliver after commit from a persistent outbox. This trades immediate delivery for recoverability.

Retry without repeating the booking operation. Make failures visible and manual retries auditable.
Apply erasure and recipient restrictions to queued data. Email is the first channel; later
channels consume the same events. Calendar attachments and subscriptions communicate the schedule,
not an alternative source of truth.
