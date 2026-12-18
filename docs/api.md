# Web API

`drawbridge/main.py` creates the Flask app (`create_app()`); Gunicorn runs
it in the container (see [deployment.md](deployment.md)). `/api/*` routes
are versioned under `/api/v1`. `/ztp.py` and `/files/*` aren't versioned,
because devices fetch them by URL.

## Device-facing routes (no login)

Devices have no credentials, so these are open. Drawbridge assumes a
trusted network.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/ztp.py` | The base ZTP script, with the Drawbridge URL (from the request) and syslog port filled in. Point DHCP Option 67 here |
| GET | `/api/v1/provision-request?serial=…&version=…&mac=…` | Asks what this device should get; see below |
| PUT, POST | `/api/v1/provision-request/facts` | Records what the device reports about itself on its active session. Body `{"serial", "model", "version"}`; only `serial` is required. `404 device_not_active` without a session |
| PUT, POST | `/api/v1/provision-complete` | Reports the outcome. Body `{"serial", "event", "image", "config_file", "detail"}`; only `serial` is required. Writes a `ProvisioningLog` row and deletes the session |
| PUT, POST | `/api/v1/device-logs` | One log line from the script. Body `{"serial", "message"}`, plus an optional `state` (one of `PROVISIONING_STATES`, otherwise `422 invalid_state`) to set on the session. Without it, the state is inferred from the message; see [logging.md](logging.md) |
| GET | `/files/images/<filename>` | Download an image |
| GET | `/files/configs/<filename>` | Download a config |
| GET | `/health` | Liveness check |

The `PUT` routes parse the body as JSON whatever the `Content-Type`,
because IOS XE's `copy flash:x http://…` sends a PUT without one.

### `/api/v1/provision-request`

A plain `GET` with query-string parameters, since IOS XE's `copy` can't
send a request body:

```
GET /api/v1/provision-request?serial=FJC2517X0AB&version=17.09.01&mac=aa:bb:cc:dd:ee:ff
```

`version` is what the device runs now. `mac` is optional and only recorded.

The assignment comes from the first of these that exists: the device
registered with that serial, the wildcard entry (serial `*`), the defaults
from Settings. Responses:

- `200` with `{"serial", "version", "image", "config_file", ...}`.
  `version` is the desired version. `image` is the file to install, or
  `null` if no version is assigned or the device already runs it. A
  `ProvisioningSession` is created or refreshed with the caller's IP.
- `404 device_not_found`: nothing assigned. The script exits.
- `409 image_missing_for_version`: the desired version has no image, e.g.
  because it was deleted. The script exits without applying the config.
- `422 missing_parameter`: no `serial` or no `version`.

## Operator routes (login required)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/v1/devices/` | List registered devices |
| POST | `/api/v1/devices/` | Register a device (serial plus optional mac, description, version, config_file). `version` must match an uploaded image, otherwise `422 unknown_version`. Serial `*` is the wildcard entry. Re-registering a serial updates it |
| GET | `/api/v1/devices/<serial>` | One device |
| PUT | `/api/v1/devices/<serial>` | Replace a device's mac, description, version and config_file. Omitted fields are cleared |
| DELETE | `/api/v1/devices/<serial>` | Remove a device and its device logs (refused while it's provisioning) |
| GET | `/api/v1/devices/sessions` | Devices provisioning right now |
| GET | `/api/v1/devices/sessions/<serial>` | One active session |
| DELETE | `/api/v1/devices/sessions/<serial>` | Cancel a session that will never finish (device died, script failed before reporting). Logs a `provision_canceled` event; a late report from the device then gets `404 device_not_active` |
| GET | `/api/v1/log` | Provisioning log within the retention window |
| GET | `/api/v1/device-logs?serial=…` | Device log feed (script lines and syslog), newest first. Without `after_id`, only the newest 500 rows. `after_id` returns every row newer than that id, for polling |
| GET, POST | `/files/images` | List / upload images. Optional `sha256` form field must match the upload, otherwise it's computed. The version is taken from the optional `version` field or parsed from the filename (`422 version_required` if neither works). It must be zero-padded `XX.YY.ZZ` with an optional lowercase rebuild letter, as the first line of `show version` prints it (`17.09.04`, `17.09.04a`), otherwise `422 invalid_version`. One image per version: `409 version_conflict` unless `replace=true` |
| GET, POST | `/files/configs` | List / upload configs |
| PUT | `/files/<type>/<filename>` | Update a file's stored sha256 |
| DELETE | `/files/<type>/<filename>` | Delete a file. `409 image_in_use` if devices are assigned the image's version, unless `?confirm=true` |
| GET | `/api/v1/settings/log-retention` | Retention in days, or `indefinite` |
| PUT | `/api/v1/settings/log-retention` | Change it (admin) |
| GET | `/api/v1/settings/session-timeout` | `{"session_timeout_minutes"}`: minutes without device contact before a session times out; `0` = never |
| PUT | `/api/v1/settings/session-timeout` | Change it (admin). Non-negative integer |
| GET | `/api/v1/settings/defaults` | `{"version", "config_file"}` for unregistered devices |
| PUT | `/api/v1/settings/defaults` | Change them (admin). `version` must match an uploaded image and `config_file` an uploaded config; `""` or `null` clears one, a missing key is unchanged |
| GET, POST | `/api/v1/users` | List / create accounts (admin). Creating returns a one-time claim token |
| PUT, DELETE | `/api/v1/users/<id>` | Change role / delete (admin). The last admin can't be removed |
| POST | `/api/v1/users/<id>/reset-password` | Make an account claim a new password (admin) |

## Auth routes

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/api/v1/auth/login` | `{"username", "password"}`. Rate-limited |
| POST | `/api/v1/auth/logout` | End the session |
| GET | `/api/v1/auth/me` | Current user `{id, username, role}` |
| POST | `/api/v1/auth/claim` | First password for a new account: `{"username", "password", "token"}` |
| POST | `/api/v1/auth/reset-password` | Finish a forced reset: `{"username", "current_password", "new_password"}` |
| POST | `/api/v1/auth/change-password` | Change your own password |

See [authentication.md](authentication.md) for how accounts work.
