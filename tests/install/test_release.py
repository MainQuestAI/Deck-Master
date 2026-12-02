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


@pytest.mark.parametrize('status,expected', [
    ('404', 'release create v2.0.0 release-assets/* --title Deck Master v2.0.0 --notes-file docs/releases/2.0.0.md'),
    ('200', 'release edit v2.0.0 --notes-file docs/releases/2.0.0.md'),
])
def test_publish_uses_release_notes_file_when_present(tmp_path, status, expected):
    workflow = (Path(__file__).resolve().parents[2] / '.github/workflows/release.yml').read_text()
    publish = workflow.split('      - name: Publish GitHub Release assets\n', 1)[1]
    script = textwrap.dedent(publish.split('        run: |\n', 1)[1])
    notes = tmp_path / 'docs' / 'releases' / '2.0.0.md'
    notes.parent.mkdir(parents=True)
    notes.write_text('# 2.0.0 Release Notes\n', encoding='utf-8')
    gh = tmp_path / 'gh'
    gh.write_text('''#!/bin/sh
printf '%s\\n' "$*" >> "$CALLS"
if [ "$1" = api ]; then
  if [ "$TEST_STATUS" = 200 ]; then exit 0; fi
  echo "gh: failure (HTTP $TEST_STATUS)" >&2
  exit 1
fi
''')
    gh.chmod(0o755)
    calls = tmp_path / 'calls'
    result = subprocess.run(['bash', '-e', '-c', script], cwd=tmp_path,
        env={**os.environ, 'PATH': f'{tmp_path}:{os.environ["PATH"]}', 'GH_REPO': 'synthetic/repo',
            'GITHUB_REF_NAME': 'v2.0.0', 'TEST_STATUS': status, 'CALLS': str(calls)},
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    lines = calls.read_text().splitlines()
    assert lines[-1] == expected
