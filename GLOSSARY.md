# Resource Booking

An organization publishes availability and authorizes people to reserve its resources. The first
organization is TSV Blaichach. Its Sportbus is a resource, not a separate booking domain.

## People and authority

**Organization**:
The operator responsible for all resources, users and access policy in one installation.
_Avoid_: Tenant, Booking Group

**User**:
A person identified by a personal sign-in identity. Being authenticated does not confer access.
_Avoid_: Email address, Booker (unless authorized to book)

**Visitor**:
Someone viewing public information without relying on any role. A visitor is not a permission grant.

**Invitation**:
A pending offer of access to a verified recipient. It does not authenticate the recipient.
_Avoid_: Login link

**Booker**:
A user allowed to reserve specified resources and manage eligible own bookings.
_Avoid_: Driver, registrar

**Resource Manager**:
A user responsible for the operation and bookings of assigned resources, not organization-wide
access policy.
_Avoid_: Organization Admin

**Organization Admin**:
A user with installation-wide authority over resources, users, configuration and audit.
_Avoid_: Shared administrator, Resource Manager

**Access Group**:
A set of users receiving shared permissions. Membership can be manual or mapped from the identity
provider. It answers “who may do this?”
_Avoid_: Booking Group

**Booking Group**:
The affiliation represented by a booking, called **Nutzergruppe** in German. Where enabled, a
Booker selects one permitted affiliation; membership does not grant resource access.
_Avoid_: Access Group, department, Abteilung

## Inventory and reservations

**Resource**:
One independently reservable item, such as a vehicle, room or piece of equipment.
_Avoid_: Vehicle (as a generic term), capacity pool

**Resource Type**:
A shared definition of a resource's behavior, inherited booking fields and defaults.
_Avoid_: Category

**Category**:
A navigation grouping independent of type and permissions, such as a location.
_Avoid_: Resource Type, Access Group

**Booking**:
An exclusive reservation of one resource for a positive interval. It may be ownerless when
managed by an authorized manager.
_Avoid_: Trip (except when describing the actual journey)

**Booking owner**:
The person for whom the reservation is held, distinct from the actor who created or changed it.
Losing booking permission does not erase ownership.
_Avoid_: Creator, driver

**Occupancy**:
Time blocked by a confirmed reservation or a pending request awaiting approval. Adjacent intervals
do not overlap. Occupancy does not imply public visibility.

**Closure**:
An operational block on availability, such as maintenance, not a booking for a person.

## TSV Blaichach

**Sportbus**:
The club vehicle and only bookable resource at launch. The Kreisjugendring bus is an external
fallback, not managed inventory.

**Driver**:
The person named to drive the Sportbus, who may be its Booker or another person. This is a
vehicle-specific booking field, not a permission or a universal requirement.
