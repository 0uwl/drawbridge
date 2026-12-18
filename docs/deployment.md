# Deployment

Drawbridge is one container image, `ghcr.io/0uwl/drawbridge:latest`
(amd64 and arm64), run rootless under Podman. It serves plain HTTP and is
meant for trusted networks such as a lab or a staging bench.

## Install

On an Ubuntu/Debian host, [install.sh](../install.sh) installs podman if
it's missing, pulls the image and installs the Quadlet unit for your user:

```bash
curl -fsSL https://raw.githubusercontent.com/0uwl/drawbridge/main/install.sh | bash
```

Run it as your normal user, not with `sudo`; it only calls `sudo` itself to
install podman. If a unit is already installed and differs, it offers to
back it up before replacing it.

Then:

```bash
# 1. Set SECRET_KEY (openssl rand -hex 32), and optionally ADMIN_PASSWORD
$EDITOR ~/.config/containers/systemd/drawbridge.container
# 2. Create the data directories
mkdir -p ~/.local/share/drawbridge/{data,files}
# 3. Start it
systemctl --user daemon-reload && systemctl --user start drawbridge
```

[uninstall.sh](../uninstall.sh) removes the container, the unit, the database
and the uploaded files.

### Versions

Images are only published for releases:

| Image tag | Moves when |
|---|---|
| `:0.4.0` | Never |
| `:0.4` | A new `v0.4.x` is released |
| `:latest` | Any new full release |
| `:0.4.0-rc1` | Never; prereleases don't move the other tags |

`install.sh` installs the latest release, and the unit runs `:latest`. To pin
a version or go back to an older one, set `DRAWBRIDGE_REF` to its tag, e.g.
`DRAWBRIDGE_REF=v0.4.0` (see the [README](../README.md)), or change `Image=`
in the installed unit. Back up the data directory before going back: an older
version may not read a newer database.

### Coming from the pod-based install

If you're coming from the pod-based install, stop it and remove its units
first, since the old nginx container holds port 8080. Your data directory
stays as it is:

```bash
systemctl --user stop drawbridge-pod.service
cd ~/.config/containers/systemd
rm -f drawbridge.pod drawbridge-{rsyslog,bootstrap,nginx}.container
systemctl --user daemon-reload
```

To keep it running after you log out, enable lingering once:
`loginctl enable-linger $USER`.

Finally, set DHCP Option 67 on your DHCP server to
`http://<host>:8080/ztp.py` (see [dhcp.md](dhcp.md)), and make sure devices
can reach the host on TCP 8080 and UDP 514.

The first admin account is `admin`. Its password comes from a systemd
credential, `ADMIN_PASSWORD`, or is generated and printed to the container
log once (`journalctl --user -u drawbridge`); see
[authentication.md](authentication.md).

## Container

`Containerfile` is a two-stage, multi-arch build:

- Stage 1 (`node:22-slim`, pinned to `$BUILDPLATFORM`) builds the Vue UI
  (`frontend/`). The output is plain JS/CSS, so it doesn't need to be built
  under emulation for arm64. See [frontend.md](frontend.md).
- Stage 2 (`python:3.12-slim`) installs the Python dependencies, copies the
  app and the built UI into `drawbridge/static/`, and runs as non-root
  user `drawbridge` (UID 1000). The command is plain
  `gunicorn "drawbridge:create_app()" -c drawbridge/gunicorn.conf.py`: one
  gevent worker on `0.0.0.0:$DRAWBRIDGE_PORT` (default 8080), plus the
  built-in syslog receiver on UDP `$SYSLOG_LISTEN_PORT` (default 10514).
- `/app/data` (SQLite database) and `/app/files` (images, configs)
  are bind mounts. The rest of the filesystem is read-only at
  runtime, with a tmpfs on `/tmp`. Uploads don't pass through `/tmp`; they
  are streamed straight into `/app/files`.

The Quadlet unit (`quadlet/drawbridge.container`) publishes `8080/tcp`
and host `514/udp` to container `10514/udp`. Port 514 is privileged and the
image never runs as root, so Podman does the remapping.

`UserNS=keep-id:uid=1000,gid=1000` maps the container's UID 1000 to your
host user, so the bind-mounted directories under
`~/.local/share/drawbridge/` need no `chown`.

## Checking a deployment

```bash
curl http://<host>:8080/health                # {"status": "healthy"}
curl http://<host>:8080/ztp.py | head -30     # DRAWBRIDGE_URL filled in
logger -n <host> -P 514 -d "syslog test"      # appears under Device Logs
```

## Development Setup

`./dev.sh` is the normal entry point: it builds `Containerfile.dev` (Python
+ Node + Playwright/Chromium, kept separate from the production
`Containerfile`) and runs it with the repo bind-mounted in, so no host
Python/Node install is required. Inside the container it starts Flask
(debug/reload) and the Vite dev server (HMR) together — see
[frontend.md](frontend.md) ("Development workflow"). Browse
`http://localhost:5173`; `dev.sh` publishes `5173` and `$DRAWBRIDGE_PORT`
(default `8080`) to the host. `frontend/node_modules` lives in a named
volume (`drawbridge-dev-node-modules`), not the bind mount, so `npm
install` output never lands in the host tree. Ctrl-C stops the container,
resets the dev SQLite database, and offers to run `pytest` and rebuild the
production image.

