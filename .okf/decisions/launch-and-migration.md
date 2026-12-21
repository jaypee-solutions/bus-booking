---
type: Decision
title: Launch and migration
description: Empty installation, explicit TSV provisioning and Sportbus cutover gates.
tags: [launch, migration, scope]
timestamp: "2026-12-21T00:00:00Z"
sources:
  - id: deployment
    resource: https://github.com/jaypee-solutions/resource-booking/blob/main/docs/deployments/tsv-blaichach.md
    title: TSV Blaichach deployment
---

# Launch and migration

Fresh installations contain no club records. An explicit idempotent TSV initialization command
must create only the Sportbus and approved configuration, without resetting administrator edits.
The legacy import is separate. A room is a test fixture, never a deployment seed.[^deployment]

Review identity and Nutzergruppe mappings. Unmatched reservations remain managed and occupied;
unknown groups and active overlaps block cutover. Reconcile all baseline records and subsequent
changes. Require live Pocket ID, mail, accessibility, backup and restore checks before opening the
service. Announce the standalone URL directly.[^deployment]

Run `backend/scripts/tsv.py` offline, outside the generic image. Review all 14 candidates
without granting access. Import 40 baseline records by stable ID, repeat, then reconcile.
Assignment requires an explicit reviewed match to a verified account. The service and deployment
tool share an exclusive local volume lock. Synthetic acceptance is not launch approval.[^deployment]

[^deployment]: TSV Blaichach deployment
