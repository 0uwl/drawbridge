import logging

from flask import Blueprint, request
from flask_login import login_required

from drawbridge.db import get_session
from drawbridge.queries import add_device_log_entry, get_provisioning_session, list_device_logs, touch_session
from drawbridge.utils import error_response, success_response


def create_blueprint():
    bp = Blueprint('device_logs', __name__)

    @bp.get('/device-logs')
    @login_required
    def get_device_logs():
        session = get_session()
        serial = request.args.get('serial')
        entries = list_device_logs(session, serial=serial)
        return success_response('Returned device logs', payload=[e.as_dict() for e in entries], level=logging.DEBUG)

    @bp.route('/device-logs', methods=['PUT', 'POST'])
    def post_device_log():
        """Called by the ZTP script's log_to_server() (see scripts/ztp-base.py).
        Accepts PUT because IOS XE's `copy` to an HTTP URL can only send a
        PUT. Unauthenticated, and any serial is accepted: the script logs
        before it has asked for an assignment, and unregistered devices may
        get the defaults. source is always stamped 'script' here; 'syslog'
        rows come from drawbridge/syslog_receiver.py."""
        # force=True: IOS XE `copy` sends PUT without Content-Type: application/json
        data = request.get_json(force=True, silent=True) or {}
        serial = data.get('serial')
        message = data.get('message')
        if not serial or not message:
            return error_response('Request body is missing required parameter serial/message', 'missing_parameter', code=422)

        session = get_session()
        touch_session(get_provisioning_session(session, serial))
        add_device_log_entry(session, serial=serial, source='script', message=message)
        session.commit()
        return success_response(f'{serial} log recorded')

    return bp
