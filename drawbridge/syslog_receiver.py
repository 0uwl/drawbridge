"""Built-in syslog receiver. The ZTP script points the device's syslog at
Drawbridge while it provisions (see scripts/ztp_script.py), and each message
is stored as a DeviceLogEntry, tagged with the serial the device puts in
front of each message (`logging origin-id string <serial>`, set by the
script). Install/reboot messages also update that serial's provisioning
session state (see device_events.py).

Runs inside the single Gunicorn worker as a gevent UDP server, started from
the post_worker_init hook in gunicorn.conf.py, so it shares the app's
SQLite engine and needs no extra process or container.
"""
import logging
import re

from gevent.server import DatagramServer

logger = logging.getLogger('gunicorn.error')

# Longest message stored; anything longer is cut off.
MAX_MESSAGE_LENGTH = 4096

# RFC 3164/5424 messages start with "<PRI>"; it carries nothing the Device
# Logs view needs.
_PRI_PREFIX = re.compile(r'^<\d{1,3}>')

# With `logging origin-id string <serial>` IOS XE puts the serial in front of
# the timestamp, after the sequence number when sequence numbers are on:
# "45: FJC2517X0AB: *Dec 18 10:00:00.123: %SYS-5-CONFIG_I: ...".
# ponytail: layout not yet confirmed on a real switch; tighten once it is.
_ORIGIN_ID = re.compile(r'^(?:\d+:\s*)?([A-Z][A-Z0-9]+):\s')


def parse_message(data: bytes) -> str | None:
    message = data.decode('utf-8', errors='replace').strip()
    message = _PRI_PREFIX.sub('', message).strip()
    if not message:
        return None
    return message[:MAX_MESSAGE_LENGTH]


def parse_origin_id(message: str) -> str | None:
    match = _ORIGIN_ID.match(message)
    return match.group(1) if match else None


def record_message(session_factory, ip: str, data: bytes) -> None:
    from drawbridge.device_events import detect_state
    from drawbridge.queries import add_device_log_entry, get_provisioning_session, touch_session

    message = parse_message(data)
    if message is None:
        return

    # Not matched by source IP: a DHCP address can move to another device
    # while a stale session still holds it. A line without an origin-id is
    # stored untagged and touches no session.
    serial = parse_origin_id(message)
    session = session_factory()
    try:
        active = get_provisioning_session(session, serial) if serial else None
        touch_session(active)
        state = detect_state(message)
        if active is not None and state is not None:
            active.state = state
        add_device_log_entry(session, serial=serial, source='syslog', message=message)
        session.commit()
    except Exception:
        session.rollback()
        logger.exception('syslog receiver: failed to record message from %s', ip)
    finally:
        session.close()


class SyslogServer(DatagramServer):
    def __init__(self, listener, session_factory):
        super().__init__(listener)
        self.session_factory = session_factory

    def handle(self, data, address):
        record_message(self.session_factory, address[0], data)


def start(app, host: str = '0.0.0.0', port: int = 10514) -> SyslogServer:
    server = SyslogServer((host, port), app.extensions['db_session_factory'])
    server.start()
    logger.info('syslog receiver listening on udp/%s', server.address[1])
    return server
