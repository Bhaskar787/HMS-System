# API operation index

Generated from [OpenAPI](openapi.json). Paths below are absolute.
The contract supplies field types and response schemas. Authorization summaries
are a guide to the backend checks, which also enforce active assignments,
module switches and scope. See [security](../security.md) and [portal authorization](../portal-authorization.md).

| Method | Path | Access | Responses |
|---|---|---|---|
| GET | `/api/schema/` | Schema endpoint | 200 |
| POST | `/api/v1/auth/login/` | Public, credential validation and throttling | 200 |
| POST | `/api/v1/auth/logout/` | Valid refresh credential; audience and session checks | 200 |
| GET | `/api/v1/auth/me/` | Staff JWT; password-change restrictions apply | 200 |
| POST | `/api/v1/auth/password/change/` | Staff JWT; password-change restrictions apply | 204 |
| POST | `/api/v1/auth/password/setup/` | Public, credential validation and throttling | 200, 204 |
| POST | `/api/v1/auth/refresh/` | Valid refresh credential; audience and session checks | 200 |
| GET | `/api/v1/clinical-setup/departments/` | admin.write or appointments.manage_own_setup with doctor ownership | 200 |
| GET | `/api/v1/clinical-setup/my-sessions/` | Doctor ownership and appointments.read | 200 |
| GET | `/api/v1/clinical-setup/practitioners/` | admin.write or appointments.manage_own_setup with doctor ownership | 200 |
| POST | `/api/v1/clinical-setup/practitioners/` | admin.write or appointments.manage_own_setup with doctor ownership | 201 |
| GET | `/api/v1/clinical-setup/schedules/` | admin.write or appointments.manage_own_setup with doctor ownership | 200 |
| POST | `/api/v1/clinical-setup/schedules/` | admin.write or appointments.manage_own_setup with doctor ownership | 200, 201 |
| GET | `/api/v1/departments/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/departments/create/` | admin.write and applicable delegation or facility-wide checks | 201 |
| GET | `/api/v1/departments/{department_id}/lifecycle/{action}/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/departments/{department_id}/lifecycle/{action}/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/emr/diagnosis-codes/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/emr/diagnosis-codes{format}` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/emr/encounters/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/emr/encounters/history/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/emr/encounters/history{format}` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/emr/encounters/{id}/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/emr/encounters/{id}/diagnoses/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/emr/encounters/{id}/diagnoses/` | admin.read; additional scope and superuser checks where applicable | 201 |
| POST | `/api/v1/emr/encounters/{id}/diagnoses/{diagnosis_id}/remove/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/emr/encounters/{id}/diagnoses/{diagnosis_id}/remove{format}` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/emr/encounters/{id}/diagnoses{format}` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/emr/encounters/{id}/diagnoses{format}` | admin.read; additional scope and superuser checks where applicable | 201 |
| GET | `/api/v1/emr/encounters/{id}/note/` | admin.read; additional scope and superuser checks where applicable | 200 |
| PUT | `/api/v1/emr/encounters/{id}/note/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/emr/encounters/{id}/note/addenda/` | admin.read; additional scope and superuser checks where applicable | 201 |
| POST | `/api/v1/emr/encounters/{id}/note/addenda{format}` | admin.read; additional scope and superuser checks where applicable | 201 |
| POST | `/api/v1/emr/encounters/{id}/note/sign/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/emr/encounters/{id}/note/sign{format}` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/emr/encounters/{id}/note{format}` | admin.read; additional scope and superuser checks where applicable | 200 |
| PUT | `/api/v1/emr/encounters/{id}/note{format}` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/emr/encounters/{id}/prescriptions/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/emr/encounters/{id}/prescriptions/` | admin.read; additional scope and superuser checks where applicable | 201 |
| POST | `/api/v1/emr/encounters/{id}/prescriptions/{prescription_id}/cancel/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/emr/encounters/{id}/prescriptions/{prescription_id}/cancel{format}` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/emr/encounters/{id}/prescriptions{format}` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/emr/encounters/{id}/prescriptions{format}` | admin.read; additional scope and superuser checks where applicable | 201 |
| GET | `/api/v1/emr/encounters/{id}/vitals/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/emr/encounters/{id}/vitals/` | admin.read; additional scope and superuser checks where applicable | 201 |
| GET | `/api/v1/emr/encounters/{id}/vitals{format}` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/emr/encounters/{id}/vitals{format}` | admin.read; additional scope and superuser checks where applicable | 201 |
| GET | `/api/v1/emr/encounters/{id}{format}` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/emr/encounters{format}` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/facilities/` | System superuser | 200 |
| POST | `/api/v1/facilities/` | System superuser | 201 |
| GET | `/api/v1/facilities/{facility_id}/lifecycle/{action}/` | System superuser | 200 |
| POST | `/api/v1/facilities/{facility_id}/lifecycle/{action}/` | System superuser | 200 |
| GET | `/api/v1/health/` | Public | 200 |
| GET | `/api/v1/laboratory/analyzers/inbox/` | Scoped eligible technologist or Pathologist with analyzers.review and laboratory.worklist_read | 200, 401, 403, 404, 400, 503 |
| GET | `/api/v1/laboratory/analyzers/inbox/{message_id}/` | Scoped eligible technologist or Pathologist with analyzers.review and laboratory.worklist_read | 200, 401, 403, 404, 400, 503 |
| POST | `/api/v1/laboratory/analyzers/inbox/{message_id}/import/` | Scoped technologist with analyzers.review and laboratory.result_enter; current work ownership | 201, 401, 403, 404, 400, 409, 503 |
| GET | `/api/v1/laboratory/analyzers/inbox/{message_id}/reviews/` | Scoped eligible technologist or Pathologist with analyzers.review and laboratory.worklist_read | 200, 401, 403, 404, 400, 503 |
| POST | `/api/v1/laboratory/analyzers/inbox/{message_id}/reviews/` | Scoped eligible technologist or Pathologist with analyzers.review and laboratory.worklist_read | 201, 401, 403, 404, 400, 409, 503 |
| GET | `/api/v1/laboratory/catalogue/` | Staff JWT and laboratory.catalog_read, with additional facility authority for drafts | 200, 401, 403, 404 |
| GET | `/api/v1/laboratory/catalogue/categories/` | Staff JWT and laboratory.catalog_read, with additional facility authority for drafts | 200, 401, 403, 404 |
| POST | `/api/v1/laboratory/catalogue/categories/` | Staff JWT and facility-wide laboratory.catalog_configure | 201, 401, 403, 404, 400, 409 |
| PATCH | `/api/v1/laboratory/catalogue/categories/{row_id}/` | Staff JWT and facility-wide laboratory.catalog_configure | 200, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/catalogue/readiness/` | Staff JWT and laboratory.catalog_read, with additional facility authority for drafts | 200, 401, 403, 404 |
| POST | `/api/v1/laboratory/catalogue/tests/` | Staff JWT and facility-wide laboratory.catalog_configure | 201, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/catalogue/tests/{test_id}/versions/` | Staff JWT and laboratory.catalog_read, with additional facility authority for drafts | 200, 401, 403, 404 |
| POST | `/api/v1/laboratory/catalogue/tests/{test_id}/versions/` | Staff JWT and facility-wide laboratory.catalog_configure | 201, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/catalogue/units/` | Staff JWT and laboratory.catalog_read, with additional facility authority for drafts | 200, 401, 403, 404 |
| POST | `/api/v1/laboratory/catalogue/units/` | Staff JWT and facility-wide laboratory.catalog_configure | 201, 401, 403, 404, 400, 409 |
| PATCH | `/api/v1/laboratory/catalogue/units/{row_id}/` | Staff JWT and facility-wide laboratory.catalog_configure | 200, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/catalogue/versions/{version_id}/` | Staff JWT and laboratory.catalog_read, with additional facility authority for drafts | 200, 401, 403, 404 |
| PATCH | `/api/v1/laboratory/catalogue/versions/{version_id}/` | Staff JWT and facility-wide laboratory.catalog_configure | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/catalogue/versions/{version_id}/publish/` | Staff JWT, facility-wide laboratory.catalog_approve and eligible Pathologist | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/catalogue/versions/{version_id}/retire/` | Staff JWT, facility-wide laboratory.catalog_approve and eligible Pathologist | 200, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/collection/` | Synthetic staff JWT and scoped laboratory.collect with current collection credentials | 200, 401, 403, 404, 400 |
| GET | `/api/v1/laboratory/critical-notifications/` | Scoped laboratory.critical_notify and worklist_read or laboratory.critical_ack and exact recipient scope | 200, 401, 403, 404, 400 |
| GET | `/api/v1/laboratory/critical-notifications/{notification_id}/` | Scoped laboratory.critical_notify and worklist_read or laboratory.critical_ack and exact recipient scope | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/critical-notifications/{notification_id}/acknowledge/` | Synthetic staff JWT, scoped laboratory.critical_ack and exact originally delivered Doctor recipient | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/critical-notifications/{notification_id}/communicate/` | Eligible performing-lab professional with scoped laboratory.critical_notify and worklist_read | 200, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/critical-notifications/{notification_id}/history/` | Scoped laboratory.critical_notify and worklist_read or laboratory.critical_ack and exact recipient scope | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/device/inbox/` | Dedicated scoped synthetic analyzer credential; no staff or patient token | 200, 202, 400, 401, 403, 409, 413, 415, 429, 503 |
| GET | `/api/v1/laboratory/instruments/` | Scoped staff with analyzers.configure or analyzers.approve_profile; device metadata only | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/instruments/` | Scoped staff with analyzers.configure | 201, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/instruments/{instrument_id}/` | Scoped staff with analyzers.configure or analyzers.approve_profile; device metadata only | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/instruments/{instrument_id}/credentials/rotate/` | Scoped staff with analyzers.configure | 201, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/instruments/{instrument_id}/credentials/{credential_id}/revoke/` | Scoped staff with analyzers.configure | 200, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/instruments/{instrument_id}/profiles/` | Scoped staff with analyzers.configure or analyzers.approve_profile; device metadata only | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/instruments/{instrument_id}/profiles/` | Scoped staff with analyzers.configure | 201, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/instruments/{instrument_id}/profiles/{profile_id}/activate/` | Scoped Pathologist with analyzers.approve_profile and independent approval | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/instruments/{instrument_id}/suspend/` | Scoped staff with analyzers.configure | 200, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/items/{item_id}/` | Synthetic staff JWT, eligible performing-lab professional and laboratory.worklist_read | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/items/{item_id}/claim/` | Synthetic staff JWT and Lab technologist with scoped laboratory.worklist_read and laboratory.result_enter | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/items/{item_id}/reassign/` | Synthetic staff JWT and Pathologist with scoped laboratory.worklist_read and laboratory.worklist_assign | 200, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/items/{item_id}/results/` | Synthetic staff JWT, eligible performing-lab professional and laboratory.worklist_read | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/items/{item_id}/results/` | Synthetic staff JWT and Lab technologist with scoped laboratory.worklist_read and laboratory.result_enter | 201, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/orders/` | Synthetic staff JWT and scoped laboratory.clinical_read or laboratory.worklist_read | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/orders/` | Synthetic staff JWT, ordering Doctor, laboratory.order_place and clinical_read | 201, 401, 403, 404, 400, 409, 200 |
| GET | `/api/v1/laboratory/orders/encounters/{encounter_id}/catalogue/` | Synthetic staff JWT and scoped laboratory.clinical_read or laboratory.worklist_read | 200 |
| GET | `/api/v1/laboratory/orders/encounters/{encounter_id}/reports/` | Scoped synthetic Pathologist with laboratory.report_prepare | 200 |
| GET | `/api/v1/laboratory/orders/encounters/{encounter_id}/reports/{version_id}/pdf/` | Synthetic staff JWT and scoped laboratory.clinical_read or laboratory.worklist_read | 200 |
| GET | `/api/v1/laboratory/orders/{order_id}/` | Synthetic staff JWT and scoped laboratory.clinical_read or laboratory.worklist_read | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/orders/{order_id}/cancel/` | Synthetic staff JWT, performing lab, laboratory.order_disposition and worklist_read | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/orders/{order_id}/collect/` | Synthetic staff JWT and scoped laboratory.collect with current collection credentials | 201, 401, 403, 404, 400, 409, 200 |
| GET | `/api/v1/laboratory/orders/{order_id}/reports/` | Scoped synthetic Pathologist with laboratory.report_prepare | 200, 401, 403, 404, 400, 503 |
| POST | `/api/v1/laboratory/orders/{order_id}/reports/` | Scoped synthetic Pathologist with laboratory.report_prepare | 201, 401, 403, 404, 400, 409, 503, 200 |
| POST | `/api/v1/laboratory/orders/{order_id}/request-cancellation/` | Synthetic staff JWT, own order, laboratory.order_cancel_request and clinical_read | 200, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/receiving/` | Synthetic staff JWT and scoped laboratory.specimen_disposition | 200, 401, 403, 404, 400 |
| GET | `/api/v1/laboratory/report-versions/{version_id}/` | Scoped synthetic Pathologist with laboratory.report_internal_read | 200, 401, 403, 404, 400, 503 |
| POST | `/api/v1/laboratory/report-versions/{version_id}/disclose-to-portal/` | Scoped synthetic Pathologist with laboratory.report_disclose and exact current issue | 200, 401, 403, 404, 400, 409, 503 |
| POST | `/api/v1/laboratory/report-versions/{version_id}/generate/` | Scoped synthetic Pathologist with laboratory.report_prepare | 200, 401, 403, 404, 400, 409, 503, 202 |
| POST | `/api/v1/laboratory/report-versions/{version_id}/issue/` | Scoped synthetic Pathologist with laboratory.report_issue | 200, 401, 403, 404, 400, 409, 503 |
| GET | `/api/v1/laboratory/report-versions/{version_id}/lifecycle/` | Scoped synthetic Pathologist with internal read or a report lifecycle grant | 200, 401, 403, 404, 400, 503 |
| GET | `/api/v1/laboratory/report-versions/{version_id}/pdf/` | Scoped synthetic Pathologist with laboratory.report_internal_read | 401, 403, 404, 400, 409, 503, 200 |
| POST | `/api/v1/laboratory/report-versions/{version_id}/withdraw/` | Scoped synthetic Pathologist with laboratory.report_amend | 200, 401, 403, 404, 400, 409, 503 |
| POST | `/api/v1/laboratory/report-versions/{version_id}/withdraw/preview/` | Scoped synthetic Pathologist with laboratory.report_amend | 200, 401, 403, 404, 400, 409, 503 |
| GET | `/api/v1/laboratory/reports/` | Scoped synthetic Pathologist with laboratory.report_internal_read | 200, 401, 403, 404, 400, 503 |
| GET | `/api/v1/laboratory/reports/{report_id}/` | Scoped synthetic Pathologist with laboratory.report_internal_read | 200, 401, 403, 404, 400, 503 |
| POST | `/api/v1/laboratory/reports/{report_id}/amendments/` | Scoped synthetic Pathologist with laboratory.report_amend | 200, 401, 403, 404, 400, 409, 503 |
| GET | `/api/v1/laboratory/reports/{report_id}/lifecycle-history/` | Scoped synthetic Pathologist with laboratory.report_history | 200, 401, 403, 404, 400, 503 |
| GET | `/api/v1/laboratory/reports/{report_id}/versions/` | Scoped synthetic Pathologist with laboratory.report_internal_read | 200, 401, 403, 404, 400, 503 |
| GET | `/api/v1/laboratory/results/{result_id}/` | Synthetic staff JWT, eligible performing-lab professional and laboratory.worklist_read | 200, 401, 403, 404, 400 |
| PATCH | `/api/v1/laboratory/results/{result_id}/` | Synthetic staff JWT and Lab technologist with scoped laboratory.worklist_read and laboratory.result_enter | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/results/{result_id}/authorize/` | Scoped laboratory.result_authorize and independent Pathologist | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/results/{result_id}/authorize/preview/` | Scoped laboratory.result_authorize and independent Pathologist | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/results/{result_id}/critical-notifications/` | Eligible performing-lab professional with scoped laboratory.critical_notify and worklist_read | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/results/{result_id}/return/` | Independent reviewer with scoped result_verify for submitted or result_authorize for verified | 200, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/results/{result_id}/reviews/` | Synthetic staff JWT, eligible performing-lab professional and laboratory.worklist_read | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/results/{result_id}/submit/` | Synthetic staff JWT and Lab technologist with scoped laboratory.worklist_read and laboratory.result_enter | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/results/{result_id}/verify/` | Scoped laboratory.result_verify and independent Lab technologist | 200, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/review-worklist/` | Synthetic staff JWT and scoped laboratory.worklist_read plus result_verify or result_authorize | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/specimens/lookup/` | Synthetic staff JWT with scoped laboratory.collect or laboratory.specimen_disposition | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/specimens/{specimen_id}/accept/` | Synthetic staff JWT and scoped laboratory.specimen_disposition | 200, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/specimens/{specimen_id}/history/` | Synthetic staff JWT and scoped laboratory.specimen_disposition | 200, 401, 403, 404, 400 |
| POST | `/api/v1/laboratory/specimens/{specimen_id}/invalidate/` | Synthetic staff JWT and scoped laboratory.specimen_disposition | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/specimens/{specimen_id}/label/` | Synthetic staff JWT and scoped laboratory.collect with current collection credentials | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/specimens/{specimen_id}/label/reprint/` | Synthetic staff JWT and scoped laboratory.collect with current collection credentials | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/specimens/{specimen_id}/receive/` | Synthetic staff JWT and scoped laboratory.specimen_disposition | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/specimens/{specimen_id}/recollect/` | Synthetic staff JWT and scoped laboratory.specimen_disposition | 200, 401, 403, 404, 400, 409 |
| POST | `/api/v1/laboratory/specimens/{specimen_id}/reject/` | Synthetic staff JWT and scoped laboratory.specimen_disposition | 200, 401, 403, 404, 400, 409 |
| GET | `/api/v1/laboratory/worklists/` | Synthetic staff JWT, eligible performing-lab professional and laboratory.worklist_read | 200, 401, 403, 404, 400 |
| GET | `/api/v1/modules/` | admin.read; additional scope and superuser checks where applicable | 200 |
| PATCH | `/api/v1/modules/{code}/` | admin.write and applicable delegation or facility-wide checks | 200 |
| GET | `/api/v1/patient-access/departments/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/patient-access/grants/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/patient-access/grants/{row_id}/preview/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/patient-access/grants/{row_id}/revoke/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/patient-access/requests/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/patient-access/requests/create/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/patient-access/requests/preview/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/patient-access/requests/{row_id}/decide/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/patient-access/requests/{row_id}/preview/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/patients/` | registration.read | 200 |
| POST | `/api/v1/patients/` | registration.write | 201 |
| GET | `/api/v1/patients/merge-history/lookup/` | registration.read | 200 |
| GET | `/api/v1/patients/merge-requests/` | registration.read | 200 |
| POST | `/api/v1/patients/merge-requests/{request_id}/approve/` | registration.write | 200 |
| POST | `/api/v1/patients/merge-requests/{request_id}/preview/` | registration.write | 200 |
| GET | `/api/v1/patients/registration-options/` | registration.read | 200 |
| GET | `/api/v1/patients/search/` | registration.read | 200 |
| GET | `/api/v1/patients/{patient_id}/` | registration.read | 200 |
| PATCH | `/api/v1/patients/{patient_id}/` | registration.write | 200 |
| POST | `/api/v1/patients/{patient_id}/correction-preview/` | registration.write | 200 |
| GET | `/api/v1/patients/{patient_id}/corrections/` | registration.read | 200 |
| GET | `/api/v1/patients/{patient_id}/duplicates/` | registration.read | 200 |
| GET | `/api/v1/patients/{patient_id}/merge-history/` | registration.read | 200 |
| POST | `/api/v1/patients/{patient_id}/merge-preview/` | registration.write | 200 |
| POST | `/api/v1/patients/{patient_id}/merge-requests/` | registration.write | 200 |
| GET | `/api/v1/permissions/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/portal/accounts/{id}/lifecycle/{action}/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/accounts/{id}/lifecycle/{action}/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| GET | `/api/v1/portal/appointments/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/appointments/` | Patient JWT, verified ownership, configured facility and portal module | 201 |
| GET | `/api/v1/portal/appointments/{appointment_id}/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/appointments/{appointment_id}/cancel/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/appointments/{appointment_id}/pay/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| GET | `/api/v1/portal/capabilities/` | Public or challenge holder; facility, module and OTP checks | 200 |
| GET | `/api/v1/portal/consents/{id}/withdraw/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/consents/{id}/withdraw/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| GET | `/api/v1/portal/doctors/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| GET | `/api/v1/portal/lab-reports/` | Patient OTP JWT, active portal-link consent and exact current issued and cleared synthetic report at the configured facility | 200, 400, 401, 403, 404, 429, 503 |
| GET | `/api/v1/portal/lab-reports/{version_id}/` | Patient OTP JWT, active portal-link consent and exact current issued and cleared synthetic report at the configured facility | 200, 400, 401, 403, 404, 429, 503 |
| GET | `/api/v1/portal/lab-reports/{version_id}/pdf/` | Patient OTP JWT, active portal-link consent and exact current issued and cleared synthetic report at the configured facility | 200, 400, 401, 403, 404, 429, 503 |
| POST | `/api/v1/portal/link/` | Public or challenge holder; facility, module and OTP checks | 202 |
| POST | `/api/v1/portal/login/` | Public or challenge holder; facility, module and OTP checks | 202 |
| GET | `/api/v1/portal/me/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/otp/verify/` | Public or challenge holder; facility, module and OTP checks | 200 |
| GET | `/api/v1/portal/patients/{patient_id}/account-status/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| GET | `/api/v1/portal/patients/{patient_id}/consents/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/patients/{patient_id}/consents/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| POST | `/api/v1/portal/recovery/{patient_id}/` | Staff JWT, registration.write and portal.recover_account, facility-wide | 201 |
| POST | `/api/v1/portal/register/` | Public or challenge holder; facility, module and OTP checks | 202 |
| GET | `/api/v1/portal/slots/free/` | Patient JWT, verified ownership, configured facility and portal module | 200 |
| GET | `/api/v1/queue/board/{code}/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/queue/boards/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/queue/boards/` | admin.read; additional scope and superuser checks where applicable | 201 |
| GET | `/api/v1/queue/boards/{id}/` | admin.read; additional scope and superuser checks where applicable | 200 |
| PATCH | `/api/v1/queue/boards/{id}/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/queue/boards/{id}/new-code/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/queue/dashboard-summary/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/queue/doctor/call-next/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/queue/doctor/tickets/{ticket_id}/{action_name}/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/queue/doctor/today/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/queue/ticket/{code}/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/queue/walk-in/discovery/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/queue/walk-in/next-session/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/queue/walk-in/tickets/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/queue/walk-in/tickets/` | admin.read; additional scope and superuser checks where applicable | 201 |
| GET | `/api/v1/queue/walk-in/tickets/filter-options/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/queue/walk-in/tickets/{id}/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/queue/walk-in/tickets/{id}/cancel/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/queue/walk-in/tickets/{id}/check-in/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/queue/walk-in/tickets/{id}/print/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/rbac/check/` | Staff JWT; own effective access | 200 |
| GET | `/api/v1/rbac/matrix/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/rbac/workspace/history/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/rbac/workspace/security-events/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/role-assignments/` | admin.read; additional scope and superuser checks where applicable | 200 |
| POST | `/api/v1/role-assignments/create/` | admin.write and applicable delegation or facility-wide checks | 200 |
| DELETE | `/api/v1/role-assignments/{assignment_id}/` | admin.write and applicable delegation or facility-wide checks | 204 |
| GET | `/api/v1/role-permission-changes/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/roles/` | admin.read; additional scope and superuser checks where applicable | 200 |
| PUT | `/api/v1/roles/{role_name}/permissions/` | System superuser; global role definition | 200 |
| GET | `/api/v1/scheduling/appointments/` | appointments.read | 200 |
| POST | `/api/v1/scheduling/appointments/` | appointments.write | 201 |
| GET | `/api/v1/scheduling/appointments/filter-options/` | appointments.read | 200 |
| GET | `/api/v1/scheduling/appointments/{id}/` | appointments.read | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/cancel/` | appointments.write | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/check-in/` | appointments.write | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/complete/` | emr.write and own practitioner | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/confirm/` | appointments.write | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/no-show/` | appointments.write | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/reschedule/` | appointments.write | 200 |
| POST | `/api/v1/scheduling/appointments/{id}/start-consultation/` | emr.write and own practitioner | 200 |
| GET | `/api/v1/scheduling/departments/` | appointments.read | 200 |
| GET | `/api/v1/scheduling/practitioners/` | appointments.read | 200 |
| GET | `/api/v1/scheduling/schedules/{id}/lifecycle/{action}/` | appointments.read | 200 |
| POST | `/api/v1/scheduling/schedules/{id}/lifecycle/{action}/` | appointments.write | 200 |
| GET | `/api/v1/scheduling/schedules/{id}/slots/` | appointments.read | 200 |
| GET | `/api/v1/scheduling/slots/free-range/` | appointments.read | 200 |
| GET | `/api/v1/scheduling/slots/free/` | appointments.read | 200 |
| GET | `/api/v1/scheduling/slots/{id}/lifecycle/{action}/` | appointments.read | 200 |
| POST | `/api/v1/scheduling/slots/{id}/lifecycle/{action}/` | appointments.write | 200 |
| GET | `/api/v1/security-events/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/staff/` | admin.read; additional scope and superuser checks where applicable | 200 |
| GET | `/api/v1/staff/accounts/` | admin.write and delegated staff scope | 200 |
| POST | `/api/v1/staff/accounts/` | admin.write and delegated staff scope | 201 |
| PATCH | `/api/v1/staff/accounts/{staff_code}/` | admin.write and delegated staff scope | 200 |
| GET | `/api/v1/staff/accounts/{staff_code}/lifecycle/{action}/` | admin.write and delegated staff scope | 200 |
| POST | `/api/v1/staff/accounts/{staff_code}/lifecycle/{action}/` | admin.write and delegated staff scope | 200 |
| POST | `/api/v1/staff/accounts/{staff_code}/password-reset-link/` | admin.write and delegated staff scope | 200 |
| POST | `/api/v1/staff/accounts/{staff_code}/revoke-sessions/` | admin.write and delegated staff scope | 204 |
| POST | `/api/v1/staff/accounts/{staff_code}/setup-link/` | admin.write and delegated staff scope | 200 |
| PATCH | `/api/v1/staff/accounts/{staff_code}/status/` | admin.write and delegated staff scope | 200 |

## Response and request schemas

### GET `/api/schema/`

Parameters: `format` (query), `lang` (query).

- 200: `inline / empty`

### POST `/api/v1/auth/login/`

Request schema: `StaffStatusToken`.

- 200: `StaffStatusToken`

### POST `/api/v1/auth/logout/`

Request schema: `SessionLogout`.

- 200: `SessionLogout`

### GET `/api/v1/auth/me/`

- 200: `Me`

### POST `/api/v1/auth/password/change/`

Request schema: `PasswordChange`.

- 204: `inline / empty`

### POST `/api/v1/auth/password/setup/`

Request schema: `PasswordSetup`.

- 200: `PasswordSetupSession`
- 204: `inline / empty`

### POST `/api/v1/auth/refresh/`

Request schema: `SessionRefresh`.

- 200: `SessionRefresh`

### GET `/api/v1/clinical-setup/departments/`

- 200: `inline / empty`

### GET `/api/v1/clinical-setup/my-sessions/`

- 200: `inline / empty`

### GET `/api/v1/clinical-setup/practitioners/`

- 200: `inline / empty`

### POST `/api/v1/clinical-setup/practitioners/`

Request schema: `PractitionerSetup`.

- 201: `PractitionerReadiness`

### GET `/api/v1/clinical-setup/schedules/`

- 200: `inline / empty`

### POST `/api/v1/clinical-setup/schedules/`

Request schema: `ScheduleSetup`.

- 200: `ClinicalScheduleSaved`
- 201: `ClinicalScheduleSaved`

### GET `/api/v1/departments/`

- 200: `inline / empty`

### POST `/api/v1/departments/create/`

Request schema: `DepartmentCreate`.

- 201: `CategoryOption`

### GET `/api/v1/departments/{department_id}/lifecycle/{action}/`

Parameters: `action` (path, required), `department_id` (path, required).

- 200: `LifecyclePreview`

### POST `/api/v1/departments/{department_id}/lifecycle/{action}/`

Request schema: `LifecycleInput`.

Parameters: `action` (path, required), `department_id` (path, required).

- 200: `LifecycleResult`

### GET `/api/v1/emr/diagnosis-codes/`

Parameters: `q` (query, required), `system` (query).

- 200: `inline / empty`

### GET `/api/v1/emr/diagnosis-codes{format}`

Parameters: `format` (path, required), `q` (query, required), `system` (query).

- 200: `inline / empty`

### GET `/api/v1/emr/encounters/`

Parameters: `appointment` (query), `patient` (query), `status` (query), `walk_in_ticket` (query).

- 200: `inline / empty`

### GET `/api/v1/emr/encounters/history/`

Parameters: `before` (query), `limit` (query), `patient` (query, required).

- 200: `inline / empty`

### GET `/api/v1/emr/encounters/history{format}`

Parameters: `before` (query), `format` (path, required), `limit` (query), `patient` (query, required).

- 200: `inline / empty`

### GET `/api/v1/emr/encounters/{id}/`

Parameters: `id` (path, required).

- 200: `Encounter`

### GET `/api/v1/emr/encounters/{id}/diagnoses/`

Parameters: `id` (path, required).

- 200: `inline / empty`

### POST `/api/v1/emr/encounters/{id}/diagnoses/`

Request schema: `DiagnosisInput`.

Parameters: `id` (path, required).

- 201: `Diagnosis`

### POST `/api/v1/emr/encounters/{id}/diagnoses/{diagnosis_id}/remove/`

Request schema: `DiagnosisRemoveInput`.

Parameters: `diagnosis_id` (path, required), `id` (path, required).

- 200: `Diagnosis`

### POST `/api/v1/emr/encounters/{id}/diagnoses/{diagnosis_id}/remove{format}`

Request schema: `DiagnosisRemoveInput`.

Parameters: `diagnosis_id` (path, required), `format` (path, required), `id` (path, required).

- 200: `Diagnosis`

### GET `/api/v1/emr/encounters/{id}/diagnoses{format}`

Parameters: `format` (path, required), `id` (path, required).

- 200: `inline / empty`

### POST `/api/v1/emr/encounters/{id}/diagnoses{format}`

Request schema: `DiagnosisInput`.

Parameters: `format` (path, required), `id` (path, required).

- 201: `Diagnosis`

### GET `/api/v1/emr/encounters/{id}/note/`

Parameters: `id` (path, required).

- 200: `ClinicalNote`

### PUT `/api/v1/emr/encounters/{id}/note/`

Request schema: `NoteDraftInput`.

Parameters: `id` (path, required).

- 200: `ClinicalNote`

### POST `/api/v1/emr/encounters/{id}/note/addenda/`

Request schema: `NoteAddendumInput`.

Parameters: `id` (path, required).

- 201: `NoteAddendum`

### POST `/api/v1/emr/encounters/{id}/note/addenda{format}`

Request schema: `NoteAddendumInput`.

Parameters: `format` (path, required), `id` (path, required).

- 201: `NoteAddendum`

### POST `/api/v1/emr/encounters/{id}/note/sign/`

Request schema: `NoteSignInput`.

Parameters: `id` (path, required).

- 200: `ClinicalNote`

### POST `/api/v1/emr/encounters/{id}/note/sign{format}`

Request schema: `NoteSignInput`.

Parameters: `format` (path, required), `id` (path, required).

- 200: `ClinicalNote`

### GET `/api/v1/emr/encounters/{id}/note{format}`

Parameters: `format` (path, required), `id` (path, required).

- 200: `ClinicalNote`

### PUT `/api/v1/emr/encounters/{id}/note{format}`

Request schema: `NoteDraftInput`.

Parameters: `format` (path, required), `id` (path, required).

- 200: `ClinicalNote`

### GET `/api/v1/emr/encounters/{id}/prescriptions/`

Parameters: `id` (path, required).

- 200: `inline / empty`

### POST `/api/v1/emr/encounters/{id}/prescriptions/`

Request schema: `PrescriptionInput`.

Parameters: `id` (path, required).

- 201: `Prescription`

### POST `/api/v1/emr/encounters/{id}/prescriptions/{prescription_id}/cancel/`

Request schema: `PrescriptionCancelInput`.

Parameters: `id` (path, required), `prescription_id` (path, required).

- 200: `Prescription`

### POST `/api/v1/emr/encounters/{id}/prescriptions/{prescription_id}/cancel{format}`

Request schema: `PrescriptionCancelInput`.

Parameters: `format` (path, required), `id` (path, required), `prescription_id` (path, required).

- 200: `Prescription`

### GET `/api/v1/emr/encounters/{id}/prescriptions{format}`

Parameters: `format` (path, required), `id` (path, required).

- 200: `inline / empty`

### POST `/api/v1/emr/encounters/{id}/prescriptions{format}`

Request schema: `PrescriptionInput`.

Parameters: `format` (path, required), `id` (path, required).

- 201: `Prescription`

### GET `/api/v1/emr/encounters/{id}/vitals/`

Parameters: `id` (path, required).

- 200: `inline / empty`

### POST `/api/v1/emr/encounters/{id}/vitals/`

Request schema: `VitalsInput`.

Parameters: `id` (path, required).

- 201: `Vitals`

### GET `/api/v1/emr/encounters/{id}/vitals{format}`

Parameters: `format` (path, required), `id` (path, required).

- 200: `inline / empty`

### POST `/api/v1/emr/encounters/{id}/vitals{format}`

Request schema: `VitalsInput`.

Parameters: `format` (path, required), `id` (path, required).

- 201: `Vitals`

### GET `/api/v1/emr/encounters/{id}{format}`

Parameters: `format` (path, required), `id` (path, required).

- 200: `Encounter`

### GET `/api/v1/emr/encounters{format}`

Parameters: `appointment` (query), `format` (path, required), `patient` (query), `status` (query), `walk_in_ticket` (query).

- 200: `inline / empty`

### GET `/api/v1/facilities/`

- 200: `inline / empty`

### POST `/api/v1/facilities/`

Request schema: `Facility`.

- 201: `Facility`

### GET `/api/v1/facilities/{facility_id}/lifecycle/{action}/`

Parameters: `action` (path, required), `facility_id` (path, required).

- 200: `LifecyclePreview`

### POST `/api/v1/facilities/{facility_id}/lifecycle/{action}/`

Request schema: `LifecycleInput`.

Parameters: `action` (path, required), `facility_id` (path, required).

- 200: `LifecycleResult`

### GET `/api/v1/health/`

- 200: `HealthResponse`

### GET `/api/v1/laboratory/analyzers/inbox/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `instrument_id` (query), `page` (query), `page_size` (query), `status` (query).

