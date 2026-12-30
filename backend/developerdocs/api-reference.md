# API guide

## Contract and access

The [operation index](reference/api-operations.md) lists registered API methods,
access summaries, response codes and schema names. The [OpenAPI JSON](reference/openapi.json)
contains request, response and parameter definitions. The live Swagger UI is
at /api/docs/ and the schema is at /api/schema/. Django Admin is separate.

Use a staff access JWT for staff endpoints and a patient access JWT for the
patient namespace. Public login, setup and OTP requests do not require a bearer
token. Refresh and logout require the appropriate refresh credential. Staff
requests use X-Facility-Code when selecting an authorized facility. Optional
X-Department-Code narrows scope where supported. Portal facility selection
is fixed by the server. A module switch and effective permission may both be
required. See [security](security.md) and [portal authorization](portal-authorization.md).

## Examples

The following are synthetic request shapes. Replace placeholders privately.
Never paste tokens or passwords into shared logs or issue trackers.

```json
{"username":"example_staff","password":"<password>"}
```

```json
{"name":"Synthetic Patient","sex":"F","dob":"1990-01-01","phone":"9800000001","consent":true}
```

The second example is a portal registration challenge request. It returns a
challenge ID and expiry, not the OTP. Verify through /api/v1/portal/otp/verify/
with purpose, challenge_id and the code received through the approved channel.

```json
{"purpose":"register","challenge_id":"<challenge-uuid>","code":"<received-code>"}
```

Staff booking uses patient_id, slot_id and channel. Patient booking supplies
only slot_id. Send an optional Idempotency-Key for a retry of the same booking.
The server resolves patient ownership from the authenticated account.

```json
{"patient_id":"<patient-uuid>","slot_id":123,"channel":"counter"}
```

## Responses

Typical responses include 200 for reads, 201 for creation, 202 for an OTP
challenge and 204 for some mutations. Validation returns 400, authentication
failure 401, authorization denial 403, invisible or missing resources 404,
business conflicts 409, throttling 429 and unavailable integrations 503.
Inspect the actual endpoint schema and error body. Paginated directories return
count, next, previous and results. Some directory responses also include page
and page_size. Appointment pagination defaults to 20, with a maximum of 100.

## Staff onboarding

Create an authorized staff account with confirmed email and role context.
The login endpoint exchanges the one-time invitation code for a setup
authorization. POST the token, password and optional sign_in flag to
/api/v1/auth/password/setup/. When sign_in is true, the response contains a
staff session and facility. Without it the successful response is 204.
Password reset uses an authorized email link. Session revocation is available
through the staff account revoke-sessions action. See
[staff onboarding](staff-onboarding-email.md).

## Contract limitations

OpenAPI describes shapes, not every runtime authorization or business rule.
The operation index is a source-informed summary. Review view permissions and
service checks for exact behavior. Do not treat a documented action as permission
to invoke it. Production payment confirmation is unavailable without an approved
payment-evidence integration.

## B3N2 lifecycle actions

| Endpoint | Actions |
|---|---|
| /api/v1/facilities/{id}/lifecycle/{action}/ | deactivate, restore |
| /api/v1/departments/{id}/lifecycle/{action}/ | deactivate, restore |
| /api/v1/staff/accounts/{staff_code}/lifecycle/{action}/ | suspend, reactivate, depart |

GET returns dependencies, blockers and a nullable confirmation. POST requires
confirmation, reason and confirmed, plus password for facility actions and
departure. A stale or consumed confirmation returns 409. The legacy staff status
PATCH also requires the lifecycle confirmation fields. Department listing accepts
include_inactive=true for facility-wide administrators.

## B3N3 schedule lifecycle

| Endpoint | Methods and actions |
|---|---|
| `/api/v1/scheduling/schedules/{id}/lifecycle/{action}/` | GET preview, POST deactivate or restore |
| `/api/v1/scheduling/slots/{id}/lifecycle/{action}/` | GET preview, POST block or unblock |
| `/api/v1/scheduling/schedules/{id}/slots/` | GET paginated managed slots |

