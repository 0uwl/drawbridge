"""Built-in syslog receiver. The ZTP script points the device's syslog at
Drawbridge while it provisions (see scripts/ztp_script.py), and each message
is stored as a DeviceLogEntry, tagged with the serial of the provisioning
session whose IP it came from. Install/reboot messages also update that
session's state (see device_events.py).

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


def parse_message(data: bytes) -> str | None:
    message = data.decode('utf-8', errors='replace').strip()
    message = _PRI_PREFIX.sub('', message).strip()
    if not message:
        return None
    return message[:MAX_MESSAGE_LENGTH]


def record_message(session_factory, ip: str, data: bytes) -> None:
    from drawbridge.device_events import detect_state
    from drawbridge.queries import add_device_log_entry, find_active_session_by_ip, touch_session

    message = parse_message(data)
    if message is None:
        return

    session = session_factory()
    try:
        active = find_active_session_by_ip(session, ip)
        touch_session(active)
        state = detect_state(message)
        if active is not None and state is not None:
            active.state = state
        add_device_log_entry(
            session, serial=active.serial if active else None, source='syslog', message=message,
        )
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