- 200: `PaginatedMessageDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 503: `inline / empty`

### GET `/api/v1/laboratory/analyzers/inbox/{message_id}/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `message_id` (path, required).

- 200: `MessageDetail`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 503: `inline / empty`

### POST `/api/v1/laboratory/analyzers/inbox/{message_id}/import/`

Request schema: `ImportInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `message_id` (path, required).

- 201: `ImportData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`
- 503: `inline / empty`

### GET `/api/v1/laboratory/analyzers/inbox/{message_id}/reviews/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `message_id` (path, required), `page` (query), `page_size` (query).

- 200: `PaginatedReviewDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 503: `inline / empty`

### POST `/api/v1/laboratory/analyzers/inbox/{message_id}/reviews/`

Request schema: `ReviewInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `message_id` (path, required).

- 201: `ReviewData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`
- 503: `inline / empty`

### GET `/api/v1/laboratory/catalogue/`

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header), `category_id` (query), `code` (query), `page` (query), `page_size` (query), `scope` (query).

- 200: `PaginatedVersionSummaryList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`

### GET `/api/v1/laboratory/catalogue/categories/`

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header), `page` (query), `page_size` (query).

- 200: `PaginatedCategoryDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`

### POST `/api/v1/laboratory/catalogue/categories/`

