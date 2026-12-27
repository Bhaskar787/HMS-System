# Local synthetic OTP delivery

## Named development database

The isolated database remains the default. To use the local `hms_db` on
port 5433, explicitly set `PORTAL_DEV_OTP_ALLOW_HMS_DB=True`. This authorizes
local delivery for new synthetic registrations only. Existing accounts are
never enrolled by matching a phone number. Local login requires a server-created
provenance record bound to the account and phone. Local OTP cannot link or
recover existing accounts. Synthetic accounts retain unverified real-mobile
flags and cannot authenticate through a trusted SMS provider. Changing the OTP
key invalidates their local provenance lookup.

The additive migration `portal.0004_synthetic_portal_provenance` creates
the registry without enrolling existing accounts. Do not copy registry rows
between environments or mark real accounts as synthetic. Use a fresh approved
number for each new test registration. If a number is already occupied,
use another approved unused number.

Use a private environment file or existing secure shell configuration.
The following are the required non-secret settings. Keep your existing local
database password and Django encryption keys private. Set a dedicated random
`PORTAL_OTP_HMAC_KEY` of at least 32 characters and retain it across restarts.

To create a private configuration without putting the password in shell
history, run this once from the repository root. It refuses to overwrite an
existing file. Use the same file in each terminal.

```sh
python3 - <<'PY'
import getpass, os, secrets, shlex
from pathlib import Path
from urllib.parse import quote

home = Path.home().resolve()
outbox = home / ".hms-otp-outbox"
outbox.mkdir(mode=0o700, exist_ok=True)
if outbox.is_symlink() or outbox.stat().st_mode & 0o077:
    raise SystemExit("Outbox must be a private directory.")
password = quote(getpass.getpass("Local PostgreSQL password: "), safe="")
values = {
    "DATABASE_URL": f"postgresql://hms_user:{password}@127.0.0.1:5433/hms_db",
    "HMS_ENVIRONMENT": "development",
    "DJANGO_DEBUG": "True",
    "DJANGO_ALLOWED_HOSTS": "localhost,127.0.0.1",
    "PORTAL_FACILITY_CODE": "A01",
    "PORTAL_OTP_PROVIDER": "apps.portal.local_sms.LocalDevelopmentSMSProvider",
    "PORTAL_OTP_HMAC_KEY": secrets.token_urlsafe(48),
    "PORTAL_DEV_OTP_ISOLATED": "False",
    "PORTAL_DEV_OTP_ALLOW_HMS_DB": "True",
    "PORTAL_DEV_OTP_PHONES": "9800000001,9800000002,9800000003,9800000004,9800000005",
    "PORTAL_DEV_OTP_OUTBOX": str(outbox),
}
fd = os.open(home / ".hms-otp-hms-db-env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w") as stream:
    for key, value in values.items():
        stream.write(f"export {key}={shlex.quote(value)}\n")
PY
source "$HOME/.hms-otp-hms-db-env"
```

```sh
export HMS_ENVIRONMENT=development
export DJANGO_DEBUG=True
export DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
# DATABASE_URL must point to PostgreSQL at 127.0.0.1:5433/hms_db.
export PORTAL_FACILITY_CODE=A01
export PORTAL_OTP_PROVIDER=apps.portal.local_sms.LocalDevelopmentSMSProvider
export PORTAL_DEV_OTP_ISOLATED=False
export PORTAL_DEV_OTP_ALLOW_HMS_DB=True
export PORTAL_DEV_OTP_PHONES=9800000001,9800000002,9800000003,9800000004,9800000005
export PORTAL_DEV_OTP_OUTBOX="$HOME/.hms-otp-outbox"
mkdir -p "$PORTAL_DEV_OTP_OUTBOX"
chmod 700 "$PORTAL_DEV_OTP_OUTBOX"
cd backend
source .venv/bin/activate
python manage.py showmigrations portal
python manage.py runserver 127.0.0.1:8001
```

Apply the additive migration first if pending using
`python manage.py migrate portal 0004_synthetic_portal_provenance` after
reviewing `python manage.py migrate portal 0004_synthetic_portal_provenance --plan`.
In another terminal load the same private environment and run
`python manage.py retrieve_local_otp --phone 9800000001` after requesting
the code in the UI. Never redirect or share the output. Start the frontend
with `pnpm dev --host 127.0.0.1 --port 5173` from `frontend`.
Do not expose the backend through a proxy, tunnel or shared host. Disable
the local provider before deploying or using a real SMS provider. Existing
records, staff permissions and appointment history are unchanged.

## Isolated database

The local outbox is opt-in and is never available in production. It does not
send SMS. Use a separate PostgreSQL database with no real patient data, a
loopback-only Django server, and only the listed synthetic numbers. Do not use
a reverse proxy, tunnel, shared host or production credentials.

