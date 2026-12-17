"""The built-in UDP syslog receiver (drawbridge/syslog_receiver.py)."""
import socket

import gevent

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


def test_record_message_tags_serial_by_source_ip(app):
    with app.app_context():
        session = get_session()
        session.add(ProvisioningSession(serial='SN1', ip='192.168.100.15', state='lease_approved'))
        session.commit()

        syslog_receiver.record_message(
            app.extensions['db_session_factory'], '192.168.100.15', b'<189>%LINK-3-UPDOWN: Interface Gi1/0/1',
        )

        rows = session.query(DeviceLogEntry).all()
    assert len(rows) == 1
    assert rows[0].serial == 'SN1'
    assert rows[0].source == 'syslog'
    assert rows[0].message == '%LINK-3-UPDOWN: Interface Gi1/0/1'


def test_record_message_leaves_serial_empty_without_a_session(app):
    with app.app_context():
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
        b'<189>%INSTALL-5-INSTALL_COMPLETED_INFO: Completed install activate',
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
