# Patient authorization

## Identity and scope

Patients remain facility-level identities. A department never owns a patient
record. The original UUID, UHID and registration facility are preserved across
visits. Restricted and merged records remain excluded from ordinary access.
Registration authorship, shared contact details, appointments and consultations
never establish general directory access.

Facility-wide staff need the applicable operation permission. Department-only
staff also need an open, unexpired grant for the patient, facility and their
authorized department. The shared patient selector checks active facility and
department, patient eligibility and grant expiry on each query. Directory,
search, detail, correction, consent and read-only Admin use this scope. A grant
never supplies an operation permission. Contact and identifier corrections and
merge/history retain their separate facility-wide requirements. Portal ownership
and consent remain independently enforced.

## B3N5C request and approval

An authorized facility-wide registrar with registration.read and
registration.write can request access for an eligible patient. Department staff
may request only for their own department using an already authorized patient
reference. Without such a reference, use central registration for matching.
There is no blind lookup or registration receipt. New registrations never create
general grants automatically.

Select a purpose and expiry within 30 days. A request expires after 24 hours or
at the requested expiry, whichever comes first. The requester confirms with
their password. A different active staff member with explicit facility-wide
registration.grant_patient_access and registration.read reviews and confirms
with their own password. Their actual staff department cannot be the target
department. A selected UI department does not confer authority. Preview receipts
expire after five minutes, are single-use and bind the current state and action.

Approval rechecks requester authority, patient eligibility and dependencies under
PostgreSQL locks. A renewal requires a new request and independent approval.
An approved renewal closes the previous grant as superseded and creates a new
record. Expired grants are denied immediately and closed as naturally expired
when replaced. An authorized facility-wide user with
registration.revoke_patient_access and registration.read can revoke with a
reason, password and confirmation. Revocation also expires pending requests for
that patient and department. A later grant requires a new request and approval.

Patient restriction or merge, and facility or department deactivation, close
grants and expire pending requests. Restoration does not reopen them. Grant and
request history is protected and lifecycle events are audited without patient
narratives or credentials. No grants are backfilled.

## Separate clinical access

Practitioner-specific scheduling and consultation continue to use their own
ownership and assignment checks. General grant expiry does not cancel
appointments, end treatment or change consent. Referral, encounter, emergency
and continuing-care authorization need separately approved workflows. No
emergency bypass is provided.

## B3N5B compatibility

The default Hospital administrator role includes registration.write.
Correction-specific permissions, reasons, reauthentication and confirmation
remain required. RBAC synchronization preserves customized grants.

## B3N6 frontend behavior

Department access navigation and direct routes share the same permission gate.
Patient directory and profile views revalidate access on focus and periodically.
A denied profile clears its displayed data and draft. A grant expiry affects
general department access and does not cancel appointments or separately
authorized practitioner access. Server authorization remains authoritative.

## B3N8 administrator access

A facility-wide Hospital administrator assignment provides the default
registration correction, history and department grant/revoke permissions.
An active staff profile in the selected facility is also required. Department
requests still require independent approval by a different eligible staff
member. Patient restriction, merge state and operation-specific checks remain
in force. A shared contact or previous appointment never supplies a grant.

The Department Access page hides the request form when authorization fails and
shows separate loading, denied and service-error states. A 403 from departments,
requests or grants can indicate missing active staff, facility scope, module or
permission. Refresh the signed-in session after provisioning. See
[security](security.md) for the provisioning procedure.

## C1I3D scope alignment

Operational department scope comes from active role assignments, independently of the staff home department. Patient department grants remain separately required under the existing privacy policy. Queue or scheduling access does not grant longitudinal patient access.


## Queue patient access

Queue issuance does not create patient department grants. Existing patient privacy and explicit grant checks remain authoritative. See [C1I6 queue handover](phase-c1i6-queue-handover.md).


## C4A7D clinical report access

A current treatment relationship and existing patient access checks remain necessary for doctor report access. Portal access independently requires ownership, consent and explicit report clearance. See [C4A7C](phase-c4a7c-emr-lis-integration.md).
