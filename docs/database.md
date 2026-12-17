# Database

One SQLite file, `/app/data/drawbridge.db` by default (`DATABASE_PATH`).
SQLAlchemy ORM models live in `drawbridge/models.py`; `drawbridge/db.py`
creates the engine and, on startup, creates any missing tables, seeds
settings, and bootstraps the first admin on a fresh database.

## Schema

```python
class Device(Base):
    """A registered device and its assignment. Exists from registration through the
    full ZTP lifecycle — not deleted on provisioning so a failed run can be
    retried without re-registration. Operator must explicitly DELETE to remove."""
    __tablename__ = 'devices'

    serial: Mapped[str] = mapped_column(primary_key=True)  # '*' is the wildcard entry
    mac: Mapped[str | None]
    description: Mapped[str | None]
    version: Mapped[str | None]      # desired version; falls back to default_version Setting on creation
    config_file: Mapped[str | None]  # falls back to default_config_file Setting on creation
    added_at: Mapped[str]
    added_by: Mapped[str | None]


class ProvisioningSession(Base):
    """Transient record of an in-progress ZTP run. Created when
    /api/provision-request hands a serial an assignment; deleted when
    /api/provision-complete fires (success or failure). The Device
    row is not touched."""
    __tablename__ = 'provisioning_sessions'

    serial: Mapped[str] = mapped_column(primary_key=True)
    mac: Mapped[str | None]
    ip: Mapped[str | None]
    image: Mapped[str | None]        # the assignment handed out (device's own or the defaults)
    config_file: Mapped[str | None]
    model: Mapped[str | None]        # reported by the device
    version: Mapped[str | None]      # reported by the device
    state: Mapped[str]               # 'lease_approved', 'script_fetched', 'downloading',
                                     # 'updating_software', 'rebooting', 'configuring', 'error'
    approved_at: Mapped[str]
    last_seen_at: Mapped[str | None] # last contact from the device; see architecture.md, "Stuck sessions"


class ProvisioningLog(Base):
    """Archival record written when a device completes or fails provisioning
    and its ProvisioningSession row is deleted. Subject to the retention
    policy in Setting; purged once a row outlives it."""
    __tablename__ = 'provisioning_log'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    serial: Mapped[str]
    event: Mapped[str]               # 'provision_complete', 'provision_failed', 'provision_canceled', 'provision_timed_out'
    image: Mapped[str | None]
    config_file: Mapped[str | None]
    ip: Mapped[str | None]
    timestamp: Mapped[str]
    detail: Mapped[str | None]


class ZTPFile(Base):
    """Metadata record for every file managed by Drawbridge. The file itself
    lives on disk under FILES_PATH/<type>/; this row tracks its type, size,
    and SHA-256 so the UI and devices can verify integrity. Composite PK on
    (file_type, filename) — the same filename may exist under different types."""
    __tablename__ = 'ztp_files'

    file_type:   Mapped[str] = mapped_column(primary_key=True)  # 'image', 'config'
    filename:    Mapped[str] = mapped_column(primary_key=True)
    size_bytes:  Mapped[int]
    sha256:      Mapped[str]
    version:     Mapped[str | None]  # images only, one image per version
    uploaded_at: Mapped[str]
    uploaded_by: Mapped[str | None]


class Setting(Base):
    """Small admin-configurable key/value store. First row of interest:
    key='log_retention_days', value='30' (or 'indefinite'), and
    default_version / default_config_file, the assignment for unregistered
    serials."""
    __tablename__ = 'settings'

    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str]
    updated_at: Mapped[str]
    updated_by: Mapped[str | None]


class User(Base, UserMixin):
    __tablename__ = 'users'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(unique=True)
    email: Mapped[str | None]
    password_hash: Mapped[str | None]   # null until the account is claimed
    claim_token: Mapped[str | None]     # single-use, nulled once claimed
    role: Mapped[str]                   # 'admin' or 'operator'
    is_active: Mapped[bool] = mapped_column(default=True)
    must_reset_password: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[str]
    last_login_at: Mapped[str | None]
```

There's no migration framework. `create_all()` only creates missing
tables, so on startup `db.py` also adds columns that came later
(`_add_new_columns`) and missing indexes (`_sync_indexes`) to existing
databases.

Older versions assigned an image filename (`devices.image`) instead of a
version. That column is ignored, not converted: set a version on those
devices, and re-upload images that have none.

Older versions had `auth_source`, `saml_issuer` and `saml_subject` columns
on `users`. `db.py` drops them on startup (`_drop_legacy_columns`), since
`auth_source` was `NOT NULL` without a default and would otherwise break
creating users.

`must_reset_password` is set on the bootstrap admin only when its initial
password came from `ADMIN_PASSWORD` (a plaintext env var) rather than a
systemd credential or the default random-generated password — see
[authentication.md](authentication.md) ("Bootstrap admin password sources")
for why those three sources aren't treated the same.

A request-scoped session is opened per Flask request (e.g. via
`app.teardown_appcontext`) and closed/rolled back at the end of the request.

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
