# Authentication

The web UI and the operator API (devices, files, users, settings) require a
logged-in account. Device-facing routes (`/ztp.py`, file downloads,
provision-request/complete, device logs) don't: a device has no
credentials, and Drawbridge assumes a trusted network.

Accounts are local only: usernames and scrypt password hashes in the
`users` table. **Flask-Login** tracks the session (`login_user()`,
`current_user`, `@login_required`); `drawbridge/auth.py` holds the password
checks (`verify_password`, `verify_claim`), the `admin_required` decorator
and the rate limiter.

The session cookie isn't marked `Secure`, because Drawbridge serves plain
HTTP. It's `SameSite=Lax`.

## User management and account lifecycle

Two roles: `admin` and `operator`. Operators can do everything except manage
other accounts — they have no access to `/api/users`. Only admins can create
accounts, change roles, or delete accounts.

### First admin

Bootstrapped on first startup (see [decisions.md](decisions.md)): username `admin`, password
sourced per "Bootstrap admin password sources" below.

### Bootstrap admin password sources

`drawbridge/db.py`'s `_initial_admin_password()` resolves the bootstrap
admin's password in this priority order, each seeded only on first run (the
missing-DB-file gate — same as the rest of `_bootstrap_once`). The line
between forcing a reset and not isn't "who chose the password" — it's
whether the plaintext ends up somewhere durable and outside the app's
control:

1. **A systemd credential** named `admin_password` — read from
   `$CREDENTIALS_DIRECTORY/admin_password` when `LoadCredential=` (or
   `SetCredential=`) supplies one (see [deployment.md](deployment.md)). The
   only source that doesn't force a reset: the plaintext is exposed to the
   process only via a private, per-invocation directory, and never appears
   in `podman inspect`, `/proc/*/environ`, `systemctl show`, or any log.
2. **`ADMIN_PASSWORD`**, a plaintext env var. This value has to persist at
   rest somewhere (a Quadlet unit's `Environment=` line, a `.env` file) for
   the container to read it on every restart, so it's a standing plaintext
   credential for as long as that file exists. An empty or unset
   `ADMIN_PASSWORD` falls through to the next source, not to an empty
   password.
3. **The default**: a random 12-character password (`secrets.choice`),
   printed to stdout once. High entropy doesn't help here — the risk isn't
   guessing, it's that container stdout routinely ends up retained
   indefinitely in journald or shipped to log-aggregation infrastructure
   with broader read access than a single config file. The password itself
   is only ever shown this once, but the log line containing it typically
   outlives that.

Sources 2 and 3 both set `User.must_reset_password` on the bootstrap admin
to bound that exposure window — `login()` validates the password normally
but withholds a session (`POST /api/v1/auth/login` returns
`{must_reset_password: true, username}` instead of a logged-in session)
until `POST /api/v1/auth/reset-password` (`username`, `current_password`,
`new_password`) is called, which sets a new password, clears the flag, and
establishes the session itself.

`reset-password` is deliberately a separate, unauthenticated-by-necessity
route rather than an extension of `/auth/change-password`: it's the only
way to complete a reset when no session exists yet, and gating it on
`must_reset_password` being set means it can't be used as a back door
around the normal, session-based change-password flow for accounts that
don't need one.

### New accounts

An admin creates a user with just a username and a
role via `POST /api/users`. No password is set at creation time
(`password_hash` stays `NULL`), and a single-use
`claim_token` (`secrets.token_urlsafe(32)`) is generated and returned once in
that response's payload — never shown again, never included when listing
users (`GET /api/users`). The account is unusable via `/login` in this state
— `login()` treats a null `password_hash` as invalid credentials.

`POST /api/auth/claim` requires the matching `token` alongside the username
and new password; on success `claim_token` is nulled so the token can't be
reused. This replaces alpha's passwordless-until-claimed race (first `POST`
with a known username won) — that race is now closed: claiming requires
something out-of-band (the token, handed to the intended user by the admin
who created the account), not just guessing or racing on the username.

### Password changes and resets

Once claimed, a user changes their own password later via
`POST /api/auth/change-password` (requires their current password). An admin
can also force a re-claim via `POST /api/users/<id>/reset-password`: it nulls
`password_hash` and issues a fresh `claim_token`, returned the same way as at
creation, and the account goes through `POST /api/auth/claim` again — the
same path a brand-new account uses. This intentionally does **not** reuse
`POST /api/auth/reset-password`: that route checks the caller's
*current_password* against `password_hash`, which is impossible to satisfy
once an admin has nulled it. `must_reset_password` is left untouched by this
route, since `login()` already refuses a null `password_hash` before ever
consulting that flag.

### Password rules, rate limiting and logging

All three password-entry endpoints (`claim`, `reset-password`,
`change-password`) enforce a minimum password length of 8 characters.
`generate_password_hash` calls are pinned to `method='scrypt'` explicitly, so
a future Werkzeug default change can't silently alter hash strength for new
passwords. Every failed attempt on `login`/`claim`/`reset-password`/
`change-password` logs a single line (username + event type, e.g.
`login_failed`, `claim_failed`, `weak_password`) — never the password
itself — so repeated failures are visible in logs even though the client
response stays generic. `POST /api/v1/auth/login`, `/claim`, and
`/reset-password` are also rate-limited per-IP (`Flask-Limiter`, in-memory
storage, which is enough since Drawbridge runs a single worker).

`login()`/`reset_password()` also check `login_user()`'s return value: if
`User.is_active` were ever `False` (nothing in the app sets this today — no
deactivate-account control exists yet), Flask-Login refuses to establish a
session, and the route now correctly returns `403 account_inactive` instead
of a false "logged in" response.

### Deletion

An admin can delete any other account via `DELETE
/api/users/<id>` without needing that user's password. Deleting or demoting
(via `PUT /api/users/<id>`) the last remaining admin is rejected, so the
system can never end up with zero admins.
