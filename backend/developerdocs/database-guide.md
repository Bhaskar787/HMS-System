# Database guide

## Identity and relationships

PostgreSQL stores all HMS domain records. Patient primary keys are UUIDs. UHIDs
are separate human-facing identifiers allocated using a locked number series.
Staff users and patient portal users have distinct eligibility checks. A
practitioner profile belongs to a staff profile. Role assignments join users,
groups, facilities and optional departments with validity and revocation fields.

[Full model relationship inventory](reference/model-relationships.md) and
[generated relationship diagram](diagrams/model-relationships.mmd) include
actual foreign keys, nullable links and deletion behavior.

:::figure database

## Patient and scheduling records

A patient belongs to a registering facility and may have contacts, encrypted
identifiers with lookup hashes, addresses, relationships and consent records.
Restricted and merged records have special visibility rules. The presence of a
merge model does not establish a complete merge or unmerge workflow.

A weekly DoctorSchedule links a practitioner, department and facility. Generated
Slot rows link to that schedule. Appointments reference the patient, practitioner
and slot. BookingRequest binds an optional retry key to its actor, facility and
appointment. Active-state uniqueness constraints prevent competing bookings.
The appointment captures its session end for deadline calculations.

PatientAccount links one user to one patient. OTPChallenge stores a keyed code
digest and encrypted payload, not the code. OTPAbuseBucket tracks limits.
AssistedVerification records authorized in-person recovery. SyntheticPortalProvenance
marks only new local synthetic registrations. StaffEmailDelivery stores delivery
metadata, without message bodies or credentials. SecurityAuditEvent and
RolePermissionChange retain security history.

## Deletion and migrations

Historical relationship protection and the limits of Django deletion
controls are described in [the lifecycle policy](record-lifecycle.md).

PROTECT relationships prevent deletion of referenced rows. CASCADE and SET_NULL
are used on specific dependent or optional links. Review the generated inventory
and model definitions before any change. Preserve historical records and use
authorized lifecycle operations. Application-level audit immutability does not
prevent a database administrator from altering storage.

Important migrations include patients 0004 for UUID primary keys, identity 0009
for authentication lifecycle and 0010 for staff email onboarding, scheduling
0009 for captured session deadlines and 0010 for booking idempotency, and portal
0004 for synthetic provenance. Portal 0003 irreversibly retires legacy
patient-only passwords and clears prior verification. Scheduling 0009 backfills
from available schedule data, which may not reflect past schedule edits.
Scheduling 0006 rejects unmapped legacy references. Inspect each migration and
rehearse upgrades on an authorized protected clone before deployment.

## Inspection

Run `python manage.py showmigrations` and `python manage.py migrate --plan`
against the intended environment. Use `python manage.py makemigrations --check
--dry-run` for drift detection. Back up and verify restore before applying
approved migrations. Do not use a development database for automated tests.

## B3N2 lifecycle migration

Identity migration 0012 changes the staff status choices to include suspended.
It does not rewrite existing records. B3N1 migrations and 0012 must be applied
only through the normal approved deployment process. Rehearse both fresh and
upgrade migrations on disposable PostgreSQL databases before deployment.

## B3N3 schedule lifecycle

Identity migration 0013 widens ModulePermission.action from 20 to 40 characters
for the approved lifecycle actions. Existing permissions and records are
preserved. Run the normal migration and `python manage.py sync_rbac` during an
authorized deployment. Customized role grants are retained for manual review.
Schedule activity and manual slot blocks use existing fields. No schedule,
appointment or audit history is deleted.

## Patient correction storage

PatientCorrectionHistory stores protected patient, actor and scope references,
a per-patient version and encrypted evidence. A unique constraint protects
version ordering. PatientContact.is_current retains superseded contacts.
PatientAccount.contact_reverification_required blocks ownership after a login
contact correction. Apply the new patient and portal migrations only through
the normal reviewed deployment process.

## Patient merge relationships

Migration 0008 adds immutable merge requests and a nullable one-to-one link
from the existing merge record to its request. Both patient references and
staff references use protected foreign keys. Existing merge rows remain intact.
The dependency fingerprint contains no raw patient values. Run migrations and
RBAC synchronization through the approved deployment process.


## B3N5 integration audit

See the [B3N5 integration audit](phase-b3n5-integration-audit.md) for observed scope, lifecycle, confirmation, dependency and frontend limitations. The audit is historical. See the subsequent B3N5B and B3N5C sections for approved corrections.

## B3N5C access history

Patient migration 0009 adds protected patient department request and grant
tables. A partial unique constraint permits one open grant per patient and
department. Checks constrain expiry to 30 days and enforce closure consistency.
Cross-table facility and eligibility checks run in transactional services.
No data migration or automatic grant backfill is included.

## B3N8 local provisioning

The approved local example adds one StaffProfile and one facility-wide
RoleAssignment to an existing user, plus two append-only security audit events.
It does not change the user, role definitions or patient records. The initial
association and assignment must be transactional. The standard invitation
workflow creates a new user and cannot attach an existing one. See
[security](security.md) for prerequisites and [B3N8 readiness](phase-b3n8-local-readiness.md)
for verification. No schema change is required.


## B3N9 audit indexes

Core migration 0006 adds the facility, descending creation time and ID
index for the event feed. Identity migration 0014 adds descending change
time and ID indexes, with and without a role prefix. These use PostgreSQL
concurrent index creation outside a transaction. Review migration state and
index validity after an interrupted deployment before retrying. No migration
was applied to the local development database during B3N9.

