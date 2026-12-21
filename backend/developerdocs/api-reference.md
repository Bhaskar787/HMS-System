# API reference

Base path is `/api/v1/` unless specified. Protected endpoints require a valid access JWT unless the endpoint is login/password setup. Facility-scoped requests send `X-Facility-Code`; department narrowing is derived from the caller's effective assignment and, where supported, query filters. Module + permission requirements are enforced by backend views. Common responses: 400 validation, 401 unauthenticated/expired, 403 denied or invalid scope, 404 unavailable/invisible record, 409 business conflict. Exact schema is available at `/api/docs/` and `/api/schema/`.

## Identity and administration

| Method | Path | Purpose and access |
|---|---|---|
| POST | `/auth/login/` | Credentials -> access/refresh JWT; login throttle |
| POST | `/auth/refresh/` | Refresh/rotate JWT |
| POST | `/auth/logout/` | Blacklist refresh token |
| GET | `/auth/me/` | Current identity, facility and access context |
| POST | `/auth/password/setup/` | Set password from time-limited setup/reset token |
| POST | `/auth/password/change/` | Authenticated password change |
| GET | `/facilities/` | Facility listing; system superuser policy |
| POST | `/facilities/` | Create facility; system superuser policy |
| POST | `/departments/create/` | Create department; `admin.write` and facility scope |
| GET, POST | `/staff/accounts/` | List/create staff login; `admin.write` |
| PATCH | `/staff/accounts/{staff_code}/` | Update staff profile; `admin.write` |
| PATCH | `/staff/accounts/{staff_code}/status/` | Account active status; `admin.write` |
| POST | `/staff/accounts/{staff_code}/setup-link/` | Resend password setup link; `admin.write` |
| POST | `/staff/accounts/{staff_code}/password-reset-link/` | Create password reset link; `admin.write` |
| GET, POST | `/clinical-setup/practitioners/` | Practitioner registration/self setup; clinical setup authorization |
| GET, POST | `/clinical-setup/schedules/` | Weekly schedule setup; clinical setup authorization |
| GET | `/modules/` | Facility module list; `admin.read` |
| PATCH | `/modules/{code}/` | Toggle module; `admin.write` |
| GET | `/rbac/matrix/` | Matrix, `admin.read` |
| GET | `/rbac/check/?permission={code}` | Check current permission |
| GET | `/staff/`, `/departments/`, `/roles/`, `/permissions/` | Administrative selectors; `admin.read` |
| GET | `/role-assignments/` | List assignments; `admin.read` |
| POST | `/role-assignments/create/` | Assign a role; `admin.write` |
| DELETE | `/role-assignments/{id}/` | Soft revoke; `admin.write` (not hard-delete) |
| PUT | `/roles/{role_name}/permissions/` | Update global role grants; `admin.write`; audited |
| GET | `/role-permission-changes/` | Permission change history; `admin.read` |
| GET | `/security-events/` | Scoped security event list; `admin.read` |

## Patients

| Method | Path | Purpose and payload |
|---|---|---|
| GET | `/patients/` | Paginated Patient Directory; optional `search`, exact `uhid`, `gender` (`M/F/O/U`), `date_from`, `date_to`, `ordering`, `page`, `page_size`; requires `registration.read` and enabled module |
| POST | `/patients/` | Register patient; validated registration payload; returns patient including UUID `id` and UHID |
| GET | `/patients/registration-options/` | Categories and Nepal administrative geography options; registration read |
| GET | `/patients/search/?q=...&page=1&page_size=20` | Backward-compatible search by supported exact UHID, phone or name; paginated minimal result |
| GET | `/patients/{patient_uuid}/` | Visible patient details; facility-scoped |
| PATCH | `/patients/{patient_uuid}/` | Update permitted profile fields; registration write |

Directory query example: `/api/v1/patients/?search=Bhaskar&gender=M&date_from=2026-12-01&date_to=2026-12-17&page=1&page_size=20`. `ordering` accepts `name`, `-name`, `uhid`, `-uhid`, `registration_date`, `-registration_date`, `date_of_birth`, or `-date_of_birth`. Invalid filters, dates, ordering, UHID, or page sizes above 100 return 400. `q` is accepted as a compatibility alias for `search` on the collection, but both together are rejected.

Responses include `count`, `next`, `previous`, `page`, `page_size`, `results`. Directory results include UUID `id`, UHID, name, sex, DOB, status, registration timestamp, and a masked primary phone (`••••` plus final four digits). They do not include raw contact details, document values, consent, relationships or clinical data. Restricted and merged patients remain excluded. Registration-date filters use the model's `created_at` timestamp in the configured Asia/Kathmandu timezone.

Example (synthetic):

```json
{
  "count": 1,
  "next": null,
  "previous": null,
  "page": 1,
  "page_size": 20,
  "results": [
    {
      "id": "7abf82a0-34d4-4d6f-9b27-2ad39c6311a2",
      "uhid": "A01-0012345-6",
      "name": "Example Patient",
      "name_local": "",
      "sex": "F",
      "dob": "1990-01-01",
      "status": "active",
      "registered_at": "2026-12-17T10:30:00+05:45",
      "primary_contact": "•••• 0011"
    }
  ]
}
```

Authorization requires an authenticated user, `registration.read`, an enabled registration module, and valid facility context. The queryset filters by `registered_facility`, excludes restricted/merged records, and never trusts a facility query parameter. Department assignments constrain the permission check when a department scope is selected. Since the current patient model has no department FK, directory rows are shared at facility scope rather than divided into department-owned patient lists; invalid/cross-facility department context is denied.

## Scheduling

All scheduling paths are under `/api/v1/scheduling/`; `appointments` module must be enabled.

| Method | Path | Purpose, input and access |
|---|---|---|
| GET | `/departments/` | Departments with eligible scheduled practitioners; appointments.read |
| GET | `/practitioners/?department_code=...&q=...` | Active registered, scheduled practitioners; appointments.read |
| GET | `/slots/free/?practitioner_id={id}&date=YYYY-MM-DD` | Free slots; appointments.read |
| GET | `/appointments/?date=...&patient_id={uuid}&practitioner_id=...&status=...` | Scoped appointment list; appointments.read |
| POST | `/appointments/` | Book `{patient_id, slot_id, channel}`; appointments.write |
| GET | `/appointments/{id}/` | View one scoped appointment; appointments.read |
| POST | `/appointments/{id}/confirm/` | Confirm held appointment; appointments.write |
| POST | `/appointments/{id}/cancel/` | Cancel with `{reason}`; appointments.write |
| POST | `/appointments/{id}/reschedule/` | Reschedule with `{slot_id}`; appointments.write |
| POST | `/appointments/{id}/check-in/` | Check in; appointments.write |
| POST | `/appointments/{id}/no-show/` | Mark missed appointment after rule threshold; appointments.write |
| POST | `/appointments/{id}/start-consultation/` | Doctor starts consultation; `emr.write`, own practitioner scope |
| POST | `/appointments/{id}/complete/` | Finish consultation; `emr.write`, own practitioner scope |

Business-rule booking failures return 409 with `detail`. See [workflows](workflows.md) for lifecycle and concurrency behavior.

## Operational endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health/` | Health check |
| GET | `/api/schema/` | OpenAPI schema |
| GET | `/api/docs/` | Swagger UI |
| Django admin | `/admin/` | Restricted operational/admin UI; see [security](security.md) |
