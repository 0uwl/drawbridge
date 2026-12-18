import hashlib
import logging
import os
import tempfile

from flask import Blueprint, Request, current_app, request, send_from_directory
from flask_login import current_user
from werkzeug.utils import secure_filename

from drawbridge.db import get_session
from drawbridge.queries import (
    add_file,
    delete_file,
    get_file,
    get_file_by_version,
    list_devices_by_version,
    list_files,
    touch_session_by_ip,
    update_file_hash,
)
from drawbridge.utils import allowed_file, error_response, is_valid_sha256, is_valid_version, parse_version_from_filename, success_response

# Prefix of in-progress uploads in FILES_PATH; leftovers from a crash are
# removed at startup (main.create_app).
UPLOAD_TMP_PREFIX = '.upload-'


class _UploadFile:
    """A temp file in FILES_PATH that hashes what Werkzeug's form parser
    writes into it. Werkzeug would otherwise spool the whole body to /tmp
    (RAM in the container) and the handler would copy it from there: a
    long loop with no gevent yield that stalls every other request. This
    way each chunk goes from the socket straight to disk, and the handler
    only moves the finished file into place with os.rename."""

    def __init__(self, directory: str):
        fd, self.name = tempfile.mkstemp(dir=directory, prefix=UPLOAD_TMP_PREFIX)
        self._file = os.fdopen(fd, 'w+b')
        self.sha256 = hashlib.sha256()
        self.size = 0

    def write(self, data: bytes) -> int:
        self.sha256.update(data)
        self.size += len(data)
        return self._file.write(data)

    def close(self) -> None:
        # Werkzeug closes request files at teardown; the temp file is gone
        # by then if the handler renamed it into place.
        self._file.close()
        try:
            os.unlink(self.name)
        except FileNotFoundError:
            pass

    def __getattr__(self, name):
        return getattr(self._file, name)


class UploadRequest(Request):
    def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
        return _UploadFile(current_app.config['FILES_PATH'])

ALLOWED_EXTENSIONS = {
    'image':  {'bin', 'spa', 'pkg', 'tar'},
    'config': {'cfg', 'conf', 'txt'},
}

_TYPE_SUBDIR = {
    'image':  'images',
    'config': 'configs',
}


def _type_dir(file_type: str) -> str:
    return os.path.join(current_app.config['FILES_PATH'], _TYPE_SUBDIR[file_type])


def _require_auth():
    """Returns a 401 error response when the caller is not authenticated, else None."""
    if not current_user.is_authenticated:
        return error_response('Authentication required', 'unauthorized', code=401, silent=True)
    return None


def _handle_list(file_type: str):
    db_session = get_session()
    files = list_files(db_session, file_type)
    return success_response(f"Returned all {file_type}s", payload=[f.as_dict() for f in files], level=logging.DEBUG)


def _handle_serve(file_type: str, filename: str):
    """Unauthenticated: devices fetch files over HTTP during ZTP, like
    from any TFTP/HTTP ZTP server."""
    db_session = get_session()
    if get_file(db_session, file_type, filename) is None:
        return error_response(f'{filename} not found', 'file_not_found', code=404)
    touch_session_by_ip(db_session, request.remote_addr)
    db_session.commit()
    return send_from_directory(_type_dir(file_type), filename)


def _handle_upload(file_type: str):
    if 'file' not in request.files:
        return error_response('No file part in request', 'missing_file', code=422)

    upload = request.files['file']
    if not upload.filename:
        return error_response('No filename provided', 'missing_filename', code=422)

    safe_name = secure_filename(upload.filename)
    if not safe_name:
        return error_response('Invalid filename', 'invalid_filename', code=422)

    if not allowed_file(safe_name, ALLOWED_EXTENSIONS[file_type]):
        allowed = ', '.join(sorted(ALLOWED_EXTENSIONS[file_type]))
        return error_response(
            f'File extension not allowed for {file_type}s. Allowed: {allowed}',
            'invalid_extension',
            code=422,
        )

    expected_sha256 = request.form.get('sha256', '').strip()
    if expected_sha256 and not is_valid_sha256(expected_sha256):
        return error_response('sha256 must be 64 hex characters', 'invalid_hash', code=422)

    db_session = get_session()

    version = None
    replaced = None
    if file_type == 'image':
        version = request.form.get('version', '').strip() or parse_version_from_filename(safe_name)
        if not version:
            return error_response(
                'Could not determine a version from the filename — supply one explicitly (XX.YY.ZZ)',
                'version_required',
                code=422,
            )
        if not is_valid_version(version):
            return error_response(
                f"Version '{version}' must be written as show version prints it: XX.YY.ZZ, e.g. 17.09.04 or 17.09.04a",
                'invalid_version',
                code=422,
            )
        conflict = get_file_by_version(db_session, 'image', version)
        replace = request.form.get('replace', '').strip().lower() in ('1', 'true')
        if conflict is not None and conflict.filename != safe_name:
            if not replace:
                return error_response(
                    f"Version '{version}' is already mapped to '{conflict.filename}' — "
                    "resubmit with replace=true to replace the mapping, or choose a different version",
                    'version_conflict',
                    code=409,
                )
            # Removed only once the new image is stored and committed.
            replaced = conflict.filename

    if get_file(db_session, file_type, safe_name) is not None:
        return error_response(
            f'{safe_name} already exists — delete it first to replace it',
            'file_exists',
            code=409,
        )

    stream = upload.stream  # an _UploadFile, already fully written; see UploadRequest
    digest = stream.sha256.hexdigest()
    if expected_sha256 and digest != expected_sha256.lower():
        return error_response(
            'Uploaded file does not match the supplied sha256',
            'hash_mismatch',
            code=422,
        )

    type_dir = _type_dir(file_type)
    target = os.path.join(type_dir, safe_name)
    stream.flush()
    # ponytail: the get_file check above and this rename can't interleave with
    # another upload only because one gevent worker runs them with no yield
    # in between (docs/database.md, "Concurrency: one gevent worker").
    os.rename(stream.name, target)
    try:
        if replaced is not None:
            delete_file(db_session, 'image', replaced)
        add_file(
            db_session,
            file_type=file_type,
            filename=safe_name,
            size_bytes=stream.size,
            sha256=digest,
            version=version,
            uploaded_by=current_user.username,
        )
        db_session.commit()
    except Exception:
        os.unlink(target)
        raise

    if replaced is not None:
        try:
            os.unlink(os.path.join(type_dir, replaced))
        except OSError:
            pass
    return success_response(f"File '{safe_name}' uploaded", code=201)