Request schema: `CategoryInput`.

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header).

- 201: `CategoryData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### PATCH `/api/v1/laboratory/catalogue/categories/{row_id}/`

Request schema: `PatchedCategoryEditInput`.

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header), `row_id` (path, required).

- 200: `CategoryData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/catalogue/readiness/`

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header).

- 200: `ReadinessData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`

### POST `/api/v1/laboratory/catalogue/tests/`

Request schema: `TestInput`.

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header).

- 201: `VersionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/catalogue/tests/{test_id}/versions/`

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header), `page` (query), `page_size` (query), `test_id` (path, required).

- 200: `PaginatedVersionSummaryList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`

### POST `/api/v1/laboratory/catalogue/tests/{test_id}/versions/`

Request schema: `DefinitionInput`.

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header), `test_id` (path, required).

- 201: `VersionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/catalogue/units/`

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header), `page` (query), `page_size` (query).

- 200: `PaginatedUnitDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`

### POST `/api/v1/laboratory/catalogue/units/`

Request schema: `UnitInput`.

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header).

- 201: `UnitData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### PATCH `/api/v1/laboratory/catalogue/units/{row_id}/`

Request schema: `PatchedUnitEditInput`.

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header), `row_id` (path, required).

- 200: `UnitData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/catalogue/versions/{version_id}/`

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header), `version_id` (path, required).

