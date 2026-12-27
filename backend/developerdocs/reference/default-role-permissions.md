# Default role permission matrix

Generated from `identity/rbac_catalog.py`, including implied read and extra grants.
This is the seed catalog. Live customized grants and effective scope may differ.
Use the RBAC matrix API to inspect current grants.

| Role | Permission codes |
|---|---|
| Front office | `appointments.read`, `appointments.write`, `billing.read`, `billing.write`, `call_centre.read`, `call_centre.write`, `cashier.read`, `cashier.write`, `claims.read`, `feedback.read`, `portal.read`, `queue.read`, `queue.write`, `registration.read`, `registration.write`, `reports.read` |
| Doctor | `appointments.manage_own_setup`, `appointments.read`, `blood_bank.read`, `emergency.read`, `emergency.write`, `emr.read`, `emr.write`, `icu.read`, `icu.write`, `ipd.read`, `ipd.write`, `laboratory.read`, `microbiology.read`, `mrd.read`, `nursing.read`, `ot.read`, `ot.write`, `pacs.read`, `pharmacy.read`, `queue.read`, `radiology.read`, `registration.read`, `reports.read` |
| Nurse | `appointments.read`, `dietary.read`, `dietary.write`, `emergency.read`, `emergency.write`, `emr.read`, `housekeeping.read`, `icu.read`, `icu.write`, `ipd.read`, `ipd.write`, `laboratory.read`, `laboratory.write`, `mrd.read`, `nursing.read`, `nursing.write`, `ot.read`, `pharmacy.read`, `queue.read`, `registration.read`, `reports.read`, `stores.read` |
| Lab technologist | `analyzers.read`, `analyzers.write`, `blood_bank.read`, `blood_bank.write`, `emr.read`, `laboratory.read`, `laboratory.write`, `microbiology.read`, `microbiology.write`, `registration.read`, `reports.read`, `stores.read` |
| Pathologist | `analyzers.read`, `blood_bank.approve`, `blood_bank.read`, `emr.read`, `laboratory.approve`, `laboratory.read`, `microbiology.approve`, `microbiology.read`, `registration.read`, `reports.read` |
| Radiologist | `emr.read`, `pacs.read`, `pacs.write`, `radiology.approve`, `radiology.read`, `registration.read`, `reports.read` |
| Pharmacist | `billing.read`, `billing.write`, `emr.read`, `narcotics.read`, `narcotics.write`, `nursing.read`, `pharmacy.read`, `pharmacy.write`, `registration.read`, `reports.read`, `stores.read`, `stores.write` |
| Storekeeper / purchase | `narcotics.read`, `pharmacy.read`, `reports.read`, `stores.read`, `stores.write` |
| Cashier / billing | `appointments.read`, `billing.read`, `billing.write`, `cashier.read`, `cashier.write`, `claims.read`, `claims.write`, `deposits.read`, `deposits.write`, `queue.read`, `registration.read`, `reports.read` |
| Insurance officer | `billing.read`, `claims.read`, `claims.write`, `emr.read`, `laboratory.read`, `pharmacy.read`, `radiology.read`, `registration.read`, `reports.read` |
| Accounts manager | `billing.approve`, `billing.read`, `cashier.read`, `claims.read`, `deposits.approve`, `deposits.read`, `finance.read`, `finance.write`, `reports.read`, `stores.read` |
| Hospital administrator | `admin.read`, `admin.write`, `ambulance.read`, `ambulance.write`, `appointments.read`, `billing.approve`, `billing.read`, `biomedical.read`, `biomedical.write`, `call_centre.read`, `claims.approve`, `claims.read`, `cssd.read`, `cssd.write`, `dietary.read`, `feedback.read`, `feedback.write`, `finance.read`, `housekeeping.read`, `housekeeping.write`, `hr.read`, `hr.write`, `mrd.read`, `mrd.write`, `portal.read`, `portal.write`, `registration.read`, `registration.write`, `reports.read`, `stores.approve`, `stores.read` |
| IT administrator | `admin.read`, `admin.write` |
# Patient access scope

Department-only role assignments do not grant general patient directory access.
Facility-wide registration permissions and action-specific permissions remain
required. Explicit patient department grants are proposed for separate approval.
See [Patient authorization](../patient-authorization.md). No default role grants
were changed in B3N5A.

## B3N5C department access

The default Hospital administrator role adds registration.grant_patient_access
and registration.revoke_patient_access. Both require explicit facility-wide
assignments and registration.read. No other default role changes. Customized
role grants are preserved by synchronization. See patient-authorization.md.

## B3N6 frontend alignment

No permission codes or default grants changed. Navigation and direct department
access routes use the same shared gate. Backend checks remain authoritative for
facility-wide approval and department-scoped requests.

## B3N9 workspace

The audit workspace uses existing admin.read and system administrator checks. No default grants changed. See [security](../security.md) for scope.
