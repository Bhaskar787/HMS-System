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
