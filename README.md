# Drawbridge

A small web tool for provisioning Cisco IOS XE devices with Classic Zero
Touch Provisioning (ZTP) on a local network. Register devices by serial
number, upload images and configs, pick the software version and config each
one should get, and watch the devices
provision themselves.

- One container, plain HTTP, a single SQLite file.
- Works with any DHCP server: point Option 67 at
  `http://<drawbridge-host>:8080/ztp.py` and that's it.
- Images are only sent to devices that aren't already on the desired version.
- Unregistered devices can get a default version/config, or nothing.
- Live device logs: the ZTP script reports its progress, and the device's
  syslog is sent to Drawbridge while it provisions.

> Drawbridge is meant for trusted networks such as a lab or a staging
> bench. Devices aren't authenticated and nothing is encrypted, so anyone on
> the network can see what's served and fetch it.

## Documentation

| Topic | Covers |
|---|---|
| [Architecture](docs/architecture.md) | What runs where, the provisioning flow, repo layout |
| [DHCP setup](docs/dhcp.md) | Option 67 examples for common DHCP servers |
| [Deployment](docs/deployment.md) | Install, the container, environment variables, dev setup |
| [Web API](docs/api.md) | Device-facing and operator endpoints |
| [Device logs](docs/logging.md) | Script logs and the built-in syslog receiver |
| [Database](docs/database.md) | SQLite schema, why one worker is enough, retention |
| [Authentication](docs/authentication.md) | Local accounts, roles, password flows |
| [Frontend](docs/frontend.md) | Vue/Vite UI and how it's built into the image |
| [Testing](docs/testing.md) | What the test suite covers |
| [Decisions](docs/decisions.md) | Design choices and why |

## Installation

`ghcr.io/0uwl/drawbridge:latest` is a multi-arch image (amd64 and arm64),
so it also runs on a 64-bit Raspberry Pi. On an Ubuntu/Debian host,
[install.sh](install.sh) installs podman if needed, pulls the image and
installs a Quadlet unit for your user:

```bash
curl -fsSL https://raw.githubusercontent.com/0uwl/drawbridge/main/install.sh | bash
```

Run it as your normal user, not with `sudo`; it only uses `sudo` to install
podman. Review the script first either way. Then set `SECRET_KEY` in the
installed unit, create the data directories and start it. The script
prints the exact commands, and [docs/deployment.md](docs/deployment.md) has
the details.

To install from another branch or tag, name it in both places:

```bash
curl -fsSL https://raw.githubusercontent.com/0uwl/drawbridge/development/install.sh | DRAWBRIDGE_REF=development bash
```

[uninstall.sh](uninstall.sh) removes the container, the Quadlet unit, the
database and the uploaded files.

Last step: on your DHCP server, set Option 67 to
`http://<drawbridge-host>:8080/ztp.py` (examples in
[docs/dhcp.md](docs/dhcp.md)), and make sure devices can reach TCP 8080 and
UDP 514 on the host.

## Development

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest
```

Don't `pip install` the `drawbridge` package itself: `pyproject.toml` has no
`[build-system]`, and `pythonpath = ["."]` lets pytest import it from the
repo root.

`./dev.sh` starts a full dev session (Flask with reload plus the Vite dev
server with HMR) in a container; see [docs/frontend.md](docs/frontend.md).

### Branches and releases

```
feature branch ──PR──> development ──release PR──> main
```

1. Branch from `development` and open a PR back into it. CI runs on the PR.
2. Merging publishes the `:development` image. Try it on a test device.
3. To release, open a PR from `development` into `main` and merge it with a
   merge commit (not squash or rebase). That publishes `:latest`. Then tag
   `main`.
4. A workflow opens a PR from `main` back into `development`. Merge it, also
   with a merge commit, before the next release.

`main` only accepts PRs from `development`; a CI check fails for any other
branch. Urgent fixes take the same route.
