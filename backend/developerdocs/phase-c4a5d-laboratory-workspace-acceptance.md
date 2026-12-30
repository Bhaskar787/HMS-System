# C4A5D laboratory workspace acceptance

Carepoint's Laboratory sidebar opens a scope-aware workspace. The overview requests counts from the authorized catalogue, order, specimen, result, communication and report collections. Each section loads on demand. Clinical and performing-department operations require a selection in the existing Carepoint toolbar. The same synthetic-only controls used by the laboratory APIs govern the workspace.

## Staff workflow

| Workspace | Operations |
|---|---|
| Catalogue | Filter current, historical and draft versions. Configure categories and measurement units. Create and revise test or panel definitions, then publish or retire an exact version with the appropriate account. |
| Orders | Place synthetic orders that pin exact published versions. Review accessions, order state and requested tests. Request or perform early cancellation where the existing command permits it. |
| Collection and receiving | Confirm the patient's name and UHID, assign requirements, record collection, issue or reprint an audited barcode label, and review custody. Scan, receive, accept, reject, invalidate or request recollection through existing commands. |
| Worklist and review | Claim work or assign an eligible technologist, save typed observations against pinned samples, submit an exact revision, return it for correction, verify independently, and authorize using the server confirmation. Review immutable decisions and revision history. |
| Critical communication | Review the laboratory inbox or assigned doctor inbox. Record synthetic in-app delivery or failure and acknowledge the exact communication. |
| Reports | Check order readiness, prepare and generate the PDF, preview privately, issue, authorize portal disclosure, register an amendment, and confirm withdrawal. Review versions and publication history. |

The [workspace diagram](diagrams/laboratory-workspace.mmd) shows the roles and handoffs. Patient access continues through the separate OTP portal and its exact-version disclosure gate.

## Scope and safety

The existing auth/me response shape now projects explicit laboratory role grants into its department-scoped and facility-wide permission lists. Assigned staff and active modules gate the navigation. The UI does not expand the registered professional, patient, department or action authority in the backend. Commands use pinned revisions, current eligibility and idempotency keys where required. Confirmed authorization and withdrawal ask the server for a fresh confirmation. The workspace aborts outstanding requests and remounts when account or operational scope changes. Error messages avoid echoing submitted laboratory values. Preview files and print labels remain in memory.

The catalogue's nested panel, parameter, specimen and reference definitions use editable JSON arrays matching the existing contract. The order and assignment forms accept existing patient and practitioner identifiers. This preserves current backend selectors and is a usability limitation for operational rollout. A browser's local PDF support controls the preview and operating system print controls handle the barcode. Clinical operation, real equipment and message delivery remain disabled.

## Build and verification

The C4A5C build's largest entry chunk was 500.27 kB (156.38 kB gzipped). Lazy loading the staff shell and password-setup page as well as the laboratory routes reduced the entry chunk to 392.33 kB (121.90 kB gzipped). The Vite size warning cleared. The schema and migration set are unchanged.

Browser checks used separate synthetic staff accounts, local OTP and disposable PostgreSQL. Desktop, tablet, 390 px and 320 px were checked for horizontal overflow. Barcode issuance and preview, private PDF bytes, and patient report access were verified in Chromium. Chromium verified catalogue publication, doctor ordering, collection and barcode preview, rejection and recollection, acceptance, correction, independent verification, authorization, critical communication and acknowledgment, report preparation and PDF preview, issuance, separate clearance and patient OTP access. The browser also verified department and facility denials, direct route denial, sign-out, revocation of an active role through the RBAC API, and the absence of stale detail after a department change. The previously issued version was withdrawn and blocked for the patient. After specimen replacement, fresh review and critical acknowledgment, the amended version was issued and cleared separately and appeared in My Reports. Physical printer output was outside the browser test.

### Evidence

| Browser view | Capture |
|---|---|
| Orders at desktop and tablet | [1440 px](evidence/c4a5d/orders-desktop.png), [768 px](evidence/c4a5d/orders-tablet.png) |
| Orders at phone widths | [390 px](evidence/c4a5d/orders-390.png), [320 px](evidence/c4a5d/orders-320.png) |
| Collection and barcode label | [Synthetic label](evidence/c4a5d/collection-label.png) |
| Report lifecycle and publication history | [Amendment](evidence/c4a5d/report-amendment.png) |
| Patient report | [Original](evidence/c4a5d/patient-report.png), [Amended](evidence/c4a5d/patient-amendment.png) |

### Regression runs

| Suite | Passed |
|---|---:|
| Full Django backend | 958 |
| LIS and patient portal | 267 |
| PostgreSQL LIS concurrency | 37 |
| Queue and scheduling | 307 |
| Frontend | 81 |
| Focused identity scope | 5 |

The full Django run includes the LIS and portal cases. The suite counts overlap. Django checks, migration drift, strict OpenAPI validation, TypeScript, lint, production build and Git diff checks passed. The strict OpenAPI report matched the existing generated schema because the permission projection retains its existing response shape. Existing clinical decisions, tables and RBAC seed grants were reused.

Clinical activation requires approval of laboratory, privacy and operational policies identified in [C4A1](phase-c4a1-lis-architecture-design.md). The implementation stops before C4A6.
