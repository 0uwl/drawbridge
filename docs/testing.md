# Testing

Tests live in `tests/` and use pytest. Each test gets a fresh app with a
temporary SQLite file (`tmp_path`), so nothing outside the test touches the
real database. No DHCP server, device or container is needed.

```bash
pytest -v
pytest tests/test_lease_api.py   # one file
pytest --tb=short
```

What's covered, roughly by file:

- `test_golden_path.py`: register a device, then fetch `/ztp.py` and run
  the served script against the app (urllib is routed into the Flask test
  client). Checks the provisioning log and the script's log lines end to
  end. Also checks that an unknown serial with no defaults changes nothing.
- `test_ztp_api.py`: `/ztp.py` fills in the URL and syslog port, refuses an
  unsafe `Host` header, and serves valid Python.
- `test_ztp_base.py`: the script's own logic with `urlopen` and IOS XE's
  `cli` module mocked: HTTP URLs, the C9200CX `copy` path, adding and
  removing the syslog host.
- `test_lease_api.py`: provision-request (registered, defaults, 404,
  repeat calls) and provision-complete.
- `test_session_timeout.py`: stale sessions end and are logged, every kind
  of device contact refreshes `last_seen_at`, the timeout setting.
- `test_syslog_receiver.py`: parsing, serial tagging by IP, and a real UDP
  datagram through the gevent server.
- `test_device_logs_api.py`, `test_devices_api.py`, `test_files_api.py`,
  `test_settings_api.py`: the operator and device routes, including
  defaults and the PUT-without-Content-Type case IOS XE's `copy` produces.
- `test_auth*.py`, `test_rate_limiting.py`: login, claim, resets, roles,
  rate limits.
- `test_db.py`, `test_queries.py`, `test_models.py`: schema creation, admin
  bootstrap, the legacy-column migration, retention purging.

`tests/browser-integration/` is a separate, opt-in check that drives the
UI in headless Chromium against a running `dev.sh` session (not part of
`pytest`); see its README.

Things the suite can't check, which need a real device: what IOS XE's
`copy` does on a non-2xx response, and whether the `show version` field
names match every platform.
