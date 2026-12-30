# Hospital Management System

Modular monolith: Django + DRF backend, React frontend, PostgreSQL.

## Local setup

1. Start the database:
   docker compose -f infrastructure/docker-compose.yml up -d

2. Backend:
   cd backend
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   cp .env.example .env   # then edit the values
   python manage.py migrate
   python manage.py createsuperuser
   python manage.py runserver 8001

## Local ports

| Service    | Port |
|------------|------|
| PostgreSQL | 5433 |
| Django API | 8001 |
| Frontend   | 5173 |

## Useful URLs

- http://127.0.0.1:8001/api/v1/health/
- http://127.0.0.1:8001/api/docs/
- http://127.0.0.1:8001/admin/

## Layout

- backend/         Django project (config/ and apps/)
- frontend/        React + TypeScript + Vite app
- infrastructure/  Docker and deployment files
- docs/            Architecture, database and API notes

## Notes

- The database password in `backend/.env` must match `POSTGRES_PASSWORD` in `infrastructure/docker-compose.yml`.
- Auth endpoints: `/api/v1/auth/login/`, `/refresh/`, `/logout/`, `/me/`.
- RBAC: `/api/v1/modules/` (list), `PATCH /api/v1/modules/<code>/` (enable/disable), `/api/v1/rbac/matrix/`, `/api/v1/rbac/check/?permission=`.
- Admin RBAC: `/api/v1/staff/`, `/api/v1/role-assignments/`, `POST /api/v1/role-assignments/create/`, `DELETE /api/v1/role-assignments/<id>/`, and `PUT /api/v1/roles/<role>/permissions/`.
- Role permission audit history: `/api/v1/role-permission-changes/` (admin read access). Role permission grants are intentionally global across facilities; edits affect current and future role holders and are not reset by `seed_initial`.
- Patient registration: `POST /api/v1/patients/`; requires `registration.write` and the registration module enabled at the selected facility.
- Send `X-Facility-Code` when a user works at more than one facility.
- Optional demo accounts are created by `python manage.py seed_initial` only when `HMS_DEMO_PASSWORD` is set in the environment.
- Frontend (port 5173): administrators with `admin.write` can manage modules, role assignments, and role grants; staff with `registration.write` can use the patient registration form while the module is on.

## Scheduling (appointments)

App: `backend/apps/scheduling/`. Booking uses timed slots.

### Logic

| Part | What it is | Example |
|------|------------|---------|
| DoctorSchedule | Weekly timetable for one doctor, entered by staff in the admin | Doctor 1, Monday, 09:00 to 12:00, 10-minute slots, valid from 13 Dec |
| Slot | One bookable time, made from a schedule by `generate_slots` | 14 Dec, 09:30 to 09:40 |
| Appointment | One patient booked into one slot | Patient 101, 14 Dec 09:30, booked |

Patient, doctor, facility and department are real links (ForeignKeys) to `patients.Patient`, `identity.PractitionerProfile`, `core.Facility` and `core.Department` (team decision, 15 Dec 2026). Patient IDs are UUIDs, e.g. `"3f2c9a1e-..."`; the receptionist gets one from patient search.

Rules, enforced by the database:

- One active appointment per slot (no double booking).
- One active appointment per patient, per doctor, per day.
- A held (online) appointment must have an expiry time.

Active means `held`, `booked`, `checked_in` or `in_consultation`. Cancelled, expired, no-show, rescheduled and finished appointments are kept as history and free the slot.

### Flow

```mermaid
flowchart LR
    A[DoctorSchedule] -->|generate_slots| B[Slots]
    B -->|free_slots| C[Free list]
    C -->|book| D{Channel}
    D -->|counter / phone / walk-in| E[booked]
    D -->|online| F[held, 10 min]
    F -->|confirm in time| E
    F -->|10 min pass| G[expired, slot free]
    E -->|check_in| H[checked_in]
    H -->|start_consultation| K[in_consultation]
    K -->|complete| I[completed]
    E -->|cancel| J[cancelled, slot free]
    E -->|no_show, 30 min after start| L[no_show]
    E -->|reschedule| M[rescheduled, new booking made]
```

Booking locks the slot row (`SELECT ... FOR UPDATE`), so two people booking the same slot at once cannot both succeed.

