# HMS Developer Documentation

This documentation describes the implementation currently present in this repository. Source code is authoritative where older reports or notes differ. The project is a Django modular monolith with a React client; the implemented clinical workflows currently center on identity/RBAC, patient registration/search and appointment scheduling.

## Start here

| Topic | Guide |
|---|---|
| Architecture and request flow | [Architecture](architecture.md) |
| Development history and verification state | [Progress record](development-progress.md) |
| Django applications | [Backend guide](backend-guide.md) |
| React routes, API client and feature alignment | [Frontend and integration](frontend-integration.md) |
| Entities, keys, constraints and migrations | [Database guide](database-guide.md) |
| Authentication, RBAC, privacy and Django Admin | [Security guide](security.md) |
| Implemented HTTP endpoints | [API reference](api-reference.md) |
| End-to-end user flows | [Workflows](workflows.md) |
| Local setup | [Setup guide](setup.md) |
| Tests and verification | [Testing guide](testing.md) |
| Gaps and next work | [Known limitations and roadmap](known-limitations.md) |

## Diagrams

- [System architecture](diagrams/system-architecture.mmd)
- [Authentication](diagrams/authentication-workflow.mmd)
- [Patient registration](diagrams/patient-registration.mmd)
- [Scheduling](diagrams/scheduling-workflow.mmd)

## Generated PDF

The printable combined guide is [HMS_Developer_Guide.pdf](HMS_Developer_Guide.pdf). The architecture/API document retained under its previous filename is [HMS_Backend_Architecture_and_API.pdf](HMS_Backend_Architecture_and_API.pdf).

## Reading conventions

- **Implemented** means source code and/or tests for the behavior exist.
- **Verified** means a test or check was actually run and its result is recorded with scope and date.
- **Pending** means this documentation pass did not verify runtime behavior. A test file existing does not prove a test was executed.
- API permission requirements summarize current view permission code. Facility and department context can narrow access further.
- UI route guards improve navigation; the API remains the authorization boundary.
