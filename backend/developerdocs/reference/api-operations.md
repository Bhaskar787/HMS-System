# API operation index

Generated from [OpenAPI](openapi.json). Paths below are absolute.
The contract supplies field types and response schemas. Authorization summaries
are a guide to the backend checks, which also enforce active assignments,
module switches and scope. See [security](../security.md) and [portal authorization](../portal-authorization.md).

| Method | Path | Access | Responses |
|---|---|---|---|
| GET | `/api/schema/` | Schema endpoint | 200 |
| POST | `/api/v1/auth/login/` | Public, credential validation and throttling | 200 |
| POST | `/api/v1/auth/logout/` | Valid refresh credential; audience and session checks | 200 |
| GET | `/api/v1/auth/me/` | Staff JWT; password-change restrictions apply | 200 |
| POST | `/api/v1/auth/password/change/` | Staff JWT; password-change restrictions apply | 204 |
| POST | `/api/v1/auth/password/setup/` | Public, credential validation and throttling | 200, 204 |
| POST | `/api/v1/auth/refresh/` | Valid refresh credential; audience and session checks | 200 |
| GET | `/api/v1/clinical-setup/my-sessions/` | Doctor ownership and appointments.read | 200 |
| GET | `/api/v1/clinical-setup/practitioners/` | admin.write or appointments.manage_own_setup with doctor ownership | 200 |
| POST | `/api/v1/clinical-setup/practitioners/` | admin.write or appointments.manage_own_setup with doctor ownership | 201 |
| GET | `/api/v1/clinical-setup/schedules/` | admin.write or appointments.manage_own_setup with doctor ownership | 200 |
| POST | `/api/v1/clinical-setup/schedules/` | admin.write or appointments.manage_own_setup with doctor ownership | 200, 201 |
| GET | `/api/v1/departments/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/departments/create/` | admin.write and applicable delegation or facility-wide checks | 201 |
| GET | `/api/v1/facilities/` | System superuser | 200 |
| POST | `/api/v1/facilities/` | System superuser | 201 |
| GET | `/api/v1/health/` | Public | 200 |
| GET | `/api/v1/modules/` | admin.read; additional scope and superuser checks where applicable | 200 |
| PATCH | `/api/v1/modules/{code}/` | admin.write and applicable delegation or facility-wide checks | 200 |
| GET | `/api/v1/patients/` | registration.read | 200 |
| POST | `/api/v1/patients/` | registration.write | 201 |
| GET | `/api/v1/patients/registration-options/` | registration.read | 200 |
| GET | `/api/v1/patients/search/` | registration.read | 200 |
| GET | `/api/v1/patients/{patient_id}/` | registration.read | 200 |
| PATCH | `/api/v1/patients/{patient_id}/` | registration.write | 200 |
| GET | `/api/v1/permissions/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/portal/appointments/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/appointments/` | Patient JWT, verified ownership, configured facility and portal module | 201 |
| GET | `/api/v1/portal/appointments/{appointment_id}/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/appointments/{appointment_id}/cancel/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/appointments/{appointment_id}/pay/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| GET | `/api/v1/portal/capabilities/` | Public or challenge holder; facility, module and OTP checks | 200 |
| GET | `/api/v1/portal/doctors/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/link/` | Public or challenge holder; facility, module and OTP checks | 202 |
| POST | `/api/v1/portal/login/` | Public or challenge holder; facility, module and OTP checks | 202 |
| GET | `/api/v1/portal/me/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/otp/verify/` | Public or challenge holder; facility, module and OTP checks | 200 |
| POST | `/api/v1/portal/recovery/{patient_id}/` | Staff JWT, registration.write and portal.recover_account, facility-wide | 201 |
| POST | `/api/v1/portal/register/` | Public or challenge holder; facility, module and OTP checks | 202 |
| GET | `/api/v1/portal/slots/free/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| GET | `/api/v1/rbac/check/` | Staff JWT; own effective access | 200 |
| GET | `/api/v1/rbac/matrix/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/role-assignments/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/role-assignments/create/` | admin.write and applicable delegation or facility-wide checks | 200 |
| DELETE | `/api/v1/role-assignments/{assignment_id}/` | admin.write and applicable delegation or facility-wide checks | 204 |
| GET | `/api/v1/role-permission-changes/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/roles/` | admin.read; additional scope and superuser checks where applicable | 200 |
| PUT | `/api/v1/roles/{role_name}/permissions/` | System superuser; global role definition | 200 |
| GET | `/api/v1/scheduling/appointments/` | appointments.read | 200 |
| POST | `/api/v1/scheduling/appointments/` | appointments.write | 201 |
| GET | `/api/v1/scheduling/appointments/{id}/` | appointments.read | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/cancel/` | appointments.write | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/check-in/` | appointments.write | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/complete/` | emr.write and own practitioner | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/confirm/` | appointments.write | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/no-show/` | appointments.write | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/reschedule/` | appointments.write | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/start-consultation/` | emr.write and own practitioner | 200 |
| GET | `/api/v1/scheduling/departments/` | appointments.read | 200 |
| GET | `/api/v1/scheduling/practitioners/` | appointments.read | 200 |
| GET | `/api/v1/scheduling/slots/free-range/` | appointments.read | 200 |
| GET | `/api/v1/scheduling/slots/free/` | appointments.read | 200 |
| GET | `/api/v1/security-events/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/staff/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/staff/accounts/` | admin.write and delegated staff scope | 200 |
| POST | `/api/v1/staff/accounts/` | admin.write and delegated staff scope | 201 |
| PATCH | `/api/v1/staff/accounts/{staff_code}/` | admin.write and delegated staff scope | 200 |
| POST | `/api/v1/staff/accounts/{staff_code}/password-reset-link/` | admin.write and delegated staff scope | 200 |
| POST | `/api/v1/staff/accounts/{staff_code}/revoke-sessions/` | admin.write and delegated staff scope | 204 |
| POST | `/api/v1/staff/accounts/{staff_code}/setup-link/` | admin.write and delegated staff scope | 200 |
| PATCH | `/api/v1/staff/accounts/{staff_code}/status/` | admin.write and delegated staff scope | 200 |

## Response and request schemas

### GET `/api/schema/`

Parameters: `format` (query), `lang` (query).

- 200: `inline / empty`

### POST `/api/v1/auth/login/`

Request schema: `StaffStatusToken`.

- 200: `StaffStatusToken`

### POST `/api/v1/auth/logout/`

Request schema: `SessionLogout`.

- 200: `SessionLogout`

### GET `/api/v1/auth/me/`

- 200: `Me`

### POST `/api/v1/auth/password/change/`

Request schema: `PasswordChange`.

- 204: `inline / empty`

### POST `/api/v1/auth/password/setup/`

Request schema: `PasswordSetup`.

- 200: `PasswordSetupSession`
- 204: `inline / empty`

### POST `/api/v1/auth/refresh/`

Request schema: `SessionRefresh`.

- 200: `SessionRefresh`

### GET `/api/v1/clinical-setup/my-sessions/`

- 200: `inline / empty`

### GET `/api/v1/clinical-setup/practitioners/`

- 200: `inline / empty`

### POST `/api/v1/clinical-setup/practitioners/`

Request schema: `PractitionerSetup`.

- 201: `PractitionerReadiness`

### GET `/api/v1/clinical-setup/schedules/`

- 200: `inline / empty`

### POST `/api/v1/clinical-setup/schedules/`

Request schema: `ScheduleSetup`.

- 200: `ClinicalScheduleSaved`
- 201: `ClinicalScheduleSaved`

### GET `/api/v1/departments/`

- 200: `inline / empty`

### POST `/api/v1/departments/create/`

Request schema: `DepartmentCreate`.

- 201: `CategoryOption`

### GET `/api/v1/facilities/`

- 200: `inline / empty`

### POST `/api/v1/facilities/`

Request schema: `Facility`.

- 201: `Facility`

### GET `/api/v1/health/`

- 200: `HealthResponse`

### GET `/api/v1/modules/`

- 200: `inline / empty`

### PATCH `/api/v1/modules/{code}/`

Request schema: `PatchedToggleModule`.

Parameters: `code` (path, required).

- 200: `FacilityModule`

### GET `/api/v1/patients/`

Parameters: `date_from` (query), `date_to` (query), `gender` (query), `ordering` (query), `page` (query), `page_size` (query), `q` (query), `search` (query), `uhid` (query).

- 200: `PatientDirectoryPageResponse`

### POST `/api/v1/patients/`

Request schema: `PatientRegistration`.

- 201: `PatientOutput`

### GET `/api/v1/patients/registration-options/`

- 200: `RegistrationOptions`

### GET `/api/v1/patients/search/`

Parameters: `page` (query), `page_size` (query), `q` (query, required).

- 200: `PatientSearchPageResponse`

### GET `/api/v1/patients/{patient_id}/`

Parameters: `patient_id` (path, required).

- 200: `PatientOutput`

### PATCH `/api/v1/patients/{patient_id}/`

Request schema: `PatchedPatientUpdate`.

Parameters: `patient_id` (path, required).

- 200: `PatientOutput`

### GET `/api/v1/permissions/`

- 200: `inline / empty`

### GET `/api/v1/portal/appointments/`

- 200: `PortalAppointmentPage`

### POST `/api/v1/portal/appointments/`

Request schema: `PortalBook`.

Parameters: `Idempotency-Key` (header).

- 201: `PortalAppointment`

### GET `/api/v1/portal/appointments/{appointment_id}/`

Parameters: `appointment_id` (path, required).

- 200: `PortalAppointment`

### POST `/api/v1/portal/appointments/{appointment_id}/cancel/`

Request schema: `PortalCancel`.

Parameters: `appointment_id` (path, required).

- 200: `PortalAppointment`

### POST `/api/v1/portal/appointments/{appointment_id}/pay/`

Parameters: `appointment_id` (path, required).

- 200: `PortalPaid`

### GET `/api/v1/portal/capabilities/`

- 200: `PortalCapabilities`

### GET `/api/v1/portal/doctors/`

- 200: `inline / empty`

### POST `/api/v1/portal/link/`

Request schema: `LinkInput`.

- 202: `ChallengeOutput`

### POST `/api/v1/portal/login/`

Request schema: `MobileInput`.

- 202: `ChallengeOutput`

### GET `/api/v1/portal/me/`

- 200: `PatientMe`

### POST `/api/v1/portal/otp/verify/`

Request schema: `VerifyInput`.

- 200: `PatientTokens`

### POST `/api/v1/portal/recovery/{patient_id}/`

Request schema: `RecoveryInput`.

Parameters: `patient_id` (path, required).

- 201: `RecoveryOutput`

### POST `/api/v1/portal/register/`

Request schema: `RegistrationInput`.

- 202: `ChallengeOutput`

### GET `/api/v1/portal/slots/free/`

Parameters: `date_from` (query, required), `days` (query), `practitioner_id` (query, required).

- 200: `inline / empty`

### GET `/api/v1/rbac/check/`

Parameters: `department` (query), `facility` (query), `permission` (query, required).

- 200: `inline / empty`

### GET `/api/v1/rbac/matrix/`

- 200: `inline / empty`

### GET `/api/v1/role-assignments/`

- 200: `inline / empty`

### POST `/api/v1/role-assignments/create/`

Request schema: `AssignmentInput`.

- 200: `Assignment`

### DELETE `/api/v1/role-assignments/{assignment_id}/`

Parameters: `assignment_id` (path, required).

- 204: `inline / empty`

### GET `/api/v1/role-permission-changes/`

- 200: `inline / empty`

### GET `/api/v1/roles/`

- 200: `inline / empty`

### PUT `/api/v1/roles/{role_name}/permissions/`

Request schema: `PermissionSet`.

Parameters: `role_name` (path, required).

- 200: `RolePermissions`

### GET `/api/v1/scheduling/appointments/`

Parameters: `page` (query), `page_size` (query).

- 200: `PaginatedAppointmentList`

### POST `/api/v1/scheduling/appointments/`

Request schema: `Book`.

Parameters: `Idempotency-Key` (header).

- 201: `Appointment`

### GET `/api/v1/scheduling/appointments/{id}/`

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/cancel/`

