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