```bash
./dev.sh
```

For a real headless-browser check of frontend behavior (not just the API
response) against a running `dev.sh` session, see
`tests/browser-integration/README.md`.

To run things by hand instead (no container):

```bash
# Clone and set up a virtualenv
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Run Flask in dev mode
export FLASK_APP=drawbridge/main.py
export FLASK_DEBUG=1
export DATABASE_PATH=./dev-data/drawbridge.db
export FILES_PATH=./dev-data/files
export DRAWBRIDGE_PORT=8080
mkdir -p dev-data/files
flask run --port $DRAWBRIDGE_PORT

# Run tests
pytest

# Build the container image (multi-stage: builds frontend/, then the Python app)
podman build -t localhost/drawbridge:latest .

# Build for a specific arch other than the host's (e.g. targeting a Raspberry
# Pi from an amd64 dev machine) - requires qemu-user-static for the emulated
# arch to be installed on the build host
podman build --arch arm64 -t localhost/drawbridge:latest .

# Build and push a single multi-arch manifest covering both amd64 and arm64
podman manifest create drawbridge-manifest
podman build --arch amd64 --manifest drawbridge-manifest .
podman build --arch arm64 --manifest drawbridge-manifest .
podman manifest push drawbridge-manifest <registry>/drawbridge:latest
```

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `SECRET_KEY` | none, required | Session-signing key. Generate once (`openssl rand -hex 32`) and keep it stable; changing it logs everyone out |
| `DRAWBRIDGE_PORT` | `8080` | Port Gunicorn binds in the container, and the port `dev.sh`/`flask run` and the Vite dev proxy use. The script served at `/ztp.py` picks up whatever URL the device used, so nothing else needs changing |
| `SYSLOG_LISTEN_PORT` | `10514` | UDP port of the built-in syslog receiver inside the container. `0` turns it off |
| `SYSLOG_PORT` | `514` | Syslog port the ZTP script tells devices to send to, i.e. the host side of the published UDP port |
| `DATABASE_PATH` | `/app/data/drawbridge.db` | SQLite database file |
| `SQLITE_BUSY_TIMEOUT_MS` | `1000` | Per-connection `PRAGMA busy_timeout`; see [database.md](database.md) |
| `FILES_PATH` | `/app/files` | Root for uploaded files; `images/` and `configs/` are created on startup. Uploads in progress are written here as `.upload-*` (left over ones are removed on startup), so it needs room for one extra copy of the largest image |
| `ZTP_SCRIPT_PATH` | `scripts/ztp_script.py` in the app | Template served at `/ztp.py`. `{{DRAWBRIDGE_URL}}` and `{{SYSLOG_PORT}}` in it are filled in per request |
| `LOG_LEVEL` | `INFO` | `TRACE`/`DEBUG`/`INFO`/`WARNING`/`ERROR`. `TRACE` also logs every successful API response with the user and IP |
| `SESSION_TIMEOUT_MINUTES` | `60` | Seeds the session timeout on first run only; change it later in Settings. Minutes without contact from a device before its provisioning session ends as timed out. `0` = never |
| `LOG_RETENTION_DAYS` | `30` | Seeds the retention setting on first run only; change it later in Settings. `indefinite` disables purging |
| `DEFAULT_VERSION` | none | Seeds the default version on first run only; change it later in Settings. Unregistered devices get the defaults, and newly registered devices without an assignment start with them |
| `DEFAULT_CONFIG_FILE` | none | Same, for the config |
| `ADMIN_PASSWORD` | none | Initial `admin` password on first run. Forces a reset on first login, since it sits in plaintext. If neither this nor a credential is set, a random password is printed once |
| `CREDENTIALS_DIRECTORY` | set by systemd | If it contains `admin_password` on first run, that becomes the initial `admin` password, without a forced reset; see below |
| `FLASK_DEBUG` | `0` | `1` only in local development |

### Systemd credentials for the bootstrap admin password

`ADMIN_PASSWORD` is simple but has to sit in plaintext somewhere durable
(a Quadlet unit's `Environment=` line, a `.env` file) for the container to
read it on every restart. A systemd credential avoids that: the secret
lives in its own file (optionally encrypted at rest via
`systemd-creds encrypt`), is exposed to the service only via a private,
per-invocation `$CREDENTIALS_DIRECTORY`, and never shows up in
`systemctl show`, `podman inspect`, or a process's `/proc/*/environ`.

In a Quadlet `.container` unit:

```ini
[Service]
LoadCredential=admin_password:/path/to/admin-password-secret
```

Whether Podman forwards the loaded credential into the container and sets
`CREDENTIALS_DIRECTORY` there by itself depends on the Podman version, and
hasn't been confirmed. If it doesn't, bind-mount the credentials directory
and set `CREDENTIALS_DIRECTORY` in `[Container]` yourself. Because
this is the more secure delivery channel regardless of wiring details, a
password sourced this way does **not** force a reset on first login, unlike
`ADMIN_PASSWORD`.
