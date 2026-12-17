import re
from pathlib import Path

from flask import Blueprint, Response, current_app, request

from drawbridge.utils import error_response

# Characters a scheme://host:port/ URL can contain. Anything else in the
# Host header is refused rather than written into a Python string literal.
_SAFE_URL = re.compile(r'^https?://[A-Za-z0-9.\-:\[\]]+/?$')


def create_blueprint():
    bp = Blueprint('ztp_script', __name__)

    @bp.get('/ztp.py')
    def ztp_script():
        """The script DHCP Option 67 points devices at. Served with the URL
        the device used to reach Drawbridge filled in, so the script calls
        back to the same place without any hand-edited constant.
        Unauthenticated: a device has no credentials at this point."""
        base_url = request.host_url
        if not _SAFE_URL.match(base_url):
            return error_response('Invalid Host header', 'invalid_host', code=400)

        script = Path(current_app.config['ZTP_SCRIPT_PATH']).read_text()
        script = script.replace('{{DRAWBRIDGE_URL}}', base_url.rstrip('/'))
        script = script.replace('{{SYSLOG_PORT}}', str(int(current_app.config['SYSLOG_PORT'])))
        return Response(script, mimetype='text/x-python')

    return bp
