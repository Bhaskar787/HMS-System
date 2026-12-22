# Staff onboarding and recovery

Staff use the existing HMS login and JWT session system. B3A scope and
delegation checks still govern account creation and management.

## Invitation

An authorized administrator confirms the work email, creates the staff
profile and account, and assigns an allowed role in the selected facility and
department. The account has an unusable password. After commit, HMS sends a
random, purpose-bound invitation credential to the work email. The default
lifetime is 24 hours. The invitation is a random eight-digit one-time code.
The database stores an account-bound keyed SHA-256 digest using the Django
secret key. Existing long invitations remain valid until expiry or reissue.

The employee enters the username and eight-digit code on the staff login
screen. The server locks the user row, checks eligibility, expiry and attempts,
and exchanges the invitation once for a 15-minute password-setup authorization.
No staff JWT is issued during this exchange. The setup page asks for a new
password and confirmation. Django validates and hashes it, consumes the
authorization and revokes previous sessions. The setup page requests a new
staff session and opens the role-aware dashboard after setup. The authorization
is held in page memory after navigation.

Administrators can resend an invitation after the 60-second cooldown. Reissue
invalidates the previous credential. Five failed invitation attempts expire
the invitation by default. Login and setup retain their existing throttles.
Use a shared cache for rate limiting across application workers. The code
is a one-time sign-in credential. The employee chooses a strong permanent
password during setup. Rotating the Django secret key invalidates pending codes.

Invitation and reset emails include an inline-styled HMS HTML version and a
plain-text fallback. The private local outbox stores both encrypted.

## Assisted recovery

An authorized administrator verifies the employee's identity and work email
before requesting a reset. The existing delegation rules protect other
facilities, departments and privileged accounts. System administrators and
privileged role holders cannot be reset through this workflow. A reset revokes
existing sessions and sends a single-use, one-hour link to the confirmed
work email. The setup page is at `/login/setup-password`. Older `/setup-password` links remain supported.
Its token is in the URL fragment and is removed from the address
bar when the setup page opens. Reissue invalidates the old link. There is no
public password reset endpoint.

Delivery failures leave the account in its existing pending state. Check
configuration, then use the authorized resend action. Do not create a second
account. Changing a pending account's email invalidates its outstanding
credential. Existing staff passwords are unchanged by deployment.

## Local development

Use synthetic work email addresses ending in `@example.test`. The local
outbox requires development mode, DEBUG, a local PostgreSQL database and a
private directory outside the repository. It writes encrypted, owner-only
messages. The retrieval command consumes the message on an interactive
terminal and rejects expired or superseded deliveries. Never redirect or
share its output.

```sh
mkdir -p "$HOME/.hms-staff-mail"
chmod 700 "$HOME/.hms-staff-mail"
export HMS_ENVIRONMENT=development
export DJANGO_DEBUG=True
export STAFF_EMAIL_MODE=local
export STAFF_EMAIL_FROM=hms@example.test
export STAFF_LOGIN_URL=http://127.0.0.1:5173/login
export STAFF_EMAIL_OUTBOX="$HOME/.hms-staff-mail"
export STAFF_SUPPORT_CONTACT="Contact your hospital administrator."
cd backend
source .venv/bin/activate
python manage.py runserver 127.0.0.1:8001
```

Keep the existing private `FIELD_ENCRYPTION_KEY` configured. Start the
frontend on port 5173. Create a synthetic staff member with a confirmed
`@example.test` address. The staff directory API returns a delivery ID.
Retrieve that ID in another terminal with the same environment.

```sh
python manage.py retrieve_staff_email --delivery DELIVERY_UUID
```

The directory must be canonical, owned by the current user and mode 0700.
Expired encrypted files may be removed by the local operator after testing.
Never use local mail delivery on a deployed system.

## Deployment

Set `STAFF_EMAIL_MODE=smtp`, a verified `STAFF_EMAIL_FROM`, a trusted HTTPS
`STAFF_LOGIN_URL` ending in `/login`, and a support contact. Configure
`EMAIL_HOST`, `EMAIL_PORT` (normally 587), `EMAIL_HOST_USER` and
`EMAIL_HOST_PASSWORD` through the deployment secret manager. TLS is required.
Configure sender-domain authentication and a trusted SMTP service before
enabling delivery. No paid provider is bundled. SMTP failures are recorded
without message bodies or credentials. Delivery is synchronous after commit;
a process crash between commit and send can leave a pending delivery that
requires authorized resend.

## API and audit

- `POST /api/v1/staff/accounts/` creates the account and queues an invitation.
- `POST /api/v1/staff/accounts/<staff_code>/setup-link/` reissues an invitation
  with `email_confirmed=true`.
- `POST /api/v1/staff/accounts/<staff_code>/password-reset-link/` requires
  `email_confirmed=true` and `identity_verified=true`.
- `POST /api/v1/auth/login/` accepts normal passwords or invitation credentials.
  Invitation exchange returns only a short-lived setup authorization.
- `POST /api/v1/auth/password/setup/` consumes setup or reset authorization.
- `POST /api/v1/staff/accounts/<staff_code>/revoke-sessions/` revokes sessions.

Audit events record creation, issuance, exchange, delivery outcome, password
completion, revocation and authorization denial. They exclude credentials and
email bodies. The delivery table stores only operational metadata.

## Preview the email design

With development mode and DEBUG enabled, render a synthetic preview without
retrieving any real invitation or credential:

```sh
python manage.py preview_staff_email > /tmp/hms-staff-preview.html
open /tmp/hms-staff-preview.html
```

The displayed example code cannot activate an account. Actual messages are
multipart HTML and plain text when sent through the configured SMTP transport.

## Gmail SMTP verification

For local SMTP testing set STAFF_EMAIL_MODE=smtp, a verified sender, a trusted
local login URL, and the SMTP values in the private backend environment.
Use smtp.gmail.com on port 587 with TLS. Use a Google App Password where the
account policy permits it. Do not use the normal account password. Keep SSL
disabled. Deployed staff need a trusted reachable HTTPS login URL.

Check configuration presence without printing secrets

```sh
python manage.py shell -c 'from django.conf import settings as s; print("SMTP configured:", bool(s.EMAIL_HOST and s.EMAIL_HOST_USER and s.EMAIL_HOST_PASSWORD and s.STAFF_EMAIL_FROM and s.STAFF_LOGIN_URL))'
```

To verify connectivity and authentication without sending a message, use the
configured SMTP backend in a private terminal. This opens and closes a
connection without sending mail

```sh
python manage.py shell -c 'from django.core.mail import get_connection; c=get_connection("django.core.mail.backends.smtp.EmailBackend", timeout=10); c.open(); c.close(); print("SMTP connection closed")'
```

A successful connection does not verify inbox delivery. For an invitation
failure, inspect the delivery status, verify sender and address policy, then
use the authorized resend after the cooldown. Never share exception output
containing credentials. Delivery occurs synchronously after transaction commit.
A process crash may leave a pending delivery that requires authorized resend.
