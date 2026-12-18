"""The built-in UDP syslog receiver (drawbridge/syslog_receiver.py)."""
import socket

import gevent
import pytest

from drawbridge import syslog_receiver
from drawbridge.db import get_session
from drawbridge.models import DeviceLogEntry, ProvisioningSession


def test_parse_message_strips_priority_and_whitespace():
    assert syslog_receiver.parse_message(b'<189>12: %SYS-5-CONFIG_I: Configured\n') == '12: %SYS-5-CONFIG_I: Configured'


def test_parse_message_ignores_empty_datagrams():
    assert syslog_receiver.parse_message(b'<13>  \n') is None


def test_parse_message_truncates_long_messages():
    message = syslog_receiver.parse_message(b'x' * 10_000)
    assert len(message) == syslog_receiver.MAX_MESSAGE_LENGTH


@pytest.mark.parametrize('message, serial', [
    # Captured from a real switch.
    ('FJC283114LN: *Dec 18 2026 07:33:42 CET: %SYS-6-LOGGINGHOST_STARTSTOP: '
     'Logging to host 192.168.1.5 port 0 CLI Request Triggered', 'FJC283114LN'),
    ('45: FJC2517X0AB: *Dec 18 10:00:00.123: %SYS-5-CONFIG_I: Configured', 'FJC2517X0AB'),
    ('FJC2517X0AB: Dec 18 10:00:00: %SYS-5-CONFIG_I: Configured', 'FJC2517X0AB'),
    ('45: *Dec 18 10:00:00.123: %SYS-5-CONFIG_I: Configured', None),
    ('45: Dec 18 10:00:00.123: %SYS-5-CONFIG_I: Configured', None),
    ('%LINK-3-UPDOWN: Interface Gi1/0/1', None),
])
def test_parse_origin_id(message, serial):
    assert syslog_receiver.parse_origin_id(message) == serial


def test_record_message_tags_serial_from_origin_id(app):
    with app.app_context():
        session = get_session()
        session.add(ProvisioningSession(serial='SN1', ip='192.168.100.15', state='lease_approved'))
        session.commit()

        syslog_receiver.record_message(
            app.extensions['db_session_factory'], '192.168.100.15', b'<189>12: SN1: %LINK-3-UPDOWN: Interface Gi1/0/1',
        )

        rows = session.query(DeviceLogEntry).all()
    assert len(rows) == 1
    assert rows[0].serial == 'SN1'
    assert rows[0].source == 'syslog'
    assert rows[0].message == '12: SN1: %LINK-3-UPDOWN: Interface Gi1/0/1'


def test_record_message_ignores_a_stale_session_on_the_same_ip(app):
    """Device B got the DHCP address a stale session for A still holds:
    B's lines must not keep A alive or change A's state."""
    with app.app_context():
        session = get_session()
        ps = ProvisioningSession(serial='FOC0001A', ip='10.0.0.50', state='lease_approved')
        session.add(ps)
        session.commit()
        last_seen = ps.last_seen_at

    syslog_receiver.record_message(
        app.extensions['db_session_factory'], '10.0.0.50',
        b'<187>3: FOC0002B: %INSTALL-3-OPERATION_ERROR_MESSAGE: failed',
    )

    with app.app_context():
        session = get_session()
        a = session.get(ProvisioningSession, 'FOC0001A')
        assert a.state == 'lease_approved'
        assert a.last_seen_at == last_seen
        assert [r.serial for r in session.query(DeviceLogEntry).all()] == ['FOC0002B']


def test_record_message_leaves_serial_empty_without_origin_id(app):
    with app.app_context():
        session = get_session()
        session.add(ProvisioningSession(serial='SN1', ip='10.0.0.99', state='lease_approved'))
        session.commit()
        syslog_receiver.record_message(app.extensions['db_session_factory'], '10.0.0.99', b'hello')
        rows = get_session().query(DeviceLogEntry).all()
    assert len(rows) == 1
    assert rows[0].serial is None


def test_record_message_updates_session_state(app):
    with app.app_context():
        session = get_session()
        session.add(ProvisioningSession(serial='SN1', ip='192.168.100.15', state='lease_approved'))
        session.commit()

    syslog_receiver.record_message(
        app.extensions['db_session_factory'], '192.168.100.15',
        b'<189>7: SN1: %INSTALL-5-INSTALL_COMPLETED_INFO: Completed install activate',
    )

    with app.app_context():
        assert get_session().get(ProvisioningSession, 'SN1').state == 'rebooting'


def test_server_stores_datagrams_sent_over_udp(app):
    server = syslog_receiver.start(app, host='127.0.0.1', port=0)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(b'<14>test message', ('127.0.0.1', server.address[1]))

        with app.app_context():
            session = get_session()
            for _ in range(200):
                gevent.sleep(0.01)
                session.expire_all()
                rows = session.query(DeviceLogEntry).all()
                if rows:
                    break
        assert [r.message for r in rows] == ['test message']
    finally:
        server.stop()
