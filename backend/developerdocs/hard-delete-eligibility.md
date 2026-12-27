# Permanent deletion eligibility

## B3N7 approved assessment

Manual permanent deletion is deferred for every current business model. The
hard-delete registry remains empty. No hard-delete permission, default grant,
endpoint, button or schema change is approved. Deactivation, suspension,
revocation, cancellation and restoration retain their existing meanings.

A missing current foreign key is not proof of no historical use. The following
assessment is based on source and schema inspection. No live records were
classified or inspected.

| Model | Current lifecycle | Retention and dependency considerations | Manual deletion |
| --- | --- | --- | --- |
| Facility | Deactivate / restore | Staff, departments, patients, configuration and audit | No |
| Department | Deactivate / restore | Staff, roles, schedules, slots, access requests and grants | Deferred |
| Province | Correct reference | Districts and historical addresses | No |
| District | Correct reference | Local levels and addresses | No |
| LocalLevel | Correct reference | Addresses | No |
| NumberSeries | Preserve counter | Identifier allocation and non-reuse | No |
| Module | Catalog synchronization | Facility flags, permissions and historical configuration | No |
| FacilityModule | Enable / disable | Facility configuration and history | No |
| SecurityAuditEvent | Append only | Independent security evidence | No |
| LifecycleConfirmation | Expire / consume | Authorization evidence and replay protection | No |
| User | Suspend / restore | Staff, portal, audit attribution and identity | No |
| StaffProfile | Suspend / depart | Employment, assignments and practitioner links | No |
| PractitionerProfile | Preserve | Schedules, appointments and registration history | No |
| RoleAssignment | Revoke | Authorization history and attribution | No |
| ModulePermission | Catalog synchronization | Role grants and customized permissions | No |
| RolePermission | Controlled grant / revoke | Effective grants and permission-change history | No manual deletion |
| RolePermissionChange | Append only | Security history | No |
| RolePermissionCustomization | Preserve | Customized grant provenance | No |
| StaffEmailDelivery | Retain | Onboarding delivery evidence | No |
| PatientCategory | Deactivate | Patient references, correction history and seeded codes | Deferred |
| Patient | Correct / merge | UUID, UHID, identity, clinical and booking references | No |
| PatientLegacyIdMap | Preserve | Legacy identity crosswalk | No |
| PatientIdentifier | Retire / correct | Identifier history and ownership | No |
| PatientContact | Correct / retire | Contact and ownership history | No |
| PatientAddress | Correct / retire | Address history | No |
| PatientRelationship | Preserve | Linked identities and relationship history | No |
| Consent | Withdraw / replace | Original consent evidence | No |
| PatientCorrectionHistory | Append only | Encrypted correction evidence | No |
| PatientMergeRequest | Decide / expire | Independent approval evidence | No |
| PatientMerge | Preserve | Original identities and merge decisions | No |
| PatientDepartmentAccessRequest | Decide / expire | Access decisions and patient history | No |
| PatientDepartmentAccessGrant | Revoke / expire | Access history and request references | No |
| DoctorSchedule | Deactivate / restore | Generated slots and previously offered availability | Deferred |
| Slot | Block / unblock | Booking history, manual blocks and regeneration | Deferred |
| Appointment | Cancel / reschedule / complete | Clinical and booking history | No |
| BookingRequest | Expiry-based job cleanup | Temporary idempotency window; appointment retained | Job only |
| PatientAccount | Suspend / restore | Ownership and patient identity | No |
| SyntheticPortalProvenance | Preserve | Development ownership boundary | No |
| AssistedVerification | Expire / consume | Identity verification evidence | No |
| OTPChallenge | Expiry-based job cleanup | Temporary challenge retention | Job only |
| OTPAbuseBucket | Retain | Abuse controls | No |

## Future approval requirements

A candidate needs reliable, durable evidence that it was never operationally
used, including historical references, audits and previous assignments. A
missing reference or missing audit event cannot establish this. Exclude seeded
reference records. Unknown provenance blocks deletion. Existing records must
not be backfilled as unused without independent evidence.

- Categories need evidence of never being assigned, including before later
  corrections. Departments need evidence of no historical staff, grants,
  scheduling or patient access. Schedules need evidence they were never
  published or used. Slots may be regenerated and may carry manual blocks.
- Obtain separate approval for each model, permission code, default grants,
  scope and any independent approval requirement. No default grants exist.
- Preview identity, scope, dependencies, historical use, blockers, deletion
  scope and audit consequences without disclosing unauthorized records.
- Require current model-specific authorization, a reason, record-specific
  typed confirmation and throttled password reauthentication. Bind a short-lived
  single-use server confirmation to actor, scope, resource and dependency state.
- Revalidate authorization, history and dependencies inside the transaction.
  Coordinate locks with every writer, reject stale or replayed requests and
  test concurrent dependency creation. Keep an independent audit event with a
  durable resource reference, actor, scope, outcome, timestamp and safe reason.
- Review foreign-key effects and audit retention before enabling any policy.
  Preserve protected relationships and prevent cascading deletion of history.
  Add schema only if independently justified and approved.

The existing shared hard-delete helper uses the literal DELETE and requires
endpoint-level reauthentication throttling. Both controls need review before
any executable policy is approved. Existing automated cleanup of expired OTP
challenges and booking keys remains governed by its retention settings.
