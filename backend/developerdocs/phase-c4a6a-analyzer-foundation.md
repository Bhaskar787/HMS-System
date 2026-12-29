# C4A6A analyzer foundation and secure message intake

C4A6A implements device registration, approved synthetic interface profiles, dedicated machine credentials and durable message receipt. C4A5D is the engineering checkpoint on `bhaskar-lis` at `072541a`. The analyzer and laboratory modules must both be enabled at the device's active facility. The performing department must be active, clinical and listed in the existing laboratory department configuration.

## Approved permissions

| Permission | Default role | Authority |
|---|---|---|
| `analyzers.configure` | Hospital administrator | Register devices, create immutable draft snapshots, suspend devices, rotate or revoke credentials, and read configuration metadata. |
| `analyzers.approve_profile` | Pathologist | Read configuration metadata and independently approve and activate the latest draft revision with current NMC registration. |

Requests require a current staff session, explicit grant and active assignment and a selected performing department. An explicit facility-wide assignment can authorize actions in a selected performing department of that facility. Existing broad analyzer grants confer no authority on the new endpoints. Customized roles are preserved by the existing `sync_rbac` process. Superuser status supplies no analyzer authority. Neither approved grant provides patient results, inbox payloads or inbox history. `analyzers.review` is deferred to C4A6B.

A profile revision is an immutable full snapshot. Contributors accumulate across unapproved draft replacements. An approver must be absent from that contributor set. Approval records the exact revision and practitioner. A new revision leaves the currently approved profile in use until it receives fresh approval. Suspension revokes the active credential and requires a newly approved profile before the device can intake again.

## API contract

The staff endpoints share the prefix `/api/v1/laboratory/` and use the standard staff JWT, facility header and performing-department header.

| Operation | Body or behavior |
|---|---|
| GET, POST `instruments/` | Scoped paginated list and registration. Registration takes `code` and `name` and creates a disabled device. |
| GET `instruments/{instrument_id}/` | Status, scope, approved profile pointer and latest credential metadata. No credential secret appears in this response. |
| GET, POST `instruments/{instrument_id}/profiles/` | Scoped version history and complete draft submission. Supply `expected_latest`, `interface` set to `synthetic_json`, `message_version` set to 1 and `max_payload_bytes` between 512 and 16384. |
| POST `instruments/{instrument_id}/profiles/{profile_id}/activate/` | Independently approve and activate the latest draft. Empty object body. |
| POST `instruments/{instrument_id}/suspend/` | Suspend the instrument and revoke its credential. Empty object body. |
| POST `instruments/{instrument_id}/credentials/rotate/` | Supply the expected latest credential UUID, or null for the first credential. Rotation atomically revokes the former credential and returns the new authorization value once. If the response is lost, consult metadata and rotate again. |
| POST `instruments/{instrument_id}/credentials/{credential_id}/revoke/` | Revoke the exact credential. Repetition returns its revoked state. Empty object body. |

`POST /api/v1/laboratory/device/inbox/` requires `Authorization: Analyzer <opaque-key>.<secret>`. The server stores only the digest of the random 256-bit secret and rechecks revocation after acquiring the device lock. Staff and patient tokens cannot be used for intake. Machine requests cannot select facility or department by header or query parameter.

The body requires a declared byte length, identity encoding and UTF-8 JSON. The absolute transport limit is 16 KiB, and the pinned profile can set a lower limit. Duplicate JSON keys, extra fields, unsupported versions, malformed input and non-synthetic specimen references are rejected at contract validation. The HTTP body is read before taking write locks.

```json
{
  "schema_version": 1,
  "message_id": "SYN-0001",
  "specimen_reference": "SIM-PROBE-42",
  "observations": [
    {"test_code": "SIM_TEST", "value": "4.700", "unit": "SIM_UNIT"}
  ]
}
```

The envelope permits 1 to 48 observations with bounded code, value and unit strings. Values remain opaque transport evidence. The response carries the local receipt UUID, receipt time, status, coded reason and replay marker. A new durable receipt returns 202, including an invalid body that was quarantined. An exact replay returns 200 with the original receipt. Changed bytes under the same external ID return 409 with a distinct quarantined receipt. Repeated identical conflicts return the same 409 receipt. Bounded malformed input without a usable identifier is deduplicated by device and digest. Invalid HTTP framing, unsupported media or encoding and oversize requests return 400, 415 and 413 respectively, without a receipt. If the connection fails before receipt confirmation, retry the same identifier and bytes. Receipt success never implies clinical acceptance.

## Data protection and concurrency

Migration `0019_analyzer_foundation` creates six laboratory tables for instrument identity, profile snapshots, approvals, credentials, message receipts and intake events. Migration `0020_analyzer_guards` protects identity, approvals and append-only evidence. It checks profile and credential relationships and requires conflict evidence to refer to the original record for the same device and identifier. The guards prevent rollback of the schema while device history exists.

A device row lock serializes intake, activation, suspension and credential mutations. PostgreSQL uniqueness defends the canonical external identifier and deduplicates exact-byte replays and conflicts. The database stores ciphertext using the existing rotating field-encryption keys. The message preserves the byte digest, original encrypted bytes, credential and profile references, receive time, outcome and coded validation history. Receipt, history and mandatory audit commit together. General audits carry opaque local IDs and codes. Machine ingress has IP and credential-scope throttles using the shared DRF cache infrastructure. The synthetic endpoint defaults off through `ANALYZER_SYNTHETIC_INTAKE_ENABLED` and also requires the existing development/test isolation, verified loopback database and local-request gates. The current synthetic guard requires Django debug mode, `LABORATORY_SYNTHETIC_ORDERING_ENABLED=true`, `LABORATORY_ORDER_INTEGRATION_MODE=synthetic_disabled`, `PORTAL_DEV_OTP_ISOLATED=true` and `PORTAL_DEV_OTP_ALLOW_HMS_DB=false`. Use an isolated `hms_otp_dev_*` PostgreSQL database and the configured performing departments. No clinical deployment should set the analyzer opt-in.

## Verification and outstanding approvals

Verification uses synthetic data on disposable PostgreSQL. The focused suite covers configuration grants, independent approval, immutable history, machine credentials, scope, malformed and oversized input, exact and conflicting replays, concurrent intake, concurrent rotation and audit rollback. The populated upgrade retains the two C4A5D report revisions, publication decisions, ready private PDFs and a customized analyzer role. The dedicated rollout command `python manage.py sync_rbac` adds the approved default permissions for roles that follow the catalog.

| Suite | Passed |
|---|---:|
| Full Django backend | 971 |
| LIS and patient portal | 280 |
| Focused analyzer | 13 |
| PostgreSQL laboratory concurrency | 39 |
| Queue and scheduling | 307 |
| Frontend | 81 |

The backend suites overlap. The final full run reported all 971 tests passing before the test-cluster shutdown interrupted Django’s teardown. The disposable test database and its four clones were then removed and the cluster was stopped. Fresh migration verified 31 laboratory tables. Django checks, migration drift, strict OpenAPI, TypeScript, frontend lint and build, and Git diff checks passed.

Clinical activation remains disabled. Future approvals include vendor profiles and integration networks, operational retention and key management, and C4A6B review and import decisions. No actual instrument transport, specimen matching, parameter mapping, result creation or clinical release is present. Developer PDF regeneration is deferred to C4A6C.
