#!/usr/bin/env bash
# Installs podman on an Ubuntu/Debian host (amd64 or arm64, e.g. Raspberry
# Pi OS) if it isn't there yet, installs the Drawbridge Quadlet unit for the
# invoking user, and pulls the published container image. It does not start
# the container: SECRET_KEY and the host data directories still need setting
# up by hand; see the "Done" message at the end and docs/deployment.md.
#
# Drawbridge doesn't need or install a DHCP server. Point DHCP Option 67 on
# whichever server you already run at http://<this-host>:8080/ztp.py (see
# docs/dhcp.md).
#
# Run as your normal (non-root) user, NOT via sudo. The only step that needs
# root is installing podman, and the script calls sudo itself for that.
#
# Runnable standalone (curl -fsSL .../install.sh | bash) as well as from a
# repo checkout: when quadlet/drawbridge.container isn't next to this script
# it's fetched from RAW_BASE.
set -euo pipefail

# Overridable so a curl-piped run can target a branch or tag instead of
# main. It goes on the bash side of the pipe, and has to match the ref in
# the curl URL, since a piped script can't tell where it was fetched from:
#   curl -fsSL https://raw.githubusercontent.com/0uwl/drawbridge/development/install.sh | DRAWBRIDGE_REF=development bash
DRAWBRIDGE_REF="${DRAWBRIDGE_REF:-main}"
RAW_BASE="https://raw.githubusercontent.com/0uwl/drawbridge/$DRAWBRIDGE_REF"

# Same tag scheme as .github/workflows/ci.yml's publish job: main is
# :latest, every other ref is tagged with its own name.
if [ "$DRAWBRIDGE_REF" = "main" ]; then
    IMAGE_TAG="latest"
else
    IMAGE_TAG="$DRAWBRIDGE_REF"
fi
IMAGE="ghcr.io/0uwl/drawbridge:$IMAGE_TAG"

if [ "$(id -u)" -eq 0 ]; then
    echo "install.sh should be run as your normal (non-root) user, not as root or via sudo. Re-run as: bash install.sh (or curl ... | bash)" >&2
    exit 1
fi

script_source="${BASH_SOURCE[0]:-}"
if [ -n "$script_source" ] && script_dir="$(cd "$(dirname "$script_source")" >/dev/null 2>&1 && pwd)" && [ -f "$script_dir/quadlet/drawbridge.container" ]; then
    quadlet_src="$script_dir/quadlet/drawbridge.container"
else
    if ! command -v curl >/dev/null 2>&1; then
        echo "install.sh needs curl to fetch quadlet/drawbridge.container when run without a repo checkout" >&2
        exit 1
    fi
    tmp_dir="$(mktemp -d)"
    trap 'rm -rf "$tmp_dir"' EXIT
    echo "==> Fetching quadlet/drawbridge.container from $RAW_BASE"
    curl -fsSL "$RAW_BASE/quadlet/drawbridge.container" -o "$tmp_dir/drawbridge.container"
    quadlet_src="$tmp_dir/drawbridge.container"
fi

if ! command -v podman >/dev/null 2>&1; then
    if ! command -v apt-get >/dev/null 2>&1; then
        echo "podman is not installed and install.sh can only install it on Ubuntu/Debian (apt-get). Install podman yourself and re-run." >&2
        exit 1
    fi
    echo "==> Installing podman (needs sudo)"
    sudo apt-get update
    sudo apt-get install -y podman
else
    echo "==> podman already installed ($(podman --version))"
fi

echo "==> Pulling $IMAGE"
# Not sudo'd: the Quadlet unit runs rootless under your own systemd --user
# instance and reads your own podman storage, not root's.
podman pull "$IMAGE"

# Only written if missing or different, and an edited unit is backed up
# first, so a re-run never silently loses SECRET_KEY etc.
quadlet_dir="$HOME/.config/containers/systemd"
quadlet_dest="$quadlet_dir/drawbridge.container"
mkdir -p "$quadlet_dir"

if [ -f "$quadlet_dest" ] && cmp -s "$quadlet_src" "$quadlet_dest"; then
    echo "==> Quadlet unit at $quadlet_dest already matches, nothing to do"
elif [ -f "$quadlet_dest" ]; then
    echo "==> Quadlet unit already exists at $quadlet_dest and differs from the version being installed"
    backup_answer="y"
    if [ -r /dev/tty ]; then
        read -r -p "    Back up the existing unit before overwriting? [Y/n] " backup_answer < /dev/tty || backup_answer="y"
    fi
    case "$backup_answer" in
        [nN]*) ;;
        *)
            backup="$quadlet_dest.bak.$(date +%Y%m%d%H%M%S)"
            cp -p "$quadlet_dest" "$backup"
            echo "    Backed up existing unit to $backup"
            ;;
    esac
    install -m 644 "$quadlet_src" "$quadlet_dest"
    echo "==> Installed Quadlet unit to $quadlet_dest. Reapply any custom values (SECRET_KEY, etc.) from your backup"
else
    echo "==> Installing Quadlet unit to $quadlet_dest"
    install -m 644 "$quadlet_src" "$quadlet_dest"
fi

echo "==> Done. Before starting the container:"
echo "      - edit SECRET_KEY (and ADMIN_PASSWORD or LoadCredential=) in $quadlet_dest"
echo "      - mkdir -p $HOME/.local/share/drawbridge/{data,files}"
echo "      - systemctl --user daemon-reload && systemctl --user start drawbridge"
echo "    Then set DHCP Option 67 on your DHCP server to http://<this-host>:8080/ztp.py"
echo "    See docs/deployment.md and docs/dhcp.md for details."
