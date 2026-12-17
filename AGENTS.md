# Drawbridge

Web tool for provisioning Cisco IOS XE devices with Classic ZTP on a trusted
local network: Flask and SQLite backend, Vue frontend, one container.

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt  # setup
.venv/bin/pytest                           # all tests, over a minute
.venv/bin/pytest tests/test_lease_api.py   # one file
cd frontend && npm ci && npm run type-check
./dev.sh                                   # interactive dev session in a container
```

Don't `pip install` the `drawbridge` package itself; it has no build system.

## Where to look

| Working on | Source | Tests | Doc |
|---|---|---|---|
| Provisioning flow | `drawbridge/api/leases.py`, `drawbridge/queries.py` | `tests/test_lease_api.py`, `tests/test_golden_path.py` | `docs/architecture.md` |
| Script run on the device | `scripts/ztp_script.py`, `drawbridge/api/ztp.py` | `tests/test_ztp_base.py`, `tests/test_ztp_api.py` | `docs/architecture.md` |
| Device logs, syslog, session state | `drawbridge/syslog_receiver.py`, `drawbridge/device_events.py`, `drawbridge/api/device_logs.py` | `tests/test_syslog_receiver.py`, `tests/test_device_events.py`, `tests/test_device_logs_api.py` | `docs/logging.md` |
| Session timeout | `drawbridge/session_reaper.py`, `drawbridge/queries.py` | `tests/test_session_timeout.py` | `docs/architecture.md` |
| Images, configs, versions | `drawbridge/api/files.py`, `drawbridge/utils.py` | `tests/test_files_api.py` | `docs/api.md` |
| Device registry, active sessions | `drawbridge/api/devices.py` | `tests/test_devices_api.py` | `docs/api.md` |
| Login, passwords, rate limits | `drawbridge/auth.py`, `drawbridge/api/auth.py` | `tests/test_auth_api.py`, `tests/test_rate_limiting.py` | `docs/authentication.md` |
| Users, settings, provisioning log | `drawbridge/api/settings.py` | `tests/test_settings_api.py` | `docs/api.md` |
| Schema, startup, retention | `drawbridge/models.py`, `drawbridge/db.py`, `drawbridge/queries.py` | `tests/test_db.py`, `tests/test_queries.py` | `docs/database.md` |
| Frontend | `frontend/src/` | `tests/browser-integration/` | `docs/frontend.md` |
| Container, install, env vars | `Containerfile`, `quadlet/drawbridge.container`, `install.sh` | `tests/test_install.py` | `docs/deployment.md` |
| CI and releases | `.github/workflows/ci.yml` | | `README.md` |

Also: `docs/decisions.md` (why things are the way they are), `docs/dhcp.md`
(DHCP server examples), `docs/testing.md` (what each test file covers).

To find a topic, run `grep -nE '^##+ ' docs/*.md` and read only that section.

## Rules that are easy to break

- Run one gevent worker only. SQLite and the syslog port rely on it
  (`docs/database.md`, "Concurrency: one gevent worker").
- There's no migration framework. Add new columns on existing tables to
  `_NEW_COLUMNS` in `drawbridge/db.py` too (`docs/database.md`, "Schema evolution").
- Keep `<path:filename>` on the file routes; don't change it to `<string:...>`.
- Routes the device reports to must accept PUT without a `Content-Type`
  (`docs/decisions.md`, "C9200CX network stack isolation").
- In the frontend, only Pinia stores call the API (`docs/frontend.md`, "API access").
- Branch from `main` and open a PR. Pushing a `v*` tag publishes a release.

## Update the docs in the same change

- Environment variable: `docs/deployment.md`
- Route or response: `docs/api.md`
- Design choice: a section in `docs/decisions.md`
- New source area or doc: the table above