The isolated option requires development mode, DEBUG, explicit isolation, a local
PostgreSQL database named `hms_otp_dev_...`, loopback hosts and a private
outbox directory outside the repository. Requests and verification must come
from loopback. Only explicitly configured numbers matching `9800000xxx`
are accepted. These are test identifiers and must never be sent to an SMS
gateway. The standard random challenge, expiry, rate limits, attempts and
ownership checks remain in effect.

## Set up a separate database

Start the existing local PostgreSQL service if needed. From the repository
root, create a new database using the local Compose role. This command fails
if the name already exists. Choose another unused name with the same prefix
if necessary.

```sh
docker compose -f infrastructure/docker-compose.yml up -d
docker exec -it hms-postgres createdb -U hms_user hms_otp_dev_local
cd backend
source .venv/bin/activate
```

Create a private environment file outside the repository. Enter the password
for the local Compose database role when prompted. The script refuses to
overwrite an existing file. Keep this file private and use the same file in
both terminals so the encryption key matches.

```sh
python - <<'PY'
import getpass, os, secrets, shlex
from pathlib import Path
from urllib.parse import quote

home = Path.home().resolve()
outbox = home / ".hms-otp-outbox"
outbox.mkdir(mode=0o700, exist_ok=True)
if outbox.is_symlink() or outbox.stat().st_mode & 0o077:
    raise SystemExit("Outbox must be a private directory.")
password = quote(getpass.getpass("Local PostgreSQL password: "), safe="")
values = {
    "DATABASE_URL": f"postgresql://hms_user:{password}@127.0.0.1:5433/hms_otp_dev_local",
    "HMS_ENVIRONMENT": "development",
    "DJANGO_DEBUG": "True",
    "DJANGO_ALLOWED_HOSTS": "localhost,127.0.0.1",
    "PORTAL_FACILITY_CODE": "A01",
    "PORTAL_OTP_PROVIDER": "apps.portal.local_sms.LocalDevelopmentSMSProvider",
    "PORTAL_OTP_HMAC_KEY": secrets.token_urlsafe(48),
    "PORTAL_DEV_OTP_ISOLATED": "True",
    "PORTAL_DEV_OTP_PHONES": "9800000001",
    "PORTAL_DEV_OTP_OUTBOX": str(outbox),
}
fd = os.open(home / ".hms-otp-dev-env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w") as stream:
    for key, value in values.items():
        stream.write(f"export {key}={shlex.quote(value)}\n")
PY
source "$HOME/.hms-otp-dev-env"
python manage.py migrate
python manage.py seed_initial
python manage.py sync_rbac
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8001
```

Sign in as the synthetic setup's superuser and enable the Patient Portal
module for A01. Registration must also be enabled. Start the frontend in
another terminal with `cd frontend && pnpm dev --host 127.0.0.1`. Select Patient
and request a code using the configured synthetic number.

## Request and retrieve a code

For a terminal-only request, use this synthetic registration. It creates a
challenge only. Registration requires successful OTP verification and consent.

```sh
curl -sS http://127.0.0.1:8001/api/v1/portal/register/ \
  -H 'Content-Type: application/json' \
  -d '{"name":"Synthetic Demo","sex":"F","dob":"1990-01-01","phone":"9800000001","consent":true}'
```

Alternatively request the code through the patient UI. In a second local
terminal, retrieve the code once within 120 seconds.

```sh
cd backend
source .venv/bin/activate
source "$HOME/.hms-otp-dev-env"
python manage.py retrieve_local_otp --phone 9800000001
```

Enter the code in the UI for the challenge you requested. A curl challenge
cannot be verified by an unrelated UI challenge. After registration, use
`/api/v1/portal/login/` with the same phone for a new login challenge.

The command requires an interactive terminal. Do not redirect or share its
output. Outbox files are encrypted, owner-only and consumed on retrieval.
Expired entries are rejected and removed on the next operation. To purge
expired entries explicitly, run `python manage.py retrieve_local_otp --purge`.
The OTP challenge itself expires after 300 seconds and remains single-use.

When finished, stop the server, unset the exported settings or close the
terminals, and remove the private environment file and outbox when no longer
needed. Keep the dedicated database separate from the normal development
database unless explicitly opting into the named local database as above.
Never enable this provider in a deployed environment.

## Confirm the selected database

In each terminal load the same private environment file used by the running
server. For the named database use `source "$HOME/.hms-otp-hms-db-env"`.
For the isolated database use `source "$HOME/.hms-otp-dev-env"`.
Check the configured target without displaying the password or key

```sh
python manage.py shell -c 'from django.conf import settings; d=settings.DATABASES["default"]; print(d["NAME"], d["HOST"], d["PORT"])'
```

Request a fresh code through the UI before retrieving it. The outbox entry
expires after at most 120 seconds and retrieval consumes it. A generic
challenge for an ineligible existing account does not produce a code.
If the outbox is empty, check the server's environment, phone allowlist,
facility and module status. Respect the resend cooldown. Never share codes.