- 200: `VersionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`

### PATCH `/api/v1/laboratory/catalogue/versions/{version_id}/`

Request schema: `PatchedDraftEditInput`.

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header), `version_id` (path, required).

- 200: `VersionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/catalogue/versions/{version_id}/publish/`

Request schema: `PublicationInput`.

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header), `version_id` (path, required).

- 200: `VersionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/catalogue/versions/{version_id}/retire/`

Request schema: `RetirementInput`.

Parameters: `X-Department-Code` (header), `X-Facility-Code` (header), `version_id` (path, required).

- 200: `VersionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/collection/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `order_id` (query), `page` (query), `page_size` (query).

- 200: `PaginatedCollectionTaskDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### GET `/api/v1/laboratory/critical-notifications/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `accession` (query), `audience` (query), `created_from` (query), `created_through` (query), `facility_code` (query), `outcome` (query), `page` (query), `page_size` (query), `performing_department_id` (query), `recipient_id` (query), `status` (query).

- 200: `PaginatedCriticalNotificationDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### GET `/api/v1/laboratory/critical-notifications/{notification_id}/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `audience` (query), `notification_id` (path, required).

- 200: `CriticalNotificationData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/critical-notifications/{notification_id}/acknowledge/`

Request schema: `CriticalCommandInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `notification_id` (path, required).

- 200: `CriticalHistoryData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/critical-notifications/{notification_id}/communicate/`

Request schema: `CriticalCommunicateInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `notification_id` (path, required).