On 100,000 synthetic events across five facilities, the facility query
previously sorted 20,000 matching rows. The new index allowed a 26-row index
scan. In one local run, execution changed from 5.107 ms and 1,449 shared
buffer hits to 0.021 ms and 8 hits. A 50,000-row synthetic role history
query used the time index and returned 26 rows in 0.013 ms. These timings
depend on data and cache state. Actor foreign keys already have indexes.
Action and result indexes were not added because their benefit depends on
production selectivity. Permission delta filters inspect JSON within the
authorized query and may require more work on large histories.


## Queue persistence

Queue migrations 0001–0004 and scheduling 0011 are part of the current migration graph. Cross-table visit integrity also depends on service locks. See [C1I6 queue handover](phase-c1i6-queue-handover.md).


## C4A2 laboratory catalogue

Laboratory migrations 0001–0002 create eight UUID tables with protected foreign
keys. PostgreSQL check and unique constraints cover canonical codes, version
identity, positions, datatype shape and dates. The btree_gist-backed exclusion
constraint prevents overlapping published effective periods for a test.
Triggers protect published definitions and children, enforce key facility and
parent relationships, and prevent semantic edits to referenced master rows.
Services serialize same-facility writes on the laboratory module flag and
check cross-row panel and reference rules. Dates use inclusive starts and
exclusive ends, with a null end representing an open period.
See the [C4A2 migration and model guide](phase-c4a2-laboratory-catalogue.md) and
[model relationships](reference/model-relationships.md).


## C4A3A order foundation

Laboratory migrations 0003–0004 add `LabOrder`, `LabOrderedTest` and
`LabCommandReceipt`. UUID keys and protected references retain order and
catalogue history. A facility-code trigger protects the namespace used by
`NumberSeries` for LIS accessions. Order, line and receipt guards enforce
identity, relationship and transition integrity. See the
[relationship diagram](diagrams/model-relationships.mmd) and
[C4A3A migration guide](phase-c4a3a-laboratory-orders.md).

## C4A3B specimen relationships

Laboratory migrations 0005–0006 add LabSpecimen, LabSpecimenAssignment and LabSpecimenEvent. The active assignment key joins an ordered test and pinned requirement. The specimen barcode is globally unique. The guard migrations preserve specimen identity, event sequencing, order progress and receipt consistency. See [C4A3B schema](phase-c4a3b-specimen-collection.md) and [model relationships](reference/model-relationships.md).


## C4A3C specimen disposition

Laboratory migrations 0007 and 0008 add state and custody fields, a protected predecessor relationship and a partial unique index for a current requirement assignment. PostgreSQL validates specimen state events, active assignments and receipt consistency. See [C4A3C](phase-c4a3c-specimen-disposition.md).

## C4A4A result revisions and provenance

Laboratory migrations 0009 and 0010 extend LabOrderedTest with an assignee and work revision and create LabResultSet, LabObservation and LabObservationSample. Exact catalogue, specimen, assignment and actor references are protected. Partial uniqueness permits one current result per ordered test. PostgreSQL protects sealed results and append-only observations and ensures specimen invalidation and result eligibility agree at commit.

[C4A4A result entry](phase-c4a4a-laboratory-result-entry.md)

## C4A4B result review ledger

Migrations 0011 and 0012 add protected review decisions, review versions and correction lineage. PostgreSQL enforces append-only decisions, exact sealed generations, current specimen integrity and actor separation. Existing result observations keep their identifiers and content.

[C4A4B laboratory result authorization](phase-c4a4b-laboratory-result-authorization.md)

## C4A4C critical assessment and event ledgers

Migrations 0013 and 0014 add an immutable assessment linked to each sealed observation and an append-only critical event ledger. Protected links capture exact provenance and lifecycle causes. PostgreSQL guards events, validates sequence and prevents generic deletion.

[C4A4C critical result communication](phase-c4a4c-critical-result-communication.md)

## C4A5A sealed reports and private artifacts

Migrations 0015 and 0016 add four laboratory report tables and PostgreSQL guards. NumberSeries allocates a stable non-resetting facility sequence. Manifest content, exact result decisions and historical artifacts are retained.

[C4A5A report foundation](phase-c4a5a-laboratory-report-foundation.md)

## C4A5B report publication ledger

Migrations 0017 and 0018 add a protected append-only publication ledger and PostgreSQL state, sequence and critical eligibility guards. Existing sealed report and artifact rows are preserved.

[C4A5B report lifecycle](phase-c4a5b-report-lifecycle.md)

## Analyzer transport schema

Laboratory migrations 0019 and 0020 add scoped instruments, immutable profile revisions and approvals, credentials, transport messages and intake events. Retain original evidence and link conflicts to the first receipt. PostgreSQL enforces uniqueness and protected history. Read access to ciphertext is confined to the private database tier. See [C4A6A retention and verification](phase-c4a6a-analyzer-foundation.md).

## Analyzer mapping, validation and provenance

Migrations 0021 through 0024 add mappings, review attempts, candidates, unique message imports and links from observations to the exact validated candidates. Existing receipts and clinical result history are preserved.


## C4A7D local migration state

The read-only local inspection found EMR 0001-0006 and laboratory 0001-0025 pending. Laboratory 0001 requests btree_gist; laboratory 0025 depends on EMR 0006. Review the [acceptance report](phase-c4a7d-final-integration-acceptance.md) before deployment.
