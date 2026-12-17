# Database

One SQLite file, `/app/data/drawbridge.db` by default (`DATABASE_PATH`).
SQLAlchemy ORM models live in `drawbridge/models.py`; `drawbridge/db.py`
creates the engine and, on startup, creates any missing tables, seeds
settings, and bootstraps the first admin on a fresh database.

## Schema

Columns, defaults and the reason for each are in `drawbridge/models.py`.

| Model | Table | Holds | Lifetime |
|---|---|---|---|
| `Device` | `devices` | A registered serial and its assigned version and config. Serial `*` is the wildcard entry | Until an operator deletes it |
| `ProvisioningSession` | `provisioning_sessions` | One run in progress: the assignment handed out, what the device reported, its state and last contact | Deleted when the run completes, fails, times out or is canceled |
| `ProvisioningLog` | `provisioning_log` | One row per finished run | Purged after the retention window |
| `DeviceLogEntry` | `device_logs` | Script progress lines and device syslog (see [logging.md](logging.md)) | Purged after the retention window, or with its device |
| `ZTPFile` | `ztp_files` | Type, size, SHA-256 and version of a file stored under `FILES_PATH/<type>/` | Until the file is deleted |
| `Setting` | `settings` | Key/value settings an admin can change at runtime | Permanent |
| `User` | `users` | Accounts and roles (see [authentication.md](authentication.md)) | Until an admin deletes it |

A request-scoped session is opened per Flask request (`get_session()` in
`drawbridge/db.py`) and closed or rolled back at the end of the request.

## Schema evolution

There's no migration framework. `create_all()` only creates missing
tables, so on startup `db.py` also adds columns that came later
(`_add_new_columns`, listed in `_NEW_COLUMNS`) and missing indexes (`_sync_indexes`) to existing
databases.

Older versions assigned an image filename (`devices.image`) instead of a
version. That column is ignored, not converted: set a version on those
devices, and re-upload images that have none.

Older versions had `auth_source`, `saml_issuer` and `saml_subject` columns
on `users`. `db.py` drops them on startup (`_drop_legacy_columns`), since
`auth_source` was `NOT NULL` without a default and would otherwise break
creating users.

## Concurrency: one gevent worker

Gunicorn always runs exactly one worker with the `gevent` worker class
(`drawbridge/gunicorn.conf.py`). That's enough for Drawbridge's load and
keeps the database simple:

- gevent runs each request in a greenlet and switches whenever one waits
  on I/O, so one worker serves many requests at once, e.g. several devices
  downloading large images while an operator uses the UI.
- `PRAGMA journal_mode=WAL` (set on every connection) lets reads go ahead
  while a write is in progress. Drawbridge's writes are small and rare: a
  few rows per provisioning run, plus syslog lines.
- `PRAGMA busy_timeout=<SQLITE_BUSY_TIMEOUT_MS>` (default 1000 ms) makes a
  write wait briefly for the lock instead of failing with `database is
  locked`.
- `check_same_thread=False`, because gevent may hand a connection between
  greenlets in the one process.
- The engine is created inside `create_app()`, after Gunicorn forks the
  worker. A `sqlite3` connection shared across `fork()` corrupts the
  database.
- With a single process there's nothing to race, so startup schema
  creation and the admin bootstrap need no locking.

Back up all three files: `drawbridge.db`, `drawbridge.db-wal` and
`drawbridge.db-shm`. The database must be on a local filesystem (WAL doesn't
work on network storage), which a bind-mounted host directory is.

## Log Retention & Data Minimisation

Drawbridge isn't an inventory system, though a registered `Device` row
stays until an operator deletes it. What's transient is the
`ProvisioningSession`, deleted as soon as `/api/provision-complete` fires
(see [architecture.md](architecture.md), "Provisioning flow"). What persists past that
point is `ProvisioningLog`: when a device was provisioned and what
image/config file it received, for audit and troubleshooting, not asset
tracking.

- Retention is controlled by the `Setting` row keyed `log_retention_days` —
  an **admin-configurable, DB-backed setting** via `GET`/`PUT
  /api/settings/log-retention`, not a fixed env var, so it can change
  without a container restart.
- Default is `30` days. `LOG_RETENTION_DAYS` (env var) seeds this row on
  first `init_db()` run only — after that, the DB value is authoritative.
- An admin can set the value to the literal string `indefinite`, which
  disables purging entirely. This is an explicit, visible override of the
  "don't keep this stuff" default, not a loophole — the schema and the UI
  should make clear that's what's happening.
- Purging is lazy, not a separate scheduled job: before inserting a new
  `ProvisioningLog` row, delete existing rows older than the current
  retention setting (skipped entirely when retention is `indefinite`). This
  needs no extra process or systemd timer, consistent with the project's
  preference for minimal moving parts — the tradeoff is that on a
  long-idle deployment, expired rows linger until the next provisioning
  event, which is acceptable for a log, not a security control.
- Only finished runs land in `ProvisioningLog` (`provision_complete`,
  `provision_failed`, `provision_canceled` when an operator cancels a
  session, `provision_timed_out` when a session times out); provision-request calls are not logged. The retention rule
  covers all device-identifying archival data.
- `DeviceLogEntry` (see [logging.md](logging.md)) is purged by the same
  `log_retention_days` setting and the same lazy-purge-on-insert pattern —
  not a second, independently configured retention knob. Deleting a device
  also deletes its log rows. Finishing, canceling or timing out a session
  doesn't, so the run can still be reviewed.
