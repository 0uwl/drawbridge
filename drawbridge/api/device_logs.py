import logging

from flask import Blueprint, request
from flask_login import login_required

from drawbridge.db import get_session
from drawbridge.device_events import detect_state
from drawbridge.models import PROVISIONING_STATES
from drawbridge.queries import add_device_log_entry, get_provisioning_session, list_device_logs, touch_session
from drawbridge.utils import error_response, success_response

# Newest rows a first fetch (no after_id) returns. A polled fetch with
# after_id isn't capped: that would leave a gap between what the client
# has and the rows it gets. frontend/src/stores/deviceLogs.ts keeps the
# same number of rows.
DEVICE_LOG_LIMIT = 500


def create_blueprint():
    bp = Blueprint('device_logs', __name__)

    @bp.get('/device-logs')
    @login_required
    def get_device_logs():
        session = get_session()
        serial = request.args.get('serial')
        after_id = request.args.get('after_id', type=int)
        limit = None if after_id is not None else DEVICE_LOG_LIMIT
        entries = list_device_logs(session, serial=serial, after_id=after_id, limit=limit)
        return success_response('Returned device logs', payload=[e.as_dict() for e in entries], level=logging.DEBUG)

    @bp.route('/device-logs', methods=['PUT', 'POST'])
    def post_device_log():
        """Called by the ZTP script's log_to_server() and report_new_state()
        (see scripts/ztp_script.py). Accepts PUT because IOS XE's `copy` to
        an HTTP URL can only send a PUT. Unauthenticated, and any serial is
        accepted: the script logs before it has asked for an assignment, and
        unregistered devices may get the defaults. source is always stamped
        'script' here; 'syslog' rows come from drawbridge/syslog_receiver.py.

        An explicit `state` (one of PROVISIONING_STATES) is applied to the
        active session as is. Without one, the state is inferred from the
        message by device_events.detect_state()."""
        # force=True: IOS XE `copy` sends PUT without Content-Type: application/json
        data = request.get_json(force=True, silent=True) or {}
        serial = data.get('serial')
        message = data.get('message')
        explicit_state = data.get('state')
        if not message or not serial:
            return error_response('Request body is missing required parameter serial/message', 'missing_parameter', code=422)
        if explicit_state and explicit_state not in PROVISIONING_STATES:
            return error_response(f'{explicit_state} is not a valid state', 'invalid_state', code=422)

        session = get_session()
        active = get_provisioning_session(session, serial)
        touch_session(active)
        add_device_log_entry(session, serial=serial, source='script', message=message)

        state = explicit_state or detect_state(message)
        if state is not None and active is not None:
            active.state = state
        session.commit()
        return success_response(f'{serial} log recorded')

    return bp
