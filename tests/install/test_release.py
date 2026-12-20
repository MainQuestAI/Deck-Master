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


@pytest.mark.parametrize(
    'event_name,ref,package_ok,should_publish',
    [
        ('workflow_dispatch', 'refs/heads/main', True, False),
        ('workflow_dispatch', 'refs/tags/v2.0.0', True, False),
        ('workflow_dispatch', 'refs/tags/v2.0.0-rc1', True, False),
        ('push', 'refs/heads/main', True, False),
        ('push', 'refs/tags/v2.0.0-rc1', True, True),
        ('push', 'refs/tags/v2.0.0', True, True),
        ('push', 'refs/tags/v2.0.0', False, False),
    ],
)
def test_manual_dispatch_and_non_tag_pushes_never_publish_and_keep_read_permissions(
    event_name, ref, package_ok, should_publish
):
    import re

    workflow = (Path(__file__).resolve().parents[2] / '.github/workflows/release.yml').read_text()
    top_section, jobs_section = workflow.split('jobs:\n', 1)
    package_section, publish_section = jobs_section.split('  publish:\n', 1)

    # Top-level and package job stay read-only; only publish escalates to contents: write.
    assert 'contents: read' in top_section
    assert 'contents: write' not in top_section
    assert 'contents: read' in package_section
    assert 'contents: write' not in package_section
    assert 'contents: write' in publish_section
    assert 'needs: package' in publish_section

    # Manual dispatch even on a version tag must use INPUT_TAG, never tag-push publish.
    assert '[ "${GITHUB_EVENT_NAME:-}" = "push" ] && [ "${GITHUB_REF_TYPE:-}" = "tag" ]' in package_section

    match = re.search(r'^\s+if:\s*(.+)$', publish_section, re.MULTILINE)
    assert match, 'publish job must guard execution with if:'
    condition = match.group(1).strip()
    assert condition == "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')"

    # Evaluate the exact condition matrix + needs: package requirement offline.
    actual_publish = package_ok and (event_name == 'push') and ref.startswith('refs/tags/v')
    assert actual_publish is should_publish