- 200: `CriticalHistoryData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/critical-notifications/{notification_id}/history/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `audience` (query), `notification_id` (path, required), `page` (query), `page_size` (query).

- 200: `PaginatedCriticalHistoryDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/device/inbox/`

Request schema: `SyntheticWireInput`.

- 200: `ReceiptData`
- 202: `ReceiptData`
- 400: `inline / empty`
- 401: `inline / empty`
- 403: `inline / empty`
- 409: `ReceiptData`
- 413: `inline / empty`
- 415: `inline / empty`
- 429: `inline / empty`
- 503: `inline / empty`

### GET `/api/v1/laboratory/instruments/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `page` (query), `page_size` (query), `q` (query), `status` (query).

- 200: `PaginatedInstrumentDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/instruments/`

Request schema: `InstrumentInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header).

- 201: `InstrumentData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/instruments/{instrument_id}/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `instrument_id` (path, required).

- 200: `InstrumentDetail`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/instruments/{instrument_id}/credentials/rotate/`

Request schema: `RotationInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `instrument_id` (path, required).

- 201: `RotationData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/instruments/{instrument_id}/credentials/{credential_id}/revoke/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `credential_id` (path, required), `instrument_id` (path, required).

- 200: `CredentialData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/instruments/{instrument_id}/profiles/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `instrument_id` (path, required), `page` (query), `page_size` (query).

- 200: `PaginatedProfileDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/instruments/{instrument_id}/profiles/`

Request schema: `ProfileInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `instrument_id` (path, required).

- 201: `ProfileData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/instruments/{instrument_id}/profiles/{profile_id}/activate/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `instrument_id` (path, required), `profile_id` (path, required).

- 200: `ProfileData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/instruments/{instrument_id}/suspend/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `instrument_id` (path, required).

- 200: `InstrumentData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/items/{item_id}/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `item_id` (path, required).

- 200: `BenchDetailData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/items/{item_id}/claim/`

