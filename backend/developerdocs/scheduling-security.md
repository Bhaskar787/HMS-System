# Scheduling and appointment lifecycle

## Practitioner setup

An authorized administrator creates a staff login and assigns the Doctor role.
A practitioner registration links to that staff profile. The administrator can
create weekly sessions within the authorized scope. A doctor with
appointments.manage_own_setup and an active Doctor assignment can manage only
their own setup. Without that permission, eligible doctors can still view
their sessions through the read-only own-session endpoint when they have
appointments.read. Role assignment alone does not create a bookable schedule.

## Availability

A DoctorSchedule specifies a weekday, local start and end time, slot length and
validity dates. Generate slots after setting up the session. Availability filters
active facilities, departments, practitioners and applicable schedules. The
booking service checks eligibility again inside a transaction and locks the slot.
Active appointment uniqueness constraints prevent duplicate slot and
patient-practitioner-day bookings.

## State transitions

:::figure lifecycle

[State diagram source](diagrams/appointment-states.mmd)

Counter, phone and walk-in bookings are made by authorized staff. Online
bookings create a ten-minute hold. Staff cannot confirm a payment-required
online hold. Demo confirmation requires the explicit development or test gates
and creates no payment transaction. Real payment evidence and counter-payment
verification remain future work.

Check-in requires booked status and the appointment's Asia/Kathmandu calendar
date. Early arrival is allowed on that date. Late arrival is allowed through
the captured session end plus the configured grace period, inclusive. After
that deadline check-in is rejected even if the no-show job has not run.
Only booked appointments can become no-show after the deadline. Checked-in,
in-consultation and terminal appointments cannot be marked no-show.

Rescheduling creates a replacement and marks the original rescheduled.
Cancellation and expiry release availability according to the service rules.
Consultation start and completion require the authorized practitioner.
The session end is captured at booking so later schedule edits do not change
existing deadlines.

## Retries and operations

Booking accepts an optional Idempotency-Key. Replays require matching payload
and current authorization. Conflicts return 409. Keys expire according to
BOOKING_KEY_RETENTION_HOURS. Older clients may omit the key and do not receive
retry protection. The frontend retains the key for an uncertain retry.

Run `python manage.py hms_job generate_slots`, `expire_holds`,
`mark_no_shows` and `cleanup` through an external scheduler. See
[operations](operations-b3g.md) for cadence and monitoring. Session advisory locks
require a direct PostgreSQL session. Appointment transitions record audit events.
