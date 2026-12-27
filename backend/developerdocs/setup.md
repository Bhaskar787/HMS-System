# Local development setup

## Prerequisites

Install Python compatible with backend/requirements.txt, Node.js compatible
with the frontend package versions, pnpm and Docker Compose. Start the Docker
daemon first. Commands below assume the repository root unless stated otherwise.

## Database and backend

```sh
docker compose -f infrastructure/docker-compose.yml up -d
docker compose -f infrastructure/docker-compose.yml ps
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
```

Edit the private .env before continuing. Set independent random Django, field
encryption and hashing keys. Match the database credentials to the Compose
configuration. Use development mode, DEBUG and loopback hosts locally. See
[environment reference](environment.md). Never commit .env. For an existing
installation, retain its encryption and hashing keys and back up before changes.

```sh
python manage.py migrate
python manage.py seed_initial
python manage.py sync_rbac
# Fresh installation only, if no system administrator exists
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8001
```

Seeding and migration write to the configured database. Run these only after
checking the local target. Seed creates facility A01, geography and the module
and role catalogs. It creates demo users only if HMS_DEMO_PASSWORD is set.
Synchronization preserves customized roles. Create departments, assign staff
roles and configure practitioner registration and sessions through authorized
administration. Generate slots after scheduling sessions exist.

## Frontend

In a second terminal from the repository root

```sh
cd frontend
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1 --port 5173 --strictPort
```

Open http://127.0.0.1:5173. The API defaults to http://127.0.0.1:8001.
PostgreSQL uses 5433. VITE_API_URL overrides the API origin at build time.
The alternative backend port 8002 requires updating the frontend API origin
and restarting Vite. See [local OTP](local-otp-development.md) for isolated
and named development database modes.

## Troubleshooting

- Missing activation script means the virtual environment needs to be created
  in backend/.venv. Check the current directory before creating it.
- Connection refused means PostgreSQL is unavailable or the host or port is
  wrong. Check Compose status and the configured 5433 mapping.
- Password authentication failure means the connection credentials do not match
  the existing PostgreSQL role. Compose initialization variables do not change
  credentials in an existing volume. Verify the intended instance with its owner.
- If 8001 or 5173 is in use, identify the process with
  `lsof -nP -iTCP:8001 -sTCP:LISTEN` or the equivalent for 5173. Stop only
  your own duplicate process. Use Vite strictPort to avoid a silent port change.
- Portal 503 means the configured facility or provider is unavailable. Check
  PORTAL_FACILITY_CODE, module flags and provider configuration. OTP 503 can
  also mean local outbox configuration is invalid. Use the same private
  environment in the server and retrieval terminal. A code must be requested
  first and retrieved once within the outbox lifetime.
- SMTP authentication failure requires checking the provider settings and
  app-password policy. See [staff email](staff-onboarding-email.md). For failed
  invitations, verify the address and transport, then use authorized resend.
- An incorrect facility selection can deny a staff login or action. Check the
  active role assignment and facility before changing permissions.

## B3N8 existing local installation

Use Docker Desktop with the Compose file above. For an existing installation,
keep the private environment and encryption keys. Review the target and
migration plan before applying changes. Synchronization preserves customized
roles. The following inspection commands do not apply migrations

```sh
cd backend
source .venv/bin/activate
python manage.py shell -c 'from django.conf import settings; d=settings.DATABASES["default"]; print(d["NAME"], d["HOST"], d["PORT"])'
python manage.py showmigrations
python manage.py migrate --plan
```

After backup and approval, run `python manage.py migrate` and
`python manage.py sync_rbac` against the verified local target. Do not create
another superuser for an existing installation. Provision operational access
as described in [security](security.md). Start the backend with
`python manage.py runserver 127.0.0.1:8001` and start Vite on port 5173 as above.

For synthetic OTP retrieval, load the same private environment in both
terminals and request a code in the UI before running
`python manage.py retrieve_local_otp --phone <approved-synthetic-number>`
in an interactive terminal. Codes expire and are consumed on retrieval.
See [local OTP](local-otp-development.md) for isolated and named database modes.
For staff email, configure local encrypted delivery or private SMTP settings
as described in [staff onboarding](staff-onboarding-email.md). Never print
credentials or share outbox contents.

After role provisioning, sign out and back in. Check the selected facility,
active staff record and role assignment in the authorized staff directory.
Use the [B3N8 checklist](phase-b3n8-local-readiness.md) for acceptance.
