# Decisions

Product and engineering decisions, with links to their requirements and ADRs.

* [Backend cutover](backend-cutover.md) - Package, configuration and storage compatibility.
* [Resource booking platform](resource-platform.md) -
  Resource boundaries, permanent URLs, lifecycle, field revisions, launch scope and browser deployment.
* [Booking intervals](booking-intervals.md) -
  Half-open reservation intervals and local end-of-day semantics.
* [Booking groups](booking-groups.md) -
  Permitted affiliations, defaults, deactivation and historical booking links.
* [Access and visibility](access-and-visibility.md) -
  Pocket ID, invitations, suspension, direct and inherited grants and resource-scoped disclosure.
* [Privacy and retention](privacy-and-retention.md) -
  Retention, erasure and backup reconciliation for booking data.
* [Reservation storage](reservation-storage.md) -
  Intended SQLite write serialization and backup design.
* [Launch and migration](launch-and-migration.md) -
  Sportbus-only launch scope and explicit migration cutover gates.
