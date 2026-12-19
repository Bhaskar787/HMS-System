# End-to-end workflows

## Authentication

1. Staff submits username/password and facility code on `/login`.
2. Client POSTs credentials to `/auth/login/`, stores access/refresh tokens in session storage, and stores facility context.
3. Auth provider loads `/auth/me/`; backend resolves role assignments and facility/module permissions.
4. API calls send bearer token and `X-Facility-Code`. One in-flight refresh is shared; a 401 causes one retry after refresh.
5. Logout submits refresh token to `/auth/logout/` for blacklist, then clears local tokens.

```mermaid
sequenceDiagram
  participant U as Staff
  participant F as React client
  participant I as Identity API
  U->>F: username, password, facility
  F->>I: POST /auth/login/
  I-->>F: access + refresh
  F->>I: GET /auth/me/ with bearer + facility
  I-->>F: user, role, module/permission context
  F->>I: protected API request
  I-->>F: scoped response or authorization error
```

## Patient registration

1. Registration screen loads options (category and geography) and validates required inputs in the browser.
2. `POST /patients/` is authorized by `registration.write` and the registration module.
3. Serializer performs shape/business validation. The service runs transactionally, checks likely duplicates, allocates UHID using a locked number series and creates patient plus related records.
4. Uniqueness/integrity conflicts return a safe validation/409 response; success returns safe patient output with UUID and UHID.
5. Frontend uses the UUID for subsequent detail or appointment booking.

```mermaid
sequenceDiagram
  participant UI as Registration UI
  participant API as Patients API
  participant S as Registration service
  participant DB as PostgreSQL
  UI->>API: POST /patients/ (validated form)
  API->>API: authentication, module, facility, permission
  API->>S: validated data + actor + facility
  S->>DB: atomic duplicate check, number series lock, records
  DB-->>S: patient UUID + UHID
  S-->>API: created patient
  API-->>UI: 201 safe patient response
```

## Patient search and profile

Search submits `q` to `/patients/search/`. Backend checks registration read and facility scope, normalizes the query, matches supported UHID/phone/name paths, filters merged and restricted rows according to policy, paginates, returns safe fields and records a security event without storing raw search text. Profile GET/PATCH uses the UUID route and repeats facility/privacy checks. A missing or inaccessible record is not disclosed as a different-facility record.

## Doctor setup and scheduling

1. Administrator assigns a Doctor role to the staff login. The role is for access; it does not itself create clinical identity.
2. Authorized setup creates a `PractitionerProfile` on the same `StaffProfile` (council, registration number, specialty/validity).
3. Admin or eligible doctor self-service saves weekday sessions with department, time range, slot length and start date.
4. Slot-generation command materializes future `Slot` rows from active schedules; the system has commands but no configured worker/scheduler container.
5. Reception selects department/practitioner/date, requests free slots, selects a patient UUID and books.
6. Service locks slot and checks it remains free, same facility, and patient/practitioner eligibility. Competing bookings cannot both commit; database uniqueness constraints reinforce the rule.
7. Appointment moves through held/booked, checked-in, in-consultation and completed, or terminal cancelled/expired/no-show/rescheduled states using action endpoints.

```mermaid
flowchart LR
  Staff[StaffProfile + Doctor role] -->|clinical registration| Practitioner[PractitionerProfile]
  Practitioner --> Schedule[Weekly schedule]
  Schedule -->|generate_slots command| Slots[Slot rows]
  Slots -->|facility scoped free-slots query| Choice[Choose slot]
  Patient[Patient UUID] --> Booking[Transactional booking]
  Choice --> Booking
  Booking -->|counter/phone| Booked[booked]
  Booking -->|online| Held[held, expires]
  Held -->|confirm| Booked
  Booked --> Checkin[checked_in]
  Checkin --> Consult[in_consultation]
  Consult --> Completed[completed]
  Booked --> Cancelled[cancelled / rescheduled / no_show]
```

If availability changes between search and booking, booking fails with HTTP 409; the client should refresh slot options and explain the conflict. A weekly schedule start date is not necessarily the first available day: generation must match weekday, validity interval and configured horizon.

## Administration and RBAC

Admin creates staff account/profile, then assigns an existing catalog role at a facility/optional department and date range. Access is computed from active, unrevoked assignments plus global role grants and facility module flags. Assignment removal is soft revocation. Role grant edits are global and require explicit confirmation; a change audit stores actor and before/after permission codes. Scoped security event history is read-only. Django Admin further constrains operational models; it is not a bypass for application lifecycle rules.
