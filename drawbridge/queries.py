"""Query helpers for the models in drawbridge/models.py, called from the API
blueprints.

These functions only stage changes (add/delete) on the Session passed in —
they don't commit. Committing is the caller's responsibility, so a route
that needs several of these in one transaction (e.g. /api/provision-request
checking a device then creating a ProvisioningSession row) can do so
atomically.
"""
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from drawbridge.models import Device, DeviceLogEntry, ProvisioningSession, ProvisioningLog, Setting, User, ZTPFile, utcnow_iso

# Device queries

def get_device(session: Session, serial: str) -> Device | None:
    return session.get(Device, serial)


def list_devices(session: Session) -> list[Device]:
    return list(session.scalars(select(Device).order_by(Device.added_at)).all())


def get_device_or_wildcard(session: Session, serial: str) -> Device | None:
    """Exact serial match first; falls back to the 'allow all' wildcard
    entry (serial='*') if one exists and no exact match does — see
    docs/decisions.md, "Wildcard allowlist entry". Only used at
    /api/v1/provision-request time; every other route (edit, delete, lookup
    by an operator) still keys strictly off the real serial."""
    device = get_device(session, serial)
    if device is not None:
        return device
    return get_device(session, '*')


def list_devices_by_version(session: Session, version: str) -> list[Device]:
    """Allowlist entries whose desired version resolves to a given image -
    used to warn an operator before deleting an image still in use (see
    drawbridge/api/files.py)."""
    return list(session.scalars(select(Device).where(Device.version == version)).all())


def add_device(
    session: Session,
    *,
    serial: str,
    mac: str | None = None,
    description: str | None = None,
    version: str | None = None,
    config_file: str | None = None,
    added_by: str | None = None,
) -> Device:
    """Idempotent on serial: re-registering an existing serial updates its
    mutable fields instead of raising on the primary-key collision.

    version and config_file fall back to their default_* Setting rows on
    creation only — re-registration leaves them unchanged if not explicitly
    provided."""
    device = session.get(Device, serial)
    if device is not None:
        device.mac = mac
        device.description = description
        device.added_by = added_by
        if version is not None:
            device.version = version
        if config_file is not None:
            device.config_file = config_file
        return device

    if version is None:
        setting = get_setting(session, 'default_version')
        if setting is not None:
            version = setting.value
    if config_file is None:
        setting = get_setting(session, 'default_config_file')
        if setting is not None:
            config_file = setting.value

    device = Device(serial=serial, mac=mac, description=description, version=version, config_file=config_file, added_by=added_by)
    session.add(device)
    return device


def update_device(
    session: Session,
    serial: str,
    *,
    mac: str | None = None,
    description: str | None = None,
    version: str | None = None,
    config_file: str | None = None,
) -> Device | None:
    """Edits an existing allowlist entry in place. Returns None (does not
    create) when the serial doesn't already exist — unlike add_device's
    re-registration path, an admin editing a typo'd serial should 404, not
    silently create a new device."""
    device = session.get(Device, serial)
    if device is None:
        return None

    device.mac = mac
    device.description = description
    device.version = version
    device.config_file = config_file
    return device


def delete_device(session: Session, serial: str) -> bool:
    device = session.get(Device, serial)
    if device is None:
        return False
    session.delete(device)
    return True


# ProvisioningSession queries

def list_sessions(session: Session) -> list[ProvisioningSession]:
    return list(session.scalars(select(ProvisioningSession).order_by(ProvisioningSession.approved_at)).all())


def get_provisioning_session(session: Session, serial: str) -> ProvisioningSession | None:
    return session.get(ProvisioningSession, serial)


def find_active_session_by_ip(session: Session, ip: str) -> ProvisioningSession | None:
    """Best-effort match of a file download's source IP to the device's
    in-progress ProvisioningSession (syslog uses the origin-id instead).
    The session table is small (a handful of concurrent ZTP runs at most),
    so a linear scan needs no index."""
    return session.scalar(select(ProvisioningSession).where(ProvisioningSession.ip == ip))


def create_provisioning_session(
    session: Session,
    *,
    serial: str,
    mac: str | None = None,
    ip: str | None = None,
    image: str | None = None,
    config_file: str | None = None,
) -> ProvisioningSession:
    """Idempotent on serial: a device may hit /api/provision-request more
    than once per boot cycle, and a repeat call just refreshes the session
    with the latest ip/mac and assignment. The ip is kept so file downloads
    can be matched to the device (see find_active_session_by_ip)."""
    ps = session.get(ProvisioningSession, serial)
    if ps is not None:
        touch_session(ps)
        if mac is not None:
            ps.mac = mac
        if ip is not None:
            ps.ip = ip
        ps.image = image
        ps.config_file = config_file
        return ps
    ps = ProvisioningSession(
        serial=serial, mac=mac, ip=ip, image=image, config_file=config_file, state='lease_approved',
    )
    session.add(ps)
    return ps


