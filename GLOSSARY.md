# Resource booking

An organization manages availability and reservations for its resources. The first deployment
is Bus Booking for TSV Blaichach.

## People and reservations

**Booking**:
An exclusive reservation of one resource for a time interval, associated with one Nutzergruppe.
A booking may be ownerless when made or managed by an administrator.
_Avoid_: Trip (when referring to the reservation record)

**Booker**:
A person authorized to reserve a resource and manage their own bookings. The booker may reserve
the Sportbus for someone else to drive.
_Avoid_: Driver, registrar

**Administrator**:
A named person authorized to manage access, public information and any booking for the
organization, including bookings without an owner.
_Avoid_: Shared account, booking group

**Driver**:
The person named to drive the Sportbus. This role may be filled by the booker or another person
and does not apply to a room.
_Avoid_: Booker

## Organization and resources

**Organization**:
The operator responsible for one installation and its access policy. At launch this is TSV
Blaichach, not each participating school or club section.
_Avoid_: Nutzergruppe

**Resource**:
One independently reservable item, such as a vehicle or a room. Overlapping bookings of different
resources do not conflict.
_Avoid_: Vehicle (as a generic term), booking group

**Booking group**:
The affiliation assigned to a booking, called **Nutzergruppe** in German. At TSV this may be a
club section or an approved outside organization such as the school, municipality or youth house.
_Avoid_: Department, Abteilung

**Sportbus**:
The TSV Blaichach club bus managed by the first release of Bus Booking.
_Avoid_: Kreisjugendring bus (informational fallback only)
