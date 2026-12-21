# Frontend and backend integration

## Frontend structure

`frontend/src/app/` composes the app, route table, `AuthProvider`, navigation and guards. `features/auth`, `administration`, `patients` and `scheduling` own feature screens and API adapters. `shared/api/client.ts` handles common HTTP and session behavior. React Router 7 defines the current paths in `app/routePaths.ts`; `sonner` supplies toast feedback.

## API client and session

The API base is `VITE_API_URL`, defaulting to `http://127.0.0.1:8001`. Access token, refresh token and facility code are stored in `sessionStorage` under `hms.access`, `hms.refresh`, `hms.facility`. Requests send `Authorization: Bearer …` when logged in and `X-Facility-Code` for facility context. One shared promise prevents concurrent refresh calls; after a 401 the client refreshes once and retries once. Logout calls the blacklist endpoint and clears browser tokens. API errors are converted to readable messages; a failed refresh dispatches `hms:session-expired`.

`AuthProvider` obtains user/access context from `/api/v1/auth/me/`. UI guards use backend-returned permissions and module flags. These guards are not security boundaries; backend view permissions and scope filters must always enforce the same operation.

## Route map

| Route | Screen/workflow | Access pattern |
|---|---|---|
| `/login` | Staff login | Public-only |
| `/` | Permission-aware workspace shortcuts | Authenticated |
| `/administration/modules` | Facility module switches | Admin permission guard |
| `/administration/rbac` | Role matrix and global role grants | Admin permission guard |
| `/administration/assignments` | Staff and assignments | Admin permission guard |
| `/administration/assignments/new` | Create staff account | Admin permission guard |
| `/administration/assignments/:staffCode` | Staff profile | Admin permission guard |
| `/administration/doctors` | Facility practitioner/schedule setup | Admin/setup guard |
| `/my-clinical-setup` | Practitioner self setup | Own setup guard |
| `/administration/access` | Permission history and security events | Admin permission guard |
| `/patients/register` | Patient registration | `registration.write` + module |
| `/patients/search` | Patient search | `registration.read` + module |
| `/patients/:patientId` | Patient profile | `registration.read`; update additionally requires write |
| `/appointments` | Slots and appointment management | appointments permission + module |
| `/change-password`, `/setup-password` | Required password change/setup | Auth flow exceptions |
| `/system/facilities` | System facility configuration | Superuser/system guard |
| `/unauthorized`, `*` | Access denied and not found | Public handling |

## Frontend–backend integration matrix

| Feature | Frontend route | API calls | Backend | Status |
|---|---|---|---|---|
| Login/session | `/login`, password routes | `/auth/login/`, `/auth/refresh/`, `/auth/logout/`, `/auth/me/`, password setup/change | Identity | Implemented |
| Workspace | `/` | `/auth/me/`, module/RBAC context | Identity/Core | Navigation summary, no fabricated stats |
| Facility modules | `/administration/modules` | `/modules/`, `/modules/{code}/` | Identity/Core | Implemented |
| RBAC | `/administration/rbac` | `/rbac/matrix/`, `/permissions/`, `/roles/`, `/roles/{role}/permissions/` | Identity | Implemented; grants are global per role |
| Staff and assignments | `/administration/assignments*` | `/staff/accounts/`, `/staff/`, `/departments/`, `/role-assignments/`, `/role-assignments/create/`, `/role-assignments/{id}/`, staff status/profile/setup/reset links | Identity | Implemented |
| Audit/access | `/administration/access` | `/role-permission-changes/`, `/security-events/` | Identity/Core | Implemented with metadata allowlisting |
| Clinical setup | `/administration/doctors`, `/my-clinical-setup` | `/clinical-setup/practitioners/`, `/clinical-setup/schedules/` | Identity/Core | Implemented |
| Registration options | `/patients/register` | `/patients/registration-options/` | Patients/Core | Implemented |
| Patient registration | `/patients/register` | `POST /patients/` | Patients | Implemented |
| Patient directory | `/patients` | `GET /patients/?search=…&gender=…&date_from=…&date_to=…&ordering=…&page=…` | Patients | Implemented; debounced and paginated |
| Patient search | `/patients/search`, appointments | `GET /patients/search/?q=…` | Patients | Preserved; paginated and used for appointment patient selection |
| Patient detail | `/patients/:patientId` | `/patients/{uuid}/` GET/PATCH | Patients | Implemented |
| Scheduling choices | `/appointments` | `/scheduling/departments/`, `/practitioners/`, `/slots/free/` | Scheduling | Implemented |
| Appointment list and lifecycle | `/appointments` | `/scheduling/appointments/` and action URLs | Scheduling | Implemented |
| Future modules | No verified route/API for most catalog modules | None established | Planned/catalog only | Not implemented end-to-end |

## Payload conventions and state

The exact endpoint payloads are in [API reference](api-reference.md). Search and booking use patient UUIDs, not UHID as primary key. The UI must pass the selected facility context. Components display loading/error/empty/success states; API validation errors are surfaced via shared client error parsing and toast feedback. Never fabricate counts when no dashboard endpoint exists.
