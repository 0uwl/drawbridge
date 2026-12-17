"""install.sh with curl and podman stubbed: which release and image it picks."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
RELEASES = 'https://github.com/0uwl/drawbridge/releases'

pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason='install.sh refuses to run as root')


def _install(tmp_path, ref=None, latest=f'{RELEASES}/tag/v0.4.0'):
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'podman').write_text('#!/bin/bash\necho "podman $*" >> "$HOME/calls"\n')
    (bin_dir / 'curl').write_text(f'''#!/bin/bash
echo "curl $*" >> "$HOME/calls"
case "$*" in
    *releases/latest) [ -n "{latest}" ] && printf %s "{latest}" ;;
    *) cp "{ROOT}/quadlet/drawbridge.container" "${{@: -1}}" ;;
esac
''')
    for stub in bin_dir.iterdir():
        stub.chmod(0o755)
    # Outside the checkout, like a piped run: no quadlet/ next to the script
    shutil.copy(ROOT / 'install.sh', tmp_path)
    env = {'HOME': str(tmp_path), 'PATH': f'{bin_dir}:{os.environ["PATH"]}'}
    if ref is not None:
        env['DRAWBRIDGE_REF'] = ref
    result = subprocess.run(['bash', tmp_path / 'install.sh'], env=env, capture_output=True, text=True)
    calls = tmp_path / 'calls'
    unit = tmp_path / '.config/containers/systemd/drawbridge.container'
    return result, calls.read_text() if calls.exists() else '', unit


def test_default_installs_the_latest_release(tmp_path):
    result, calls, unit = _install(tmp_path)
    assert result.returncode == 0, result.stderr
    assert '/drawbridge/v0.4.0/quadlet/drawbridge.container' in calls
    assert 'podman pull ghcr.io/0uwl/drawbridge:latest\n' in calls
    assert 'Image=ghcr.io/0uwl/drawbridge:latest\n' in unit.read_text()


def test_pinned_release_is_also_what_the_unit_runs(tmp_path):
    result, calls, unit = _install(tmp_path, ref='v0.4.0-rc1')
    assert result.returncode == 0, result.stderr
    assert '/drawbridge/v0.4.0-rc1/quadlet/drawbridge.container' in calls
    assert 'podman pull ghcr.io/0uwl/drawbridge:0.4.0-rc1\n' in calls
    assert 'Image=ghcr.io/0uwl/drawbridge:0.4.0-rc1\n' in unit.read_text()


@pytest.mark.parametrize('kwargs', [
    {'ref': 'main'},        # branches have no image
    {'latest': ''},         # lookup failed
    {'latest': RELEASES},   # no release yet
])
def test_stops_before_installing_anything(tmp_path, kwargs):
    result, calls, unit = _install(tmp_path, **kwargs)
    assert result.returncode == 1
    assert '/releases' in result.stderr
    assert 'podman' not in calls
    assert not unit.exists()
