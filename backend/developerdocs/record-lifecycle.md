# Record lifecycle policy

## Phase B3N1

Preserve clinical, identity, consent, appointment and security history. Use
correction, deactivation, revocation, cancellation, archival or withdrawal as
appropriate. System superusers do not receive a clinical deletion workflow.
The manual hard deletion allowlist is empty. No generic deletion API exists.
The following matrix describes approved policy directions, with individual
workflows still subject to the phases below.

| Records | Lifecycle |
|---|---|
| Facility, Department | Deactivate and restore after checking active staff, sessions, bookings and configuration |
| Province, District, LocalLevel | Correct reference data; unused erroneous entries require a future explicit policy |
| Module, FacilityModule | Maintain catalog and toggle facility availability |
| NumberSeries | Preserve counters and prevent identifier reuse |
| SecurityAuditEvent | Retain immutable history |
| User, StaffProfile | Suspend and restore access within delegated scope; retain identity and revoke sessions |
| PractitionerProfile | Preserve registration history; review eligibility before restoring schedules |
| RoleAssignment | Revoke and retain; create a new assignment for renewed access |
| ModulePermission, Django Group, RolePermission | Maintain through system RBAC services and audited catalog synchronization |
| RolePermissionChange, RolePermissionCustomization | Retain history and customization provenance |
| StaffEmailDelivery | Retain delivery metadata pending an approved retention policy |
| PatientCategory | Deactivate and restore reference options |
| Patient, PatientLegacyIdMap | Preserve identity and crosswalk; correct or merge through reviewed services |
| PatientIdentifier, PatientContact, PatientAddress, PatientRelationship | Preserve history; retire or correct through scoped workflows |
| Consent | Withdraw once, then record new consent separately |
| PatientMerge | Preserve decisions and review any reversal independently |
| PatientAccount, SyntheticPortalProvenance | Suspend access and retain ownership and provenance |
| AssistedVerification | Retain evidence; expire or consume tickets |
| OTPChallenge, OTPAbuseBucket | Expire temporary challenges; retain abuse controls under a defined retention policy |
| DoctorSchedule, Slot | Deactivate or block eligible future availability while preserving bookings |
| Appointment | Cancel, reschedule, expire or complete through scheduling services |
| BookingRequest | Remove after its idempotency retention window |
| Django token blacklist records | Retain revocation until token expiry and approved cleanup |

## Relationships and enforcement

Patient consent, identifiers, contacts, addresses and relationship references
now protect their patient links. Staff and practitioner links, role assignment
users and revocation actors also protect history. Creation and update
attribution now protects referenced users across audited models. Consent
capture attribution is protected separately. Temporary operational cleanup
and mutable current role grants retain their existing behavior.

These changes affect Django's deletion collector. PostgreSQL foreign keys
still enforce referential integrity, but Django PROTECT is not a database
trigger. Privileged SQL, direct updates and database administrators remain
outside the application guardrails. Audit and consent immutability against
privileged SQL requires a separately approved database privilege policy.

Consent rejects bulk updates, bulk creation and deletion. Withdrawal is
permanent on that row. Role assignments reject bulk mutations and deletion;
their identity and scope cannot be rewritten. Existing role services revoke
assignments through individual saves. Security and role audit records reject
bulk writes and deletion through their managers.

## Authorization and confirmation

Global RBAC and token diagnostics require an active system superuser and
Django view permission. Facility security audit views retain HMS scope checks.
No new permission is granted to existing roles. Global audit events without
a facility remain unavailable through the facility Admin view.

Model services may use the shared lifecycle validator inside an atomic
transaction. Each service supplies a fixed policy for permission, ownership,
scope, state and dependency checks. The policy must lock the dependencies
needed to prevent concurrent changes. Successful operations write an
independent security audit event in the same transaction.
Soft action reasons are validated and their digest is retained in the event.
Services that need a human-readable reason must use an approved structured
reason field and retention policy, avoiding free text in security metadata.

