# Hospital walkthrough

A fresh, local development demonstration with one synthetic patient. The original HMS database and its administrator were left unchanged.

## Open the demo

[Open the isolated hospital workspace](http://127.0.0.1:15174/)

Use facility **A01** and username **hospitalmanager**. The administrator password is the one you supplied for the local demo. Other staff passwords are in the private file `/tmp/hms-walkthrough-EjOano/staff-credentials`. Open that file locally and keep it private. Each staff account has its own password.

The demo database is `hms_otp_dev_walkthrough_one` on loopback port 55451. Django listens on 18005 and the frontend on 15174. The original application at port 5173 is a different environment.

## Visual workflow

![Hospital workflow from administration through patient report](diagrams/hospital-walkthrough.svg)

The diagram shows the intended handoffs. A return for correction or specimen rejection sends work back to the responsible role. Each review uses the current revision.

## Accounts and responsibilities

| Account | Role | Demonstration |
| --- | --- | --- |
| hospitalmanager | Superuser / hospital administrator | Facility, staff, modules, catalogue, patient access approval |
| demo_access_admin | Hospital administrator | Independent department-access approval |
| demo_reception | Front office, General OPD | Appointment booking and check-in |
| demo_doctor | Doctor, General OPD | Consultation, vitals, note, diagnosis, prescription, lab order |
| demo_nurse | Nurse, General OPD | Specimen collection and label |
| demo_lab_a | Lab technologist, Laboratory | Receive, accept, assign and enter results as permitted |
| demo_lab_b | Lab technologist, Laboratory | Independent result verification |
| demo_pathologist | Pathologist | Catalogue approval, result authorization and report actions as permitted |
| Demo Patient | Patient portal | OTP sign-in and disclosed reports |

Use the operational department selector when the screen requires it. Sign out before changing staff accounts. Separate browser profiles can keep sessions separate. Do not share passwords or OTPs.

## Guided demonstration

### 1. Administration

1. Sign in as hospitalmanager. Review Overview, Staff directory, Roles & permissions and Feature modules.
2. Open the staff profiles. Review facility and department assignments and professional registrations.
3. Open Laboratory → Catalogue. Review DEMO-002 and its published reference and critical rules. DEMO-001 is a simpler catalogue example. Both tests and their limits are fictitious and must never be used for patient care.
4. Open Patients and find Demo Patient. The record already exists to support the remaining steps. Review its UUID and UHID.

### 2. Department access

1. Open Patient care → Department access. Review the patient’s existing grants for General OPD and Laboratory.
2. Request access for an eligible department that lacks a current grant. Supply the documented care-coordination purpose and expiry.
3. Sign in as a different authorized facility-wide administrator to approve or reject the request after reviewing it.
4. Return to the requesting department and confirm visibility. Review renewal or revocation through the same access workflow. History is retained.

A role assignment alone does not grant access to every patient. Facility, department, patient grants and treatment relationships are checked separately. Existing grants were seeded for the demo. Do not revoke a grant needed by an active encounter.

### 3. OPD booking and arrival

1. Sign in as demo_reception. Open Appointments and select General OPD and demo_doctor.
2. Choose an available generated slot for Demo Patient. The seed creates sessions for the current day and the next two days. If today’s slots have passed, choose the next day.
3. Book and check in on the appointment date within the allowed window. The walk-in alternative is Walk-in tickets → issue token → check in, then call and start with the authorized clinician.
4. Open the appointment as demo_doctor and start the consultation. Check that the encounter is linked to the patient and doctor.

### 4. Electronic medical record

1. In the visit workspace, record fictitious vitals and save a draft note.
2. Add a clearly fictional diagnosis using the available code search. If codes are missing, the project provides an authorized ICD loading command; do not invent a clinical code.
3. Record a synthetic prescription if the workflow permits it. Review and sign the note. Use an addendum for a later correction.
4. Open the Laboratory panel within the encounter and order DEMO-002. Record the accession for the laboratory handoff.

### 5. Specimen and laboratory

1. Sign in as demo_nurse. Open the collection worklist for General OPD, confirm the demo identity and collect the synthetic specimen. Issue or preview its barcode label.
2. Sign in as demo_lab_a and select Laboratory. Receive the specimen, then accept it or reject it with an approved reason. Rejection requires recollection.
3. Claim the ready work and enter the synthetic MOCK value `1.00` for DEMO-002. Submit the result for verification. The example uses fictitious intervals only.
4. Sign in as demo_lab_b and open Result review. Verify the exact submitted revision. The submitting technologist cannot independently verify their own result.
5. Sign in as demo_pathologist and authorize the verified revision. A return creates a correction path requiring fresh entry and review.

### 6. Report and patient portal

1. In Reports, prepare the eligible authorized version and generate its private PDF. Preview it and issue the report with an account holding the required permission.
2. Record separate patient disclosure clearance for that exact version. Critical results require communication and acknowledgment before eligible release.
3. In Patients → Demo Patient → Portal access and consent, record the fictional portal-link consent only after the demo attestation. Check that the synthetic account is eligible.
4. At the login screen choose Patient and request an OTP for 9800000001. Retrieve the local code using the command below, then enter it in the portal.
5. Open My Reports. Review the issued, disclosed report and its PDF. An unissued, withdrawn or ineligible version should remain inaccessible.

### 7. Medication and eMAR boundary

The current workspace supports EMR prescription recording. Pharmacy dispensing and electronic medication administration (eMAR) are not complete implemented modules here. A prescription is not evidence that medication was dispensed or administered. Demonstrate the prescription screen, then identify dispensing, medication reconciliation and administration as future integration work.

### 8. Lifecycle checks

Use a separate demo action for each check. Avoid changing the main encounter while demonstrating a destructive or terminal transition.

| Lifecycle | Where to review | Expected behavior |
| --- | --- | --- |
| Appointment | Appointments | Authorized cancellation, reschedule, check-in and completion respect time windows |
| Staff | Staff directory | Suspension blocks access; departure preserves history |
| Department | Staff directory / organizational lifecycle | Dependencies must be resolved before deactivation |
| Schedule | Doctor setup | Block or unblock eligible future slots |
| Patient access | Department access | Independent approval, expiry and revocation |
| Patient consent | Patient profile | Withdrawal retains the consent history |
| EMR note | Visit workspace | Signed notes require addenda |
| Specimen | Laboratory | Rejection or invalidation blocks downstream eligibility |
| Result | Result review | Independent verification and authorization pin a revision |
| Report | Reports | Issue, separate disclosure, amendment and withdrawal retain history |

## Retrieve a local patient OTP

Run after requesting a code. Retrieval consumes the local outbox item.

```sh
cd ~/Documents/hospital-management-system/backend
set -a
source /tmp/hms-walkthrough-EjOano/environment
set +a
.venv/bin/python manage.py retrieve_local_otp --phone 9800000001
```

If the code expires, request another. Never include codes in screenshots or documentation.

## Restart the demo

If the servers stop, first check whether their ports are already in use. Start PostgreSQL if it is stopped.

```sh
pg_ctl -D /tmp/hms-walkthrough-EjOano/data -l /tmp/hms-walkthrough-EjOano/postgres.log \
  -o "-h 127.0.0.1 -p 55451 -k /tmp/hms-walkthrough-EjOano" start
```

Backend terminal

```sh
cd ~/Documents/hospital-management-system/backend
set -a
source /tmp/hms-walkthrough-EjOano/environment
set +a
.venv/bin/python manage.py runserver 127.0.0.1:18005
```

Frontend terminal

```sh
cd ~/Documents/hospital-management-system/frontend
VITE_API_URL=http://127.0.0.1:18005 ./node_modules/.bin/vite \
  --host 127.0.0.1 --port 15174 --strictPort --bypass-lock
```

Stop the web servers with Ctrl+C. To stop the isolated database without deleting its data, run `pg_ctl -D /tmp/hms-walkthrough-EjOano/data stop`.

## Verification and limits

The isolated database was seeded, the administrator signed in through the browser, and the dashboard displayed one patient. The full encounter-to-report walkthrough has not been replayed in this new instance. Follow the steps above to exercise it. Existing acceptance evidence is in [C4A7E](phase-c4a7e-synthetic-hospital-demo.md).

The private environment and credential files live outside the repository. Temporary directories may disappear after a reboot. The seed script refuses nonempty databases and normal HMS databases. It is intended only for a fresh isolated development database. The original database was not cleared, and the existing administrator was preserved.
