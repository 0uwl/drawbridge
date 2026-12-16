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
| GET | `/api/v1/provision-request?serial=…&mac=…` | Asks what this device should get; see below |
| PUT, POST | `/api/v1/provision-complete` | Reports the outcome. Body `{"serial", "event", "image", "config_file", "detail"}`; only `serial` is required. Writes a `ProvisioningLog` row and deletes the session |
| PUT, POST | `/api/v1/device-logs` | One log line from the script. Body `{"serial", "message"}` |
| GET | `/files/images/<filename>` | Download an image |
| GET | `/files/configs/<filename>` | Download a config |
| GET | `/files/scripts/<filename>` | Download an uploaded script |
| GET | `/health` | Liveness check |

The `PUT` routes parse the body as JSON whatever the `Content-Type`,
because IOS XE's `copy flash:x http://…` sends a PUT without one.

### `/api/v1/provision-request`

A plain `GET` with query-string parameters, since IOS XE's `copy` can't
send a request body:

```
GET /api/v1/provision-request?serial=FJC2517X0AB&mac=aa:bb:cc:dd:ee:ff
```

`mac` is optional and only recorded. Responses:

- `200` with `{"serial", "image", "config_file", "script", ...}`: the
  device's own assignment if the serial is registered, otherwise the
  defaults from Settings. A `ProvisioningSession` is created or refreshed
  with the caller's IP.
- `404 device_not_found`: not registered and no defaults set. The script
  exits.
- `422 missing_parameter`: no `serial`.

## Operator routes (login required)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/v1/devices/` | List registered devices |
| POST | `/api/v1/devices/` | Register a device (serial plus optional mac, description, image, config_file, script). Re-registering a serial updates it |
| GET | `/api/v1/devices/<serial>` | One device |
| DELETE | `/api/v1/devices/<serial>` | Remove a device (refused while it's provisioning) |
| GET | `/api/v1/devices/sessions` | Devices provisioning right now |
| GET | `/api/v1/devices/sessions/<serial>` | One active session |
| DELETE | `/api/v1/devices/sessions/<serial>` | Cancel a session that will never finish (device died, script failed before reporting). Logs a `provision_canceled` event; a late report from the device then gets `404 device_not_active` |
| GET | `/api/v1/log` | Provisioning log within the retention window |
| GET | `/api/v1/device-logs?serial=…` | Device log feed (script lines and syslog), newest first |
| GET, POST | `/files/images` | List / upload images. Optional `sha256` form field must match the upload, otherwise it's computed |
| GET, POST | `/files/configs` | List / upload configs |
| GET, POST | `/files/scripts` | List / upload scripts |
| PUT | `/files/<type>/<filename>` | Update a file's stored sha256 |
| DELETE | `/files/<type>/<filename>` | Delete a file |
| GET | `/api/v1/settings/log-retention` | Retention in days, or `indefinite` |
| PUT | `/api/v1/settings/log-retention` | Change it (admin) |
| GET | `/api/v1/settings/session-timeout` | `{"session_timeout_minutes"}`: minutes without device contact before a session times out; `0` = never |
| PUT | `/api/v1/settings/session-timeout` | Change it (admin). Non-negative integer |
| GET | `/api/v1/settings/defaults` | `{"image", "config_file", "script"}` for unregistered devices |
| PUT | `/api/v1/settings/defaults` | Change them (admin). Values must name uploaded files; `""` or `null` clears one, a missing key is unchanged |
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
