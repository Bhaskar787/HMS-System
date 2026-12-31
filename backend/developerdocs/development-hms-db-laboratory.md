# Local laboratory testing in hms_db

Synthetic laboratory testing is disabled by default. This opt-in is for a
loopback development workstation containing test data. It does not enable
clinical operations. Never use it in production or expose the server through
a proxy or tunnel.

The database must be PostgreSQL on loopback port 5433, named exactly
`hms_db`. The configured and live database identity, address and port are
checked. Requests must originate on loopback with a loopback host. The
isolated `hms_otp_dev_*` mode remains available with its original settings.
For a local Docker mapping to PostgreSQL port 5432, the development opt-in
also verifies the actual client TCP peer is loopback on port 5433 and the
server reports a private address. The isolated mode retains its stricter
direct-loopback check.

## Local configuration

First create the private local OTP configuration described in
[local OTP development](local-otp-development.md). Keep its HMAC key stable
and its private outbox outside the repository. The configuration must use the
local development provider and `PORTAL_DEV_OTP_ALLOW_HMS_DB=True`. It creates
provenance only for new synthetic portal registrations. Existing patients
are never enrolled by phone, name or UHID. A number already used by an
existing account cannot be used to claim it.

In the backend terminal, load that private configuration and set:

```sh
source "$HOME/.hms-otp-hms-db-env"
export HMS_ENVIRONMENT=development
export DJANGO_DEBUG=True
export DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
export PORTAL_DEV_OTP_ISOLATED=False
export PORTAL_DEV_OTP_ALLOW_HMS_DB=True
export LABORATORY_DEVELOPMENT_HMS_DB_ENABLED=True
export LABORATORY_SYNTHETIC_ORDERING_ENABLED=True
export LABORATORY_ORDER_INTEGRATION_MODE=synthetic_disabled
export LABORATORY_PERFORMING_DEPARTMENTS=A01:LAB
export PORTAL_SYNTHETIC_LAB_REPORTS_ENABLED=True
export LABORATORY_REPORT_STORAGE_ROOT="$HOME/.hms-dev-lab-reports"
mkdir -p "$LABORATORY_REPORT_STORAGE_ROOT"
chmod 700 "$LABORATORY_REPORT_STORAGE_ROOT"
export ANALYZER_SYNTHETIC_INTAKE_ENABLED=True
```

Replace `A01:LAB` with your approved facility and performing department codes.
The lab catalogue, module, staff registrations, permissions, treatment
relationships and department access must also be configured. Use only the
synthetic analyzer simulator; leave operational approval and external
notification integrations disabled. Report storage must be a canonical,
private directory outside the repository.

Check the connection and migration plan before starting. These commands do
not apply migrations.

```sh
cd ~/Documents/hospital-management-system/backend
source .venv/bin/activate
python manage.py shell -c "from django.db import connection; c=connection.cursor(); c.execute('SELECT current_database(), inet_server_addr()::text, inet_server_port()'); name, addr, port=c.fetchone(); assert name == 'hms_db' and addr in ('127.0.0.1/32', '127.0.0.1', '::1/128', '::1') and port == 5433; print(name, addr, port)"
python manage.py showmigrations --plan
python manage.py runserver 127.0.0.1:8001
```

In a second terminal:

```sh
cd ~/Documents/hospital-management-system/frontend
VITE_API_URL=http://127.0.0.1:8001 pnpm dev --host 127.0.0.1 --port 5173 --strictPort
```

Stop any existing servers on these ports first. Open http://localhost:5173/.
If migrations are pending, review and back up the database before separately
authorizing migration. No migration, RBAC synchronization or data seeding
is performed by this setup. Do not run test suites against `hms_db`.

Register a fresh synthetic patient through the trusted local portal flow
using an unused allowlisted phone and complete local OTP verification.
Existing patients without server-created synthetic provenance remain blocked.
The local OTP retrieval command is described in the OTP guide. The patient
must also have portal consent and an authorized treatment relationship for
the selected doctor. Lab staff must use their own authorized accounts for
collection, receiving, results, independent verification and authorization.
Issue and separately disclose the report before viewing it in the portal.

To turn this off, stop Django and remove the overrides or set
`LABORATORY_DEVELOPMENT_HMS_DB_ENABLED=False`. Restart Django. Existing
test orders and audit records remain in the database. The artifact cleanup
command remains restricted to isolated databases.