Request schema: `RevisionInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `item_id` (path, required).

- 200: `BenchDetailData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/items/{item_id}/reassign/`

Request schema: `BenchAssignmentInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `item_id` (path, required).

- 200: `BenchDetailData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/items/{item_id}/results/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `item_id` (path, required), `page` (query), `page_size` (query).

- 200: `PaginatedResultDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/items/{item_id}/results/`

Request schema: `RevisionInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `item_id` (path, required).

- 201: `ResultData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/orders/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `accession` (query), `encounter_id` (query), `page` (query), `page_size` (query), `priority` (query), `scope` (query, required), `status` (query).

- 200: `PaginatedOrderSummaryList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/orders/`

Request schema: `SubmitOrder`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header).

- 201: `OrderData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`
- 200: `OrderData`

### GET `/api/v1/laboratory/orders/encounters/{encounter_id}/catalogue/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `encounter_id` (path, required).

- 200: `inline / empty`

### GET `/api/v1/laboratory/orders/encounters/{encounter_id}/reports/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `encounter_id` (path, required).

- 200: `inline / empty`

### GET `/api/v1/laboratory/orders/encounters/{encounter_id}/reports/{version_id}/pdf/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `encounter_id` (path, required), `version_id` (path, required).

- 200: `inline / empty`

### GET `/api/v1/laboratory/orders/{order_id}/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `order_id` (path, required), `scope` (query, required).

- 200: `OrderData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/orders/{order_id}/cancel/`

Request schema: `RevisionInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `order_id` (path, required).

- 200: `OrderData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/orders/{order_id}/collect/`

Request schema: `CollectInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `order_id` (path, required).

- 201: `CollectionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`
- 200: `CollectionData`

### GET `/api/v1/laboratory/orders/{order_id}/reports/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `order_id` (path, required).

- 200: `ReportReadinessData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 503: `inline / empty`

### POST `/api/v1/laboratory/orders/{order_id}/reports/`

Request schema: `ReportPrepareInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `order_id` (path, required).

- 201: `ReportVersionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`
- 503: `inline / empty`
- 200: `ReportVersionData`

### POST `/api/v1/laboratory/orders/{order_id}/request-cancellation/`

Request schema: `RequestOrderCancellation`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `order_id` (path, required).

- 200: `OrderData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/receiving/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `page` (query), `page_size` (query), `status` (query).

- 200: `PaginatedSpecimenDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### GET `/api/v1/laboratory/report-versions/{version_id}/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `version_id` (path, required).

- 200: `ReportDetailData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 503: `inline / empty`

### POST `/api/v1/laboratory/report-versions/{version_id}/disclose-to-portal/`

Request schema: `ReportDiscloseInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `version_id` (path, required).

- 200: `ReportPublicationData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`
- 503: `inline / empty`

### POST `/api/v1/laboratory/report-versions/{version_id}/generate/`

Request schema: `ReportGenerateInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `version_id` (path, required).

- 200: `ReportArtifactData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`
- 503: `inline / empty`
- 202: `ReportArtifactData`

### POST `/api/v1/laboratory/report-versions/{version_id}/issue/`

Request schema: `ReportIssueInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `version_id` (path, required).

- 200: `ReportPublicationData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`
- 503: `inline / empty`

### GET `/api/v1/laboratory/report-versions/{version_id}/lifecycle/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `version_id` (path, required).

- 200: `ReportLifecycleData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 503: `inline / empty`

### GET `/api/v1/laboratory/report-versions/{version_id}/pdf/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `version_id` (path, required).

- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`
- 503: `inline / empty`
- 200: `inline / empty`

### POST `/api/v1/laboratory/report-versions/{version_id}/withdraw/`

Request schema: `ReportWithdrawalInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `version_id` (path, required).

- 200: `ReportPublicationData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`
- 503: `inline / empty`

### POST `/api/v1/laboratory/report-versions/{version_id}/withdraw/preview/`

Request schema: `ReportWithdrawalPreviewInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `version_id` (path, required).

- 200: `ReportWithdrawalPreviewData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`
- 503: `inline / empty`

### GET `/api/v1/laboratory/reports/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `accession` (query), `artifact_status` (query), `page` (query), `page_size` (query), `performing_department_id` (query), `prepared_from` (query), `prepared_through` (query), `ready` (query), `report_number` (query).

- 200: `PaginatedReportIdentityDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 503: `inline / empty`

### GET `/api/v1/laboratory/reports/{report_id}/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `report_id` (path, required).

- 200: `ReportIdentityData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 503: `inline / empty`

### POST `/api/v1/laboratory/reports/{report_id}/amendments/`

Request schema: `ReportAmendInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `report_id` (path, required).

- 200: `ReportPublicationData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`
- 503: `inline / empty`

### GET `/api/v1/laboratory/reports/{report_id}/lifecycle-history/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `page` (query), `page_size` (query), `report_id` (path, required).

- 200: `PaginatedReportPublicationDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 503: `inline / empty`

### GET `/api/v1/laboratory/reports/{report_id}/versions/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `page` (query), `page_size` (query), `report_id` (path, required).

- 200: `PaginatedReportVersionDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 503: `inline / empty`

### GET `/api/v1/laboratory/results/{result_id}/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `result_id` (path, required).

- 200: `ResultData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### PATCH `/api/v1/laboratory/results/{result_id}/`

Request schema: `PatchedEditResultInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `result_id` (path, required).

- 200: `ResultData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/results/{result_id}/authorize/`

Request schema: `AuthorizeReviewInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `result_id` (path, required).

- 200: `ReviewDecisionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/results/{result_id}/authorize/preview/`

Request schema: `ReviewVersionInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `result_id` (path, required).

- 200: `AuthorizationPreviewData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/results/{result_id}/critical-notifications/`

Request schema: `ReviewVersionInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `result_id` (path, required).

- 200: `CriticalCreatedData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/results/{result_id}/return/`

Request schema: `ReturnReviewInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `result_id` (path, required).

- 200: `ReviewDecisionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/results/{result_id}/reviews/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `page` (query), `page_size` (query), `result_id` (path, required).

- 200: `PaginatedReviewDecisionDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/results/{result_id}/submit/`

Request schema: `RevisionInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `result_id` (path, required).

- 200: `ResultData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/results/{result_id}/verify/`

Request schema: `ReviewVersionInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `result_id` (path, required).

- 200: `ReviewDecisionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/review-worklist/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `accession` (query), `page` (query), `page_size` (query), `performing_department_id` (query), `status` (query), `submitted_from` (query), `submitted_through` (query).

- 200: `PaginatedReviewQueueDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/specimens/lookup/`

Request schema: `BarcodeLookupInput`.

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header).

- 200: `SpecimenData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/specimens/{specimen_id}/accept/`

Request schema: `RevisionInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `specimen_id` (path, required).

- 200: `CollectionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/specimens/{specimen_id}/history/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `page` (query), `page_size` (query), `specimen_id` (path, required).

- 200: `PaginatedSpecimenEventDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### POST `/api/v1/laboratory/specimens/{specimen_id}/invalidate/`

Request schema: `SpecimenInvalidateInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `specimen_id` (path, required).

- 200: `CollectionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/specimens/{specimen_id}/label/`

Request schema: `RevisionInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `specimen_id` (path, required).

- 200: `LabelCommandData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/specimens/{specimen_id}/label/reprint/`

Request schema: `ReprintInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `specimen_id` (path, required).

- 200: `LabelCommandData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/specimens/{specimen_id}/receive/`

Request schema: `RevisionInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `specimen_id` (path, required).

- 200: `CollectionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/specimens/{specimen_id}/recollect/`

Request schema: `RevisionInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `specimen_id` (path, required).

- 200: `CollectionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### POST `/api/v1/laboratory/specimens/{specimen_id}/reject/`

Request schema: `SpecimenRejectInput`.

Parameters: `Idempotency-Key` (header, required), `X-Department-Code` (header, required), `X-Facility-Code` (header), `specimen_id` (path, required).

- 200: `CollectionData`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`
- 409: `CatalogueErrorData`

### GET `/api/v1/laboratory/worklists/`

Parameters: `X-Department-Code` (header, required), `X-Facility-Code` (header), `accession` (query), `assigned_to_id` (query), `category_id` (query), `collection_date` (query), `page` (query), `page_size` (query), `performing_department_id` (query), `priority` (query), `ready_for_testing` (query), `receipt_date` (query), `result_status` (query), `test_id` (query), `workflow_status` (query).

