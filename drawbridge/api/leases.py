from flask import Blueprint, request

from drawbridge.db import get_session
from drawbridge.queries import (
    add_log_entry, create_provisioning_session, delete_provisioning_session, get_default_assignment,
    get_device_or_wildcard, get_file_by_version, get_provisioning_session, update_session_facts,
)
from drawbridge.utils import error_response, success_response

def create_blueprint():
    bp = Blueprint('leases', __name__)

    @bp.get('/provision-request')
    def provision_request():
        """Called by the ZTP script on boot (see scripts/ztp_script.py) to ask
        what this device should get. A plain GET with query-string params,
        since IOS XE's `copy` primitive (the only network I/O available on
        some platforms) can't attach a request body. Unauthenticated: a
        device has no credentials at this point.

        A registered serial gets its own assignment, then the wildcard entry
        (serial='*') applies, then the defaults from Settings, then a 404.

        version is the device's current version, compared against the desired
        one to decide whether the response names an image. See docs/api.md."""
        serial = request.args.get('serial')
        if not serial:
            return error_response('Request is missing required parameter serial', 'missing_parameter', code=422)

        version = request.args.get('version')
        if not version:
            return error_response('Request is missing required parameter version', 'missing_parameter', code=422)

        mac = request.args.get('mac')

        session = get_session()
        # Exact serial match, falling back to the 'allow all' wildcard entry
        # (serial='*') if one exists — see docs/decisions.md, "Wildcard
        # allowlist entry".
        device = get_device_or_wildcard(session, serial)

        if device is not None:
            assignment = device.as_dict()
        else:
            defaults = get_default_assignment(session)
            if defaults is None:
                return error_response(f'{serial} not found and no defaults are set', 'device_not_found', code=404)
            assignment = defaults

        image = None
        desired = assignment['version']
        if desired and desired != version:
            image_file = get_file_by_version(session, 'image', desired)
            if image_file is None:
                # Fail closed: the desired version has no image mapped to it
                # (e.g. it was deleted later), so don't silently proceed with
                # config only.
                return error_response(
                    f"{serial}'s desired version '{desired}' has no image mapped to it",
                    'image_missing_for_version',
                    code=409,
                )
            image = image_file.filename

        create_provisioning_session(
            session,
            serial=serial,
            mac=mac,
            ip=request.remote_addr,
            image=image,
            config_file=assignment['config_file'],
        )
        session.commit()

        # serial is overridden for the wildcard case, where the entry's own
        # serial is literally '*'. image is the resolved filename (or None).
        payload = {**assignment, 'serial': serial, 'image': image}
        return success_response(f'{serial} assigned', payload=payload)

    @bp.route('/provision-request/facts', methods=['PUT', 'POST'])
    def provision_request_facts():
        """Called by the ZTP script once it has a session, to report facts
        (model, version) that the initial GET can't carry. Unauthenticated,
        sent the same way as /provision-complete."""
        # force=True: IOS XE `copy` sends PUT without Content-Type: application/json
        data = request.get_json(force=True, silent=True)
        if data is None:
            return error_response('Empty request body', 'empty_request_body', code=422)

        serial = data.get('serial')
        if serial is None:
            return error_response('Request body is missing required parameter serial', 'missing_parameter', code=422)

        session = get_session()
        if update_session_facts(session, serial=serial, model=data.get('model'), version=data.get('version')) is None:
            return error_response(f'{serial} is not in active provisioning', 'device_not_active', code=404)
        session.commit()

        return success_response(f'{serial} facts recorded')

    @bp.route('/provision-complete', methods=['PUT', 'POST'])
    def provision_complete():
        # force=True: IOS XE `copy` sends PUT without Content-Type: application/json
        data = request.get_json(force=True, silent=True)
        if data is None:
            return error_response('Empty request body', 'empty_request_body', code=422)

        serial = data.get('serial')
        if serial is None:
            return error_response('Request body is missing required parameter serial', 'missing_parameter', code=422)

        event = data.get('event', 'provision_complete')
        detail = data.get('detail')

        session = get_session()
        active = get_provisioning_session(session, serial)

        if active is None:
            return error_response(f'{serial} is not in active provisioning', 'device_not_active', code=404)

        # Falls back to the session's assigned image/config_file when the
        # device doesn't report its own (the base script doesn't).
        image = data.get('image')
        if image is None:
            image = active.image

        config_file = data.get('config_file')
        if config_file is None:
            config_file = active.config_file

        add_log_entry(
            session,
            serial=serial,
            event=event,
            ip=active.ip,
            image=image,
            config_file=config_file,
            detail=detail,
        )
        delete_provisioning_session(session, serial)
        # DeviceLogEntry rows are deliberately NOT cleared here on a clean
        # success — an operator wants to see the raw run that just
        # completed, not just the "Provisioned" summary (see
        # frontend/src/views/Devices.vue). They're cleared instead when the
        # device is removed from the allowlist entirely (devices.py's
        # DELETE route) or age out via log_retention_days like everything
        # else — see docs/database.md, "Log Retention & Data Minimisation".
        session.commit()

        return success_response(f'{serial} provisioning recorded')

    return bp
