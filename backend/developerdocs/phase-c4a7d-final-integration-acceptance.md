# C4A7D — Final integration acceptance and local readiness

## Merge and deployment status

The branch is `bhaskar`, with the merge from `gitlab/main` still in progress.
The index and working tree both contain changes. Review both before staging the
final candidate. No merge commit, push, reset or abort was performed.

The two parent comparisons were reviewed alongside the C4A7A findings and
C4A7B/C corrections. The candidate retains the authoritative EMR encounter,
queue arrival integration and separate LIS publication lifecycle. The nullable
protected order-to-encounter relationship preserves standalone orders.
No unresolved index entries or conflict markers were found in application
sources. Both staged and unstaged whitespace checks passed. Automated checks
cannot establish semantic equivalence for every change in the two parents.

## Read-only local database inspection

The connection identified itself as `hms_db` with PostgreSQL
`transaction_read_only=on`. No migration or RBAC synchronization was run there.

- Pending EMR migrations: 0001 through 0006.
- Pending laboratory migrations: 0001 through 0025.
- Other pending migrations: none in the observed plan.
- Installed extension: plpgsql. Laboratory 0001 requests btree_gist.
  The migration account needs permission to install the extension, or a DBA
  must provision it before a separately approved migration.
- The catalog comparison found 24 missing permission codes in the analyzer and
  laboratory namespaces and two customized role records. Run a reviewed
  `sync_rbac` only against the intended database after migration. It updates
  default roles and preserves marked customized role grants. Review customized
  roles manually for newly needed permissions.
- Backend requirements add `nepali-datetime==1.0.8.5` for clinical dates.
  Install the complete pinned requirements file in the virtual environment.

## Verification

| Check | Result |
| --- | --- |
| Full backend suite | 1085 passed, process exit 0 |
| Frontend suite | 83 passed |
| Frontend build and TypeScript | Passed |
| Frontend lint | Passed |
| Django checks and migration drift | Passed, no drift |
| Strict OpenAPI | Passed, zero warnings |
| Python compilation | Passed |
| Fresh disposable PostgreSQL migration | Passed |
| Populated standalone-order upgrade rehearsal | Passed |
| Git diff and cached diff whitespace | Passed |

The isolated browser used synthetic fixtures created through existing service
and API test helpers. It verified private PDF generation, issuance, separate
patient disclosure, doctor report access, patient OTP login, report listing,
detail and PDF download (HTTP 200). It also verified withdrawal and rejection
of an unrelated clinician's direct encounter URL. The browser case started
with a pre-created encounter, order, accepted specimen and independently
authorized result. Registration, appointment creation, collection and review
were not all performed through browser controls in one continuous session.
The full linked workflow and correction, recollection, amendment, withdrawal
and authorization cases are covered by backend regression tests. Browser
retesting of those additional paths remains a manual acceptance task.

## Local development and synthetic isolation

Ordinary local startup uses the existing private environment and port 8001.
The synthetic LIS gate requires a **separate** loopback PostgreSQL database
named `hms_otp_dev_...`. It deliberately refuses `hms_db`, even when local
patient OTP has been authorized there. Do not enable real clinical operations.

For the normal read-only inspection, from the repository root:

```sh
cd backend
source .venv/bin/activate
PGOPTIONS='-c default_transaction_read_only=on' python manage.py showmigrations --plan
```

For an isolated acceptance environment, first configure the private Django
signing and field encryption/hash keys as described in [setup](setup.md).
Create a new local PostgreSQL database with your authorized local database
user. The following assumes the Compose user and port and a new unused name.

```sh
docker compose -f infrastructure/docker-compose.yml up -d
createdb -h 127.0.0.1 -p 5433 -U hms_user hms_otp_dev_c4a7d_local
cd backend
source .venv/bin/activate
python -m pip install -r requirements.txt
# Load your private environment, then point DATABASE_URL at the NEW database.
# Keep the password and keys out of shell history and version control.
```

To create a private isolated configuration once, run this from the repository
root. It prompts for the local PostgreSQL password and refuses to overwrite
an existing configuration. The backend still loads its signing and field keys
from the private `backend/.env` unless already supplied in the environment.

