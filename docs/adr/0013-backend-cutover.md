# Keep storage and Pocket ID registration independent of the package rename

Move the uv project into `backend/` and use the `resource_booking` command and `RESOURCE_BOOKING_`
settings together. Operators must update launch configuration rather than rely on two competing
sets of environment variables.

Keep `bus-booking.sqlite3` on the existing volume. Changing the filename would silently start an
empty database and moving only the main file could lose committed WAL data. Keep the existing
Pocket ID group and callback and logout routes so an upgrade does not require simultaneous
provider changes. See the [upgrade procedure](../../README.md#upgrade-from-bus-booking).
