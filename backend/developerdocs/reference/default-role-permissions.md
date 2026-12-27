# Default role permission matrix

Generated from `identity/rbac_catalog.py`, including implied read and extra grants.
This is the seed catalog. Live customized grants and effective scope may differ.
Use the RBAC matrix API to inspect current grants.

| Role | Permission codes |
|---|---|
| Front office | `appointments.read`, `appointments.write`, `billing.read`, `billing.write`, `call_centre.read`, `call_centre.write`, `cashier.read`, `cashier.write`, `claims.read`, `feedback.read`, `portal.read`, `queue.read`, `queue.write`, `registration.manage_consent`, `registration.read`, `registration.review_duplicates`, `registration.write`, `reports.read` |
| Doctor | `appointments.manage_own_schedule_lifecycle`, `appointments.manage_own_setup`, `appointments.read`, `blood_bank.read`, `emergency.read`, `emergency.write`, `emr.read`, `emr.write`, `icu.read`, `icu.write`, `ipd.read`, `ipd.write`, `laboratory.read`, `microbiology.read`, `mrd.read`, `nursing.read`, `ot.read`, `ot.write`, `pacs.read`, `pharmacy.read`, `queue.read`, `radiology.read`, `registration.read`, `reports.read` |
| Nurse | `appointments.read`, `dietary.read`, `dietary.write`, `emergency.read`, `emergency.write`, `emr.read`, `housekeeping.read`, `icu.read`, `icu.write`, `ipd.read`, `ipd.write`, `laboratory.read`, `laboratory.write`, `mrd.read`, `nursing.read`, `nursing.write`, `ot.read`, `pharmacy.read`, `queue.read`, `registration.read`, `reports.read`, `stores.read` |
| Lab technologist | `analyzers.read`, `analyzers.write`, `blood_bank.read`, `blood_bank.write`, `emr.read`, `laboratory.read`, `laboratory.write`, `microbiology.read`, `microbiology.write`, `registration.read`, `reports.read`, `stores.read` |
| Pathologist | `analyzers.read`, `blood_bank.approve`, `blood_bank.read`, `emr.read`, `laboratory.approve`, `laboratory.read`, `microbiology.approve`, `microbiology.read`, `registration.read`, `reports.read` |
| Radiologist | `emr.read`, `pacs.read`, `pacs.write`, `radiology.approve`, `radiology.read`, `registration.read`, `reports.read` |
| Pharmacist | `billing.read`, `billing.write`, `emr.read`, `narcotics.read`, `narcotics.write`, `nursing.read`, `pharmacy.read`, `pharmacy.write`, `registration.read`, `reports.read`, `stores.read`, `stores.write` |
| Storekeeper / purchase | `narcotics.read`, `pharmacy.read`, `reports.read`, `stores.read`, `stores.write` |
| Cashier / billing | `appointments.read`, `billing.read`, `billing.write`, `cashier.read`, `cashier.write`, `claims.read`, `claims.write`, `deposits.read`, `deposits.write`, `queue.read`, `registration.read`, `reports.read` |
| Insurance officer | `billing.read`, `claims.read`, `claims.write`, `emr.read`, `laboratory.read`, `pharmacy.read`, `radiology.read`, `registration.read`, `reports.read` |
| Accounts manager | `billing.approve`, `billing.read`, `cashier.read`, `claims.read`, `deposits.approve`, `deposits.read`, `finance.read`, `finance.write`, `reports.read`, `stores.read` |
| Hospital administrator | `admin.read`, `admin.write`, `ambulance.read`, `ambulance.write`, `appointments.manage_schedule_lifecycle`, `appointments.read`, `billing.approve`, `billing.read`, `biomedical.read`, `biomedical.write`, `call_centre.read`, `claims.approve`, `claims.read`, `cssd.read`, `cssd.write`, `dietary.read`, `feedback.read`, `feedback.write`, `finance.read`, `housekeeping.read`, `housekeeping.write`, `hr.read`, `hr.write`, `mrd.read`, `mrd.write`, `portal.manage_account_status`, `portal.read`, `portal.write`, `queue.read`, `registration.correct_patient`, `registration.correct_patient_contact`, `registration.correct_patient_identifier`, `registration.grant_patient_access`, `registration.merge_patient`, `registration.read`, `registration.read_correction_history`, `registration.read_merge_history`, `registration.review_duplicates`, `registration.revoke_patient_access`, `registration.write`, `reports.read`, `stores.approve`, `stores.read` |
| IT administrator | `admin.read`, `admin.write` |


## Queue role scope

The default catalog grants Front office queue.read/write and Doctor and Nurse queue.read. Hospital administrator defaults include queue.read. Board management requires admin.write. Customized roles may differ. See [C1I6 queue handover](phase-c1i6-queue-handover.md).