### Commands

```
python manage.py generate_slots --days 30   # create slots ahead; run nightly
python manage.py expire_holds               # expire unpaid online holds; run every minute
```

### API

| Method | URL | Purpose |
|--------|-----|---------|
| GET | `/api/v1/scheduling/slots/free/?practitioner_id=1&date=2026-12-14` | Free slots for a doctor on a day |
| GET | `/api/v1/scheduling/appointments/?patient_id=3f2c9a1e-...&date=2026-12-14` | List appointments (filters optional) |
| POST | `/api/v1/scheduling/appointments/` | Book: `{"patient_id": "3f2c9a1e-...", "slot_id": 37, "channel": "counter"}` |
| GET | `/api/v1/scheduling/appointments/{id}/` | One appointment |
| POST | `/api/v1/scheduling/appointments/{id}/confirm/` | Held to booked (after online payment) |
| POST | `/api/v1/scheduling/appointments/{id}/complete/` | Consultation finished (needs `in_consultation`; doctor) |
| POST | `/api/v1/scheduling/appointments/{id}/check-in/` | Patient arrived |


Responses: 400 bad input, 403 no permission, 404 not found, 409 refused by a booking rule (with the reason in `detail`). Login required.

### Tests

```
python manage.py test apps.scheduling
```

**Permissions.** Every scheduling endpoint needs the "appointments" module switched on for the facility (`X-Facility-Code` header) and the right role permission:

| Who | Permission | Can do |
|-----|------------|--------|
| Front office | `appointments.write` | book, confirm, cancel, check-in, no-show |
| Doctor | `emr.write` | start-consultation, complete |
| Any role with `appointments.read` | `appointments.read` | free slots, list and view appointments |

**New status: `in_consultation`.** Between checked-in and completed (report Figure 4). It is active, so the slot stays occupied. `complete` now needs `in_consultation`.

```
checked_in --(start-consultation)--> in_consultation --(complete)--> completed
```

**No-show.** A `booked` appointment can be marked `no_show` once its slot started more than 30 minutes ago.

**Overlapping schedules.** One doctor cannot have two active sessions on the same weekday whose times and valid dates overlap. Back-to-back sessions (09:00 to 12:00, then 12:00 to 14:00) are allowed. Checked when slots are generated (`generate_slots` stops with an error).

**New command**

```
python manage.py mark_no_shows              # mark booked-but-absent appointments; run nightly
```

**New endpoints**

| Method | URL | Purpose |
|--------|-----|---------|
| POST | `/api/v1/scheduling/appointments/{id}/start-consultation/` | Doctor calls the patient in |
| POST | `/api/v1/scheduling/appointments/{id}/no-show/` | Patient didn't come (30 min after the slot starts) |
| POST | `/api/v1/scheduling/appointments/{id}/reschedule/` | Move to another slot: `{"slot_id": 5}`; returns the new appointment, old one becomes `rescheduled` |

**Merged with main (UUID patients, ForeignKeys).** Scheduling now links to real records, and `patient_id` is a UUID. Booking checks that the patient exists ("Patient not found." → 409). In-consultation, no-show, permissions and reschedule were re-applied on top (migration `0008`). The scheduling routes are switched on.

**Reschedule.** Moves a `booked` appointment to another slot in one all-or-nothing step. The old appointment becomes `rescheduled` (its slot is free again); the new one links back with `rescheduled_from`. On 409 nothing changes and the patient keeps the old slot. A paid online booking stays `booked` (no new 10-minute hold). Front office only.

**Patient search.** One search box at the desk; the result's `id` is the `patient_id` for booking.

| Typed | Searched as | Rule |
|-------|-------------|------|
| `A01-0012345-6` | UHID | Exact match (any case) |
| `9800000001`, `+977 980-0000001`, Nepali digits | Phone | At least 7 digits |
| `sita rai` | Name | At least 3 letters, part of the name |

- Merged records are never returned; deceased are returned with their status.
- Restricted patients (VIP, staff, HIV and so on) are found only by exact UHID.
- At most 20 results: `id`, `uhid`, `name`, `name_local`, `sex`, `dob`, `status`.
- Needs `registration.read`. Each search is audited (who, search type, result count), never the search text.

