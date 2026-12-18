# Architecture

## What this is

A small web tool for provisioning Cisco IOS XE devices with Classic Zero
Touch Provisioning (ZTP) on a local network. You register devices by
serial number, upload images and configs, assign them, and watch the
devices provision themselves. Everything runs in one container over plain
HTTP.

Drawbridge doesn't run a DHCP server and doesn't care which one you use.
The only thing it needs from the network is DHCP Option 67 pointing the
device at `http://<drawbridge-host>:8080/ztp.py` (see [dhcp.md](dhcp.md)).

It's meant for trusted networks such as a lab or a staging bench. It makes
no attempt to authenticate devices or encrypt traffic; see
[decisions.md](decisions.md) for why the earlier "hardened ZTP" design was
dropped.

## System

```
Local network
   │  DHCP (any server)            Option 67 → http://<host>:8080/ztp.py
   │
   ▼
┌──────────────────────────────────────────────────────────────┐
│  Host (any amd64/arm64 Linux with Podman, e.g. Raspberry Pi) │
│                                                              │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  Drawbridge container (rootless Podman)                │  │
│  │                                                        │  │
│  │  Gunicorn, 1 gevent worker                             │  │
│  │   ├─ :8080  web UI (compiled Vue), admin API,          │  │
│  │   │         /ztp.py, file downloads, device callbacks  │  │
│  │   └─ :10514/udp  built-in syslog receiver              │  │
│  │                                                        │  │
│  │  /app/data   SQLite database (drawbridge.db)           │  │
│  │  /app/files  images / configs                          │  │
│  └────────────────────────────────────────────────────────┘  │
│                                                              │
│  Published: 8080/tcp, 514/udp → 10514                        │
│  Bind mounts: ~/.local/share/drawbridge/{data,files}         │
└──────────────────────────────────────────────────────────────┘
```

One process does everything. gevent lets that single worker serve many
devices and operators at once (it switches between requests whenever one
is waiting on the network, e.g. while streaming an image), and having one
process means one writer to the SQLite file and one owner of the syslog
port. See [database.md](database.md).

## Provisioning flow

1. The device boots with no startup config and sends a DHCP request.
2. Your DHCP server gives it an address and Option 67
   `http://<host>:8080/ztp.py`.
3. The device fetches `/ztp.py`. Drawbridge serves `scripts/ztp_script.py`
   with the URL the device used filled in, so the script knows where to call
   back without any hand-edited constant.
4. The script reads its own serial from `show version`, points the device's
   syslog at Drawbridge (UDP 514) with that serial as the origin-id, and calls
   `GET /api/v1/provision-request?serial=...&version=...`.
5. Drawbridge looks the serial up:
   - registered → `200` with that device's version and config;
   - not registered, but there's a wildcard entry (serial `*`) → `200` with
     the wildcard's version and config;
   - neither, but defaults are set in Settings → `200` with the defaults;
   - otherwise → `404`, and the script exits without changing anything.

   The response names an image only if the device isn't already on the
   desired version. On `200` a `ProvisioningSession` row records the device's IP, so its
   file downloads can be matched to it.
6. The script reports its model and version, downloads the image
   if there is one, applies the config, and logs its progress and state to
   `/api/v1/device-logs`. Installing the image is disabled for now: it will
   be done through an EEM script, which isn't written yet. The device log
   and the completion entry's detail both say the image wasn't installed.
7. The script reports completion with `PUT /api/v1/provision-complete`.
   Drawbridge writes a `ProvisioningLog` row and deletes the session. The
   registered `Device` row stays until an operator deletes it, so a device
   can be provisioned again. If a device stops contacting Drawbridge, its
   session times out (see "Stuck sessions" below), or an operator can
   cancel it from the Sessions view.
8. The script removes the `logging host` and `logging origin-id` lines it
   added and the files it wrote.

## Stuck sessions

Every contact from a device refreshes its session's `last_seen_at`:
provision-request, device log lines and syslog messages (matched by
serial), and file downloads (matched by source IP). A background
greenlet (`drawbridge/session_reaper.py`, started next to the syslog
receiver) checks every minute and ends any session that has been silent for
longer than the **session timeout** (Settings, default 60 minutes, `0` =
never). It logs a `provision_timed_out` entry. The registered device is
kept, so it provisions again on its next boot. The default leaves room for
the reboot during an image upgrade, when a device is quiet for several
minutes.

There's no ICMP ping: silence is measured from the device's own traffic,
which works through NAT and firewalls that drop ping.

On C9200CX, the Guestshell has no network stack of its own, so the script
does all of its HTTP through IOS XE's `copy` command instead of Python's
`urllib`. That's why the device-facing callbacks accept `PUT` and don't
require a `Content-Type`.

## Repository layout

```
drawbridge/
├── README.md
├── AGENTS.md                  <- map of the repo for coding agents (CLAUDE.md imports it)
├── docs/                      <- this file and the other design docs
├── Containerfile              <- image: builds frontend/, then the Python app
├── Containerfile.dev          <- dev image used by dev.sh (Python + Node + Playwright)
├── dev.sh                     <- one-command dev session (Flask + Vite)
├── install.sh                 <- installs podman, pulls the image, installs the Quadlet unit
├── uninstall.sh               <- removes the container, unit, database and files
├── quadlet/
│   └── drawbridge.container   <- Podman Quadlet unit
├── frontend/                  <- Vue 3 + Vite UI, built into drawbridge/static (see frontend.md)
├── drawbridge/
│   ├── main.py                <- Flask app factory, serves the built UI
│   ├── gunicorn.conf.py       <- one gevent worker; starts the syslog receiver
│   ├── syslog_receiver.py     <- gevent UDP syslog server
│   ├── device_events.py       <- log message → provisioning state
│   ├── session_reaper.py      <- ends sessions whose device went silent
│   ├── db.py                  <- SQLite engine, schema creation, admin bootstrap
│   ├── models.py              <- SQLAlchemy models
│   ├── queries.py             <- query helpers used by the API
│   ├── auth.py                <- Flask-Login setup, password checks, rate limiter
│   └── api/
│       ├── ztp.py             <- GET /ztp.py (templated base script)
│       ├── leases.py          <- provision-request / provision-complete
│       ├── device_logs.py     <- device log feed
│       ├── devices.py         <- device registry CRUD, active sessions
│       ├── files.py           <- file upload / download
│       ├── auth.py            <- login, logout, claim, password changes
│       └── settings.py        <- users, provisioning log, retention, defaults
├── scripts/
│   └── ztp_script.py            <- base ZTP script served at /ztp.py
└── tests/
```
