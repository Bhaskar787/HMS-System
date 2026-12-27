# Phase B3N5C verification

## Scope and policy

Patients remain facility identities. General department access requires a current explicit grant plus the existing operation permission. Practitioner-specific scheduling and consultation authorization remains separate. No access is inferred from registration, contacts or appointments.

The approved registration.grant_patient_access and registration.revoke_patient_access permissions are included in the default Hospital administrator role. Facility-wide authority is required. Customized grants are preserved by synchronization. No automatic synchronization was run against the development database.

## Schema and workflow

Patient migration 0009 creates protected request and grant history with UUIDs, status and decision metadata, expiry and uniqueness constraints. Requests require independent approval. Approval and revocation use password reauthentication, expiring single-use confirmation and audit events. Grants last at most 30 days. Renewal creates a new request and grant. Expiry is enforced at read time. Restriction, merge and facility or department deactivation invalidate access without restoring it automatically.

Facility-wide registration staff can request access for an existing patient. Department-only staff cannot search for unauthorized patients. Where no authorized reference exists, central registration must match identity and initiate the request. No registration receipt or automatic grant is issued.

## Verification

| Check | Result |
| --- | --- |
| Full backend regression | 632 passed |
| Focused B3N5C and related FK test | 19 passed |
| PostgreSQL concurrency | 24 passed |
| Frontend regression | 70 passed |
| Fresh and upgrade PostgreSQL migrations | Passed |
| Django checks and migration drift | Passed, no drift |
| Strict OpenAPI validation | Passed |
| Python compilation | Passed |
| TypeScript and frontend build, lint | Passed |
| Synthetic browser | Request, independent approval, revocation and history verified |
| Git diff check | Passed |

All database testing used a separate disposable PostgreSQL cluster. No migration or permission synchronization was applied to hms_db.

## Limitations

Grant authorization does not replace operation permissions, restricted or merged patient protections, or portal ownership. Cross-table invariants depend on application services and locking; privileged direct SQL can bypass application controls. Existing customized roles require deliberate permission review. Referral, encounter, emergency and continuing-care authorization need separately approved designs. No emergency bypass, merge reversal or permanent deletion is provided.
