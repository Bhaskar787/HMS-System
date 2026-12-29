# Default role permission matrix

Generated from `identity/rbac_catalog.py`, including implied read and extra grants.
This is the seed catalog. Live customized grants and effective scope may differ.
Use the RBAC matrix API to inspect current grants.

| Role | Permission codes |
|---|---|
| Front office | `appointments.read`, `appointments.write`, `billing.read`, `billing.write`, `call_centre.read`, `call_centre.write`, `cashier.read`, `cashier.write`, `claims.read`, `feedback.read`, `portal.read`, `queue.read`, `queue.write`, `registration.manage_consent`, `registration.read`, `registration.review_duplicates`, `registration.write`, `reports.read` |
| Doctor | `appointments.manage_own_schedule_lifecycle`, `appointments.manage_own_setup`, `appointments.read`, `blood_bank.read`, `emergency.read`, `emergency.write`, `emr.read`, `emr.write`, `icu.read`, `icu.write`, `ipd.read`, `ipd.write`, `laboratory.catalog_read`, `laboratory.clinical_read`, `laboratory.critical_ack`, `laboratory.order_cancel_request`, `laboratory.order_place`, `laboratory.read`, `microbiology.read`, `mrd.read`, `nursing.read`, `ot.read`, `ot.write`, `pacs.read`, `pharmacy.read`, `queue.read`, `radiology.read`, `registration.read`, `reports.read` |
| Nurse | `appointments.read`, `dietary.read`, `dietary.write`, `emergency.read`, `emergency.write`, `emr.read`, `housekeeping.read`, `icu.read`, `icu.write`, `ipd.read`, `ipd.write`, `laboratory.catalog_read`, `laboratory.collect`, `laboratory.read`, `laboratory.write`, `mrd.read`, `nursing.read`, `nursing.write`, `ot.read`, `pharmacy.read`, `queue.read`, `registration.read`, `reports.read`, `stores.read` |
| Lab technologist | `analyzers.read`, `analyzers.review`, `analyzers.write`, `blood_bank.read`, `blood_bank.write`, `emr.read`, `laboratory.catalog_read`, `laboratory.critical_notify`, `laboratory.order_disposition`, `laboratory.read`, `laboratory.result_enter`, `laboratory.result_verify`, `laboratory.specimen_disposition`, `laboratory.worklist_read`, `laboratory.write`, `microbiology.read`, `microbiology.write`, `registration.read`, `reports.read`, `stores.read` |
| Pathologist | `analyzers.approve_profile`, `analyzers.read`, `analyzers.review`, `blood_bank.approve`, `blood_bank.read`, `emr.read`, `laboratory.approve`, `laboratory.catalog_approve`, `laboratory.catalog_read`, `laboratory.critical_notify`, `laboratory.order_disposition`, `laboratory.read`, `laboratory.report_amend`, `laboratory.report_disclose`, `laboratory.report_history`, `laboratory.report_internal_read`, `laboratory.report_issue`, `laboratory.report_prepare`, `laboratory.result_authorize`, `laboratory.specimen_disposition`, `laboratory.worklist_assign`, `laboratory.worklist_read`, `microbiology.approve`, `microbiology.read`, `registration.read`, `reports.read` |
| Radiologist | `emr.read`, `pacs.read`, `pacs.write`, `radiology.approve`, `radiology.read`, `registration.read`, `reports.read` |
| Pharmacist | `billing.read`, `billing.write`, `emr.read`, `narcotics.read`, `narcotics.write`, `nursing.read`, `pharmacy.read`, `pharmacy.write`, `registration.read`, `reports.read`, `stores.read`, `stores.write` |
| Storekeeper / purchase | `narcotics.read`, `pharmacy.read`, `reports.read`, `stores.read`, `stores.write` |
| Cashier / billing | `appointments.read`, `billing.read`, `billing.write`, `cashier.read`, `cashier.write`, `claims.read`, `claims.write`, `deposits.read`, `deposits.write`, `queue.read`, `registration.read`, `reports.read` |
| Insurance officer | `billing.read`, `claims.read`, `claims.write`, `emr.read`, `laboratory.read`, `pharmacy.read`, `radiology.read`, `registration.read`, `reports.read` |
| Accounts manager | `billing.approve`, `billing.read`, `cashier.read`, `claims.read`, `deposits.approve`, `deposits.read`, `finance.read`, `finance.write`, `reports.read`, `stores.read` |
| Hospital administrator | `admin.read`, `admin.write`, `ambulance.read`, `ambulance.write`, `analyzers.configure`, `appointments.manage_schedule_lifecycle`, `appointments.read`, `billing.approve`, `billing.read`, `biomedical.read`, `biomedical.write`, `call_centre.read`, `claims.approve`, `claims.read`, `cssd.read`, `cssd.write`, `dietary.read`, `feedback.read`, `feedback.write`, `finance.read`, `housekeeping.read`, `housekeeping.write`, `hr.read`, `hr.write`, `laboratory.catalog_configure`, `laboratory.catalog_read`, `mrd.read`, `mrd.write`, `portal.manage_account_status`, `portal.read`, `portal.write`, `queue.read`, `registration.correct_patient`, `registration.correct_patient_contact`, `registration.correct_patient_identifier`, `registration.grant_patient_access`, `registration.merge_patient`, `registration.read`, `registration.read_correction_history`, `registration.read_merge_history`, `registration.review_duplicates`, `registration.revoke_patient_access`, `registration.write`, `reports.read`, `stores.approve`, `stores.read` |
| IT administrator | `admin.read`, `admin.write` |

## Queue role scope

The default catalog grants Front office queue.read/write and Doctor and Nurse queue.read. Hospital administrator defaults include queue.read. Board management requires admin.write. Customized roles may differ. See [C1I6 queue handover](../phase-c1i6-queue-handover.md).

## Laboratory staff scope

The staff profile advertises laboratory actions only from explicit role grants in the selected scope. Facility-wide catalogue administration, performing department operations, and doctor recipient actions have different requirements. See [C4A5D workspace acceptance](../phase-c4a5d-laboratory-workspace-acceptance.md).

## Analyzer permissions

C4A6A defaults analyzers.configure to Hospital administrator and analyzers.approve_profile to Pathologist. Customized grants are preserved. The prior broad analyzer permissions confer no authority on the new routes. Machine receipt uses a separate principal. C4A6B adds analyzers.review for eligible Lab technologists and Pathologists. Import also requires laboratory.result_enter and current ownership. See [C4A6A](../phase-c4a6a-analyzer-foundation.md) and [C4A6B](../phase-c4a6b-analyzer-result-import.md).
