# Local development setup

## Requirements

- Python 3 as supported by `backend/requirements.txt` (Django currently 5.2.20 in the project environment).
- Node.js compatible with Vite 8 and TypeScript 6.
- pnpm (lockfile is `frontend/pnpm-lock.yaml`).
- Docker Compose for the local PostgreSQL service, or a compatible local PostgreSQL instance.

## Backend and database

From the repository root:

```sh
docker compose -f infrastructure/docker-compose.yml up -d
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Edit `backend/.env` locally. Configure `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `DATABASE_URL`, `FIELD_ENCRYPTION_KEY`, and `FIELD_HASH_KEY` according to `.env.example`; generate encryption keys using the documented Fernet-compatible method, do not reuse sample placeholders. The database URL credentials must match the compose environment. Never copy a real `.env` into documentation or Git.

```sh
python manage.py migrate
python manage.py seed_initial
python manage.py createsuperuser
python manage.py runserver 8001
```

`seed_initial` can create demo accounts only when `HMS_DEMO_PASSWORD` is set; use only local test values.

## Frontend

In a second terminal:

```sh
cd frontend
pnpm install --frozen-lockfile
```

Optional `VITE_API_URL` sets the API origin; without it the client uses `http://127.0.0.1:8001`.

```sh
pnpm dev --host 127.0.0.1
```

Open `http://127.0.0.1:5173`. Local services are PostgreSQL 5433, Django 8001 and Vite 5173. Useful endpoints: `/api/v1/health/`, `/api/docs/`, `/admin/`.

## Common issues

- `venv/bin/activate` missing: this repo's setup uses `backend/.venv/bin/activate`.
- Database connection refused: start compose and verify `DATABASE_URL` host/port/password match local compose configuration.
- CORS failure: use the configured localhost frontend origin or update local settings deliberately.
- Login fails after creating a staff account: confirm account is active, password setup completed, facility context is valid and active role assignment exists.
- No doctor in scheduling: verify active Doctor role, practitioner registration, schedule validity and generated slots; role assignment alone is not practitioner registration.
- No slots: run `generate_slots` against a disposable/local DB and verify date/weekday/schedule validity. Do not run commands against production without an operations plan.
- Existing `test_hms_db` prompt: use a separate disposable test DB; do not allow deletion of an unknown database.

The `infrastructure/docker-compose.yml` file provisions only PostgreSQL. It does not start Django, Vite or recurring scheduling commands.
