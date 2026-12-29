# Patient portal authorization

## Facility and ownership

PORTAL_FACILITY_CODE identifies exactly one active facility. An empty, missing or inactive facility fails closed with a generic 503. Client headers, query parameters and payloads cannot select another facility. The public capabilities endpoint returns only booleans and never identifies a facility. No fallback or family delegation is provided.

Protected requests require a patient JWT with the current session version and an active, verified patient account. The existing mobile verification checks require an unambiguous verified self contact, an active user and an active unrestricted patient. Staff identities cannot act as patients. Appointments are filtered by both the account's patient and the configured facility. Inaccessible appointment IDs return 404.

## Endpoint authorization matrix

All paths below use /api/v1/portal/ unless marked otherwise. All portal operations require the configured active facility, except capabilities which returns unavailable flags. P denotes the portal module, R registration, and A appointments. Public OTP requests retain the existing IP/contact limits and purpose-bound challenge checks.

| Method and path | Actor and ownership | Modules | Additional checks and limits |
|---|---|---|---|
| GET capabilities/ | Public | None | IP throttle, safe availability flags |
| POST register/ | Public | P + R | OTP, consent, duplicate checks on completion |
| POST link/ | Public | P + R | Assisted ticket, patient and contact matching, OTP |
| POST login/ | Public | P | Verified mobile, generic challenge response |
| POST otp/verify/ | Public challenge holder | P, plus R for register/link | Purpose, expiry, attempt limits, facility binding and current eligibility |
| POST recovery/{patient_uuid}/ | Authorized staff | P + R | Explicit facility-wide registration.write and portal.recover_account, in-person verification and audit |
| GET me/ | Verified patient | P | Own account |
| GET doctors/ | Verified patient | P + A | Bookable practitioners, availability limits |
| GET slots/free/ | Verified patient | P + A | Scoped bookable slots, bounded date window, availability limits |
| GET appointments/ | Verified patient | P | Own facility history |
| POST appointments/ | Verified patient | P + A | Own patient, eligible slot, booking limits, transactional scheduling checks |
| GET appointments/{id}/ | Verified patient | P | Own facility appointment |
| POST appointments/{id}/cancel/ | Verified patient | P | Own held/booked appointment, cancellation limits |
| POST appointments/{id}/pay/ | Verified patient | P + A | Own live hold, isolated demo only, booking limits |
| POST /api/v1/auth/refresh/ | Valid refresh token | P for patient tokens | Current session and verified ownership |
| POST /api/v1/auth/logout/ | Valid refresh token | None | Signature, audience and session version; revokes session even if portal is disabled |

Denied authorization returns 403 or 401 for invalid sessions, missing resources return 404, rate limits return 429, and unavailable services return 503. Booking conflicts return 409. Resending uses the same challenge creation endpoints. There is no patient rescheduling endpoint currently.

## Module switches and transactions

Disabling P blocks normal portal operations and patient refresh. Logout remains available. Disabling R blocks registration, linking and their outstanding OTP completions, while verified login remains available. Disabling A blocks discovery, new booking and demo confirmation. Authorized history and eligible cancellation remain available while P is enabled. Switching modules does not delete records. Staff workflows retain their independent authorization.

OTP challenges bind the facility at issuance. Challenges issued before this change must be requested again. Completion rechecks facility and module state within the existing transaction. Scheduling mutations recheck the same portal boundaries and use existing slot eligibility and concurrency controls. The approved no-show rule is unchanged.

Online booking is unavailable unless isolated demo confirmation is explicitly enabled. Production has no payment-evidence integration. Existing holds can still be cancelled or expire. No real payment or SMS gateway is implemented.

## Limits and configuration

Existing OTP contact and IP counters remain database-backed. Portal API throttles add per-account and IP limits, plus availability, booking/confirmation and cancellation limits. Configure PORTAL_CAPABILITIES_RATE, PORTAL_PATIENT_RATE, PORTAL_PATIENT_IP_RATE, PORTAL_AVAILABILITY_RATE, PORTAL_BOOKING_RATE and PORTAL_CANCEL_RATE. DRF cache throttles are approximate under concurrent requests. Configure REDIS_URL for a shared production cache and enforce edge rate limits. Configure DJANGO_TRUSTED_PROXY_COUNT only for a verified proxy topology. OTP counters use the direct remote address.

Set PORTAL_FACILITY_CODE and configure a trusted SMSProvider and a dedicated PORTAL_OTP_HMAC_KEY of at least 32 characters. Missing provider configuration fails closed. Keep secrets in the server environment. HMS_ENVIRONMENT defaults to production. Demo confirmation requires an explicit development/test environment, DEBUG, demo payment mode and PORTAL_DEMO_CONFIRMATION_ENABLED. Run manage.py check --deploy and check the portal findings before deployment. Run the deployment check with --database default to validate the configured facility and module switches as well. Runtime requests recheck them.

Security events record authorization failures and existing OTP and appointment transitions without codes, tokens or contact values. Audit retention, gateway integration, device binding and full audit automation require separate operational work. The architecture report's family accounts and other future portal features remain outside this phase.

## Staff lifecycle access

`portal.manage_account_status` requires a facility-wide grant and active staff.
`registration.manage_consent` also requires registration write and the
patient's authorized facility and department scope. The portal and registration
module switches remain enforced. No permission grants access to restricted or
merged patient records through these endpoints.

## Patient merge boundaries

Merges never transfer portal accounts, credentials, consent, verified contacts
or synthetic provenance. A source portal account blocks the merge. Pending
source recovery tickets and unshared contact challenges are invalidated when
the merge executes. Shared contacts never prove ownership. The merged patient
cannot authenticate; any replacement ownership requires the existing assisted
verification and trusted OTP workflow.


## B3N5 integration audit

See the [B3N5 integration audit](phase-b3n5-integration-audit.md) for observed scope, lifecycle, confirmation, dependency and frontend limitations. Its recommendations await approval and do not change the current policy.

## B3N5A cancellation ordering

Cancellation locks the patient account before revalidating ownership, consent, facility and session generation. Consent withdrawal locks the same account. Whichever obtains the lock first completes first. A withdrawal that commits first denies the stale cancellation. See [Patient authorization](patient-authorization.md) for department restrictions.

## B3N5B facility context

Portal account status and suspension/restoration require an explicit
facility-wide `portal.manage_account_status` grant. A valid selected department
may accompany the request without narrowing or widening that grant. Invalid or
conflicting scope values are rejected. The frontend uses facility context for
these actions and retains department context for consent operations. Confirmations
are bound to the effective scope and current authorization is checked again.
The new default registration write grant alone does not authorize recovery or
consent management.

## C4A5C synthetic laboratory reports

My Reports is disabled by default. A controlled local test requires the synthetic report opt-in, a current patient OTP session, an active exclusive account, an active portal-link consent and both portal and laboratory modules at the configured facility. The report must match the authenticated account's exact synthetic provenance and an active performing laboratory. Staff and system administrators need their existing staff workflows. They cannot use patient report endpoints.

The exact issued version and its private artifact must have a separate disclosure decision. Revocation and clinical eligibility checks govern subsequent requests. See [C4A5C authorization and verification](phase-c4a5c-patient-portal-reports.md).
