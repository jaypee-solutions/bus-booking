# Keep privacy decisions outside the SQLite rollback boundary

A consistent snapshot alone can resurrect a person, undo a shorter retention period or deliver
an old notification. Before committing an erasure or retention change, atomically persist its
marker in the private ledger. Apply missing markers on startup and before publishing a restore.
This deliberately favors completing an interrupted erasure over rolling it back. A damaged
ledger blocks startup. Operators must protect the latest ledger separately from snapshots.

Use the SQLite backup API while online. Restore only into a clean directory, with a copy of the
latest ledger from outside the backup. Merge by marker ID, migrate, reconcile, clean up, suppress
stale mail and check integrity before replacing the target directory. Reject snapshots aged
30 days or more: the shortest marker lifetime is 30 days. The default is 35 days.

One service process or one offline deployment command holds the installation lock. This assumes
local storage, not a distributed filesystem. Stop the old service before collecting the final
ledger. Never point a service directly at an unreconciled snapshot. See [ADR 0004](0004-retention-and-erasure.md).
