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

## B3N3 schedule lifecycle

Hospital administrators with `appointments.manage_schedule_lifecycle` can
manage schedules and slots within their authorized facility and department.
Doctors with `appointments.manage_own_schedule_lifecycle` can manage only their
own practitioner records. Active staff, current assignments and the enabled
appointments module are required. Read access to a session does not grant
lifecycle authority.

A schedule can be deactivated or restored through the lifecycle service.
A manually blocked slot can be unblocked only if its schedule and practitioner
remain eligible and its time still matches the schedule. Blocking also requires
an eligible future slot. Active bookings, consultations, check-ins and holds
block the operation. Expired holds require the existing expiry workflow.
The clinical setup endpoint rejects overlapping recreation of an inactive
session. Restore the existing session through the lifecycle workflow.

Booking, generation and lifecycle changes serialize on the practitioner row
in PostgreSQL. Lifecycle operations lock the affected record and recheck
authorization and dependency state when consuming the confirmation. Competing
changes invalidate stale confirmations. Manual blocks are stored separately from
schedule activity and are retained on restoration.

Audit actions are `clinical.schedule.deactivated`, `clinical.schedule.restored`,
`scheduling.slot.blocked` and `scheduling.slot.unblocked`. Audit metadata contains
the previous and new states, department and approved reason code.

## Patient merges

Active appointments and booking holds on either patient block a merge.
Historical appointments keep their original patient references. Booking locks
and rechecks the patient status; merge execution locks the same patient rows.
No appointment is cancelled or moved by a merge.


## B3N5 integration audit

See the [B3N5 integration audit](phase-b3n5-integration-audit.md) for observed scope, lifecycle, confirmation, dependency and frontend limitations. The audit is historical. See the subsequent B3N5B and B3N5C sections for approved corrections.

## B3N5C integration

General patient department grants do not replace practitioner assignment or
ownership checks for scheduling and consultation. Expiry and revocation do not
change appointments or session deadlines. Encounter and referral access remain
separate future policies.

## B3N6 scheduling interface verification

The synthetic browser walkthrough covered schedule deactivation and restoration
and slot blocking and unblocking with refreshed state. Dependency and booking
restrictions remain enforced by the scheduling service. No leave or holiday
workflow was introduced. See [B3N6 acceptance](phase-b3n6-frontend-acceptance.md).

## B3N8 slot dialog and authorization

The generated slots dialog uses a responsive wide layout, a scrollable table
and a visible close control. Block and Unblock appear only when the server
returns the corresponding lifecycle action. Facility managers with
`appointments.manage_schedule_lifecycle` use facility-wide request context;
doctors require `appointments.manage_own_schedule_lifecycle` and ownership.
The backend rechecks the target scope, future slot eligibility, dependencies
and confirmation before mutation. A manually blocked slot remains blocked
when its schedule is restored.

For missing actions, check the selected facility, active StaffProfile, current
role assignment, module and target department. Past slots cannot be changed.
Bookings and holds can block confirmation even when an action is offered.
Sign out and back in after role changes to refresh the displayed permissions.

## C1I3B shared visit integrity

A patient can hold one active appointment or walk-in ticket per practitioner
per Kathmandu day. An unexpired hold occupies the same place. The shared
conflict selector runs under the practitioner lock; booking and rescheduling
also enforce slot eligibility and patient privacy. See
[visit integrity](phase-c1i3b-visit-integrity.md) for locking and retry details.

## C1I3C queue lifecycle integration

Unresolved walk-in tickets block schedule deactivation and participate in signed dependency previews. Historical tickets and session deadlines remain intact. See [C1I3C](phase-c1i3c-queue-lifecycle.md).

## C1I3D discovery and scope

Historical appointment filters, booking availability and walk-in discovery use separate authorized data sources. See [scope alignment](phase-c1i3d-scope-alignment.md) for permissions and endpoint details.
