# Patient portal mobile verification

Staff continue to use the existing password and SimpleJWT endpoints. Patients use mobile OTP only. Patient JWTs use the existing audience and session-version checks. A verified mobile, active user and account, active unrestricted patient, and unambiguous self contact are required on every protected request and refresh.

## Registration and sign-in

POST /api/v1/portal/register/ with name, sex, dob, phone and consent=true. A challenge is returned with challenge_id, expires_in and resend_after. No patient or account is created yet. POST /api/v1/portal/otp/verify/ with purpose=register, challenge_id and code. The existing patient registration service creates the UUID, UHID and versioned consent in the same transaction as the account. The user has an unusable password. Duplicate patients and conflicting numbers require hospital assistance.

POST /api/v1/portal/login/ with phone, then verify with purpose=login. Successful verification returns access, refresh and account. No password or email login is supported. Refresh and logout use the existing /api/v1/auth/ endpoints.

## Existing records and recovery

All existing records require in-person review before linking. Existing contact flags lack a verification timestamp and cannot establish that a number has not been recycled. Shared numbers are rejected. Staff must verify identity under hospital policy and select a unique mobile. Email-only patients can provide a mobile during this review. Restricted, merged, deceased and inactive accounts require separate authorized hospital review.

A system superuser configures portal.recover_account on an appropriate role in the role matrix. No default role receives it. Role definitions apply globally, so review every holder before granting it. The operator must also have a current facility-wide registration.write grant and the registration and portal modules enabled. An active staff profile and an explicit facility-wide role grant are required even for a superuser.

From the patient profile, the authorized staff member confirms the in-person check, enters the mobile and selects a reason. POST /api/v1/portal/recovery/<patient-uuid>/ accepts phone, reason and in_person_verified=true. It returns a random, single-use recovery_ticket valid for 24 hours. Hand it to the verified patient in person. The ticket is bound to that patient and mobile; it cannot verify the number or activate an account. Reissuing invalidates earlier tickets. The patient enters UHID, phone, ticket and consent at POST /api/v1/portal/link/, then verifies the SMS through the OTP endpoint with purpose=link. Completion rechecks eligibility and consumes the ticket atomically. Existing UUIDs, UHIDs, appointments and consents remain intact. Ordinary hospital registration and appointments remain available while portal activation is pending.

## Challenge security

Codes contain six cryptographically random digits, expire after 300 seconds and permit five attempts. Resends wait 60 seconds. A contact can request five challenges per 15-minute window, and an IP can request 30. Verification is limited to 15 attempts per contact and 100 per IP per window. Counters persist across resends and purposes. Codes are verified with a dedicated HMAC key and constant-time comparison. Registration data is encrypted. Successful completion consumes the challenge in a database transaction. Delivery failure invalidates the challenge. No code or ticket is included in audit metadata. Unknown or ineligible login/link requests return an indistinguishable challenge without sending a code.

## SMS configuration

No production SMS gateway is bundled. Implement apps.portal.sms.SMSProvider in a trusted backend module, implement send_code(mobile, code) without logging credentials or codes, and configure PORTAL_OTP_PROVIDER with its dotted class path. Configure a dedicated random PORTAL_OTP_HMAC_KEY of at least 32 characters in the backend environment. Gateway credentials belong in server-side secret configuration. Test providers are rejected except for the explicitly enabled [local development outbox](local-otp-development.md). Tests also patch delivery in memory. With no provider or key, requests fail closed with HTTP 503. No email fallback is enabled.

Use HTTPS, a trusted reverse proxy that supplies the correct client address, a shared cache for DRF throttles, monitoring and gateway delivery timeouts. Database counters also enforce contact and IP limits. Deploy a Nepal-compatible gateway only after operational approval. Never include secrets in frontend configuration.

## Deployment and legacy migration

Back up and validate in staging. Deploy during a coordinated maintenance window so old password endpoints cannot remain live. Run migrate and sync_rbac, then configure the provider, key, facility modules and explicit recovery role grants. Verify staff sign-in and test SMS delivery with approved synthetic accounts before enabling patient access.

Portal migration 0002 adds challenge, abuse-counter and assisted-verification tables and a nullable verification timestamp. Migration 0003 retires passwords and increments session versions for existing patient-only users, clears verification flags and leaves records and active/inactive status intact. It preserves staff and superuser credentials if an inconsistent association exists. It is irreversible because old passwords cannot be restored. All legacy accounts, including previously marked verified and email-only accounts, need assisted recovery and subsequent OTP verification. Do not mark accounts verified in bulk. Restore from a secured backup if a deployment rollback is required.

## Testing and limitations

Run the portal, identity, patients, scheduling and full backend suites on disposable PostgreSQL. Tests capture SMS in memory. Run pnpm build, pnpm lint and pnpm test in frontend. No real SMS is sent by tests. The hospital must supply an in-person identity-check procedure and a production SMS provider. Operational retention and cleanup of expired challenge and abuse-counter rows must be scheduled according to hospital policy. See [portal authorization](portal-authorization.md) for facility and module enforcement.

## B3N4A account lifecycle

Suspension and portal-link withdrawal revoke existing sessions. Login OTP
challenges carry the session generation and cannot be used after suspension,
restoration or withdrawal. Restoration requires valid existing ownership and
fresh OTP authentication. Local synthetic provenance remains local-only and
cannot establish real mobile ownership.

## Contact corrections

Staff contact correction never verifies a replacement mobile or transfers a
portal account. An affected login contact sets a reverification flag, clears
verification, revokes sessions and invalidates pending OTP and assisted recovery
credentials. Replacement ownership requires the existing authorized in-person
recovery and trusted OTP flow. Synthetic provenance is never rewritten, and
synthetic accounts cannot be converted into real accounts by recovery.
