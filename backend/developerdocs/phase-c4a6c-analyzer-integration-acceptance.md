# C4A6C synthetic analyzer simulator, frontend completion and acceptance

C4A6C builds on the C4A6B checkpoint (`bhaskar-lis` at `072541a`) to provide a reusable development-only synthetic analyzer simulator, complete the Carepoint analyzer administration workspace, and document end-to-end integration acceptance criteria and boundaries. Actual clinical operation remains disabled and no real instruments are connected.

## Synthetic analyzer simulator

The simulator lives in `backend/apps/laboratory/analyzer_simulator.py` with the management command `backend/apps/laboratory/management/commands/simulate_analyzer.py`. It is a loopback-only HTTP client (`127.0.0.1` or `::1`) that posts strictly to the real authenticated machine endpoint `POST /api/v1/laboratory/device/inbox/`. It never writes directly to the database and refuses redirects.

### Guards and setup

Before opening any network connection, `simulate_analyzer` enforces:

1. `ANALYZER_SYNTHETIC_INTAKE_ENABLED=True`
2. `require_synthetic_database()` (isolated loopback `hms_otp_dev_*` PostgreSQL database; `hms_db` is refused)
3. Literal loopback host (`127.0.0.1` or `::1`) and valid port (`1..65535`)
4. Valid machine header format `Authorization: Analyzer <opaque-key>.<secret>` supplied through `HMS_ANALYZER_SIM_AUTHORIZATION` or interactive prompt

```sh
cd backend
export HMS_ANALYZER_SIM_AUTHORIZATION="Analyzer <key>.<secret>"
python manage.py simulate_analyzer \
  --host 127.0.0.1 \
  --port 8000 \
  --scenario valid \
  --barcode "<24-CHAR-UPPERCASE-BARCODE>" \
  --observation SIM_GLU "5.4" "mmol/L" \
  --observation SIM_HB "13.8" "g/dL"
```

### Supported scenarios

| Scenario | Behavior | Expected HTTP |
|---|---|---|
| `valid` | Sends a valid synthetic v1 envelope with one or more observations | `202` (or `200` on replay) |
| `duplicate` | Delivers identical serialized bytes twice | `202`/`200`, then `200` |
| `conflict` | Reuses `message_id` with modified first observation value | `202`/`200`, then `409` |
| `unknown-barcode` | Generates a random 24-character uppercase synthetic barcode | `202` (quarantined on review) |
| `invalid-unit` | Alters the first observation wire unit label | `202` (quarantined on review) |
| `unmapped-code` | Alters the first observation wire test code | `202` (quarantined on review) |
| `stale-profile` | Sends a valid envelope against a device whose profile changed | `202` (quarantined on review) |
| `suspended` | Sends a valid envelope for a suspended device | `401` |
| `revoked` | Sends a valid envelope with a revoked credential | `401` |

## Sample synthetic messages

Valid multi-parameter envelope (`schema_version: 1`):

```json
{
  "schema_version": 1,
  "message_id": "SIM-9f0c1a2b3c4d5e6f7a8b9c0d",
  "specimen_reference": "SIM-ABCDEFGHJKLMNPQRSTUVWXYZ",
  "observations": [
    {"test_code": "SIM_GLU", "value": "5.4", "unit": "mmol/L"},
    {"test_code": "SIM_HB", "value": "13.8", "unit": "g/dL"}
  ]
}
```

Conflict replay (same `message_id`, changed value):

```json
{
  "schema_version": 1,
  "message_id": "SIM-9f0c1a2b3c4d5e6f7a8b9c0d",
  "specimen_reference": "SIM-ABCDEFGHJKLMNPQRSTUVWXYZ",
  "observations": [
    {"test_code": "SIM_GLU", "value": "9.99", "unit": "mmol/L"},
    {"test_code": "SIM_HB", "value": "13.8", "unit": "g/dL"}
  ]
}
```

Transport receipt response (no raw payload or credential echoed):

```json
{
  "receipt_id": "<uuid>",
  "status": "received",
  "reason": "",
  "received_at": "2026-12-29T10:00:00Z",
  "replayed": false
}
```

## API contracts

All staff endpoints live under `/api/v1/laboratory/` and require the staff JWT, facility header and performing-department header.

| Method and path | Purpose |
|---|---|
| `GET`, `POST` `instruments/` | Scoped paginated list (supports `q`, `status`) and registration of disabled devices |
| `GET` `instruments/{instrument_id}/` | Device status, scope, active profile pointer and latest credential metadata |
| `GET`, `POST` `instruments/{instrument_id}/profiles/` | Paginated immutable profile history and draft submission with exact `mappings` |
| `POST` `instruments/{instrument_id}/profiles/{profile_id}/activate/` | Independent Pathologist approval and activation of the latest draft |
| `POST` `instruments/{instrument_id}/suspend/` | Suspend device and revoke its active credential |
| `POST` `instruments/{instrument_id}/credentials/rotate/` | Atomically revoke prior credential and return one-time `authorization` |
| `POST` `instruments/{instrument_id}/credentials/{credential_id}/revoke/` | Revoke exact credential (idempotent) |
| `GET` `analyzers/inbox/` | Scoped receipt metadata with optional exact `instrument_id` and `status` filters |
| `GET` `analyzers/inbox/{message_id}/` | Current review, coded blocker, typed candidates and eligible working targets |
| `GET`, `POST` `analyzers/inbox/{message_id}/reviews/` | Paginated validation history and new validation attempt (`expected_review`) |
| `POST` `analyzers/inbox/{message_id}/import/` | Whole-message import into working results (`expected_review`, `targets`) |
| `POST` `device/inbox/` | Dedicated machine intake endpoint (`Authorization: Analyzer <key>.<secret>`) |

