import pytest

from drawbridge.db import get_session
from drawbridge.models import Device, DeviceLogEntry, ProvisioningSession
from drawbridge.queries import add_device_log_entry

BASE = '/api/v1'


@pytest.fixture()
def device(app):
    with app.app_context():
        session = get_session()
        d = Device(serial='FJC2517X0AB', mac='aa:bb:cc:dd:ee:ff', added_by='operator')
        session.add(d)
        session.commit()
    return d


@pytest.fixture()
def active_session(app, device):
    with app.app_context():
        session = get_session()
        ps = ProvisioningSession(serial=device.serial, ip='192.168.100.15', state='lease_approved')
        session.add(ps)
        session.commit()
    return ps


# GET /api/v1/device-logs

def test_get_device_logs_returns_401_when_not_logged_in(client):
    response = client.get(f'{BASE}/device-logs')
    assert response.status_code == 401


def test_get_device_logs_returns_200_for_operator(app, logged_in_client):
    with app.app_context():
        add_device_log_entry(get_session(), serial='FJC2517X0AB', source='script', message='hello')
        get_session().commit()

    response = logged_in_client.get(f'{BASE}/device-logs')
    assert response.status_code == 200
    serials = {e['serial'] for e in response.get_json()['payload']}
    assert 'FJC2517X0AB' in serials


def test_get_device_logs_filters_by_serial(app, logged_in_client):
    with app.app_context():
        session = get_session()
        add_device_log_entry(session, serial='SN1', source='script', message='a')
        add_device_log_entry(session, serial='SN2', source='script', message='b')
        session.commit()

    response = logged_in_client.get(f'{BASE}/device-logs', query_string={'serial': 'SN1'})
    assert response.status_code == 200
    payload = response.get_json()['payload']
    assert len(payload) == 1
    assert payload[0]['serial'] == 'SN1'


def test_get_device_logs_after_id_returns_only_newer_rows(app, logged_in_client):
    with app.app_context():
        session = get_session()
        first = add_device_log_entry(session, serial='SN1', source='script', message='a')
        session.commit()
        second = add_device_log_entry(session, serial='SN1', source='script', message='b')
        session.commit()
        first_id = first.id

    response = logged_in_client.get(f'{BASE}/device-logs', query_string={'after_id': first_id})
    payload = response.get_json()['payload']
    assert [e['id'] for e in payload] == [second.id]


def test_get_device_logs_first_fetch_returns_only_newest_rows(app, logged_in_client, monkeypatch):
    monkeypatch.setattr('drawbridge.api.device_logs.DEVICE_LOG_LIMIT', 2)
    with app.app_context():
        session = get_session()
        for message in 'abc':
            add_device_log_entry(session, serial='SN1', source='script', message=message)
            session.commit()

    payload = logged_in_client.get(f'{BASE}/device-logs').get_json()['payload']
    assert [e['message'] for e in payload] == ['c', 'b']


def test_get_device_logs_after_id_is_not_capped(app, logged_in_client, monkeypatch):
    monkeypatch.setattr('drawbridge.api.device_logs.DEVICE_LOG_LIMIT', 1)
    with app.app_context():
        session = get_session()
        first = add_device_log_entry(session, serial='SN1', source='script', message='a')
        session.commit()
        for message in 'bc':
            add_device_log_entry(session, serial='SN1', source='script', message=message)
            session.commit()
        first_id = first.id

    response = logged_in_client.get(f'{BASE}/device-logs', query_string={'after_id': first_id})
    assert [e['message'] for e in response.get_json()['payload']] == ['c', 'b']


# POST /api/v1/device-logs

def test_post_device_log_known_device_persists_row(client, app, device):
    response = client.post(f'{BASE}/device-logs', json={'serial': device.serial, 'message': 'provisioning started'})
    assert response.status_code == 200

    with app.app_context():
        from drawbridge.models import DeviceLogEntry
        rows = get_session().query(DeviceLogEntry).all()
    assert len(rows) == 1
    assert rows[0].serial == device.serial
    assert rows[0].source == 'script'
    assert rows[0].message == 'provisioning started'


def test_put_device_log_known_device_persists_row(client, app, device):
    # Regression: log_to_server() on C9200CX can only reach this route via
    # IOS XE's `copy` primitive, which issues a PUT, not a POST — the route
    # must accept both (see docs/decisions.md, "C9200CX network stack
    # isolation").
    response = client.put(f'{BASE}/device-logs', json={'serial': device.serial, 'message': 'provisioning started'})
    assert response.status_code == 200

    with app.app_context():
        from drawbridge.models import DeviceLogEntry
        rows = get_session().query(DeviceLogEntry).all()
    assert len(rows) == 1
    assert rows[0].serial == device.serial


