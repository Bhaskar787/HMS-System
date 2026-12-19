# Database guide

PostgreSQL is the configured relational database. Django migrations are tracked separately for `core`, `identity`, `patients`, and `scheduling`. At inspection, patient UUID migration is `patients.0004_patient_uuid_primary_key`; scheduling real-FK and UUID alignment are represented by migrations `0006` and `0007`; scheduling has later lifecycle/constraint migration `0008`. Do not infer deployment state from migration files: use `showmigrations` against the intended database.

## Key relationships

```mermaid
erDiagram
  FACILITY ||--o{ DEPARTMENT : contains
  FACILITY ||--o{ STAFF_PROFILE : employs
  DEPARTMENT o|--o{ STAFF_PROFILE : assigns
  USER o|--o| STAFF_PROFILE : login_for
  STAFF_PROFILE ||--o| PRACTITIONER_PROFILE : clinical_identity
  USER ||--o{ ROLE_ASSIGNMENT : receives
  GROUP ||--o{ ROLE_ASSIGNMENT : role
  FACILITY ||--o{ ROLE_ASSIGNMENT : scopes
  DEPARTMENT o|--o{ ROLE_ASSIGNMENT : narrows
  FACILITY ||--o{ PATIENT : registers
  PATIENT ||--o{ PATIENT_IDENTIFIER : has
  PRACTITIONER_PROFILE ||--o{ DOCTOR_SCHEDULE : schedules
  FACILITY ||--o{ SLOT : owns
  DEPARTMENT ||--o{ SLOT : hosts
  SLOT ||--o{ APPOINTMENT : time_for
  PATIENT ||--o{ APPOINTMENT : books
```

## Keys and constraints

| Entity | Primary/business key | Relevant relationships/rules |
|---|---|---|
| Facility | Integer PK; unique `code` | Group code follows UHID prefix format |
| Department | Integer PK; unique `(facility, code)` | Facility FK uses `PROTECT` |
| User | Django auth PK | Optional one-to-one staff profile; groups underpin role catalog |
| StaffProfile | Integer PK; unique `staff_code` | Facility required; department optional; one-to-one optional user |
| PractitionerProfile | Integer PK | One-to-one staff; unique council/registration number |
| RoleAssignment | Integer PK | User/group/facility, optional department, valid date range; active duplicate constraints; soft revocation |
| Patient | UUID PK; unique UHID | Facility/category FKs; merge target and dependent clinical references; separate legacy-ID map |
| PatientIdentifier | Integer PK | Patient FK; encrypted value, hash index and unique active `(kind, issuer, hash)` |
| DoctorSchedule | Integer PK | Practitioner/facility/department, weekday and valid interval |
| Slot | Integer PK | Facility/practitioner/department and times; unique practitioner/start time |
| Appointment | Integer PK | Patient UUID FK, practitioner and slot; active-state uniqueness constraints |

Use UUID `Patient.id` internally; UHID is the durable human-readable identifier. Scheduling foreign keys refer to the actual domain records; module boundaries do not turn these relationships into stringly typed IDs.

## Delete behavior

Important relationships use `PROTECT` to preserve facility/department/role integrity, `SET_NULL` for optional account/audit actor links, and `CASCADE` for owned dependent rows where appropriate. Patient and scheduling lifecycle history should be changed through domain services, not direct physical deletion. See each model's `on_delete` declaration for exact behavior before adding a relationship.

## Migration safety

Review migration dependencies before changing a model. Run `python manage.py makemigrations --check --dry-run` for drift detection. Never run migration commands against production without the project's deployment process. Test databases must be explicitly isolated; do not approve Django's prompt to delete `test_hms_db` unless its data is known disposable.
