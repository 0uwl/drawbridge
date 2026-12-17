import secrets
import string
from pathlib import Path

from flask import current_app, g
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.security import generate_password_hash

from drawbridge.models import Base, Setting, User

ADMIN_USERNAME = 'admin'
ADMIN_PASSWORD_LENGTH = 12
ADMIN_CREDENTIAL_NAME = 'admin_password'

def init_db(app):
    """Create the Engine/sessionmaker and prepare the schema.

    Must be called inside create_app(), after Gunicorn forks its worker,
    never at module import time: a sqlite3 connection shared across fork()
    corrupts the database.
    """
    engine = _create_engine(app)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    app.extensions['db_engine'] = engine
    app.extensions['db_session_factory'] = session_factory

    _bootstrap_once(app, engine, session_factory)

    app.teardown_appcontext(_close_session)


def _bootstrap_once(app, engine, session_factory):
    """Schema creation, seeding and first-run admin bootstrap. No locking:
    Drawbridge runs a single Gunicorn worker (see gunicorn.conf.py), so
    only one process ever gets here at a time."""
    is_first_run = not Path(app.config['DATABASE_PATH']).exists()

    Base.metadata.create_all(engine)
    _drop_legacy_columns(engine)
    _add_new_columns(engine)

    _sync_indexes(engine)

    with session_factory() as session:
        _seed_log_retention(session, app)
        _seed_session_timeout(session, app)
        _seed_default_version(session, app)
        _seed_default_config_file(session, app)
        if is_first_run:
            _bootstrap_admin(session, app)
        session.commit()


def _sync_indexes(engine):
    """create_all() only emits CREATE INDEX while creating a brand-new
    table, so an index= added to a model later would never reach an existing
    database. Recreating every declared index with checkfirst=True closes
    that gap."""
    for table in Base.metadata.tables.values():
        for index in table.indexes:
            index.create(bind=engine, checkfirst=True)


def get_session() -> Session:
    """Request-scoped SQLAlchemy session, opened on first use within the
    current Flask app context and closed by the teardown callback that
    init_db() registers.
    """
    if 'db_session' not in g:
        g.db_session = current_app.extensions['db_session_factory']()
    return g.db_session


def _create_engine(app):
    # check_same_thread=False: the gevent worker can hand a checked-out
    # connection between greenlets within the one process.
    engine = create_engine(
        f"sqlite:///{app.config['DATABASE_PATH']}",
        connect_args={'check_same_thread': False},
    )
    busy_timeout_ms = app.config['SQLITE_BUSY_TIMEOUT_MS']

    @event.listens_for(engine, 'connect')
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute('PRAGMA journal_mode=WAL')
        cursor.execute(f'PRAGMA busy_timeout={busy_timeout_ms}')
        cursor.close()

    return engine


# Columns older Drawbridge versions created that the current models no
# longer have. They're dropped on startup: auth_source was NOT NULL with no
# default, so leaving it in place would break creating new users.
_LEGACY_COLUMNS = {'users': ('auth_source', 'saml_issuer', 'saml_subject')}


def _drop_legacy_columns(engine):
    inspector = inspect(engine)
    with engine.begin() as connection:
        for table, columns in _LEGACY_COLUMNS.items():
            if not inspector.has_table(table):
                continue
            existing = {c['name'] for c in inspector.get_columns(table)}
            for column in columns:
                if column in existing:
                    connection.execute(text(f'ALTER TABLE {table} DROP COLUMN {column}'))


# Columns added after a table first existed. create_all() only creates
# missing tables, so these are added to existing databases on startup.
_NEW_COLUMNS = {
    'devices': {'version': 'VARCHAR'},
    'provisioning_sessions': {'last_seen_at': 'VARCHAR', 'model': 'VARCHAR', 'version': 'VARCHAR'},
    'ztp_files': {'version': 'VARCHAR'},
}