| Method | URL | Purpose |
|--------|-----|---------|
| GET | `/api/v1/patients/search/?q=sita` | Find a patient by UHID, phone or name |

**Desk flow**

```mermaid
flowchart LR
    S[Search patient] -->|id| B[Book slot]
    R[Register new patient] -->|id| B
    S -->|not found| R
```

**Tests**

```
python manage.py test apps.scheduling apps.patients.tests_search
```

## Patient portal (online booking)

App: `backend/apps/portal/`. What patients do themselves, separate from staff screens. A patient login can never use staff endpoints (403), and a patient only ever sees their own record and appointments.

### Flow

```mermaid
flowchart LR
    A{Registered before?} -->|No| R[register]
    A -->|At the desk, no login| K[link: UHID + phone/email]
    A -->|Yes, online| L[login]
    R --> D[doctors]
    K --> D
    L --> D
    D --> S[free slots]
    S --> B[book: held 10 min]
    B --> P[pay]
    P -->|within 10 min| OK[booked]
    P -->|too late| X[expired, slot free]
```

### API

All under `/api/v1/portal/`. Register, link and login need no token (limited to 20 tries a minute per IP); everything else needs the patient's access token (`Authorization: Bearer ...`). Refresh tokens with `/api/v1/auth/refresh/`.

| Method | URL | Body / query | Result |
|--------|-----|--------------|--------|
| POST | `register/` | `{"name", "sex", "dob", "phone"?, "email"?, "password", "consent": true}` (phone or email required) | 201: tokens + account (new UHID) |
| POST | `link/` | `{"uhid", "login", "password", "consent": true}` (login = phone or email already on the record) | 201: tokens + account |
| POST | `login/` | `{"login", "password"}` (login = phone or email) | 200: tokens + account |
| GET | `me/` | | My UHID, name, sex, dob, phone, email |
| GET | `doctors/` | | Doctors with a current schedule: id, name, specialty, department |
| GET | `slots/free/` | `?practitioner_id=1&date=2026-12-25` | Free slots |
| GET | `appointments/` | | My appointments |
| POST | `appointments/` | `{"slot_id": 37}` | 201: held for 10 minutes, with `fee_npr` |
| GET | `appointments/{id}/` | | One of mine (404 if not mine) |
| POST | `appointments/{id}/cancel/` | `{"reason"?}` | Cancelled, slot free |
| POST | `appointments/{id}/pay/` | none | Held → booked |

Errors: 400 bad input, 401 wrong login, 403 not a patient login, 404 not found or not mine, 409 refused by a rule (`detail` says why), 429 too many tries, 503 payment switched off.

### Rules

- **Register** creates the patient through the patients module (`register_patient`), so the UHID, duplicate check and consent record match the desk. Same name, sex and date of birth as an existing patient → 409 "Use 'Link my record' with your UHID" (one person, one UHID).
- **Link** needs the UHID plus a phone or email already on that record. Every failure gives the same message, so nobody can test which UHIDs exist.
- **Login** accepts phone (any format, e.g. `+977 980-0000001`) or email (any case).
- **Booking** takes only `slot_id`; the patient comes from the login. All scheduling rules apply (no double booking, one per doctor per day, deceased refused).
- **Pay is a demo for now**: no money moves. It works only when `PAYMENT_MODE=demo` (the default when `DJANGO_DEBUG=True`); otherwise 503. A real gateway (eSewa/Khalti) will replace only the pay endpoint. `fee_npr` is a placeholder (`DEMO_CONSULTATION_FEE_NPR`).

### Settings

| Setting | Default | Meaning |
|---------|---------|---------|
| `PORTAL_FACILITY_CODE` | `A01` | Facility where online sign-ups are registered |
| `PAYMENT_MODE` | `demo` if DEBUG, else `off` | `demo` turns on demo pay |
| `DEMO_CONSULTATION_FEE_NPR` | `"500.00"` | Fee shown on screen until the fee rule is decided |

### Tests

```
python manage.py test apps.portal
```

## Walk-in queue (tokens)

App: `backend/apps/queue/`. Patients who come without a booking get a token (W-001, W-002 ...) for a doctor's **walk-in session**. Design and the senior's decisions: project doc `HMS_Walk_in_Queue_Design.md`.

