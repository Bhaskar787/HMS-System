# Backend developer guide

## Application ownership

| App | Main source | Responsibility |
|---|---|---|
| core | apps/core | Facilities, departments, module catalog, geography, number series, audit and job wrapper |
| identity | apps/identity | User and staff identity, role grants, delegation, JWT lifecycle, onboarding and practitioner setup |
| patients | apps/patients | Patient registration, privacy-aware selection, contacts, identifiers and consent |
| scheduling | apps/scheduling | Weekly schedules, generated slots, bookings and lifecycle transitions |
| portal | apps/portal | OTP challenges, patient account ownership, assisted recovery and patient API |
| laboratory | apps/laboratory | Catalogue and synthetic orders, version lifecycle, scoped access and accession allocation |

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


## Laboratory order entry points

`order_access` owns synthetic isolation and scope resolution. `order_services`
owns accession allocation, receipt replay, exact catalogue expansion and
cancellation transactions. `order_views` exposes the staff API and records
denials and conflicts after rollback. The [phase guide](phase-c4a3a-laboratory-orders.md)
describes isolated setup and migration verification.

## Synthetic specimen service

The specimen selector derives work from pinned requirements. The collection and label services own locks, assignment, barcode and audit persistence. The SVG label renderer is independent of any printer. See [C4A3B implementation](phase-c4a3b-specimen-collection.md).


## C4A3C specimen disposition

The disposition service applies receiving, assessment and recollection under the existing order locks. Specimen selectors expose current collection and readiness only from pinned requirements and active assignment history. See [C4A3C](phase-c4a3c-specimen-disposition.md).

## C4A4A laboratory services

Bench query selectors, result services and API serializers live in the laboratory app. The services use the existing synthetic order authorization and locking boundary. The specimen disposition service calls the result invalidation transition within the custody transaction.

[C4A4A result entry](phase-c4a4a-laboratory-result-entry.md)

## C4A4B review services

The laboratory review service reuses scoped order locks and the existing lifecycle confirmation for authorization. The decision ledger advances the result state in PostgreSQL. Never reopen a sealed revision for correction. Open a new numbered result after return or accepted replacement.

[C4A4B laboratory result authorization](phase-c4a4b-laboratory-result-authorization.md)

## C4A4C critical services

The critical assessment service runs after independent verification. The command adapter records local synthetic delivery outcomes and never calls an external transport. Existing review and specimen services append validity events under the shared order lock.

[C4A4C critical result communication](phase-c4a4c-critical-result-communication.md)

## C4A5A report services

The report services reserve a numbered artifact attempt and release database locks before rendering. Finalization rechecks eligibility and integrity. Failed and expired attempts are retained and can be cleaned from private storage.

[C4A5A report foundation](phase-c4a5a-laboratory-report-foundation.md)

## C4A5B publication services

The report lifecycle service locks the scoped order and version, verifies the exact artifact, and appends publication decisions with their audit records. Effective clearance is projected from the latest issue and current eligibility.

[C4A5B report lifecycle](phase-c4a5b-report-lifecycle.md)
