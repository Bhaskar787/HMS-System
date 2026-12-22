# Model relationship reference

Generated from Django model metadata without querying the database.
Only concrete HMS models are listed. Django framework tables and implicit
many-to-many tables are omitted. See migrations for historical changes.

| Model | Primary key | Outgoing relations and deletion behavior |
|---|---|---|
| core.Department | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`facility` → core.Facility (PROTECT) |
| core.District | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`province` → core.Province (PROTECT) |
| core.Facility | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable) |
| core.FacilityModule | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`facility` → core.Facility (CASCADE)<br>`module` → core.Module (CASCADE) |
| core.LocalLevel | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`district` → core.District (PROTECT) |
| core.Module | `code` | None |
| core.NumberSeries | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable) |
| core.Province | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable) |
| core.SecurityAuditEvent | `id` | `actor` → identity.User (PROTECT, nullable)<br>`facility` → core.Facility (PROTECT, nullable) |
| identity.ModulePermission | `id` | `module` → core.Module (CASCADE) |
| identity.PractitionerProfile | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`staff` → identity.StaffProfile (CASCADE) |
| identity.RoleAssignment | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`user` → identity.User (CASCADE)<br>`group` → auth.Group (PROTECT)<br>`facility` → core.Facility (PROTECT)<br>`department` → core.Department (PROTECT, nullable)<br>`revoked_by` → identity.User (SET_NULL, nullable) |
| identity.RolePermission | `id` | `group` → auth.Group (CASCADE)<br>`permission` → identity.ModulePermission (CASCADE) |
| identity.RolePermissionChange | `id` | `group` → auth.Group (PROTECT)<br>`changed_by` → identity.User (PROTECT) |
| identity.RolePermissionCustomization | `id` | `group` → auth.Group (CASCADE)<br>`customized_by` → identity.User (PROTECT) |
| identity.StaffEmailDelivery | `id` | `user` → identity.User (PROTECT) |
| identity.StaffProfile | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`user` → identity.User (SET_NULL, nullable)<br>`facility` → core.Facility (PROTECT)<br>`department` → core.Department (PROTECT, nullable) |
| identity.User | `id` | None |
| patients.Consent | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`patient` → patients.Patient (CASCADE)<br>`captured_by` → identity.User (SET_NULL, nullable) |
| patients.Patient | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`registered_facility` → core.Facility (PROTECT)<br>`category` → patients.PatientCategory (PROTECT, nullable)<br>`merged_into` → patients.Patient (PROTECT, nullable) |
| patients.PatientAddress | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`patient` → patients.Patient (CASCADE)<br>`province` → core.Province (PROTECT, nullable)<br>`district` → core.District (PROTECT, nullable)<br>`local_level` → core.LocalLevel (PROTECT, nullable) |
| patients.PatientCategory | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable) |
| patients.PatientContact | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`patient` → patients.Patient (CASCADE) |
| patients.PatientIdentifier | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`patient` → patients.Patient (CASCADE) |
| patients.PatientLegacyIdMap | `legacy_id` | `patient` → patients.Patient (PROTECT) |
| patients.PatientMerge | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`survivor` → patients.Patient (PROTECT)<br>`merged_patient` → patients.Patient (PROTECT)<br>`requested_by` → identity.User (PROTECT)<br>`approved_by` → identity.User (PROTECT)<br>`unmerged_by` → identity.User (PROTECT, nullable) |
| patients.PatientRelationship | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`patient` → patients.Patient (CASCADE)<br>`related_patient` → patients.Patient (SET_NULL, nullable) |
| portal.AssistedVerification | `id` | `patient` → patients.Patient (PROTECT)<br>`facility` → core.Facility (PROTECT)<br>`staff` → identity.User (PROTECT) |
| portal.OTPAbuseBucket | `key` | None |
| portal.OTPChallenge | `id` | None |
| portal.PatientAccount | `id` | `created_by` → identity.User (SET_NULL, nullable)<br>`updated_by` → identity.User (SET_NULL, nullable)<br>`user` → identity.User (PROTECT)<br>`patient` → patients.Patient (PROTECT) |
| portal.SyntheticPortalProvenance | `id` | `account` → portal.PatientAccount (PROTECT) |
| scheduling.Appointment | `id` | `patient` → patients.Patient (PROTECT)<br>`slot` → scheduling.Slot (PROTECT)<br>`practitioner` → identity.PractitionerProfile (PROTECT)<br>`rescheduled_from` → scheduling.Appointment (PROTECT, nullable) |
| scheduling.BookingRequest | `id` | `actor` → identity.User (PROTECT)<br>`facility` → core.Facility (PROTECT)<br>`appointment` → scheduling.Appointment (PROTECT) |
| scheduling.DoctorSchedule | `id` | `facility` → core.Facility (PROTECT)<br>`department` → core.Department (PROTECT)<br>`practitioner` → identity.PractitionerProfile (PROTECT) |
| scheduling.Slot | `id` | `schedule` → scheduling.DoctorSchedule (PROTECT)<br>`facility` → core.Facility (PROTECT)<br>`department` → core.Department (PROTECT)<br>`practitioner` → identity.PractitionerProfile (PROTECT) |