### Logic

| Part | What it is | Example |
|------|------------|---------|
| Walk-in session | A `DoctorSchedule` with `session_type = walk_in`. It makes no slots and never overlaps the doctor's appointment sessions | Dr Sunita, Tuesday, 14:00 to 16:00, 15 min per patient, cut-off 30 min, Room 3 |
| Capacity | (session length − cut-off) ÷ minutes per patient | (120 − 30) ÷ 15 = 6 tokens |
| WalkInTicket | One token for one patient in one session on one day | W-004, 24 Dec, about 14:45, NPR 505.00 paid at the counter |
| DisplayBoard | A waiting-hall screen for one department, opened by a secret link | OPD hall |

Rules:

- A ticket goes to the doctor's next walk-in session, from now up to 7 days ahead, that is before its cut-off and not full.
- Token numbers start at W-001 for each doctor, session and day, and are never reused (a cancel frees the place, not the number). Issuing holds a per-doctor lock, so two desks never get the same number.
- One place per patient, per doctor, per day, across tickets and appointments (both ways).
- Same-day tickets are `waiting` at once; future-day tickets are `issued` and need check-in on their day.
- Calling order: earlier session, then patients never sent back, then priority (elderly, disabled, pregnant), then token number. One patient with the doctor at a time.
- Approximate time = session start + tickets ahead × minutes per patient (never earlier than now). Estimates only.
- Restricted, merged and other-facility patients are hidden, as in patient search. The board and the ticket status page show no names, UHIDs or ids.

### Flow

```mermaid
stateDiagram-v2
    [*] --> waiting: same-day ticket
    [*] --> issued: future-day ticket
    issued --> waiting: check-in on the day
    waiting --> called: doctor calls next
    called --> in_consultation: start
    in_consultation --> completed: complete
    called --> waiting: send back (goes behind others)
    issued --> cancelled: desk cancels
    waiting --> cancelled: desk cancels
    issued --> no_show: nightly job, day over
    waiting --> no_show: nightly job, day over
    called --> no_show: nightly job, day over
```

### Commands

```
python manage.py mark_walk_in_no_shows      # unseen tickets from earlier days -> no-show; run nightly after midnight
```

### API

All under `/api/v1/queue/`.

| Method | URL | Who | Purpose |
|--------|-----|-----|---------|
| GET | `walk-in/next-session/?practitioner_id=1` | `queue.read` | Next open walk-in session: date, room, capacity, tickets left, next token, approximate time (404 if none in 7 days) |
| POST | `walk-in/tickets/` | `queue.write` | Issue: `{"patient_id": "3f2c...", "practitioner_id": 1, "priority_reason"?: "elderly", "payment_reference"?: "RCPT-1"}` |
| GET | `walk-in/tickets/?date=2026-12-24&practitioner_id=1&status=waiting&patient_q=Sita` | `queue.read` | Day list (date defaults to today; other filters optional) |
| GET | `walk-in/tickets/{id}/` | `queue.read` | One ticket |
| POST | `walk-in/tickets/{id}/check-in/` | `queue.write` | Issued to waiting, on the ticket's day before the session ends |
| POST | `walk-in/tickets/{id}/cancel/` | `queue.write` | `{"reason": "..."}`; only issued or waiting |
| GET | `walk-in/tickets/{id}/print/` | `queue.read` | What the slip shows (token, doctor, room, date, time, UHID, fee, secret code) |
| GET | `doctor/today/` | Doctor (`emr.write`) | My queue today: now serving, waiting in calling order, counts |
| POST | `doctor/call-next/` | Doctor | Call the next arrived patient |
| POST | `doctor/tickets/{id}/start/`, `complete/`, `send-back/` | Doctor | Move my ticket along |
| GET, POST | `boards/` | `admin.write` | List boards; create `{"name": "OPD hall", "department_code": "MED"}` |
| PATCH | `boards/{id}/` | `admin.write` | Rename, or switch off (`is_active`) |
| POST | `boards/{id}/new-code/` | `admin.write` | New secret link; the old one stops working |
| GET | `board/{code}/` | No login (120/min per IP) | Board screen data: per doctor room, now serving, next 5 tokens, waiting counts |
| GET | `ticket/{code}/` | No login (60/min per IP) | Ticket status for the QR: status, now serving, people ahead, estimated wait |