Request schema: `Cancel`.

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/check-in/`

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/complete/`

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/confirm/`

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/no-show/`

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/reschedule/`

Request schema: `Reschedule`.

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/start-consultation/`

Parameters: `id` (path, required).

- 200: `Appointment`

### GET `/api/v1/scheduling/departments/`

- 200: `inline / empty`

### GET `/api/v1/scheduling/practitioners/`

Parameters: `department_code` (query), `q` (query).

- 200: `inline / empty`

### GET `/api/v1/scheduling/slots/free-range/`

Parameters: `date_from` (query, required), `days` (query), `practitioner_id` (query, required).

- 200: `inline / empty`

### GET `/api/v1/scheduling/slots/free/`

Parameters: `date` (query, required), `practitioner_id` (query, required).

- 200: `inline / empty`

### GET `/api/v1/security-events/`

- 200: `inline / empty`

### GET `/api/v1/staff/`

- 200: `inline / empty`

### GET `/api/v1/staff/accounts/`

- 200: `inline / empty`

### POST `/api/v1/staff/accounts/`

Request schema: `StaffAccountCreate`.

- 201: `StaffDelivery`

### PATCH `/api/v1/staff/accounts/{staff_code}/`

Request schema: `PatchedStaffProfileUpdate`.

Parameters: `staff_code` (path, required).

- 200: `StaffProfileResponse`

### POST `/api/v1/staff/accounts/{staff_code}/password-reset-link/`

Request schema: `EmailConfirmation`.

Parameters: `staff_code` (path, required).

- 200: `StaffDelivery`

### POST `/api/v1/staff/accounts/{staff_code}/revoke-sessions/`

Parameters: `staff_code` (path, required).

- 204: `inline / empty`

### POST `/api/v1/staff/accounts/{staff_code}/setup-link/`

Request schema: `EmailConfirmation`.

Parameters: `staff_code` (path, required).

- 200: `StaffDelivery`

### PATCH `/api/v1/staff/accounts/{staff_code}/status/`

Request schema: `PatchedAccountStatus`.

Parameters: `staff_code` (path, required).

- 200: `StaffStatus`