- 200: `PaginatedBenchItemDataList`
- 401: `CatalogueErrorData`
- 403: `CatalogueErrorData`
- 404: `CatalogueErrorData`
- 400: `inline / empty`

### GET `/api/v1/modules/`

- 200: `inline / empty`

### PATCH `/api/v1/modules/{code}/`

Request schema: `PatchedToggleModule`.

Parameters: `code` (path, required).

- 200: `FacilityModule`

### GET `/api/v1/patient-access/departments/`

- 200: `inline / empty`

### GET `/api/v1/patient-access/grants/`

- 200: `PatientAccessGrantPage`

### POST `/api/v1/patient-access/grants/{row_id}/preview/`

Request schema: `PatientAccessRevokeInput`.

Parameters: `row_id` (path, required).

- 200: `PatientAccessPreview`

### POST `/api/v1/patient-access/grants/{row_id}/revoke/`

Request schema: `PatientAccessRevokeApply`.

Parameters: `row_id` (path, required).

- 200: `PatientAccessGrantRecord`

### GET `/api/v1/patient-access/requests/`

- 200: `PatientAccessRequestPage`

### POST `/api/v1/patient-access/requests/create/`

Request schema: `PatientAccessCreateInput`.

- 200: `PatientAccessRequestRecord`

### POST `/api/v1/patient-access/requests/preview/`

Request schema: `PatientAccessRequestInput`.

- 200: `PatientAccessPreview`

### POST `/api/v1/patient-access/requests/{row_id}/decide/`

Request schema: `PatientAccessDecideInput`.

Parameters: `row_id` (path, required).

- 200: `PatientAccessRequestRecord`

### POST `/api/v1/patient-access/requests/{row_id}/preview/`

Request schema: `PatientAccessDecisionInput`.

Parameters: `row_id` (path, required).

- 200: `PatientAccessPreview`

### GET `/api/v1/patients/`

Parameters: `date_from` (query), `date_to` (query), `gender` (query), `ordering` (query), `page` (query), `page_size` (query), `q` (query), `search` (query), `uhid` (query).

- 200: `PatientDirectoryPageResponse`

### POST `/api/v1/patients/`

Request schema: `PatientRegistration`.

- 201: `PatientOutput`

### GET `/api/v1/patients/merge-history/lookup/`

Parameters: `uhid` (query, required).

- 200: `HistoricalLookupOutput`

### GET `/api/v1/patients/merge-requests/`

- 200: `PendingList`

### POST `/api/v1/patients/merge-requests/{request_id}/approve/`

Request schema: `ApprovalInput`.

Parameters: `request_id` (path, required).

- 200: `ApprovedOutput`

### POST `/api/v1/patients/merge-requests/{request_id}/preview/`

Parameters: `request_id` (path, required).

- 200: `PreviewOutput`

### GET `/api/v1/patients/registration-options/`

- 200: `RegistrationOptions`

### GET `/api/v1/patients/search/`

Parameters: `page` (query), `page_size` (query), `q` (query, required).

- 200: `PatientSearchPageResponse`

### GET `/api/v1/patients/{patient_id}/`

Parameters: `patient_id` (path, required).

- 200: `PatientOutput`

### PATCH `/api/v1/patients/{patient_id}/`

Request schema: `PatchedCorrectionInput`.

Parameters: `patient_id` (path, required).

- 200: `PatientOutput`

### POST `/api/v1/patients/{patient_id}/correction-preview/`

Request schema: `CorrectionInput`.

Parameters: `patient_id` (path, required).

- 200: `CorrectionPreview`

### GET `/api/v1/patients/{patient_id}/corrections/`

Parameters: `patient_id` (path, required).

- 200: `inline / empty`

### GET `/api/v1/patients/{patient_id}/duplicates/`

Parameters: `patient_id` (path, required).

- 200: `CandidatesOutput`

### GET `/api/v1/patients/{patient_id}/merge-history/`

Parameters: `patient_id` (path, required).

- 200: `HistoryList`

### POST `/api/v1/patients/{patient_id}/merge-preview/`

Request schema: `RequestInput`.

Parameters: `patient_id` (path, required).

- 200: `PreviewOutput`

### POST `/api/v1/patients/{patient_id}/merge-requests/`

Request schema: `SubmitInput`.

Parameters: `patient_id` (path, required).

- 200: `RequestedOutput`

### GET `/api/v1/permissions/`

- 200: `inline / empty`

### GET `/api/v1/portal/accounts/{id}/lifecycle/{action}/`

Parameters: `action` (path, required), `id` (path, required).

- 200: `Preview`

### POST `/api/v1/portal/accounts/{id}/lifecycle/{action}/`

Request schema: `ConfirmationInput`.

Parameters: `action` (path, required), `id` (path, required).

- 200: `Result`

### GET `/api/v1/portal/appointments/`

- 200: `PortalAppointmentPage`

### POST `/api/v1/portal/appointments/`

Request schema: `PortalBook`.

Parameters: `Idempotency-Key` (header).

- 201: `PortalAppointment`

### GET `/api/v1/portal/appointments/{appointment_id}/`

Parameters: `appointment_id` (path, required).

- 200: `PortalAppointment`

### POST `/api/v1/portal/appointments/{appointment_id}/cancel/`

Request schema: `PortalCancel`.

Parameters: `appointment_id` (path, required).

- 200: `PortalAppointment`

### POST `/api/v1/portal/appointments/{appointment_id}/pay/`

Parameters: `appointment_id` (path, required).

- 200: `PortalPaid`

### GET `/api/v1/portal/capabilities/`

- 200: `PortalCapabilities`

### GET `/api/v1/portal/consents/{id}/withdraw/`

Parameters: `id` (path, required).

- 200: `Preview`

### POST `/api/v1/portal/consents/{id}/withdraw/`

Request schema: `ConfirmationInput`.

Parameters: `id` (path, required).

- 200: `Result`

### GET `/api/v1/portal/doctors/`

- 200: `inline / empty`

### GET `/api/v1/portal/lab-reports/`

Parameters: `category` (query), `issued_from` (query), `issued_through` (query), `page` (query), `q` (query).

- 200: `PortalLabReportPage`
- 400: `inline / empty`
- 401: `inline / empty`
- 403: `inline / empty`
- 404: `inline / empty`
- 429: `inline / empty`
- 503: `inline / empty`

### GET `/api/v1/portal/lab-reports/{version_id}/`

Parameters: `version_id` (path, required).

- 200: `PortalLabReportDetail`
- 400: `inline / empty`
- 401: `inline / empty`
- 403: `inline / empty`
- 404: `inline / empty`
- 429: `inline / empty`
- 503: `inline / empty`

### GET `/api/v1/portal/lab-reports/{version_id}/pdf/`

Parameters: `version_id` (path, required).

- 200: `inline / empty`
- 400: `inline / empty`
- 401: `inline / empty`
- 403: `inline / empty`
- 404: `inline / empty`
- 429: `inline / empty`
- 503: `inline / empty`

### POST `/api/v1/portal/link/`

Request schema: `LinkInput`.

- 202: `ChallengeOutput`

### POST `/api/v1/portal/login/`

Request schema: `MobileInput`.

- 202: `ChallengeOutput`

### GET `/api/v1/portal/me/`

- 200: `PatientMe`

### POST `/api/v1/portal/otp/verify/`

Request schema: `VerifyInput`.

- 200: `PatientTokens`

### GET `/api/v1/portal/patients/{patient_id}/account-status/`

Parameters: `patient_id` (path, required).

- 200: `AccountStatus`

### GET `/api/v1/portal/patients/{patient_id}/consents/`

Parameters: `patient_id` (path, required).

- 200: `inline / empty`

### POST `/api/v1/portal/patients/{patient_id}/consents/`

Request schema: `RecordInput`.

Parameters: `patient_id` (path, required).

- 200: `ConsentRecord`

### POST `/api/v1/portal/recovery/{patient_id}/`

Request schema: `RecoveryInput`.

Parameters: `patient_id` (path, required).

- 201: `RecoveryOutput`

### POST `/api/v1/portal/register/`

Request schema: `RegistrationInput`.

- 202: `ChallengeOutput`

### GET `/api/v1/portal/slots/free/`

