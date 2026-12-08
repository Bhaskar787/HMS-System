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
