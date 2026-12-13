# Hospital Management System

Modular monolith: Django + DRF backend, React frontend, PostgreSQL.

## Local setup

1. Start the database:
   docker compose -f infrastructure/docker-compose.yml up -d

2. Backend:
   cd backend
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   cp .env.example .env   # then edit the values
   python manage.py migrate
   python manage.py createsuperuser
   python manage.py runserver 8001

## Local ports

| Service    | Port |
|------------|------|
| PostgreSQL | 5433 |
| Django API | 8001 |
| Frontend   | 5173 |

## Useful URLs

- http://127.0.0.1:8001/api/v1/health/
- http://127.0.0.1:8001/api/docs/
- http://127.0.0.1:8001/admin/

## Layout

- backend/         Django project (config/ and apps/)
- frontend/        React + TypeScript + Vite app
- infrastructure/  Docker and deployment files
- docs/            Architecture, database and API notes

## Notes

- The database password in `backend/.env` must match `POSTGRES_PASSWORD` in `infrastructure/docker-compose.yml`.
- Auth endpoints: `/api/v1/auth/login/`, `/refresh/`, `/logout/`, `/me/`.
- RBAC: `/api/v1/modules/` (list), `PATCH /api/v1/modules/<code>/` (enable/disable), `/api/v1/rbac/matrix/`, `/api/v1/rbac/check/?permission=`.
- Admin RBAC: `/api/v1/staff/`, `/api/v1/role-assignments/`, `POST /api/v1/role-assignments/create/`, `DELETE /api/v1/role-assignments/<id>/`, and `PUT /api/v1/roles/<role>/permissions/`.
- Role permission audit history: `/api/v1/role-permission-changes/` (admin read access). Role permission grants are intentionally global across facilities; edits affect current and future role holders and are not reset by `seed_initial`.
- Patient registration: `POST /api/v1/patients/`; requires `registration.write` and the registration module enabled at the selected facility.
- Send `X-Facility-Code` when a user works at more than one facility.
- Optional demo accounts are created by `python manage.py seed_initial` only when `HMS_DEMO_PASSWORD` is set in the environment.
- Frontend (port 5173): administrators with `admin.write` can manage modules, role assignments, and role grants; staff with `registration.write` can use the patient registration form while the module is on.
