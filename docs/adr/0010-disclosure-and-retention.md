# Separate public listing, field disclosure and personal-data retention

A public listing is not permission to see occupancy. A public plan is not permission to see all
booking data. Enforce both decisions in the backend. A custom field defaults to restricted and
requires explicit publication at field and resource level. The stricter
[Sportbus disclosure rule](0001-public-plan-privacy.md) remains in force at TSV.

Treat every new custom field as personal by default even if it is published. Preserve only
non-personal statistics after anonymization. The [erasure path](0004-retention-and-erasure.md)
remains mandatory. Three years is the platform default and TSV policy, not a hardcoded lifetime
for all organizations. Restore must reconcile erasures before serving data.
