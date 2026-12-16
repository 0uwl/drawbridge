from flask import Blueprint, request

from drawbridge.db import get_session
from drawbridge.queries import (
    add_log_entry, create_provisioning_session, delete_provisioning_session, get_default_assignment, get_device,
    get_provisioning_session,
)
from drawbridge.utils import error_response, success_response

def create_blueprint():
    bp = Blueprint('leases', __name__)

    @bp.get('/provision-request')
    def provision_request():
        """Called by the ZTP script on boot (see scripts/ztp-base.py) to ask
        what this device should get. A plain GET with query-string params,
        since IOS XE's `copy` primitive (the only network I/O available on
        some platforms) can't attach a request body. Unauthenticated: a
        device has no credentials at this point.

        A registered serial gets its own assignment. An unregistered one
        gets the defaults from Settings, or a 404 if none are set."""
        serial = request.args.get('serial')
        if not serial:
            return error_response('Request is missing required parameter serial', 'missing_parameter', code=422)

        mac = request.args.get('mac')

        session = get_session()
        device = get_device(session, serial)

        if device is not None:
            assignment = device.as_dict()
        else:
            defaults = get_default_assignment(session)
            if defaults is None:
                return error_response(f'{serial} not found and no defaults are set', 'device_not_found', code=404)
            assignment = {'serial': serial, **defaults}

        create_provisioning_session(
            session,
            serial=serial,
            mac=mac,
            ip=request.remote_addr,
            image=assignment['image'],
            config_file=assignment['config_file'],
        )
        session.commit()

        return success_response(f'{serial} assigned', payload=assignment)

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
        # device doesn't report its own (the base script doesn't yet).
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
        session.commit()

        return success_response(f'{serial} provisioning recorded')

    return bp