```sh
python3 - <<'PY'
import getpass, os, secrets, shlex
from pathlib import Path
from urllib.parse import quote
home = Path.home().resolve()
outbox = home / ".hms-c4a7d-otp"
reports = home / ".hms-c4a7d-reports"
for directory in (outbox, reports):
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or directory.stat().st_mode & 0o077:
        raise SystemExit("Use private, non-symlink directories.")
password = quote(getpass.getpass("Local PostgreSQL password: "), safe="")
values = {
    "DATABASE_URL": f"postgresql://hms_user:{password}@127.0.0.1:5433/hms_otp_dev_c4a7d_local",
    "HMS_ENVIRONMENT": "development", "DJANGO_DEBUG": "True",
    "DJANGO_ALLOWED_HOSTS": "localhost,127.0.0.1",
    "PORTAL_FACILITY_CODE": "A01",
    "PORTAL_OTP_PROVIDER": "apps.portal.local_sms.LocalDevelopmentSMSProvider",
    "PORTAL_OTP_HMAC_KEY": secrets.token_urlsafe(48),
    "PORTAL_DEV_OTP_ISOLATED": "True", "PORTAL_DEV_OTP_ALLOW_HMS_DB": "False",
    "PORTAL_DEV_OTP_PHONES": "9800000001,9800000002,9800000003,9800000004",
    "PORTAL_DEV_OTP_OUTBOX": str(outbox),
    "LABORATORY_SYNTHETIC_ORDERING_ENABLED": "True",
    "LABORATORY_ORDER_INTEGRATION_MODE": "synthetic_disabled",
    "LABORATORY_PERFORMING_DEPARTMENTS": "A01:LAB",
    "LABORATORY_REPORT_STORAGE_ROOT": str(reports),
    "PORTAL_SYNTHETIC_LAB_REPORTS_ENABLED": "True",
}
fd = os.open(home / ".hms-c4a7d-local-env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w") as stream:
    for key, value in values.items():
        stream.write(f"export {key}={shlex.quote(value)}\n")
PY
source "$HOME/.hms-c4a7d-local-env"
```

In the private environment, set `HMS_ENVIRONMENT=development`,
`DJANGO_DEBUG=True`, `DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1`,
and `DATABASE_URL` to the newly created database on 127.0.0.1:5433.
Set `PORTAL_FACILITY_CODE=A01`,
`PORTAL_OTP_PROVIDER=apps.portal.local_sms.LocalDevelopmentSMSProvider`,
`PORTAL_DEV_OTP_ISOLATED=True`, `PORTAL_DEV_OTP_ALLOW_HMS_DB=False`,
`PORTAL_DEV_OTP_PHONES=9800000001,9800000002,9800000003,9800000004`.
Set a persistent private random `PORTAL_OTP_HMAC_KEY` and a canonical
absolute `PORTAL_DEV_OTP_OUTBOX` directory owned by the current user with
mode 0700, outside the checkout. Follow [local OTP](local-otp-development.md)
for private configuration creation. Set
`LABORATORY_SYNTHETIC_ORDERING_ENABLED=True`,
`LABORATORY_ORDER_INTEGRATION_MODE=synthetic_disabled`,
`LABORATORY_PERFORMING_DEPARTMENTS=A01:LAB`,
`PORTAL_SYNTHETIC_LAB_REPORTS_ENABLED=True` and
`LABORATORY_REPORT_STORAGE_ROOT` to a pre-provisioned canonical private
0700 directory outside the repository. Replace LAB with the actual active
performing department code. Leave operational approval and analyzer intake
disabled unless separately testing the approved synthetic analyzer workflow.

After verifying the database name and isolation, run only against that new
database:

```sh
source "$HOME/.hms-c4a7d-local-env"
python manage.py shell -c "from django.db import connection; c=connection.cursor(); c.execute('SELECT current_database(), inet_server_port()'); name, port=c.fetchone(); assert name == 'hms_otp_dev_c4a7d_local' and port in (5432, 5433)"
python manage.py migrate
python manage.py seed_initial
python manage.py sync_rbac
# Only if this fresh isolated database needs a system administrator:
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8001
```

In another terminal:

```sh
cd frontend
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1 --port 5173 --strictPort
```

Use the same private environment in the OTP retrieval terminal and run
`python manage.py retrieve_local_otp --phone 9800000001` interactively.
A code must have been requested first and can be retrieved once. Never
share codes, passwords or private PDFs.

## Manual acceptance checklist

- [ ] Confirm the intended database and preserve a backup before any separately
  approved local migration. This phase did not migrate `hms_db`.
- [ ] In the isolated environment, configure active clinic and performing lab
  departments, modules, approved synthetic staff and practitioner assignments.
  Use distinct doctor, nurse/collector, lab technologist, independent verifier
  and pathologist accounts with their existing permissions.
- [ ] Publish a synthetic test catalogue version with reference rules. Register
  an approved unused synthetic mobile and verify OTP and consent normally.
- [ ] Book an appointment or issue a walk-in token, check in and open the
  encounter as its assigned doctor. Record a consultation and place a
  synthetic encounter-linked order.
- [ ] Collect and accept the specimen, enter a result or use the synthetic
  analyzer simulator, independently verify and authorize it.
- [ ] Prepare the report, generate its private PDF, issue it and separately
  clear it for the patient portal. Check the doctor workspace and patient
  My Reports PDF download.
- [ ] Verify a different doctor and a different patient cannot access it.
- [ ] Exercise correction, rejected specimen and recollection on separate
  synthetic cases. Invalidate before registering an amendment, reissue and
  explicitly clear the replacement. Withdraw a report and verify access is
  removed. Preserve all earlier versions and audit history.
- [ ] Confirm encounter completion leaves outstanding laboratory work intact.

Billing, real instrument connectivity and real clinical laboratory operation
remain outside this acceptance. Review the merge index and any customized
RBAC grants before a separately authorized deployment.