## Permissions and security boundaries

| Capability | Required authority | Default role |
|---|---|---|
| Register, draft profiles/mappings, rotate/revoke credentials, suspend | `analyzers.configure` | Hospital administrator |
| Approve and activate latest profile draft | `analyzers.approve_profile` (with NMC registration, absent from draft contributor set) | Pathologist |
| Review inbox receipts and run validation attempts | `analyzers.review` + scoped lab worklist eligibility | Lab technologist, Pathologist |
| Import validated observations | Review authority + `laboratory.result_enter`, ownership and patient access | Lab technologist |

- Both `laboratory` and `analyzers` modules must be enabled at the active facility and performing department.
- Superuser status and broad legacy analyzer grants confer no authority.
- Staff inbox and device views never expose raw envelopes, encrypted payloads, barcodes, external identifiers or stored credential digests.
- One-time credentials are displayed only in the rotation dialog immediately after issuance (`autoComplete="off"`, `spellCheck={false}`).
- Machine requests cannot override facility or department via headers or query parameters.

## Device configuration and failure handling

1. **Register** a disabled device under **Laboratory → Analyzer devices** (`AnalyzerDevices.tsx`).
2. **Create profile draft** selecting `max_payload_bytes` (512–16384) and mapping exact wire codes/units to published single-test catalogue versions and parameters (no unit conversion).
3. **Approve and activate** the draft independently as a Pathologist.
4. **Rotate device credential** to issue a one-time `Analyzer` header value for the simulator.
5. **Deliver** synthetic observations via `simulate_analyzer` and inspect/validate in **Laboratory → Analyzer inbox** (`AnalyzerInbox.tsx`).
6. **Quarantine & failure handling**:
   - Transport errors return `400` (framing), `413` (oversize), `415` (media/encoding) or `401` (suspended/revoked) with no receipt.
   - Conflicting `message_id` bytes return `409` with a distinct quarantined receipt.
   - Validation failures (unknown barcode, unmapped code, mismatched unit, stale profile, ambiguous assignment, inaccessible specimen) remain quarantined metadata-only receipts with coded blockers and preserved attempt history.
   - Import is all-or-nothing and rejects occupied conflicting parameters, changed revisions or sealed results.

Diagram source: [laboratory-analyzer-integration.mmd](diagrams/laboratory-analyzer-integration.mmd).

## Verification status

### Executed directly in this session

| Check | Result |
|---|---|
| Frontend unit tests (`npm run test`) | **81 passed, 0 failed** |
| Frontend lint (`npm run lint`) | **Passed** |
| Frontend TypeScript + build (`npm run build`: `tsc -b && vite build`) | **Passed** (`built in 230ms`) |
| Developer PDF regeneration (`generate_pdfs.py`, ReportLab 5.0.1) | **Passed** |

### Prior C4A6B baseline (recorded in `phase-c4a6b-analyzer-result-import.md`)

| Suite | Passed |
|---|---:|
| Full Django backend | 984 |
| LIS and patient portal | 293 |
| Focused analyzer, mapping and import | 26 |
| PostgreSQL laboratory concurrency | 41 |
| Queue and scheduling | 307 |
| Frontend | 81 |

### Pending outside-sandbox execution

The main repository's `backend/.venv` and parent `.git` worktree metadata reside outside the sandbox (`Operation not permitted`), and no running PostgreSQL server was reachable on `/tmp:5432` during this session. Before formally signing off C4A6C, run on the host environment:

- Full backend, LIS/portal, analyzer (including `tests_analyzer_simulator.py` and `tests_analyzer_devices.py`) and concurrency suites on disposable PostgreSQL with clean teardown
- Fresh migration check and `manage.py check` / `makemigrations --check` / strict `spectacular --validate --fail-on-warn`
- End-to-end synthetic Chromium acceptance across desktop, tablet, 390px and 320px viewports (covering device registration → profile approval → collection/acceptance → simulator intake → review/import → submission → verification → authorization → report/portal, plus quarantine/conflict/suspended/revoked paths)
- `git status`, `git diff --check` and branch confirmation (`bhaskar-lis` at `072541a`)
- Visual page inspection of both regenerated PDFs with Poppler (`pdftoppm`)

## Remaining approvals

- Clinical activation remains disabled (`ANALYZER_SYNTHETIC_INTAKE_ENABLED` defaults `False`).
- Vendor protocol adapters, integration network security, real instrument connections, retention/key-management policy and selective partial import require separate approval.
- Stop before C4A7.
