# Use the same resource URL for visitors and authorized users

Keep [permanent resource URLs](0017-resource-lifecycle.md). Apply current visibility and grants
before rendering a page or returning information. Anonymous visitors see only active listings.
Unknown and inaccessible links return the same 404. Search uses only visible names. When only
one resource is available, show its information directly. Keep the setup inventory separate.

The public plan adds ongoing and future occupied intervals and applicable group labels to a
listing. Turning it off leaves public items visible. Neither state grants booking access.
See [ADR 0010](0010-disclosure-and-retention.md).

Keep the manager's editable configuration separate from the reader's response. Owner-only items
require current access and a non-cancelled reservation owned by the viewer on that resource.
The window opens 24 hours before start by default and closes at the exclusive end. Never cache
these responses. Render text literally and accept only HTTPS links without credentials.
