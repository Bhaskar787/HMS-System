# Testing and verification

## Backend

Activate `backend/.venv`, change into `backend/`, and use Django's test runner:

```sh
python manage.py test apps.core
python manage.py test apps.identity
python manage.py test apps.patients
python manage.py test apps.scheduling
python manage.py test
python manage.py check
python manage.py makemigrations --check --dry-run
python -m compileall apps config
```

Focused suites include `apps.identity.tests_rbac_admin`, `apps.identity.tests_token_admin`, `apps.core.tests_admin`, `apps.patients.tests_admin`, and `apps.scheduling.tests_admin`. Use a dedicated disposable PostgreSQL test database for production-engine behavior. If `test_hms_db` already exists, stop and establish ownership before using `--keepdb` or deletion; never delete a database of unknown purpose.

## Frontend

From `frontend/`:

```sh
pnpm test
pnpm lint
pnpm build
```

Tests use Node's built-in test runner (`tests/*.test.mjs`). Build includes TypeScript project checking (`tsc -b`) and Vite production bundling.

## Results captured

For the Patient Directory change on 2026-12-17, 170 backend tests passed across `apps.patients.tests_directory`, `apps.patients.tests`, `apps.patients.tests_search` and `apps.scheduling.tests`, using a fresh uniquely named disposable PostgreSQL test database. The test runner destroyed that database after completion. Frontend `pnpm test` passed 25 tests, `pnpm lint` passed, and `pnpm build` passed. Django `check`, migration dry-run (`No changes detected`), Python compilation and `git diff --check` passed. OpenAPI generation completes but the repository-wide command reports existing serializer inference errors on unrelated APIViews. See [progress](development-progress.md) for scope.

Recent preceding project verification also reported 302 relevant backend tests and 70 admin-focused tests passing. Those runs predate the Patient Directory change and do not replace the focused 170-test result above.

## Integration limits

The Django tests exercise API and service behavior using configured test DBs; browser-level end-to-end and React component-rendering tests are not present in the inspected frontend test directory. The new frontend tests cover query construction/API integration through the existing Node runner, not rendered loading/empty/error interactions. Do not claim a live browser/API integration test unless one is separately run. PostgreSQL locking behavior needs PostgreSQL-backed tests.
