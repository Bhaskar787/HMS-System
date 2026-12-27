# Testing and verification

## Safe database setup

Use a dedicated disposable PostgreSQL instance or database. Never run Django
tests against hms_db or an unknown test database. Create a separate local
PostgreSQL database and role with permission to create test databases, or
pre-provision a uniquely named disposable test database. Verify its host,
port and ownership before running tests. Django normally creates a test_
prefixed database from DATABASE_URL and destroys it afterward. Never approve
an existing database deletion unless it is confirmed disposable.

For example, in a private test shell set DATABASE_URL to the authorized
local disposable base database. Use placeholders for credentials

```sh
export DATABASE_URL='postgresql://<test-user>:<password>@127.0.0.1:<test-port>/hms_otp_dev_regression'
export HMS_ENVIRONMENT=test
cd backend
source .venv/bin/activate
python manage.py test --noinput
```

The example is a template. Use an independently provisioned disposable
instance and a valid URL. Configure all required Django keys privately.
Do not reuse the local OTP provider in production. Remove only test resources
whose ownership and disposal have been verified.

## Backend checks

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python -m compileall -q apps config
python manage.py spectacular --validate --fail-on-warn --file /tmp/hms-schema.yaml
```

The full suite exercises authorization, portal, scheduling and other workflows.
Focused suites can be selected by app or module. Run migration rehearsals on
fresh and authorized synthetic upgrade databases. Never use the development
database for destructive test setup.

## Frontend checks

```sh
cd frontend
pnpm test
pnpm lint
pnpm build
```

Build includes TypeScript checking and Vite bundling. Node tests cover client
logic and contracts. Browser verification should use synthetic accounts on an
isolated database. Rehearse invitation, password setup, recovery, portal OTP,
booking and cancellation with the configured local providers. Verify disabled
modules, wrong facility access, retry behavior and responsive layouts.
Do not capture credentials, OTPs or patient information in screenshots.

## Evidence

The B3M request reported 506 backend and 53 frontend tests passing before this
documentation phase. The application suites were not rerun for B3M. Strict
OpenAPI validation and documentation generation were run in B3M using a
non-connected placeholder database configuration. See the phase audit.


## C1I5 acceptance

See [queue integration acceptance](phase-c1i5-integration-acceptance.md) for the final test matrix, evidence and printing checklist.