Manual hard deletion requires a separately approved model policy. The
registry is empty. A future service must review dependencies, verify recent
authentication and issue a random confirmation valid for five minutes. A signed,
short-lived preview receipt binds the reviewed dependency summary to the actor,
scope, resource and state. Confirmation issuance rejects a stale preview.
Consumption binds the actor, facility, department, action, resource, reason
and reviewed state. The confirmation row is locked and consumed in the
mutation transaction. A changed state, expired token or repeated use fails.
Hard deletion uses a controlled reason code to avoid logging free text.
Any future public endpoint must also apply reauthentication throttling,
CSRF protections where applicable and a secure confirmation delivery
mechanism. Token retention and cleanup must be approved before enabling it.

The shared confirmation dialog supports reasons, typed confirmation, resource
identification, dependency summaries, loading and errors. It has no active
delete entry point. Server validation remains authoritative.

## Permissions and future phases

| Phase | Authority |
|---|---|
| B3N2 | Reuse scoped staff administration where appropriate. Facility and department lifecycle require explicit facility wide or scoped configuration authority. |
| B3N3 | Reuse doctor ownership and setup grants where sufficient. Review separate schedule lifecycle permission before granting it. |
| B3N4 | Reuse registration correction authority for existing fields. Approve separate merge, consent and portal suspension policies before implementation. |
| B3N5 | Restricted operational jobs only, with documented expiry and retention rules. |
| B3N6 | Verify all approved transitions, authorization boundaries and migrations. |

The following permissions are candidates for individual service review. None
are added to the catalog or granted by B3N1.

| Operation | Existing authority or proposed code |
|---|---|
| Staff suspension and restoration | Existing scoped `admin.write` with B3A delegation checks |
| Facility and department lifecycle | Review `admin.manage_facility_lifecycle` for facility-wide authority |
| Own practitioner setup | Existing `appointments.manage_own_setup` and ownership checks |
| Other practitioners' schedule lifecycle | Review `appointments.manage_schedule_lifecycle` with facility and department scope |
| Patient correction | Existing `registration.write` with patient privacy and scope checks |
| Patient merge and consent withdrawal | Review `registration.merge_patient` and `registration.withdraw_consent` separately |
| Portal suspension and recovery | Review `portal.manage_account_lifecycle`; retain existing `portal.recover_account` for assisted recovery only |
| Operational expiry cleanup | Dedicated restricted job identity and retention policy, no human delete grant |

Restoration rechecks current dependencies, scope, eligibility and ownership.
It never restores revoked roles, withdrawn consent or mobile verification
implicitly. No universal delete permission is introduced.

## Phase B3N2

| Resource | Authority | Transition | Dependencies |
|---|---|---|---|
| Facility | Active system superuser | Active ↔ inactive | Deactivation requires no active departments, staff, role assignments, practitioners, schedules, future bookings or holds, or active portal dependencies. Module settings are reported and retained. |
| Department | Facility-wide admin.write | Active ↔ inactive | Deactivation requires no active staff, practitioner associations, schedules, future bookings or holds, or current/future department grants. |
| Staff | B3A delegated admin.write, within scope | Active → suspended → active | Reactivation requires eligible employment, active organizational scope and a current role. Revoked roles stay revoked. |
| Staff | Same delegation, protected-account checks and password reauthentication | Eligible non-left → left | Future bookings, holds and ongoing consultations must be resolved first. Current and future grants are revoked. Departure is terminal. |

System superusers, self, patient-linked and externally associated accounts are
protected from staff lifecycle actions. Department-only authority cannot manage
departments. Facility restoration validates the group code and never restores
staff, grants or schedules. Existing legacy on-leave accounts may be reactivated
under the same eligibility checks as suspended accounts. Pending activation
continues through staff onboarding. No employment reinstatement or hard deletion
is implemented.