def test_post_device_log_active_session_without_device_row_is_accepted(client, app, active_session):
    """A serial with an active ProvisioningSession but no allowlisted Device
    row can still log — mirrors leases.py's own gate shape rather than
    requiring both."""
    response = client.post(f'{BASE}/device-logs', json={'serial': active_session.serial, 'message': 'hi'})
    assert response.status_code == 200


def test_post_device_log_unknown_serial_is_accepted(client):
    response = client.post(f'{BASE}/device-logs', json={'serial': 'UNKNOWN-0001', 'message': 'hi'})
    assert response.status_code == 200


def test_put_device_log_is_accepted_like_ios_xe_copy_sends_it(client, app, device):
    """IOS XE's `copy flash:x http://...` sends a PUT with no Content-Type."""
    response = client.put(f'{BASE}/device-logs', data=b'{"serial": "%s", "message": "via copy"}' % device.serial.encode())
    assert response.status_code == 200
    with app.app_context():
        assert [e.message for e in get_session().query(DeviceLogEntry).all()] == ['via copy']


def test_post_device_log_missing_message_returns_422(client, device):
    response = client.post(f'{BASE}/device-logs', json={'serial': device.serial})
    assert response.status_code == 422
    assert response.get_json()['error'] == 'missing_parameter'


def test_post_device_log_missing_serial_returns_422(client):
    response = client.post(f'{BASE}/device-logs', json={'message': 'hi'})
    assert response.status_code == 422
    assert response.get_json()['error'] == 'missing_parameter'


def test_post_device_log_accepts_body_without_content_type(client, app, device):
    """force=True: IOS XE's `copy` sends PUT/POST without
    Content-Type: application/json (see leases.py's provision_complete)."""
    response = client.post(
        f'{BASE}/device-logs',
        data=b'{"serial": "%s", "message": "hi"}' % device.serial.encode(),
    )
    assert response.status_code == 200


def test_post_device_log_does_not_require_login(client, device):
    """Open route, no auth decorator — same posture as provision-request/
    provision-complete: gated by serial lookup, not caller identity."""
    response = client.post(f'{BASE}/device-logs', json={'serial': device.serial, 'message': 'hi'})
    assert response.status_code == 200


# POST /api/v1/device-logs — device_events state detection side effect

def test_post_device_log_trigger_message_updates_session_state(client, app, active_session):
    response = client.post(
        f'{BASE}/device-logs',
        json={'serial': active_session.serial, 'message': '%INSTALL-5-INSTALL_COMPLETED_INFO: Completed install activate'},
    )
    assert response.status_code == 200

    with app.app_context():
        from drawbridge.queries import get_provisioning_session
        ps = get_provisioning_session(get_session(), active_session.serial)
    assert ps.state == 'rebooting'


# POST /api/v1/device-logs — explicit `state` field (script-declared, bypasses detect_state)

def test_post_device_log_explicit_state_updates_session(client, app, active_session):
    response = client.post(
        f'{BASE}/device-logs',
        json={'serial': active_session.serial, 'message': 'fetching config from server', 'state': 'downloading'},
    )
    assert response.status_code == 200

    with app.app_context():
        from drawbridge.queries import get_provisioning_session
        ps = get_provisioning_session(get_session(), active_session.serial)
    assert ps.state == 'downloading'


def test_post_device_log_explicit_state_skips_pattern_matching(client, app, active_session):
    """A message that would otherwise trigger 'rebooting' via keyword match
    is ignored once an explicit state is given — detect_state() never runs."""
    response = client.post(
        f'{BASE}/device-logs',
        json={
            'serial': active_session.serial,
            'message': 'Completed install activate',
            'state': 'configuring',
        },
    )
    assert response.status_code == 200

    with app.app_context():
        from drawbridge.queries import get_provisioning_session
        ps = get_provisioning_session(get_session(), active_session.serial)
    assert ps.state == 'configuring'


def test_post_device_log_invalid_explicit_state_returns_422(client, device):
    response = client.post(
        f'{BASE}/device-logs',
        json={'serial': device.serial, 'message': 'hi', 'state': 'not_a_real_state'},
    )
    assert response.status_code == 422
    assert response.get_json()['error'] == 'invalid_state'