def _handle_update_hash(file_type: str, filename: str):
    data = request.get_json(silent=True) or {}
    sha256 = (data.get('sha256') or '').strip()
    if not is_valid_sha256(sha256):
        return error_response('sha256 must be 64 hex characters', 'invalid_hash', code=422)

    db_session = get_session()
    f = update_file_hash(db_session, file_type, filename, sha256)
    if f is None:
        return error_response(f"File '{filename}' not found", 'file_not_found', code=404)

    db_session.commit()
    return success_response(f"File '{filename}' updated", payload=f.as_dict())


def _handle_delete(file_type: str, filename: str):
    db_session = get_session()
    file_row = get_file(db_session, file_type, filename)
    if file_row is None:
        return error_response(f"File '{filename}' not found", 'file_not_found', code=404)

    if file_type == 'image' and file_row.version:
        affected = list_devices_by_version(db_session, file_row.version)
        if affected and request.args.get('confirm', '').strip().lower() not in ('1', 'true'):
            serials = ', '.join(d.serial for d in affected)
            return error_response(
                f"Version '{file_row.version}' is mapped to {len(affected)} allowlist "
                f"entr{'y' if len(affected) == 1 else 'ies'} ({serials}) — deleting this image "
                "will leave them unable to provision until a replacement image for that version "
                "is uploaded. Resubmit with confirm=true to proceed anyway.",
                'image_in_use',
                code=409,
            )

    if not delete_file(db_session, file_type, filename):
        return error_response(f"File '{filename}' not found", 'file_not_found', code=404)

    db_session.commit()

    file_path = os.path.join(_type_dir(file_type), filename)
    try:
        os.unlink(file_path)
    except OSError:
        current_app.logger.warning(f"DB row deleted for file '{filename}' but disk file missing at {file_path}")

    return success_response(f"File '{filename}' deleted")


def create_blueprint():
    bp = Blueprint('ztp', __name__)

    @bp.route('/images', defaults={'filename': None}, methods=['GET', 'POST'])
    @bp.route('/images/<path:filename>', methods=['GET', 'PUT', 'DELETE'])
    def images(filename=None):
        if request.method != 'GET' or filename is None:
            if err := _require_auth():
                return err
        match request.method:
            case 'GET':
                return _handle_serve('image', filename) if filename else _handle_list('image')
            case 'POST':
                return _handle_upload('image')
            case 'PUT':
                assert filename is not None  # PUT route always binds <filename>
                return _handle_update_hash('image', filename)
            case 'DELETE':
                assert filename is not None  # DELETE route always binds <filename>
                return _handle_delete('image', filename)
            case _:
                return error_response('Method not allowed', 'method_not_allowed', code=405, silent=True)

    @bp.route('/configs', defaults={'filename': None}, methods=['GET', 'POST'])
    @bp.route('/configs/<path:filename>', methods=['GET', 'PUT', 'DELETE'])
    def config_files(filename=None):
        if request.method != 'GET' or filename is None:
            if err := _require_auth():
                return err
        match request.method:
            case 'GET':
                return _handle_serve('config', filename) if filename else _handle_list('config')
            case 'POST':
                return _handle_upload('config')
            case 'PUT':
                assert filename is not None  # PUT route always binds <filename>
                return _handle_update_hash('config', filename)
            case 'DELETE':
                assert filename is not None  # DELETE route always binds <filename>
                return _handle_delete('config', filename)
            case _:
                return error_response('Method not allowed', 'method_not_allowed', code=405, silent=True)

    return bp
