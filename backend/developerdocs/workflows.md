# End-to-end workflows

## Staff access

An authorized administrator creates a staff account, confirms the work email
and selects an allowed role and context. The employee enters the username and
one-time invitation code on the login screen. The server exchanges it for a
short-lived setup authorization. After choosing a permanent password, the
current client requests a staff session and opens the role-aware workspace.
Normal sign-in uses the permanent password. See
[staff onboarding](staff-onboarding-email.md) for assisted reset and resend.

## Patient registration

Staff select an authorized facility and open registration. The API validates
permissions and module status, checks duplicates and creates the patient and
related records in a transaction. A locked number series allocates the UHID.
The UUID identifies the record in API operations. Restricted and merged records
follow the existing visibility policy.

## Patient portal

A new patient submits registration and consent, receives a challenge and verifies
the mobile code. Existing records require authorized in-person verification and
a recovery ticket before linking. Login uses a fresh OTP. The server binds
patient access to the configured facility and the verified account.
Local synthetic verification cannot establish real mobile ownership.

## Scheduling

An administrator assigns a Doctor role and registers the practitioner.
An authorized administrator or doctor with own-setup permission creates a weekly
session. Generate slots, then select the department, practitioner and date.
Staff booking locks the chosen slot and checks eligibility. Online bookings
create a timed hold and require approved confirmation. Demo confirmation is
limited to explicitly enabled development or test environments.

Check in on the appointment's Kathmandu date through the session deadline.
The assigned practitioner starts and completes consultation. Cancellation,
rescheduling, expiry and no-show use the authorized lifecycle services.
See [scheduling security](scheduling-security.md) for deadlines and retries.

## Administration

Role assignments have facility, optional department and validity dates.
Global role edits and privileged delegation require a system superuser.
Other administrators can manage only eligible accounts and roles within
their delegated scope. Audit records preserve security-sensitive changes.
The frontend displays effective access and the backend enforces it independently.

## B3N2 organizational lifecycle

Open Hospital facilities or the department section of Staff directory to review
status and dependencies. Select the action, choose an approved reason and confirm.
Resolve blockers through the relevant existing workflows before retrying.
Staff profile actions support suspension, eligible reactivation and terminal
departure. Departure requires password confirmation and preserves history.
Reassign access through the normal delegation workflow when a new role is needed.

## B3N3 schedule and slot management

Open Doctor setup or My practitioner setup and select a session action.
Review dependencies, choose a reason and confirm. Resolve active appointments
through their existing workflows before retrying. Restore an inactive session
from the inactive filter. View generated slots to block or unblock eligible
future times. Doctors see lifecycle actions only for their own authorized
sessions. The backend rechecks permissions and dependencies on confirmation.

## Patient portal lifecycle

From an authorized patient profile, review portal status and consent history.
Suspend or restore portal access using the confirmation dialog, reason and
current password. Patients sign in again with OTP after restoration. Record
consent only after obtaining and documenting it. Withdrawals retain the original
record and are confirmed with a password.

## Patient corrections

Open a patient profile, select Edit profile, choose the permitted correction
type and provide a reason. Review the proposed change. Sensitive changes require
the staff password. A stale review must be prepared again. Authorized staff can
review masked correction history. Contact changes require assisted identity
verification and trusted OTP before replacement login ownership can be established.

## Duplicate review

Open Duplicate review from the patient directory or profile. Search for the
source, compare possible matches, select the canonical record and review
dependencies. Submit the reason and password. A different authorized
administrator reviews and approves the pending request with their own password.
Use merge history to navigate to the canonical record. Reversal is deferred.

Patient registration uses the existing demographic and identifier checks.
Contact matches are review suggestions and shared family numbers remain valid.

## B3N5B registration scope

Authorized Hospital administrators now have the default registration write
permission for ordinary registration. Correction actions additionally require
their specific permissions and confirmation controls. Department-only general
patient access requires the explicit grant workflow described below. Registration
rechecks facility activity under the facility group lock before allocating a UHID.

## Department access requests

Use Patient care → Department access or request from an authorized patient
profile. Central registration handles identities unavailable to department staff.
A separate facility-wide administrator approves or rejects after password
confirmation. Revocation and renewal preserve history. See patient-authorization.md.

## B3N6 administration usability

Use the selected facility and department when reviewing staff and lifecycle
actions. Facility changes clear incompatible workspace state and show a success
notice. Request department access from an authorized patient reference or use
central registration for handoff. Independent approval and revocation require
facility-wide authority and confirmation. See [B3N6 acceptance](phase-b3n6-frontend-acceptance.md).

## B3N8 local administrator workflow

After approved provisioning, sign out and sign back in. Select the assigned
facility and open Doctor setup, then View generated slots. Review dependencies
before confirming Block or Unblock. Department access shows the request form
only when authorized. A separate eligible staff member must approve requests.
If access is denied, check active staff, role validity, facility scope and
module flags before considering any permission change. See
[security](security.md) for provisioning.

### Shared visit integrity

Scheduled booking and walk-in issuance check the same active-visit boundary
under the practitioner lock. Rescheduling replaces the original transactionally.
See [visit integrity](phase-c1i3b-visit-integrity.md).

## C1I3C queue lifecycle integration

Lifecycle previews include unresolved walk-in counts. Resolve affected work through authorized workflows before deactivation or departure. Suspension remains available for security incidents. See [C1I3C](phase-c1i3c-queue-lifecycle.md).

## C1I3D discovery and scope

Historical appointment filters, booking availability and walk-in discovery use separate authorized data sources. See [scope alignment](phase-c1i3d-scope-alignment.md) for permissions and endpoint details.

## C1I3D scope alignment

For booking use available slots, for walk-in issuance use eligible walk-in sessions, and for history use authorized historical records. Switching operational department reloads permissions and clears old workspace data.


## C1I3E queue dashboard

The staff dashboard separates scheduled appointments from walk-in activity. Use the operational department selector, date control and refresh to review authorized queue totals. See [C1I3E](phase-c1i3e-queue-dashboard-alignment.md).


## C1I4A public queue

Public ticket QR links open /t/:code. Waiting-hall displays use /board/:code. See [C1I4A](phase-c1i4a-public-queue-integration.md).


## C1I4B queue audit

Ticket transitions and waiting-hall board changes record transactional security events. See the [C1I4B coverage matrix](phase-c1i4b-transactional-audit.md).


## Queue and clinical handover

The handover covers ticket states, calling order, board rotation, printing acceptance and future encounter boundaries. See [C1I6 queue handover](phase-c1i6-queue-handover.md).
