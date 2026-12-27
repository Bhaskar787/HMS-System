# Backend developer guide

## Application ownership

| App | Main source | Responsibility |
|---|---|---|
| core | apps/core | Facilities, departments, module catalog, geography, number series, audit and job wrapper |
| identity | apps/identity | User and staff identity, role grants, delegation, JWT lifecycle, onboarding and practitioner setup |
| patients | apps/patients | Patient registration, privacy-aware selection, contacts, identifiers and consent |
| scheduling | apps/scheduling | Weekly schedules, generated slots, bookings and lifecycle transitions |
| portal | apps/portal | OTP challenges, patient account ownership, assisted recovery and patient API |

## Request path

Views apply authentication, permissions and throttles. Serializers validate
input. Services own transactional mutations, while selectors and access helpers
limit reads. Keep facility, department, patient and practitioner checks in
backend code. Use the shared security audit writer with allowlisted metadata.
Never include credentials, OTPs, recovery tickets or patient details in logs.

## Operational commands

```sh
python manage.py seed_initial
python manage.py sync_rbac
python manage.py generate_slots --days 30
python manage.py hms_job expire_holds
python manage.py hms_job mark_no_shows
```

Run against the intended local environment only. Seed and sync modify catalog
data. Slot generation needs active practitioner schedules. The job wrapper
uses PostgreSQL advisory locks. See [operations](operations-b3g.md) for
scheduling and cleanup. No recurring worker is bundled.