Each preview returns safe dependency counts and blockers. An unblocked preview
issues a five-minute, actor-, scope-, action-, resource- and state-bound
single-use confirmation. Apply requires an approved reason and explicit
confirmation. Facility actions and departure also require the actor's current
password and are rate limited. Dependencies and permissions are rechecked inside
the transaction. Successful changes produce one lifecycle audit event with
actor, scope, resource, previous/new state, reason code, timestamp and outcome.
Suspension invalidates staff sessions and outstanding onboarding/reset
credentials through existing account hooks. Historical appointments, schedules,
identities and grants remain stored.

## Phase B3N3 — Schedule and slot lifecycle

| Permission | Default role | Scope |
|---|---|---|
| `appointments.manage_schedule_lifecycle` | Hospital administrator | Authorized facility and department |
| `appointments.manage_own_schedule_lifecycle` | Doctor | Own practitioner schedules and slots |

An active staff profile, a current role assignment and the enabled appointments
module are required. Department-scoped grants apply only to that department.
No new grants are assigned to Front office, Nurse, Cashier or IT administrator.
Catalog synchronization preserves customized role grants. Administrators must
review customized roles and explicitly grant any new permissions they need.

Deactivation retains the schedule, generated slots and appointments. It removes
the schedule from availability and prevents generation and booking. Resolve
active appointments and holds first. Expired holds must pass through the existing
expiry workflow. No appointments are cancelled or transferred automatically.

Restoration checks current organizational and practitioner eligibility, validity
dates, schedule overlaps and generated slot conflicts. Only eligible future
availability is generated. Existing manual blocks and historical appointment
deadlines remain unchanged. Slot block and unblock apply to eligible future
slots without unresolved appointments or holds. Historical slots remain intact.

A preview issues a five-minute single-use confirmation when dependencies permit.
The server binds it to the actor, scope, action, resource and current dependency
state. Apply requires an approved reason and explicit confirmation. Successful
actions produce one security audit event. No permanent deletion is supported.
See [scheduling security](scheduling-security.md) for locking details.

## B3N4A — Portal accounts and consent

Hospital administrators receive `portal.manage_account_status` by default.
The grant must be facility-wide. Front office receives
`registration.manage_consent` by default, alongside the existing registration
write permission. Department-only general patient access fails closed until an explicit access grant workflow is approved.
Restricted and merged patients remain unavailable through these operations.
Customized role grants are preserved by RBAC synchronization.

Suspension changes portal access only. Restoration checks patient eligibility,
existing ownership evidence, module availability and consent. Both transitions
revoke sessions, and login challenges are bound to the session generation.
Neither operation changes the patient, appointments, or synthetic provenance.

Suspension, restoration and withdrawal require a reason, password
reauthentication and a five-minute, single-use, state-bound confirmation.
Successful changes are audited. Consent capture requires staff attestation of
documented patient consent. Withdrawal preserves the original row and capture
time. A replacement creates a new row.

New portal registrations capture the accepted portal consent as a separate
portal-link record. Withdrawing portal-link consent revokes sessions and blocks portal access until
replacement consent is recorded. Accounts with no portal-link history retain
their existing behavior. Treatment/data withdrawal is recorded for review and
does not automatically block portal access or necessary care. Replacement
consent never overrides suspension or ownership checks.

## B3N4B — Patient corrections

The patient UUID, UHID, original facility, status, merge history, appointments and
consents cannot be changed through correction. The existing patient PATCH accepts
an explicit change set and a reason. Category and address require
registration.write. Both names, sex and birth date additionally require
registration.correct_patient. Contact and identifier corrections require their
separate permissions. Contact correction requires facility-wide registration.write
and registration.correct_patient_contact. History requires registration.read and
registration.read_correction_history. Department-only general access fails closed pending an explicit access grant workflow.
Restricted and merged records remain unavailable.

Hospital administrators receive the four correction permissions in the default
catalog. They also need the existing registration permissions. Front office
receives no new sensitive grants. Customized role grants are preserved.

