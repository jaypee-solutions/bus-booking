# Calendar and visibility

[Scope](../PRD.md) · [Resources](resources.md) · [Frontend](../adr/0007-react-fastapi.md)

## R1 — find a resource and book it

**FR-1, FR-R1, FR-R3.** Start with applicable public information and one Pocket ID sign-in
button. Adapt navigation to access and enabled features: start page, resources, calendar, my
bookings and administration. Skip resource selection when exactly one resource is available.
Show no inaccessible resources in search, filters, counts or suggestions.

**FR-40, FR-41, FR-42, FR-43.** Provide a unified calendar across accessible resources. Distinguish
resources and mark own bookings. Support month, week, day and agenda views, resource filters,
Booking Group filters when enabled, and “only mine”. Remember the user's last selection and
recheck it against current grants. Default to agenda on small screens. List upcoming active
bookings by start, grouped by month. Bookers can also see their own retained history, never
other Bookers' past bookings. Managers see retained history only within scope.

Selecting a calendar range opens a prefilled form. Offer an equivalent labeled form without
pointing, dragging or relying on color. Preserve entered values on validation or conflict errors.
A default booking should take at most four interactions after login. Validate the design with a
360 px viewport, touch, keyboard and desktop browsers against WCAG 2.2 AA.

## R1 — disclosure rules

**FR-45.** Configure visibility separately for every resource. Apply it on the server before
serialization, including direct requests, calendars, search, attachments and feeds.

| Resource visibility | Anonymous resource information | Anonymous occupancy |
|---|---|---|
| Private | No listing, details or confirmation of existence | None |
| Publicly listed | Listing and public information | None |
| Publicly listed with occupancy | Listing and public information | Upcoming occupied intervals and allowed fields only |

Turning off a public plan changes the third state to the second. It must not hide the resource's
public information. Neither public state grants booking access. Never expose a private resource
through a unified calendar or by guessing its stable URL.

Within a resource, public occupancy and ordinary viewers of others' bookings see dates, times
and applicable permitted group labels, not owner identifiers, purpose or management metadata.
An owner with access sees their own retained details except administrative fields. A Resource
Manager sees managed resources only. Organization Admins see all retained details.

| Custom field visibility | Who may see the value |
|---|---|
| Restricted (default) | Owner and authorized managers |
| Administrative | Authorized managers only |
| Public | Occupancy viewers only if both the field and the resource explicitly permit that field; otherwise restricted |

Field permission never enables a plan. Recheck disclosure when reading historical definitions.
A public field may still contain personal data. Apply [retention](privacy-and-retention.md)
independently. Resource information for confirmed owners follows the separate access window in
[resources](resources.md); do not put temporary access details in public responses or feeds.

## R1 — interaction and localization

Before implementing business screens, validate a design system and interactive prototype for
navigation, resource discovery, calendar selection and booking. Include denial, keyboard focus,
empty, loading, error and expired-session states. Use React and TypeScript with Vite, TanStack
Router, TanStack Query, React Hook Form, Zod, shadcn/ui and Tailwind CSS. Do not duplicate server
state in Redux. Clear private query data on logout, account changes and access revocation.

Externalize interface, validation and mail strings from the beginning. Ship German first. Resolve
an explicit supported user preference before supported browser languages, then the organization
default. Use locale-appropriate dates, clocks and week starts. Resource timezones are independent
of language. Never interpret user-provided text as HTML.

## R2 — discovery, installation and language

Add category filters, English translation and organization branding. **FR-46:** provide a
printable four-week view with identical authorization. Support PWA installation with a manifest,
without offline booking or persistent caching of private responses. The bounded unfinished draft
is not an offline submission queue.
