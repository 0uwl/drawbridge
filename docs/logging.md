# Device logs

While a device provisions, Drawbridge collects two kinds of log lines and
stores both as `DeviceLogEntry` rows, shown in the Device Logs view
(filterable by serial):

- **script**: progress lines the ZTP script sends to
  `PUT /api/v1/device-logs` (start, assignment result, completion);
- **syslog**: the device's own syslog, which the script points at
  Drawbridge for the duration of provisioning.

This is separate from `ProvisioningLog`, which holds one row per finished
run (see [database.md](database.md)).

## Syslog receiver

IOS XE can only send syslog over UDP or TCP, not HTTP, so Drawbridge has a
small built-in receiver: `drawbridge/syslog_receiver.py`, a gevent
`DatagramServer`. `gunicorn.conf.py` starts it from the `post_worker_init`
hook, inside the single Gunicorn worker, so it shares the app's database
engine and needs no extra process, supervisor or container.

- It listens on UDP `SYSLOG_LISTEN_PORT` (default `10514`) inside the
  container. Port 514 is privileged and the image never runs as root, so
  the Quadlet unit publishes host `514/udp` to `10514` instead.
- The `<PRI>` prefix is stripped, empty datagrams are ignored, and messages
  are cut off at 4096 characters.
- The script sets `logging origin-id string <serial>`, so the device puts
  its serial in front of every message (`FJC283114LN: *Dec 18 2026 ...`).
  The row is tagged with that serial, and the serial's active
  `ProvisioningSession`, if any, is refreshed. A message without an
  origin-id is stored untagged and touches no session. The sender's IP isn't
  used, because a DHCP address can move to another device while a stale
  session still holds it.
- The message is checked for install/reboot events that change the session's
  state (next section).
- Set `SYSLOG_LISTEN_PORT=0` to turn the receiver off.

TCP syslog isn't supported. UDP is what the script configures and what
every IOS XE release supports.

## Provisioning state (multi-vendor)

`drawbridge/device_events.py` maps known message texts to a session state
(`updating_software`, `rebooting`, `error`), for both syslog and script
lines. Each vendor has its own list of triggers; only Cisco IOS XE has any
today. The script can also set a state directly by sending `state` with a
log line, which skips the matching.

## Script side

`scripts/ztp_script.py`:

- `configure_syslog(True)` runs
  `logging host <drawbridge-host> transport udp port <SYSLOG_PORT>` and
  `logging trap informational` at the start. `SYSLOG_PORT` (default `514`)
  is filled in by `/ztp.py` from the `SYSLOG_PORT` environment variable, so
  set it if you publish a different host port.
- `configure_syslog(False)` removes the `logging host` line again at the
  end, even if provisioning failed. Set `REMOVE_SYSLOG_HOST_WHEN_DONE = False`
  in the script to keep it.
- `report_new_state()` sets the session state.
- `log_to_server()` sends the progress lines. It's best-effort: a failure
  to log never stops provisioning.

## Retention

`DeviceLogEntry` rows are purged by the same `log_retention_days` setting
as `ProvisioningLog`, lazily on insert (see [database.md](database.md)).

## GUI

`views/DeviceLogs.vue` (`stores/deviceLogs.ts`) at `/device-logs`,
optionally filtered with `?serial=`. Clicking a row in the Sessions view
opens it for that device. It polls every few seconds and uses `after_id` to
fetch only new rows. The first fetch returns the newest 500 rows, and the
page keeps no more than that, dropping the oldest, so one left open for
hours stays fast. Older rows stay in the database until retention purges
them.
