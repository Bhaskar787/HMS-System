# HMS Mobile (`hms_mobile`)

Unified Flutter client (Android, iOS, macOS, Linux, Windows, Web targets) backed by the HMS Django REST API (`/api/v1/` and `/api/v1/portal/`).

## Workspaces Included

At sign-in, switch between three role workspaces and toggle **English (`EN`) / नेपाली (`नेपाली`)**:

1. **Patient** (`AudienceMode.patient` -> `PatientPortalShell`)
   - OTP authentication (`/api/v1/portal/login/` -> `/api/v1/portal/otp/verify/` -> `/api/v1/portal/me/`)
   - Tabs: **Overview**, **Visits** (appointments & queue tokens), **Billing** (invoices & online pay), **Reports** (lab reports & 24h external share links)
2. **Doctor / Nurse** (`AudienceMode.staff` -> `ClinicalRoundsShell`)
   - Staff JWT sign-in (`/api/v1/auth/login/` -> `/api/v1/auth/me/`)
   - Tabs: **OPD Queue** (with Call Next Patient), **Ward Rounds** (active inpatient admissions & vitals recording), **MAR** (nursing medication worklist & dose administration)
3. **Hospital Admin** (`AudienceMode.admin` -> `HospitalAdminShell`)
   - Staff/Admin JWT sign-in (`/api/v1/auth/login/` -> `/api/v1/auth/me/`)
   - Tabs: **Summary** (BS/AD date banner, OPD/ER/IPD census, collections/refunds/deposits, unbilled charges, stock alerts), **Approvals** (Stores batch corrections, draft purchase orders, high-value billing refunds), **Modules** (feature module toggles & outbox dead-letter replay)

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

A debug build may use plain `http` to reach a server on your own network: `http://10.0.2.2:<port>` from the Android emulator, or your computer's LAN address. A release build only accepts `https`.

## Sign-in

The app renews its sign-in while it is used, and stays signed in after it is closed until the server's refresh time runs out (one day). The refresh token is kept in the phone's encrypted store, never the password. Signing out ends the person's sign-ins everywhere.

## Release

```bash
flutter build appbundle --release --dart-define=HMS_SERVER=https://hms.example.org
```

- `HMS_SERVER` fills in the server address. Add `HMS_WEBSITE` if the patient website is on another address; share links use it.
- Android signing: create a keystore, then `android/key.properties` with `storeFile`, `storePassword`, `keyAlias` and `keyPassword`. `storeFile` is relative to `android/`. Both are ignored by git; keep them safe, because updates need the same key. Without the file the release is unsigned and cannot be installed.