Parameters: `date_from` (query, required), `days` (query), `practitioner_id` (query, required).

- 200: `inline / empty`

### GET `/api/v1/queue/board/{code}/`

Parameters: `code` (path, required).

- 200: `BoardData`

### GET `/api/v1/queue/boards/`

- 200: `inline / empty`

### POST `/api/v1/queue/boards/`

Request schema: `DisplayBoard`.

- 201: `DisplayBoard`

### GET `/api/v1/queue/boards/{id}/`

Parameters: `id` (path, required).

- 200: `DisplayBoard`

### PATCH `/api/v1/queue/boards/{id}/`

Request schema: `PatchedDisplayBoard`.

Parameters: `id` (path, required).

- 200: `DisplayBoard`

### POST `/api/v1/queue/boards/{id}/new-code/`

Parameters: `id` (path, required).

- 200: `DisplayBoard`

### GET `/api/v1/queue/dashboard-summary/`

Parameters: `date` (query).

- 200: `QueueSummary`

### POST `/api/v1/queue/doctor/call-next/`

- 200: `DoctorQueueTicket`

### POST `/api/v1/queue/doctor/tickets/{ticket_id}/{action_name}/`

Parameters: `action_name` (path, required), `ticket_id` (path, required).

- 200: `DoctorQueueTicket`

### GET `/api/v1/queue/doctor/today/`

- 200: `DoctorQueue`

### GET `/api/v1/queue/ticket/{code}/`

Parameters: `code` (path, required).

- 200: `TicketStatus`

### GET `/api/v1/queue/walk-in/discovery/`

- 200: `WalkInDiscovery`

### GET `/api/v1/queue/walk-in/next-session/`

Parameters: `department_id` (query), `practitioner_id` (query, required).

- 200: `NextSession`

### GET `/api/v1/queue/walk-in/tickets/`

Parameters: `date` (query), `patient_q` (query), `practitioner_id` (query), `status` (query).

- 200: `inline / empty`

### POST `/api/v1/queue/walk-in/tickets/`

Request schema: `IssueTicket`.

- 201: `WalkInTicket`

### GET `/api/v1/queue/walk-in/tickets/filter-options/`

- 200: `TicketHistoryOptions`

### GET `/api/v1/queue/walk-in/tickets/{id}/`

Parameters: `id` (path, required).

- 200: `WalkInTicket`

### POST `/api/v1/queue/walk-in/tickets/{id}/cancel/`

Request schema: `CancelTicket`.

Parameters: `id` (path, required).

- 200: `WalkInTicket`

### POST `/api/v1/queue/walk-in/tickets/{id}/check-in/`

Parameters: `id` (path, required).

- 200: `WalkInTicket`

### GET `/api/v1/queue/walk-in/tickets/{id}/print/`

Parameters: `id` (path, required).

- 200: `TicketPrint`

### GET `/api/v1/rbac/check/`

Parameters: `department` (query), `facility` (query), `permission` (query, required).

- 200: `inline / empty`

### GET `/api/v1/rbac/matrix/`

- 200: `inline / empty`

### GET `/api/v1/rbac/workspace/history/`

Parameters: `actor` (query), `change_type` (query), `cursor` (query), `date_from` (query), `date_to` (query), `module` (query), `page_size` (query), `permission` (query), `role` (query), `sort` (query).

- 200: `HistoryPage`

### GET `/api/v1/rbac/workspace/security-events/`

Parameters: `action` (query), `actor` (query), `cursor` (query), `date_from` (query), `date_to` (query), `module` (query), `page_size` (query), `resource_type` (query), `result` (query), `sort` (query).

- 200: `EventPage`

### GET `/api/v1/role-assignments/`

- 200: `inline / empty`

### POST `/api/v1/role-assignments/create/`

Request schema: `AssignmentInput`.

- 200: `Assignment`

### DELETE `/api/v1/role-assignments/{assignment_id}/`

Parameters: `assignment_id` (path, required).

- 204: `inline / empty`

### GET `/api/v1/role-permission-changes/`

- 200: `inline / empty`

### GET `/api/v1/roles/`

- 200: `inline / empty`

### PUT `/api/v1/roles/{role_name}/permissions/`

Request schema: `PermissionSet`.

Parameters: `role_name` (path, required).

- 200: `RolePermissions`

### GET `/api/v1/scheduling/appointments/`

Parameters: `page` (query), `page_size` (query).

- 200: `PaginatedAppointmentList`

### POST `/api/v1/scheduling/appointments/`

Request schema: `Book`.

Parameters: `Idempotency-Key` (header).

- 201: `Appointment`

### GET `/api/v1/scheduling/appointments/filter-options/`

- 200: `AppointmentFilterOptions`

### GET `/api/v1/scheduling/appointments/{id}/`

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/cancel/`

Request schema: `Cancel`.

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/check-in/`

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/complete/`

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/confirm/`

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/no-show/`

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/reschedule/`

Request schema: `Reschedule`.

Parameters: `id` (path, required).

- 200: `Appointment`

### POST `/api/v1/scheduling/appointments/{id}/start-consultation/`

Parameters: `id` (path, required).

- 200: `Appointment`

### GET `/api/v1/scheduling/departments/`

- 200: `inline / empty`

### GET `/api/v1/scheduling/practitioners/`

Parameters: `department_code` (query), `q` (query).

- 200: `inline / empty`

### GET `/api/v1/scheduling/schedules/{id}/lifecycle/{action}/`

Parameters: `action` (path, required), `id` (path, required).

- 200: `ScheduleLifecyclePreview`

### POST `/api/v1/scheduling/schedules/{id}/lifecycle/{action}/`

Request schema: `ScheduleLifecycleInput`.

Parameters: `action` (path, required), `id` (path, required).

- 200: `ScheduleLifecycleResult`

### GET `/api/v1/scheduling/schedules/{id}/slots/`

Parameters: `id` (path, required).

- 200: `ManagedSlotPage`

### GET `/api/v1/scheduling/slots/free-range/`

Parameters: `date_from` (query, required), `days` (query), `practitioner_id` (query, required).

- 200: `inline / empty`

### GET `/api/v1/scheduling/slots/free/`

Parameters: `date` (query, required), `practitioner_id` (query, required).

- 200: `inline / empty`

### GET `/api/v1/scheduling/slots/{id}/lifecycle/{action}/`

Parameters: `action` (path, required), `id` (path, required).

- 200: `ScheduleLifecyclePreview`

### POST `/api/v1/scheduling/slots/{id}/lifecycle/{action}/`

Request schema: `ScheduleLifecycleInput`.

Parameters: `action` (path, required), `id` (path, required).

- 200: `ScheduleLifecycleResult`

### GET `/api/v1/security-events/`

- 200: `inline / empty`

### GET `/api/v1/staff/`

- 200: `inline / empty`

### GET `/api/v1/staff/accounts/`

- 200: `inline / empty`

### POST `/api/v1/staff/accounts/`

Request schema: `StaffAccountCreate`.

- 201: `StaffDelivery`

### PATCH `/api/v1/staff/accounts/{staff_code}/`

Request schema: `PatchedStaffProfileUpdate`.

Parameters: `staff_code` (path, required).

- 200: `StaffProfileResponse`

### GET `/api/v1/staff/accounts/{staff_code}/lifecycle/{action}/`

Parameters: `action` (path, required), `staff_code` (path, required).

- 200: `LifecyclePreview`

### POST `/api/v1/staff/accounts/{staff_code}/lifecycle/{action}/`

Request schema: `LifecycleInput`.

Parameters: `action` (path, required), `staff_code` (path, required).

- 200: `LifecycleResult`

### POST `/api/v1/staff/accounts/{staff_code}/password-reset-link/`

Request schema: `EmailConfirmation`.

Parameters: `staff_code` (path, required).

- 200: `StaffDelivery`

### POST `/api/v1/staff/accounts/{staff_code}/revoke-sessions/`

Parameters: `staff_code` (path, required).

- 204: `inline / empty`

### POST `/api/v1/staff/accounts/{staff_code}/setup-link/`

Request schema: `EmailConfirmation`.

Parameters: `staff_code` (path, required).

- 200: `StaffDelivery`

### PATCH `/api/v1/staff/accounts/{staff_code}/status/`

Request schema: `PatchedConfirmedAccountStatus`.

Parameters: `staff_code` (path, required).

- 200: `StaffStatus`
