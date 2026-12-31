# HMS Mobile (`hms_mobile`)

Unified Flutter client (Android, iOS, macOS, Linux, Windows, Web targets) backed by the HMS Django REST API (`/api/v1/` and `/api/v1/portal/`).

## Workspaces Included

At sign-in, switch between three role workspaces and toggle **English (`EN`) / नेपाली (`नेपाली`)**:

1. **Patient** (`AudienceMode.patient` -> `PatientPortalShell`)
   - OTP authentication (`/api/v1/portal/login/` -> `/api/v1/portal/otp/verify/` -> `/api/v1/portal/me/`)
   - Tabs: **Overview**, **Visits** (appointments & queue tokens), **Bills & Pay**, **Reports & Share** (lab reports & 24h external share links)
2. **Doctor / Nurse** (`AudienceMode.staff` -> `ClinicalRoundsShell`)
   - Staff JWT sign-in (`/api/v1/auth/login/` -> `/api/v1/auth/me/`)
   - Tabs: **OPD Queue** (with Call Next Patient), **Ward Rounds** (active inpatient admissions & vitals recording), **MAR & Vitals** (nursing medication worklist & dose administration)
3. **Hospital Admin** (`AudienceMode.admin` -> `HospitalAdminShell`)
   - Staff/Admin JWT sign-in (`/api/v1/auth/login/` -> `/api/v1/auth/me/`)
   - Tabs: **Summary** (BS/AD date banner, OPD/ER/IPD census, collections/refunds/deposits, unbilled charges, stock alerts), **Approvals** (Stores batch corrections, draft purchase orders, high-value billing refunds), **Modules & Ops** (feature module toggles & outbox dead-letter replay)

## Bikram Sambat & Localization

- `lib/core/bs_calendar_data.dart` and `lib/core/bikram_sambat.dart` implement `1975-2100 BS` calendar conversion matching the backend `nepali_datetime` tables.
- `lib/core/localization.dart` provides runtime EN/NE (`AppLocale.en` / `AppLocale.ne`) UI switching.

## Running & Testing

```bash
cd mobile
flutter pub get
flutter analyze
flutter test
```

When pointing at a local backend from an Android emulator, set **Server Base URL** on the sign-in screen to `http://10.0.2.2:<port>` (or your LAN/HTTPS origin) and **Facility Code** (default `A01`).
