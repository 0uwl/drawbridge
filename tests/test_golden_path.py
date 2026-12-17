"""End-to-end golden-path integration test per alpha.md step 8's manual
verification pass: register a device, simulate its ZTP phone-home and
completion report, confirm the log records it, then remove the device.
Each individual step already has focused coverage elsewhere (test_lease_api.py,
test_devices_api.py, test_settings_api.py) — this test instead asserts the
full chain behaves consistently when run in sequence, the way an operator
and a real device would actually exercise it.
"""
from drawbridge.db import get_session
from drawbridge.models import Device, ProvisioningSession

BASE = '/api/v1'
SERIAL = 'FJC2517X0AB'


def test_golden_path_register_provision_log_remove(app, logged_in_admin_client, client):
    # 1. Operator registers the device
    response = logged_in_admin_client.post(f'{BASE}/devices/', json={'serial': SERIAL, 'description': 'test switch'})
    assert response.status_code == 200

    response = logged_in_admin_client.get(f'{BASE}/devices/')
    assert response.status_code == 200
    assert SERIAL in {d['serial'] for d in response.get_json()['payload']}

    # 2. Device phones home (unauthenticated) — approved, session created
    response = client.get(
        f'{BASE}/provision-request',
        query_string={'serial': SERIAL, 'mac': 'aa:bb:cc:dd:ee:ff', 'version': '17.9.1'},
    )
    assert response.status_code == 200
    with app.app_context():
        assert get_session().get(ProvisioningSession, SERIAL) is not None

    # 3. Device reports completion (unauthenticated)
    response = client.put(
        f'{BASE}/provision-complete',
        json={'serial': SERIAL, 'event': 'provision_complete', 'image': 'cat9k.bin', 'config_file': 'base.cfg'},
    )
    assert response.status_code == 200
    with app.app_context():
        assert get_session().get(ProvisioningSession, SERIAL) is None
        # Device allowlist row is untouched by provisioning completion
        assert get_session().get(Device, SERIAL) is not None

    # 4. Operator sees the completed run in the log
    response = logged_in_admin_client.get(f'{BASE}/log')
    assert response.status_code == 200
    entries = response.get_json()['payload']
    assert any(e['serial'] == SERIAL and e['event'] == 'provision_complete' for e in entries)

    # 5. Operator removes the device
    response = logged_in_admin_client.delete(f'{BASE}/devices/{SERIAL}')
    assert response.status_code == 200
    with app.app_context():
        assert get_session().get(Device, SERIAL) is None


def _run_served_script(client, monkeypatch, serial):
    """Fetches /ztp.py the way a device would and runs it, with urllib
    routed into the Flask test client instead of the network."""
    import io
    import logging
    import sys
    import types
    import urllib.error
    import urllib.request
    from urllib.parse import urlsplit

    source = client.get('/ztp.py', base_url='http://drawbridge.test:8080').get_data(as_text=True)

    def fake_urlopen(target, timeout=None, **kwargs):
        if isinstance(target, urllib.request.Request):
            url, method, body = target.full_url, target.get_method(), target.data
        else:
            url, method, body = target, 'GET', None
        parts = urlsplit(url)
        assert f'{parts.scheme}://{parts.netloc}' == 'http://drawbridge.test:8080'
        path = parts.path + (f'?{parts.query}' if parts.query else '')
        response = client.open(path, method=method, data=body)
        if response.status_code >= 400:
            raise urllib.error.HTTPError(url, response.status_code, 'error', {}, io.BytesIO(response.data))
        return io.BytesIO(response.data)

    monkeypatch.setattr(urllib.request, 'urlopen', fake_urlopen)
    # Stand-ins for what Guestshell provides: the cli module and /bootflash
    show_version = f'System serial number : {serial}\nModel Number : C9300-24T\nVersion 17.9.1\n'
    commands = []
    cli = types.ModuleType('cli')
    cli.IOSPCLIError = type('IOSPCLIError', (Exception,), {})
    cli.cli = lambda command: show_version if command == 'show version' else ''
    cli.execute = cli.configurep = commands.append
    monkeypatch.setitem(sys.modules, 'cli', cli)
    monkeypatch.setattr(logging, 'FileHandler', lambda *a, **k: logging.NullHandler())
    module = types.ModuleType('served_ztp')
    exec(compile(source, 'ztp.py', 'exec'), module.__dict__)
    module.main()
    return commands


def test_golden_path_with_the_served_script(app, logged_in_admin_client, client, monkeypatch):
    from drawbridge.models import DeviceLogEntry, ProvisioningLog, ZTPFile

    with app.app_context():
        session = get_session()
        session.add(ZTPFile(file_type='image', filename='cat9k.bin', size_bytes=1, sha256='a' * 64, version='17.12.1'))
        session.commit()
    response = logged_in_admin_client.post(
        f'{BASE}/devices/', json={'serial': SERIAL, 'version': '17.12.1', 'config_file': 'base.cfg'})
    assert response.status_code == 200

    commands = _run_served_script(client, monkeypatch, SERIAL)

    assert 'copy http://drawbridge.test:8080/files/images/cat9k.bin flash:' in commands
    assert not any(c.startswith('install ') for c in commands if isinstance(c, str))
    assert 'copy flash:base.cfg running-config' in commands

    with app.app_context():
        session = get_session()
        assert session.get(ProvisioningSession, SERIAL) is None
        logs = session.query(ProvisioningLog).filter_by(serial=SERIAL).all()
        assert [(entry.event, entry.image, entry.config_file) for entry in logs] == [
            ('provision_complete', 'cat9k.bin', 'base.cfg'),
        ]
        assert logs[0].detail == 'ztp_script.py finished; image cat9k.bin downloaded but not installed'
        messages = [entry.message for entry in session.query(DeviceLogEntry).filter_by(serial=SERIAL)]
        assert messages[0] == 'Provisioning started. Requesting permission from Drawbridge'
        assert 'State changed to updating_software' not in messages
        assert 'Image cat9k.bin downloaded but not installed: installing is disabled for now' in messages
        assert messages[-1] == 'Provisioning complete'


def test_served_script_for_unknown_serial_without_defaults_does_nothing(app, client, monkeypatch):
    from drawbridge.models import DeviceLogEntry, ProvisioningLog

    _run_served_script(client, monkeypatch, 'UNKNOWN0001')

    with app.app_context():
        session = get_session()
        assert session.query(ProvisioningLog).count() == 0
        messages = [entry.message for entry in session.query(DeviceLogEntry)]
        assert messages[-1] == 'Provision request: denied/unreachable'
