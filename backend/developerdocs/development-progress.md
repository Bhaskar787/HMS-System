# Development progress

| Phase | Status and scope |
|---|---|
| B2B1–B2B6 | Django Admin security hardening for tokens, RBAC, patients, scheduling, core, identity and portal |
| B3A–B3I | Authorization delegation, authentication lifecycle, patient portal ownership, scheduling and integration hardening |
| B3J | Opt-in local OTP delivery with encrypted private outbox |
| B3K | Explicit synthetic provenance for authorized local development database use |
| B3L | Staff invitation, email delivery, assisted password reset and automatic sign-in after setup |
| B3M | Documentation consolidation and PDF regeneration |
| C1 | In development by another team member on a separate branch |
| C2A and later | Pending |

## Verification evidence

The B3M request reports 506 backend tests and 53 frontend tests passing, with
TypeScript build, lint, Django checks, migration drift, OpenAPI validation and
Python compilation passing. These are prior reported results. See
[documentation audit](phase-b3m-documentation-audit.md) for checks actually
performed during B3M.

Gmail SMTP configuration and authentication were manually verified previously.
Actual invitation delivery and the complete browser recovery journey remain
unverified. Production readiness also requires approved SMS and payment
integrations, operational scheduling, shared throttling, protected backups,
independent audit protection and deployment review.
