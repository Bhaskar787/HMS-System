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