def _add_new_columns(engine):
    inspector = inspect(engine)
    with engine.begin() as connection:
        for table, columns in _NEW_COLUMNS.items():
            if not inspector.has_table(table):
                continue
            existing = {c['name'] for c in inspector.get_columns(table)}
            for column, sql_type in columns.items():
                if column not in existing:
                    connection.execute(text(f'ALTER TABLE {table} ADD COLUMN {column} {sql_type}'))


def _seed_session_timeout(session, app):
    if session.get(Setting, 'session_timeout_minutes') is None:
        session.add(Setting(key='session_timeout_minutes', value=app.config['SESSION_TIMEOUT_MINUTES']))


def _seed_log_retention(session, app):
    if session.get(Setting, 'log_retention_days') is None:
        session.add(Setting(
            key='log_retention_days',
            value=app.config['LOG_RETENTION_DAYS'],
        ))


def _seed_default_version(session, app):
    value = app.config['DEFAULT_VERSION']
    if value is not None and session.get(Setting, 'default_version') is None:
        session.add(Setting(key='default_version', value=value))


def _seed_default_config_file(session, app):
    value = app.config['DEFAULT_CONFIG_FILE']
    if value is not None and session.get(Setting, 'default_config_file') is None:
        session.add(Setting(key='default_config_file', value=value))


def _initial_admin_password(app) -> tuple[str, bool, str]:
    """Resolves the bootstrap admin's initial password and whether it must
    be reset on first login, in priority order (see docs/authentication.md,
    "Bootstrap admin password sources"). The dividing line for forcing a
    reset isn't "who chose the password" — it's whether the plaintext ends
    up somewhere durable and outside the app's control:

    1. A systemd credential named 'admin_password' (LoadCredential=, read
       via $CREDENTIALS_DIRECTORY) — exposed to the process only via a
       private, per-invocation directory, never logged or persisted
       anywhere else. The only source that doesn't force a reset.
    2. ADMIN_PASSWORD, a plaintext env var — has to persist at rest
       somewhere (a Quadlet unit, a .env file) to survive restarts.
    3. The default: a freshly generated random password, printed to
       stdout once. High entropy doesn't help here — the risk isn't
       guessing, it's that container stdout routinely ends up retained
       indefinitely in journald or shipped to log-aggregation
       infrastructure with broader read access than a single config file.
       Both (2) and (3) force a reset for this reason.
    """
    creds_dir = app.config.get('CREDENTIALS_DIRECTORY')
    if creds_dir:
        cred_path = Path(creds_dir) / ADMIN_CREDENTIAL_NAME
        if cred_path.is_file():
            content = cred_path.read_text().strip()
            if content:
                return content, False, 'credential'

    env_password = app.config.get('ADMIN_PASSWORD')
    if env_password:
        return env_password, True, 'env'

    alphabet = string.ascii_letters + string.digits
    password = ''.join(secrets.choice(alphabet) for _ in range(ADMIN_PASSWORD_LENGTH))
    return password, True, 'generated'


def _bootstrap_admin(session, app):
    password, must_reset, source = _initial_admin_password(app)

    session.add(User(
        username=ADMIN_USERNAME,
        role='admin',
        password_hash=generate_password_hash(password, method='scrypt'),
        must_reset_password=must_reset,
    ))

    if source == 'credential':
        print(
            f"Drawbridge: created initial admin user '{ADMIN_USERNAME}' from the "
            f"'{ADMIN_CREDENTIAL_NAME}' systemd credential."
        )
    elif source == 'env':
        print(
            f"Drawbridge: created initial admin user '{ADMIN_USERNAME}' from "
            f"ADMIN_PASSWORD — a password reset will be required on first login."
        )
    else:
        print(
            f"Drawbridge: created initial admin user '{ADMIN_USERNAME}', "
            f"password: {password} — record this now, it will not be shown again. "
            f"A password reset will be required on first login."
        )


def _close_session(exception=None):
    session = g.pop('db_session', None)
    if session is not None:
        if exception:
            session.rollback()
        session.close()