def update_session_facts(session: Session, *, serial: str, model: str | None = None, version: str | None = None) -> ProvisioningSession | None:
    """Records the device-reported model/version onto an already-active
    session (see PUT /provision-request/facts in leases.py) - a session must
    already exist, this never creates one. A None field is left as-is rather
    than overwritten. Counts as device
    activity like touch_session above."""
    ps = get_provisioning_session(session, serial)
    if ps is None:
        return None
    if model is not None:
        ps.model = model
    if version is not None:
        ps.version = version
    touch_session(ps)
    return ps


def get_default_assignment(session: Session) -> dict | None:
    """The default version/config from Settings, handed to a serial that
    isn't registered and has no wildcard entry to fall back to. None if no
    default is set at all."""
    assignment = {}
    for key, setting_key in (('version', 'default_version'), ('config_file', 'default_config_file')):
        setting = get_setting(session, setting_key)
        assignment[key] = setting.value if setting is not None and setting.value else None
    if not any(assignment.values()):
        return None
    return assignment


def touch_session(ps: ProvisioningSession | None) -> None:
    """Records that the device behind this session just contacted
    Drawbridge. Accepts None so callers can pass a lookup result as is."""
    if ps is not None:
        ps.last_seen_at = utcnow_iso()


def touch_session_by_ip(session: Session, ip: str | None) -> None:
    if ip:
        touch_session(find_active_session_by_ip(session, ip))


def get_session_timeout_minutes(session: Session) -> int:
    """0 means sessions never time out."""
    setting = get_setting(session, 'session_timeout_minutes')
    try:
        return max(int(setting.value), 0) if setting is not None else 0
    except ValueError:
        return 0


def expire_stale_sessions(session: Session) -> list[str]:
    """Ends every session whose device has been silent for longer than the
    session_timeout_minutes setting, logging each as provision_timed_out.
    Returns the serials ended. The registered Device rows are untouched."""
    timeout = get_session_timeout_minutes(session)
    if timeout == 0:
        return []

    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=timeout)).isoformat(timespec='microseconds')
    stale = session.scalars(
        select(ProvisioningSession).where(
            func.coalesce(ProvisioningSession.last_seen_at, ProvisioningSession.approved_at) < cutoff
        )
    ).all()
    for ps in stale:
        add_log_entry(
            session,
            serial=ps.serial,
            event='provision_timed_out',
            ip=ps.ip,
            image=ps.image,
            config_file=ps.config_file,
            detail=f"no contact from the device for {timeout} minute{'' if timeout == 1 else 's'}",
        )
        session.delete(ps)
    return [ps.serial for ps in stale]


def delete_provisioning_session(session: Session, serial: str) -> bool:
    ps = session.get(ProvisioningSession, serial)
    if ps is None:
        return False
    session.delete(ps)
    return True


# User queries

def get_user_by_username(session: Session, username: str) -> User | None:
    return session.scalar(select(User).where(User.username == username))


def get_user_by_id(session: Session, user_id: int) -> User | None:
    return session.get(User, user_id)


def list_users(session: Session) -> list[User]:
    return list(session.scalars(select(User).order_by(User.username)).all())


def count_admins(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(User).where(User.role == 'admin'))


def create_user(session: Session, *, username: str, role: str) -> User:
    """Admin-created account: no password set yet — password_hash stays NULL
    until the user claims it via POST /api/auth/claim, using the claim_token
    generated here (see docs/authentication.md)."""
    user = User(username=username, role=role, claim_token=secrets.token_urlsafe(32))
    session.add(user)
    return user


def delete_user(session: Session, user_id: int) -> User | None:
    """Returns the deleted User (detached, caller's job to check role/admin
    guards before calling) or None if not found."""
    user = session.get(User, user_id)
    if user is None:
        return None
    session.delete(user)
    return user


def clear_user_password(session: Session, user: User) -> None:
    """Admin-triggered reset: nulls password_hash and issues a fresh
    claim_token so the account re-enters the same POST /auth/claim flow as a
    newly-created account. Does not call /auth/reset-password's logic —
    that route requires checking a current_password against password_hash,
    which is impossible once the hash is nulled."""
    user.password_hash = None
    user.claim_token = secrets.token_urlsafe(32)


# Setting queries

def get_setting(session: Session, key: str) -> Setting | None:
    return session.get(Setting, key)


def set_setting(session: Session, key: str, value: str, updated_by: str | None = None) -> Setting:
    setting = session.get(Setting, key)
    if setting is None:
        setting = Setting(key=key, value=value, updated_by=updated_by)
        session.add(setting)
    else:
        setting.value = value
        setting.updated_by = updated_by
        setting.updated_at = utcnow_iso()
    return setting


# ProvisioningLog queries

