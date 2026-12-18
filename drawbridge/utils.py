import hashlib
import logging
import re

from flask import current_app, jsonify, request
from flask_login import current_user

# Below DEBUG (10) — success_response() fires on every read (device list,
# session list, etc.), not just meaningful writes, so it's opt-in noise
# rather than default-on INFO. Registered here (not main.py) because main.py
# imports this module at the top of the file, ahead of its own
# gunicorn_logger.setLevel(LOG_LEVEL) call — see main.py's LOG_LEVEL comment.
TRACE = 5
logging.addLevelName(TRACE, 'TRACE')


def success_response(msg, payload=None, code=200, silent=False, level=logging.INFO):
    """Standard success envelope: {success, message, payload}."""
    username = current_user.username if current_user.is_authenticated else 'anonymous'
    current_app.logger.log(TRACE, f'{msg} (user={username} ip={request.remote_addr})')
    if not silent:
        current_app.logger.log(level, msg)
    return jsonify({
        'success': True,
        'message': msg,
        'payload': payload
    }), code


def error_response(msg, error, code=400, silent=False, level=logging.ERROR):
    """Standard error envelope: {success, message, error}."""
    username = current_user.username if current_user.is_authenticated else 'anonymous'
    current_app.logger.log(TRACE, f'{msg} (user={username} ip={request.remote_addr})')
    if not silent:
        current_app.logger.log(level, msg)
    return jsonify({
        'success': False,
        'message': msg,
        'error': error
    }), code


def allowed_file(filename: str, allowed_extensions: set[str]) -> bool:
    """Check whether filename has one of the allowed extensions."""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in allowed_extensions


def hash_file(filepath: str) -> str:
    """Compute the SHA-256 hash of a file on disk, read in chunks.
    """
    algorithm = hashlib.sha256()

    with open(filepath, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            algorithm.update(chunk)

    return algorithm.hexdigest()


_SHA256_RE = re.compile(r'^[0-9a-fA-F]{64}$')


def is_valid_sha256(value: str) -> bool:
    return bool(_SHA256_RE.fullmatch(value))


# IOS XE's own zero-padded form, as `show version` prints it on its first
# line ("Cisco IOS XE Software, Version 17.09.04a"), rebuild letter included.
# Versions are compared as exact strings, so only this one spelling is allowed.
VERSION_PATTERN = r'\d{2}\.\d{2}\.\d{2}[a-z]?'
_VERSION_RE = re.compile(rf'(?<!\d)({VERSION_PATTERN})(?![\d])')


def is_valid_version(value: str) -> bool:
    return re.fullmatch(VERSION_PATTERN, value) is not None


def parse_version_from_filename(filename: str) -> str | None:
    """Best-effort XX.YY.ZZ version extraction from an image filename (e.g.
    'cat9k_iosxe.17.09.04a.SPA.bin' -> '17.09.04a'). Returns None when no such
    pattern is found — the caller falls back to asking the operator to
    supply it manually, same UX as the sha256 field."""
    match = _VERSION_RE.search(filename)
    return match.group(1) if match else None