All staff endpoints need the "queue" module on for the facility (`X-Facility-Code` header). Responses: 400 bad input, 403 no permission, 404 not found, 409 refused by a queue rule (`detail` says why). Every issue, check-in, cancel, call, start, complete and send-back is written to the security audit log.

### Settings

| Setting | Default | Meaning |
|---------|---------|---------|
| `WALK_IN_FEE_NPR` | `"505.00"` | Walk-in fee printed on the ticket, paid at the counter, until Billing exists |
| `queue_board`, `queue_ticket` throttle rates | `120/min`, `60/min` | Limits for the two public pages, per IP |

### Tests

```
python manage.py test apps.queue apps.scheduling.tests_sessions
```
## Queue developer handover

See [C1I6 queue handover](backend/developerdocs/phase-c1i6-queue-handover.md) for local setup, API scope, acceptance and clinical integration boundaries.

## OPD and EMR (visit record)

App: `backend/apps/emr/`. Screen: `frontend/src/features/emr/`. Each OPD visit is one **encounter**: a numbered folder that holds the visit's vitals, doctor's note, diagnoses and prescriptions.

### Logic

| Part | What it is | Example |
|------|------------|---------|
| Encounter | One visit, opened when the patient arrives | `OP-2083-0000012`, Sita, Dr Sunita, open |
| Vitals | One set of measurements at one moment; never edited, a mistake is fixed by a correcting set | BP 120/80, pulse 96, temp 38.6 °C |
| ClinicalNote | The doctor's note: complaint, history, examination, assessment, plan. Draft, then signed and locked | "Fever and cough for 3 days" |
| NoteAddendum | Added to a signed note later | "CBC: WBC 14,000" |
| Diagnosis | A code from the code list, the doctor's own words, or both; one primary per visit | J20.9 Acute bronchitis, unspecified (primary) |
| DiagnosisCode | The code list (ICD-10 now, ICD-11 later), loaded by a command | J20.9, source `demo` |
| Prescription | Issued once with all its medicines; never edited, cancelled with a reason | Amoxicillin 500 mg, 1 capsule TDS × 5 days, qty 15 |

Rules:

- **Opening:** an appointment check-in, or a walk-in ticket becoming `waiting` (same-day ticket or check-in), opens the encounter in the same transaction. The doctor's start and complete move it along; a cancelled ticket or a nightly walk-in no-show cancels it. If the `emr` module is off for the facility, nothing is opened.
- **Numbers:** `OP-<BS year>-<7 digits>`, gap-free per facility, restarting each BS year (`core.next_number`, series `ENC-OP-2083`). The BS year comes from `nepali-datetime` (`apps/emr/bsdate.py`).
- **ADR-001:** scheduling and queue call `apps.emr.services` with plain values; EMR never reads their tables. Other modules read EMR through `apps.emr.selectors` (for example `encounter_summary` for billing, `prescription_for_dispense` for pharmacy, `active_diagnoses` for claims).
- **Append-only:** nothing is deleted. Vitals are corrected by a new set (`corrects`), notes get addenda after signing, diagnoses are removed with a reason, prescriptions are cancelled with a reason. The originals stay in the history.
- **Who writes:** the visit's own doctor writes the note, diagnoses and prescriptions. Any doctor can add an addendum to a signed note. Vitals: doctors (`emr.write`), and nurses once the Nursing module is on (`nursing.write`).
- **When:** vitals and prescriptions only while the visit is open or in consultation (report: orders need an open encounter). The note and diagnoses can still be finished after Complete, never on a cancelled visit.
- **Note versions:** every save sends the version it loaded. If someone saved in between (another tab), the save is refused with 409 and the doctor reloads (optimistic locking).
- **Controlled drugs:** the doctor ticks "controlled"; the prescription then needs a council registration on file and not expired. The registration number is copied onto every prescription.
- **Plausibility limits on vitals** catch typing mistakes (temperature 382, pulse 7). They are not clinical normal ranges.
- **Privacy:** restricted and merged patients are hidden, as in patient search. Every view of clinical data and every change is written to the security audit log.

