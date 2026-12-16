"""GET /ztp.py: the templated script DHCP Option 67 points devices at."""


def test_ztp_script_is_served_unauthenticated_with_url_filled_in(client):
    response = client.get('/ztp.py', base_url='http://10.0.0.5:8080')

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "DRAWBRIDGE_URL = 'http://10.0.0.5:8080'" in body
    assert "SYSLOG_PORT = '514'" in body
    assert '{{' not in body.split('if DRAWBRIDGE_URL.startswith')[0]


def test_ztp_script_uses_configured_syslog_port(app, client):
    app.config['SYSLOG_PORT'] = '1514'
    body = client.get('/ztp.py', base_url='http://drawbridge.lan').get_data(as_text=True)

    assert "DRAWBRIDGE_URL = 'http://drawbridge.lan'" in body
    assert "SYSLOG_PORT = '1514'" in body


def test_ztp_script_refuses_unsafe_host_header(client):
    response = client.get('/ztp.py', headers={'Host': "evil'host"})

    assert response.status_code == 400


def test_served_script_is_valid_python(client):
    body = client.get('/ztp.py', base_url='http://10.0.0.5:8080').get_data(as_text=True)
    compile(body, 'ztp.py', 'exec')
