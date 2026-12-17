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
# it's fetched from the release being installed.
set -euo pipefail

REPO="0uwl/drawbridge"

# Installs the latest release by default. Set DRAWBRIDGE_REF to a release tag
# to pin that version instead, on the bash side of the pipe:
#   curl -fsSL https://raw.githubusercontent.com/0uwl/drawbridge/main/install.sh | DRAWBRIDGE_REF=v0.4.0 bash
DRAWBRIDGE_REF="${DRAWBRIDGE_REF:-}"

# Same tag scheme as .github/workflows/ci.yml's publish job: v0.4.0 is
# published as :0.4.0, and the newest full release also as :latest.
case "$DRAWBRIDGE_REF" in
    "") IMAGE_TAG="latest" ;;
    v[0-9]*) IMAGE_TAG="${DRAWBRIDGE_REF#v}" ;;
    *)
        echo "DRAWBRIDGE_REF has to be a release tag such as v0.4.0, not '$DRAWBRIDGE_REF': images are only published for releases. See https://github.com/$REPO/releases" >&2
        exit 1
        ;;
esac
IMAGE="ghcr.io/$REPO:$IMAGE_TAG"

if [ "$(id -u)" -eq 0 ]; then
    echo "install.sh should be run as your normal (non-root) user, not as root or via sudo. Re-run as: bash install.sh (or curl ... | bash)" >&2
    exit 1
fi

tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT
quadlet_src="$tmp_dir/drawbridge.container"

script_source="${BASH_SOURCE[0]:-}"
if [ -n "$script_source" ] && script_dir="$(cd "$(dirname "$script_source")" >/dev/null 2>&1 && pwd)" && [ -f "$script_dir/quadlet/drawbridge.container" ]; then
    cp "$script_dir/quadlet/drawbridge.container" "$quadlet_src"
else
    if ! command -v curl >/dev/null 2>&1; then
        echo "install.sh needs curl to fetch quadlet/drawbridge.container when run without a repo checkout" >&2
        exit 1
    fi
    release="$DRAWBRIDGE_REF"
    if [ -z "$release" ]; then
        # Redirects to .../releases/tag/<tag>
        release="$(curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/$REPO/releases/latest")" || release=""
        release="${release##*/}"
        case "$release" in
            v[0-9]*) ;;
            *)
                echo "Could not look up the latest Drawbridge release. Check your connection, or set DRAWBRIDGE_REF to a tag from https://github.com/$REPO/releases" >&2
                exit 1
                ;;
        esac
    fi
    echo "==> Fetching quadlet/drawbridge.container from $release"
    curl -fsSL "https://raw.githubusercontent.com/$REPO/$release/quadlet/drawbridge.container" -o "$quadlet_src"
fi
# The unit has to run the image pulled below, not always :latest.
sed -i "s|^Image=.*|Image=$IMAGE|" "$quadlet_src"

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