### Flow

```mermaid
stateDiagram-v2
    [*] --> open: appointment check-in / walk-in arrives
    open --> in_consultation: doctor starts
    in_consultation --> completed: doctor completes
    open --> cancelled: ticket cancelled / walk-in no-show
    completed --> [*]
    cancelled --> [*]
```

### Commands

```
python manage.py load_demo_icd10            # 20 demo ICD-10 codes, marked "demo" (development only; senior, 28 Dec 2026)
python manage.py load_icd_codes icd10.csv   # the hospital's licensed list (CSV columns: code,title); before go-live
python manage.py load_icd_codes icd11.csv --system ICD11
```

`load_icd_codes` loads the whole file in one transaction (one bad row and nothing changes). Codes missing from the new file are switched off, not deleted. The demo command never overwrites imported codes. ICD-10 belongs to the WHO and needs a licence for use in software; ICD-11 is free to use.

### API

All under `/api/v1/emr/`.

| Method | URL | Who | Purpose |
|--------|-----|-----|---------|
| GET | `encounters/?walk_in_ticket=12` (or `?appointment=`, `?patient=`) | `emr.read` | Find a visit; includes `is_my_visit` |
| GET | `encounters/{id}/` | `emr.read` | One visit |
| GET | `encounters/history/?patient=<uuid>&before=<id>&limit=20` | `emr.read` | Past visits, newest first: complaint, diagnoses, latest vitals, medicines |
| GET, POST | `encounters/{id}/vitals/` | read: `emr.read`; record: `emr.write` or `nursing.write` | List vitals; record a set (`{"bp_systolic": 120, "bp_diastolic": 80, "temperature_c": "38.6"}`; correction: add `"corrects": <id>`) |
| GET, PUT | `encounters/{id}/note/` | read: `emr.read`; write: visit's doctor | Read the note (404 if none yet); save the draft (send `version` once it exists) |
| POST | `encounters/{id}/note/sign/` | visit's doctor | `{"version": 3}`; locks the note |
| POST | `encounters/{id}/note/addenda/` | any doctor | `{"text": "..."}`; signed notes only |
| GET | `diagnosis-codes/?q=bronch` | `emr.read` | Search the code list (at least 2 letters, at most 20 results) |
| GET, POST | `encounters/{id}/diagnoses/` | read: `emr.read`; add: visit's doctor | `{"code_id": 12, "text": "", "is_primary": true}` |
| POST | `encounters/{id}/diagnoses/{dx_id}/remove/` | visit's doctor | `{"reason": "..."}` |
| GET, POST | `encounters/{id}/prescriptions/` | read: `emr.read`; issue: visit's doctor | `{"items": [{"drug_name": "Amoxicillin", "strength": "500 mg", "form": "capsule", "dose": "1 capsule", "frequency": "TDS", "duration_days": 5, "quantity": 15}], "advice": ""}` |
| POST | `encounters/{id}/prescriptions/{rx_id}/cancel/` | the prescriber | `{"reason": "..."}` |

There is no endpoint to create an encounter: only an arrival opens one. Every endpoint needs the "emr" module on for the facility (`X-Facility-Code` header). Responses: 400 bad input, 403 no permission, 404 not found (or patient hidden), 409 refused by an EMR rule (`detail` says why).

Frequency codes: `OD` once a day, `BD` twice, `TDS` three times, `QID` four times, `HS` at bedtime, `SOS` when needed, `STAT` once now.

### Screen

`/visits/:encounterId` (module `emr`, permission `emr.read`): patient banner, then Vitals, Doctor's note, Diagnoses and Prescription on the left, Past visits on the right. Writing tools show only for the visit's own doctor; others see it read only. Reached from **My walk-in queue** ("Open visit record" once the patient is in) and from the appointment list's action menu.

### Settings and dependencies

| Item | Value | Meaning |
|------|-------|---------|
| `nepali-datetime` | `1.0.8.5` (in `requirements.txt`) | BS year for encounter numbers; to move into `apps.core` when a shared BS helper is agreed |
| Code list | demo until go-live | Load the licensed list with `load_icd_codes` |

### Tests

```
python manage.py test apps.emr --parallel 1
```
