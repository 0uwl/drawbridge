#!/usr/bin/env python
"""Base ZTP script served to IOS XE devices by Drawbridge.

Drawbridge serves this file at GET /ztp.py with DRAWBRIDGE_URL and
SYSLOG_PORT filled in from the URL the device used to fetch it, so DHCP
Option 67 is the only place the Drawbridge address has to be configured.

Alpha stub only: exercises the fetch/callback contract end-to-end so it can
be verified without real hardware. It does not download images or push
configuration yet.
"""

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

# Filled in by Drawbridge when it serves this script (see
# drawbridge/api/ztp.py). The fallbacks only apply when the file is run
# as-is, e.g. from the test suite or a laptop.
DRAWBRIDGE_URL = '{{DRAWBRIDGE_URL}}'
SYSLOG_PORT = '{{SYSLOG_PORT}}'

if DRAWBRIDGE_URL.startswith('{{'):
    DRAWBRIDGE_URL = os.environ.get('ZTP_TEST_URL', 'http://127.0.0.1:8080')
if SYSLOG_PORT.startswith('{{'):
    SYSLOG_PORT = '514'

DRAWBRIDGE_URL = DRAWBRIDGE_URL.rstrip('/')
DRAWBRIDGE_HOST = urllib.parse.urlsplit(DRAWBRIDGE_URL).hostname

# Remove the `logging host` line again once provisioning is finished, so
# the device doesn't keep sending syslog to Drawbridge after it's deployed.
REMOVE_SYSLOG_HOST_WHEN_DONE = True

C9200CX_PLATFORM = 'C9200CX'

STATUS_FILENAME = 'status.json'

PROVISION_REQUEST_FILENAME = 'provision-request.json'
PROVISION_REQUEST_FLASH_PATH = 'flash:' + PROVISION_REQUEST_FILENAME
PROVISION_REQUEST_LOCAL_PATH = '/bootflash/' + PROVISION_REQUEST_FILENAME


def _import_cli():
    """Returns IOS XE's `cli` module, or None outside Guestshell."""
    try:
        import cli
    except ImportError:
        return None
    return cli


def get_serial():
    """Serial lookup via 'show version'. Returns None on IOS XE if the field
    isn't found, and a local-testing fallback string outside Guestshell."""
    cli = _import_cli()
    if cli is None:
        return os.environ.get('ZTP_TEST_SERIAL', 'TEST-SERIAL-0001')

    output = cli.execute('show version')
    match = re.search(r'[Ss]erial [Nn]umber\s*:\s*(\S+)', output)
    if match:
        return match.group(1)
    return None


def get_platform():
    """Platform/PID lookup via 'show version'. Returns None on IOS XE if the
    field isn't found, and a local-testing fallback string outside
    Guestshell. Field name unverified against real hardware output."""
    cli = _import_cli()
    if cli is None:
        return os.environ.get('ZTP_TEST_PLATFORM', 'TEST-PLATFORM')

    output = cli.execute('show version')
    match = re.search(r'[Mm]odel [Nn]umber\s*:\s*(\S+)', output)
    if match:
        return match.group(1)
    return None


def configure_syslog(enable):
    """Points the device's syslog at Drawbridge (or removes that again), so
    its logs show up live in the Device Logs view. No-op outside
    Guestshell."""
    cli = _import_cli()
    if cli is None or not DRAWBRIDGE_HOST:
        return

    line = 'logging host {0} transport udp port {1}'.format(DRAWBRIDGE_HOST, SYSLOG_PORT)
    if enable:
        cli.configure([line, 'logging trap informational'])
    else:
        cli.configure(['no ' + line])


def request_provisioning(serial, platform):
    """Asks Drawbridge what this device should get. GET with query-string
    params rather than a JSON body: IOS XE's 'copy' primitive (the only
    network I/O available on C9200CX) can't attach a request body. Returns
    the parsed response dict, or None if Drawbridge has nothing for this
    device or can't be reached.
    """
    url = '{0}/api/v1/provision-request?serial={1}'.format(
        DRAWBRIDGE_URL, urllib.parse.quote(serial))

    cli = _import_cli()
    if cli is not None and platform == C9200CX_PLATFORM:
        # C9200CX's Guestshell has no usable network stack of its own, so
        # fetch via IOS XE's own 'copy' command instead.
        cli.execute('copy {0} {1}'.format(url, PROVISION_REQUEST_FLASH_PATH))
        # copy's behavior on a non-2xx response (e.g. a 404) is unverified
        # without real hardware: a missing/unreadable file means "nothing
        # to do".
        try:
            with open(PROVISION_REQUEST_LOCAL_PATH) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            return json.load(response)
    except urllib.error.URLError:
        return None  # 404 (no assignment) or unreachable


def build_status_payload(serial):
    return {
        'serial': serial,
        'event': 'provision_complete',
        'image': None,
        'config_file': None,
        'detail': 'ztp-base.py stub, contract test only, no provisioning performed',
    }


def _put_json(url, payload, platform, filename):
    """Shared PUT-JSON transport for report_status/log_to_server. On
    C9200CX the payload is written to flash and sent with IOS XE's own
    'copy' command, which issues a PUT to an HTTP destination. Everywhere
    else it's a direct HTTP request.
    """
    cli = _import_cli()
    if cli is not None and platform == C9200CX_PLATFORM:
        with open('/bootflash/' + filename, 'w') as f:
            json.dump(payload, f)
        cli.execute('copy flash:{0} {1}'.format(filename, url))
        return

    body = json.dumps(payload).encode('utf-8')
    request = urllib.request.Request(url, data=body, method='PUT', headers={'Content-Type': 'application/json'})
    urllib.request.urlopen(request, timeout=10)


def report_status(payload, platform):
    """Reports completion to Drawbridge."""
    _put_json(DRAWBRIDGE_URL + '/api/v1/provision-complete', payload, platform, STATUS_FILENAME)


def log_to_server(serial, message, platform):
    """Sends one log line to Drawbridge's device-log feed (see
    docs/logging.md). Best-effort: a failure here never stops provisioning."""
    try:
        _put_json(DRAWBRIDGE_URL + '/api/v1/device-logs', {'serial': serial, 'message': message},
                  platform, 'devicelog.json')
    except Exception:
        pass


def main():
    serial = get_serial()
    if serial is None:
        return

    platform = get_platform()
    configure_syslog(True)
    log_to_server(serial, 'provisioning started', platform)

    try:
        decision = request_provisioning(serial, platform)
        approved = decision is not None and decision.get('success')
        log_to_server(serial, 'provision-request: ' + ('assigned' if approved else 'nothing assigned/unreachable'),
                      platform)
        if not approved:
            return  # nothing to do for this device, exit cleanly

        payload = build_status_payload(serial)
        report_status(payload, platform)
        log_to_server(serial, 'provisioning complete', platform)
    finally:
        if REMOVE_SYSLOG_HOST_WHEN_DONE:
            configure_syslog(False)


if __name__ == '__main__':
    main()