def add_log_entry(
    session: Session,
    *,
    serial: str,
    event: str,
    ip: str | None = None,
    image: str | None = None,
    config_file: str | None = None,
    detail: str | None = None,
) -> ProvisioningLog:
    """Writes one ProvisioningLog row, purging expired rows first per the
    lazy-retention policy in docs/database.md."""
    retention = get_setting(session, 'log_retention_days')
    if retention is not None:
        purge_expired_logs(session, retention.value)

    entry = ProvisioningLog(
        serial=serial,
        event=event,
        ip=ip,
        image=image,
        config_file=config_file,
        detail=detail,
    )
    session.add(entry)
    return entry


# ZTPFile queries

def get_file(session: Session, file_type: str, filename: str) -> ZTPFile | None:
    return session.get(ZTPFile, (file_type, filename))


def get_file_by_version(session: Session, file_type: str, version: str) -> ZTPFile | None:
    """Looks up the (at most one, enforced at upload — see
    drawbridge/api/files.py) file mapped to a given version. Only
    meaningful for file_type='image'."""
    return session.scalar(
        select(ZTPFile).where(ZTPFile.file_type == file_type, ZTPFile.version == version)
    )


def list_files(session: Session, file_type: str) -> list[ZTPFile]:
    return list(session.scalars(
        select(ZTPFile)
        .where(ZTPFile.file_type == file_type)
        .order_by(ZTPFile.uploaded_at)
    ).all())


def add_file(
    session: Session,
    *,
    file_type: str,
    filename: str,
    size_bytes: int,
    sha256: str,
    version: str | None = None,
    uploaded_by: str | None = None,
) -> ZTPFile:
    f = ZTPFile(file_type=file_type, filename=filename, size_bytes=size_bytes, sha256=sha256, version=version, uploaded_by=uploaded_by)
    session.add(f)
    return f


def delete_file(session: Session, file_type: str, filename: str) -> bool:
    f = session.get(ZTPFile, (file_type, filename))
    if f is None:
        return False
    session.delete(f)
    return True


def update_file_hash(session: Session, file_type: str, filename: str, sha256: str) -> ZTPFile | None:
    f = session.get(ZTPFile, (file_type, filename))
    if f is None:
        return None
    f.sha256 = sha256
    return f


def list_provisioning_log(session: Session) -> list[ProvisioningLog]:
    """Rows already reflect the retention window — add_log_entry purges
    expired rows lazily on insert (see docs/database.md), so this just
    reads what's currently present, most recent first."""
    return list(session.scalars(select(ProvisioningLog).order_by(ProvisioningLog.timestamp.desc())).all())


def purge_expired_logs(session: Session, retention_days: str) -> None:
    """Deletes ProvisioningLog rows older than retention_days. A no-op when
    retention is the literal string 'indefinite' (see docs/database.md,
    "Log Retention & Data Minimisation")."""
    if retention_days == 'indefinite':
        return

    cutoff = (datetime.now(timezone.utc) - timedelta(days=int(retention_days))).isoformat(timespec='microseconds')
    session.execute(delete(ProvisioningLog).where(ProvisioningLog.timestamp < cutoff))


# DeviceLogEntry queries

def add_device_log_entry(
    session: Session,
    *,
    serial: str | None = None,
    source: str,
    message: str,
) -> DeviceLogEntry:
    """Writes one DeviceLogEntry row, purging expired rows first per the
    same lazy-retention policy add_log_entry uses (shared log_retention_days
    setting — see docs/database.md)."""
    retention = get_setting(session, 'log_retention_days')
    if retention is not None:
        purge_expired_device_logs(session, retention.value)

    entry = DeviceLogEntry(serial=serial, source=source, message=message)
    session.add(entry)
    return entry


def list_device_logs(
    session: Session, serial: str | None = None, after_id: int | None = None, limit: int | None = None
) -> list[DeviceLogEntry]:
    """after_id lets a poller fetch only rows newer than the last one it
    already has, instead of re-fetching (and the frontend re-rendering) the
    whole growing list on every poll — see docs/api.md. limit keeps only
    the newest rows."""
    stmt = select(DeviceLogEntry).order_by(DeviceLogEntry.timestamp.desc()).limit(limit)
    if serial is not None:
        stmt = stmt.where(DeviceLogEntry.serial == serial)
    if after_id is not None:
        stmt = stmt.where(DeviceLogEntry.id > after_id)
    return list(session.scalars(stmt).all())


def purge_expired_device_logs(session: Session, retention_days: str) -> None:
    """Deletes DeviceLogEntry rows older than retention_days. A no-op when
    retention is the literal string 'indefinite' (see purge_expired_logs)."""
    if retention_days == 'indefinite':
        return

    cutoff = (datetime.now(timezone.utc) - timedelta(days=int(retention_days))).isoformat(timespec='microseconds')
    session.execute(delete(DeviceLogEntry).where(DeviceLogEntry.timestamp < cutoff))


def delete_device_logs_by_serial(session: Session, serial: str) -> None:
    """Deletes all DeviceLogEntry rows for one serial, regardless of age —
    called when the device is removed (see devices.py and
    docs/database.md)."""
    session.execute(delete(DeviceLogEntry).where(DeviceLogEntry.serial == serial))
