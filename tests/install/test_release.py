"""Exercise the actual publish step without a checkout or network access."""

import os
from pathlib import Path
import subprocess
import textwrap

import pytest


@pytest.mark.parametrize('status,action', [('200', 'upload'), ('404', 'create'), ('403', None), ('network', None)])
def test_publish_uses_explicit_repository_and_only_creates_on_404(tmp_path, status, action):
    workflow = (Path(__file__).resolve().parents[2] / '.github/workflows/release.yml').read_text()
    publish = workflow.split('      - name: Publish GitHub Release assets\n', 1)[1]
    assert 'GH_REPO: ${{ github.repository }}' in publish
    script = textwrap.dedent(publish.split('        run: |\n', 1)[1])
    gh = tmp_path / 'gh'
    gh.write_text('''#!/bin/sh
printf '%s\\n' "$*" >> "$CALLS"
if [ "$1" = api ]; then
  [ "$2" = "repos/synthetic/repo/releases/tags/v2.0.0" ] || exit 9
  if [ "$TEST_STATUS" = 200 ]; then exit 0; fi
  if [ "$TEST_STATUS" = network ]; then echo 'connection reset' >&2; else echo "gh: failure (HTTP $TEST_STATUS)" >&2; fi
  exit 1
fi
''')
    gh.chmod(0o755)
    calls = tmp_path / 'calls'
    result = subprocess.run(['bash', '-e', '-c', script], cwd=tmp_path,
        env={**os.environ, 'PATH': f'{tmp_path}:{os.environ["PATH"]}', 'GH_REPO': 'synthetic/repo',
            'GITHUB_REF_NAME': 'v2.0.0', 'TEST_STATUS': status, 'CALLS': str(calls)},
        capture_output=True, text=True)
    lines = calls.read_text().splitlines()
    if action:
        assert result.returncode == 0, result.stderr
        assert lines[-1].startswith(f'release {action} v2.0.0 ')
    else:
        assert result.returncode != 0
        assert len(lines) == 1
