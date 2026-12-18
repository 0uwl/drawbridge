"""Sessions end as timed out when their device stops contacting Drawbridge
(queries.expire_stale_sessions, session_reaper.py)."""
import io
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from drawbridge import session_reaper, syslog_receiver
from drawbridge.db import get_session
from drawbridge.models import Device, ProvisioningLog, ProvisioningSession
from drawbridge.queries import expire_stale_sessions, set_setting

BASE = '/api/v1'


def _ago(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec='microseconds')


def _add_session(app, serial='FJC0001', ip='10.0.0.5', last_seen_minutes_ago=0):
    with app.app_context():
        session = get_session()
        session.add(Device(serial=serial))
        session.add(ProvisioningSession(
            serial=serial, ip=ip, image='cat9k.bin', state='lease_approved',
            approved_at=_ago(last_seen_minutes_ago), last_seen_at=_ago(last_seen_minutes_ago),
        ))
        session.commit()


def _last_seen(app, serial='FJC0001'):
    with app.app_context():
        return get_session().get(ProvisioningSession, serial).last_seen_at


def test_default_timeout_is_60_minutes(app):
    with app.app_context():
        from drawbridge.queries import get_session_timeout_minutes
        assert get_session_timeout_minutes(get_session()) == 60


def test_stale_session_is_ended_and_logged_device_kept(app):
    _add_session(app, last_seen_minutes_ago=61)
    with app.app_context():
        session = get_session()
        assert expire_stale_sessions(session) == ['FJC0001']
        session.commit()

        assert session.get(ProvisioningSession, 'FJC0001') is None
        assert session.get(Device, 'FJC0001') is not None
        entry = session.query(ProvisioningLog).one()
        assert entry.event == 'provision_timed_out'
        assert entry.image == 'cat9k.bin'
        assert entry.detail == 'no contact from the device for 60 minutes'


def test_recent_session_is_kept(app):
    _add_session(app, last_seen_minutes_ago=59)
    with app.app_context():
        assert expire_stale_sessions(get_session()) == []


def test_timeout_zero_never_expires(app):
    _add_session(app, last_seen_minutes_ago=10_000)
    with app.app_context():
        session = get_session()
        set_setting(session, 'session_timeout_minutes', '0')
        session.commit()
        assert expire_stale_sessions(session) == []


def test_session_without_last_seen_falls_back_to_approved_at(app):
    with app.app_context():
        session = get_session()
        # Raw SQL: through the ORM, None would be replaced by the column default.
        session.execute(
            text("INSERT INTO provisioning_sessions (serial, state, approved_at, last_seen_at) "
                 "VALUES ('OLD', 'lease_approved', :approved, NULL)"),
            {'approved': _ago(120)},
        )
        session.commit()
        assert expire_stale_sessions(session) == ['OLD']


def test_listing_sessions_expires_stale_ones(app, logged_in_client):
    _add_session(app, last_seen_minutes_ago=61)
    response = logged_in_client.get(f'{BASE}/devices/sessions')
    assert response.get_json()['payload'] == []


def test_reaper_run_once_commits(app):
    _add_session(app, last_seen_minutes_ago=61)
    assert session_reaper.run_once(app.extensions['db_session_factory']) == ['FJC0001']
    with app.app_context():
        assert get_session().get(ProvisioningSession, 'FJC0001') is None


def test_repeat_provision_request_refreshes_last_seen(app, client):
    _add_session(app, last_seen_minutes_ago=30)
    before = _last_seen(app)
    client.get(f'{BASE}/provision-request', query_string={'serial': 'FJC0001', 'version': '17.09.01'})
    assert _last_seen(app) > before


def test_device_log_refreshes_last_seen(app, client):
    _add_session(app, last_seen_minutes_ago=30)
    before = _last_seen(app)
    client.put(f'{BASE}/device-logs', json={'serial': 'FJC0001', 'message': 'still here'})
    assert _last_seen(app) > before


def test_file_download_refreshes_last_seen_by_ip(app, client, logged_in_client):
    logged_in_client.post('/files/images', data={'file': (io.BytesIO(b'img'), 'cat9k.17.09.01.bin')},
                          content_type='multipart/form-data')
    _add_session(app, ip='10.0.0.5', last_seen_minutes_ago=30)
    before = _last_seen(app)
    response = client.get('/files/images/cat9k.17.09.01.bin', environ_overrides={'REMOTE_ADDR': '10.0.0.5'})
    assert response.status_code == 200
    assert _last_seen(app) > before


def test_syslog_message_refreshes_last_seen_by_origin_id(app):
    _add_session(app, ip='10.0.0.5', last_seen_minutes_ago=30)
    before = _last_seen(app)
    syslog_receiver.record_message(app.extensions['db_session_factory'], '10.0.0.5', b'<14>9: FJC0001: reloading')
    assert _last_seen(app) > before


def test_get_and_put_session_timeout_setting(logged_in_admin_client, logged_in_client):
    assert logged_in_client.get(f'{BASE}/settings/session-timeout').get_json()['payload'] == {'session_timeout_minutes': 60}
    assert logged_in_client.put(f'{BASE}/settings/session-timeout', json={'session_timeout_minutes': 5}).status_code == 403


def test_admin_can_change_session_timeout(logged_in_admin_client):
    response = logged_in_admin_client.put(f'{BASE}/settings/session-timeout', json={'session_timeout_minutes': 90})
    assert response.status_code == 200
    assert logged_in_admin_client.get(f'{BASE}/settings/session-timeout').get_json()['payload'] == {'session_timeout_minutes': 90}


def test_session_timeout_rejects_bad_values(logged_in_admin_client):
    for value in (-1, '30', 1.5, True, None):
        response = logged_in_admin_client.put(f'{BASE}/settings/session-timeout', json={'session_timeout_minutes': value})
        assert response.status_code == 422, value


def test_timed_out_detail_uses_singular_for_one_minute(app):
    _add_session(app, last_seen_minutes_ago=2)
    with app.app_context():
        session = get_session()
        set_setting(session, 'session_timeout_minutes', '1')
        expire_stale_sessions(session)
        session.commit()
        assert session.query(ProvisioningLog).one().detail == 'no contact from the device for 1 minute'