Preview returns dependencies, blockers and a nullable confirmation. POST requires
confirmation, reason and confirmed set to true. Approved reason codes are
operational_change, security_concern, administrative_correction and
availability_change. A changed, expired or consumed confirmation returns 409.
Schedule and managed slot responses include lifecycle_actions for the current
actor. The service independently authorizes every request. The clinical setup
POST cannot restore inactive schedules.

## Portal lifecycle administration

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/v1/portal/patients/{patient_id}/account-status/` | Scoped portal status |
| GET, POST | `/api/v1/portal/accounts/{pk}/lifecycle/{action}/` | Preview and confirm suspend or restore |
| GET, POST | `/api/v1/portal/patients/{patient_id}/consents/` | History and attested capture |
| GET, POST | `/api/v1/portal/consents/{pk}/withdraw/` | Preview and confirm withdrawal |

Confirmation requires `confirmation`, `reason`, `confirmed` and `password`.
Consent capture requires `kind` and `attested`. Responses are not cacheable.

## Patient correction API

- PATCH /api/v1/patients/{uuid}/ accepts `changes`, `reason` and, for sensitive changes, `confirmation` and `password`.
- POST /api/v1/patients/{uuid}/correction-preview/ accepts `changes` and `reason` and returns a five-minute confirmation, reviewed values and consequences.
- GET /api/v1/patients/{uuid}/corrections/ returns authorized, masked correction history.

Submit address, contact and identifier changes separately. Contact takes a current
contact ID and replacement value. Identifier takes kind, issuer, value and an
optional existing ID. A conflict requires a fresh review.

## Patient duplicate management

All routes require authenticated staff, the registration module and explicit
scoped permissions. Responses are private and not cacheable.

- `GET /api/v1/patients/{id}/duplicates/` returns possible matches.
- `POST /api/v1/patients/{id}/merge-preview/` accepts `canonical_id` and
  `reason` and returns conflicts, dependencies and a short-lived confirmation.
- `POST /api/v1/patients/{id}/merge-requests/` accepts the same fields,
  `confirmation` and `password`.
- `GET /api/v1/patients/merge-requests/` lists pending requests by other staff.
- `POST /api/v1/patients/merge-requests/{id}/preview/` reviews a request.
- `POST /api/v1/patients/merge-requests/{id}/approve/` accepts
  `confirmation` and `password`.
- `GET /api/v1/patients/{id}/merge-history/` returns authorized decisions
- `GET /api/v1/patients/merge-history/lookup/?uhid={original_uhid}` resolves a merged UHID to its canonical record for facility-wide merge-history readers. Restricted and cross-facility records remain unavailable.
  for either identity, including canonical navigation identifiers.

A stale or expired confirmation returns 409. No reversal route is available.

## Patient department access

Under /api/v1/patient-access/ use GET departments/, requests/ and grants/.
POST requests/preview/ then requests/create/ with the same patient, department,
purpose and expires_at plus confirmation, password and confirmed. POST
requests/{id}/preview/ then requests/{id}/decide/ with action, reason and
confirmation fields. POST grants/{id}/preview/ then grants/{id}/revoke/ with
reason and confirmation fields. Request and grant lists are paginated.
Responses are private and non-cacheable. See patient-authorization.md for scope.

## B3N8 authorization context

Send `X-Facility-Code` for the selected facility. Facility-wide slot requests
omit `X-Department-Code` only when the actor has facility-wide lifecycle
authority. Department-specific requests retain the department context.
The server reauthorizes preview and mutation. The managed slots response
contains `lifecycle_actions` for presentation.

Department access uses the three GET routes under
`/api/v1/patient-access/`. HTTP 403 means the current context is unauthorized.
An empty successful list is distinct from a denial or service failure. Refresh
the session after a role assignment. Role creation uses
`POST /api/v1/role-assignments/create/` with staff code, role, optional
department and validity dates. It requires an existing active staff profile.


## B3N9 RBAC workspace API

GET /api/v1/rbac/workspace/history/ returns global role changes for system
administrators with admin.read. GET /api/v1/rbac/workspace/security-events/
returns events for the authorized facility with facility-wide admin.read.
Use X-Facility-Code for facility context. Both return results, next and
previous. Pass the opaque cursor with the same filters and scope to navigate.
Cursors expire after one hour and bind to the user, scope and filters.
New events after the first page are excluded from that traversal.

Both accept page_size (25, 50, 100), sort (newest, oldest), actor (exact
username), module and date_from/date_to (Nepal calendar dates). A single date
bound implies a 366 day window. A pair may span at most 366 days.
History also accepts role, permission and change_type (added, removed, both).
History searches by permission, module or change type default to the last
366 days when no dates are supplied. Specify dates to search earlier history.
Events also accept action, resource_type and result (success, failure).
Unsupported, repeated or invalid parameters return HTTP 400. The existing
role-permission-changes and security-events endpoints retain their response
shapes. The legacy event endpoint now blanks resource IDs outside its
allowlist of administrative resource types.

### Visit conflicts

Booking, rescheduling and walk-in issuance return HTTP 409 for a conflicting
active visit or unavailable slot. A live hold occupies the same patient,
practitioner and Kathmandu day. Refresh availability before a new attempt.
Reuse the same Idempotency-Key for an uncertain booking retry with the same
payload. See [visit integrity](phase-c1i3b-visit-integrity.md).

## C1I3C queue lifecycle integration

Queue lifecycle dependencies are included in existing lifecycle preview responses. Doctor queue mutations revalidate current scoped authorization. See [C1I3C](phase-c1i3c-queue-lifecycle.md).

## C1I3D discovery and scope

Historical appointment filters, booking availability and walk-in discovery use separate authorized data sources. See [scope alignment](phase-c1i3d-scope-alignment.md) for permissions and endpoint details.

## C1I3D scope alignment

C1I3D provides GET /api/v1/queue/walk-in/tickets/filter-options/ for authorized historical ticket choices and GET /api/v1/clinical-setup/departments/ for clinical setup choices. Both require the applicable staff authorization.


## C1I3E queue dashboard

GET /api/v1/queue/dashboard-summary/ accepts an optional ISO date and existing facility/department context. It returns scoped counts and department/practitioner summaries. See [C1I3E](phase-c1i3e-queue-dashboard-alignment.md).


## C1I4A public queue

Public queue status and board endpoints are documented in [C1I4A](phase-c1i4a-public-queue-integration.md).


## C1I4B queue audit

Queue and board mutation routes emit the actions listed in [C1I4B](phase-c1i4b-transactional-audit.md). Filter the existing security-events workspace by module, action or resource type.


## Queue integration reference

The handover lists staff and public endpoints, request examples, errors and scope. See [C1I6 queue handover](phase-c1i6-queue-handover.md).


## C4A2 laboratory catalogue

The `/api/v1/laboratory/catalogue/` namespace provides bounded catalogue
queries, readiness inspection, master-data configuration, draft revision,
publication and retirement. Staff JWT and explicit catalogue grants are
required. Use `X-Facility-Code` for facility context, and use
`X-Department-Code` only to narrow published definition reads. Draft edits
replace the nested snapshot in one command. Mutations of existing rows require
`expected_revision`. A stale revision or conflicting lifecycle decision returns
409. See the [catalogue contract](phase-c4a2-laboratory-catalogue.md) and
[OpenAPI](reference/openapi.json) for typed requests and responses.


## C4A3A laboratory order routes

The synthetic-only `/api/v1/laboratory/orders/` routes provide submission,
scoped list/detail, cancellation request and independent early cancellation.
Use `X-Department-Code` and staff JWT for all requests and
`Idempotency-Key` for POST commands. Submit explicit catalogue version UUIDs
and use the current revision for cancellation. See the
[order contract](phase-c4a3a-laboratory-orders.md) and [OpenAPI](reference/openapi.json).

## C4A3B laboratory collection API

The collection queue lists exact pinned requirement slots. Staff with scoped laboratory.collect can collect using an order revision and idempotency key, perform protected POST barcode lookup, and issue or reprint labels. See [C4A3B routes and request rules](phase-c4a3b-specimen-collection.md) and [OpenAPI](reference/openapi.json).


## C4A3C specimen disposition

Receiving uses scoped laboratory.specimen_disposition, an explicit performing department and private responses. Use an expected specimen revision and Idempotency-Key for disposition. Barcode lookup accepts scope=receiving in the body. See [C4A3C](phase-c4a3c-specimen-disposition.md).

## C4A4A laboratory bench API

Synthetic bench routes add a paginated worklist, item detail, scoped result history, claim, reassign, start, edit and submit. Work assignment and result entry use distinct expected revisions. Clients send numeric observations as plain decimal strings with the pinned unit when required. See the phase guide for filters, response shapes and conflict handling.

[C4A4A result entry](phase-c4a4a-laboratory-result-entry.md)

## C4A4B result verification and authorization

The synthetic review worklist, exact result detail and decision history provide scoped response fields for future Carepoint review screens. Mutations use expected edit and review versions. Authorization uses an explicit state-bound confirmation. Verify, return and authorize also use idempotency keys.

[C4A4B laboratory result authorization](phase-c4a4b-laboratory-result-authorization.md)

## C4A4C critical notification API

The laboratory worklist and recipient inbox provide scoped list, detail and history. Synthetic communication and acknowledgment use exact revisions, sequence checks and idempotency keys. A scoped assessment command covers sealed C4A4B imports.

[C4A4C critical result communication](phase-c4a4c-critical-result-communication.md)

## C4A5A internal laboratory report API

Scoped list, readiness, version, generation and PDF routes support the future Carepoint report workspace. Preparation and retry require expected versions and idempotency keys. Download checks current eligibility and verifies bytes.

[C4A5A report foundation](phase-c4a5a-laboratory-report-foundation.md)

## C4A5B staff report lifecycle

The staff API exposes state, safe blockers and protected paginated decision history. Issue, clearance, amendment and withdrawal use the exact version, expected lifecycle sequence and idempotency key. Withdrawal uses a separate confirmation preview.

[C4A5B report lifecycle](phase-c4a5b-report-lifecycle.md)

## Patient portal laboratory reports

The patient JWT from portal OTP is required for GET `/api/v1/portal/lab-reports/`, `/api/v1/portal/lab-reports/{version_id}/` and `/api/v1/portal/lab-reports/{version_id}/pdf/`. C4A5C allows these operations only in controlled synthetic testing. The session supplies the patient and the configured portal supplies the facility.

The list accepts `q` (report number or accession), `category`, inclusive `issued_from` and `issued_through` dates, and `page`. Pages contain up to ten reports and an authorized category facet. Detail returns the exact version's structured results. The PDF operation returns authenticated `application/pdf` bytes for preview and download. An unavailable or unknown version, including one with a failed artifact integrity check, uses the same 404 response. See the [phase contract](phase-c4a5c-patient-portal-reports.md).

## Laboratory staff frontend integration

The staff workspace uses the existing laboratory endpoints and standard paginated response. Staff operations use the authorization context returned by auth/me and the current facility and department headers. Server-advertised review, critical and publication actions govern sensitive controls. Reuse the original strict OpenAPI schemas for draft configuration and clinical commands.

## Synthetic analyzer intake

The staff device and profile endpoints are under `/api/v1/laboratory/instruments/`. The dedicated machine endpoint is `POST /api/v1/laboratory/device/inbox/`. It accepts the synthetic v1 JSON envelope and returns an opaque transport receipt. A stored quarantine is a durable transport outcome. Conflicting bytes for the same external identifier return 409. The [C4A6A contract](phase-c4a6a-analyzer-foundation.md) lists the request limits and response codes.

## Scoped analyzer review and import

Staff review uses /api/v1/laboratory/analyzers/inbox/. Validation records a separate immutable attempt. Import requires the latest attempt and exact working result revisions. See the [C4A6B API contracts](phase-c4a6b-analyzer-result-import.md).

## Encounter laboratory integration

The optional `encounter_id` on laboratory order submission links a synthetic
order to an authorized active encounter. The clinical report list and private PDF
routes are documented in [C4A7C](phase-c4a7c-emr-lis-integration.md).


## C4A7D encounter laboratory endpoints

The order API accepts an optional encounter_id. The authorized encounter catalogue, report list and private PDF endpoints are documented in [C4A7C](phase-c4a7c-emr-lis-integration.md). A selected clinical department is required.
