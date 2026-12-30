# HMS developer documentation

## Start here

| Topic | Guide |
|---|---|
| Runtime and boundaries | [Architecture](architecture.md) |
| Django apps and services | [Backend](backend-guide.md) |
| Data model and migrations | [Database](database-guide.md) |
| Authorization and privacy | [Security](security.md) |
| Record lifecycle | [Lifecycle policy](record-lifecycle.md) |
| Seed permissions | [Role matrix](reference/default-role-permissions.md) |
| API contract | [API guide](api-reference.md) and [operation index](reference/api-operations.md) |
| Browser integration | [Frontend](frontend-integration.md) |
| Local installation | [Setup](setup.md) and [environment](environment.md) |
| Patient portal | [OTP](patient-portal-otp.md) and [authorization](portal-authorization.md) |
| Local OTP | [Development modes](local-otp-development.md) |
| Staff email | [Onboarding and SMTP](staff-onboarding-email.md) |
| Scheduling | [Lifecycle](scheduling-security.md) and [operations](operations-b3g.md) |
| Verification | [Testing](testing.md), [B3N8 readiness](phase-b3n8-local-readiness.md) and [B3M audit](phase-b3m-documentation-audit.md) |
| Roadmap | [Progress](development-progress.md) and [limitations](known-limitations.md) |

## Printable guides

[Developer guide](HMS_Developer_Guide.pdf) and
[Backend architecture and API](HMS_Backend_Architecture_and_API.pdf) are
generated from the Markdown sources. See [generation instructions](generation.md).
The original stakeholder report is maintained separately and must not be
overwritten by this workflow.

## Diagrams

- [System architecture](diagrams/system-architecture.mmd)
- [Model relationships](diagrams/model-relationships.mmd)
- [Appointment states](diagrams/appointment-states.mmd)
- [Patient registration](diagrams/patient-registration.mmd)
- [Authentication](diagrams/authentication-workflow.mmd)

## Evidence

Implementation is determined from source. Historical audit reports retain the
results and limitations of their original runs. Current live grants can differ
from the default role catalog. A passing schema check does not establish
production readiness.

For the B3N4C permission matrix, merge limitations and operations, see
[record lifecycle](record-lifecycle.md) and [API reference](api-reference.md).

For frontend lifecycle integration, role verification and remaining browser
coverage, see [B3N6 acceptance](phase-b3n6-frontend-acceptance.md).

## Operational administrator access

For the distinction between system and hospital administration, see
[security](security.md). The [B3N8 readiness report](phase-b3n8-local-readiness.md)
records local provisioning, verification evidence and the acceptance checklist.
Use [setup](setup.md) for startup and [local OTP](local-otp-development.md) for
synthetic codes.


## C1I3E queue dashboard

[C1I3E queue dashboard alignment](phase-c1i3e-queue-dashboard-alignment.md) documents dashboard scope, API and acceptance.


## C1I4A public queue

[C1I4A public queue integration](phase-c1i4a-public-queue-integration.md) covers public ticket and board acceptance.


## C1I4B queue audit

[C1I4B transactional queue audit](phase-c1i4b-transactional-audit.md)


## C1I5 acceptance

See [queue integration acceptance](phase-c1i5-integration-acceptance.md) for the final test matrix, evidence and printing checklist.


## Queue development freeze

Start with the consolidated handover for architecture, permissions, endpoints and manual acceptance. See [C1I6 queue handover](phase-c1i6-queue-handover.md).


## Laboratory

- [C4A1 architecture design](phase-c4a1-lis-architecture-design.md)
- [C4A2 catalogue implementation, API and verification](phase-c4a2-laboratory-catalogue.md)
- [C4A3A synthetic orders, accessions and verification](phase-c4a3a-laboratory-orders.md)
- [C4A3B synthetic specimen collection, labels and verification](phase-c4a3b-specimen-collection.md)
- [C4A3C synthetic receiving, disposition and recollection](phase-c4a3c-specimen-disposition.md)
- [C4A4A synthetic bench worklist and manual result entry](phase-c4a4a-laboratory-result-entry.md)
- [C4A4B synthetic result verification, authorization and correction](phase-c4a4b-laboratory-result-authorization.md)
- [C4A4C synthetic critical communication and acknowledgment](phase-c4a4c-critical-result-communication.md)
- [C4A5A synthetic reports and private PDF generation](phase-c4a5a-laboratory-report-foundation.md)
- [C4A5B synthetic report lifecycle](phase-c4a5b-report-lifecycle.md)
- [C4A5C synthetic patient portal reports and browser evidence](phase-c4a5c-patient-portal-reports.md)

- [C4A5D laboratory staff workspace and synthetic acceptance](phase-c4a5d-laboratory-workspace-acceptance.md)
- [C4A6A synthetic analyzer foundation](phase-c4a6a-analyzer-foundation.md)
- [C4A6B analyzer review and result import](phase-c4a6b-analyzer-result-import.md)
- [C4A6C synthetic analyzer simulator, frontend completion and acceptance](phase-c4a6c-analyzer-integration-acceptance.md)

## Latest integration acceptance

See [C4A7D final acceptance](phase-c4a7d-final-integration-acceptance.md)
for local migration status, isolated synthetic setup and the manual checklist.
