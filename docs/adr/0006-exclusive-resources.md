# Reserve one exclusive resource per booking

The Sportbus is the first resource, not the definition of a booking. Each installation serves one
organization with its own data and access policy. Other organizations can deploy independently;
we do not introduce shared tenancy, capacity accounting or multi-resource transactions.

## Consequences

A booking references one stable resource ID. Check overlaps for that resource only, even when
SQLite serializes writes across the installation. Keep access rules, privacy and time handling
common. Require a driver and show key-holder and fallback information only where applicable.

TSV launches directly into the Sportbus experience, without a catalogue or picker. A room in
tests proves that simultaneous bookings of different resources work without bus-specific fields.
The Kreisjugendring bus is not managed inventory.
