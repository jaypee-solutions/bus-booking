# Decisions

Implementation-time decisions that are not obvious from the code and are not (or not yet) captured
as formal ADRs.

* [Resource booking platform](resource-platform.md) -
  Resource boundaries, Sportbus launch scope and browser deployment.
* [Booking intervals](booking-intervals.md) -
  Half-open reservation intervals and local end-of-day semantics.
* [Booking groups](booking-groups.md) -
  Canonical affiliation for club sections and approved outside organizations.
* [Access and visibility](access-and-visibility.md) -
  Role-based reservation visibility and individual administrator identity.
* [Privacy and retention](privacy-and-retention.md) -
  Retention, erasure and backup reconciliation for booking data.
* [Reservation storage](reservation-storage.md) -
  Intended SQLite write serialization and backup design.
* [Launch and migration](launch-and-migration.md) -
  Sportbus-only launch scope and explicit migration cutover gates.