Sensitive corrections use an expiring, single-use preview bound to the actor,
scope, patient, proposed values, reason and current dependencies. Applying requires
the actor's password. History is versioned, encrypted and append-only through
application services. History responses mask identity, contact, identifier and
address values. Security audit events contain field names and version only.
Address changes retain prior rows. Identifier changes retire the old identifier
and enforce the existing normalized uniqueness constraint.

## B3N4C — Patient duplicate management

Duplicate suggestions support human review. Shared contact information alone never
establishes identity or blocks registration. Registration still checks normalized
name, birth date and sex within the facility group and globally unique active
identifiers. Retired merged identities remain part of the demographic check.

| Permission | Default role | Scope |
|---|---|---|
| `registration.review_duplicates` | Front office, Hospital administrator | Existing registration read scope |
| `registration.merge_patient` | Hospital administrator | Facility-wide explicit grant |
| `registration.read_merge_history` | Hospital administrator | Facility-wide explicit grant |
| `registration.reverse_patient_merge` | None | Reserved, no executable reversal |

System superusers also need an active staff profile and explicit role grants.
Run `python manage.py sync_rbac` after the approved deployment migration.
Customized roles retain their existing grants and require deliberate review.

A requester selects the source and canonical record, reviews the dependency
preview, supplies a reason and reauthenticates. A different authorized staff
member reviews the same state and reauthenticates to approve. Requests and
confirmations expire after five minutes. Changed patient or dependency state
requires a new request. Both actors' current grants are checked at execution.

Only active, unrestricted patients in the same facility can be merged. The
source cannot already be a merge survivor or have a portal account. Unresolved
bookings, holds and conflicting active identifiers block execution. The source
is marked merged and points to the canonical record. UUIDs, UHIDs, original
facility and all historical references remain unchanged. The canonical record
is not overwritten. Requests and merge decisions are append-only through the
application. No reversal endpoint exists. A future reversal requires separate
approval and a reliable review of post-merge activity and ownership.


## B3N5 integration audit

See the [B3N5 integration audit](phase-b3n5-integration-audit.md) for observed scope, lifecycle, confirmation, dependency and frontend limitations. The audit is historical. See the subsequent B3N5B and B3N5C sections for approved corrections.

## B3N5B scope and locking

Facility deactivation locks the facility before lifecycle actor validation.
Registration takes the facility group locks in primary-key order and checks
the selected facility again before creating records or allocating a UHID.
Portal account lifecycle actions require facility-wide permission even with a
selected department. Consent actions retain their separate scope and permission.

## B3N5C department access lifecycle

Requests expire after 24 hours at most. Grants expire within 30 days and are
never automatically renewed. Revocation closes pending requests for the same
patient and department. Approved renewal supersedes the old grant. Restriction,
merge and scope deactivation invalidate access without reopening it on restore.
History is retained. See patient-authorization.md.

## B3N6 confirmation interface

The shared lifecycle dialog keeps passwords in component state and clears them
on stale or expired review. Obtain a new preview before retrying. The client
timeout is a usability safeguard and server confirmation expiry remains
authoritative. Dependency blockers must be resolved through the approved workflow.

## B3N7 approved policy assessment

Manual permanent deletion is deferred for all current business models. The
hard-delete registry remains empty. No new permissions, endpoints, frontend
actions or migrations are approved. Existing lifecycle operations and approved
temporary-record cleanup remain unchanged. See the
[eligibility matrix and future requirements](hard-delete-eligibility.md).

## B3N8 operational provisioning

An active system superuser can be linked to a facility StaffProfile through
approved provisioning. Schedule and slot actions require the current explicit
lifecycle grant, active staff, enabled appointments and applicable scope.
Provisioning does not change dependency previews, confirmation, reauthentication,
audit history or privacy checks. Department access requires independent approval.
Manual permanent deletion and merge reversal remain deferred. See
[security](security.md) and [B3N8 readiness](phase-b3n8-local-readiness.md).

## C1I3C queue lifecycle integration

Unresolved walk-in tickets block schedule, facility and department deactivation, staff departure and patient merge. Security suspension remains available. See [queue lifecycle](phase-c1i3c-queue-lifecycle.md).
