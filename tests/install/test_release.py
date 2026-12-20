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


def _extract_step_script(step_name: str) -> str:
    workflow = (Path(__file__).resolve().parents[2] / '.github/workflows/release.yml').read_text(encoding='utf-8')
    marker = f'      - name: {step_name}\n'
    assert marker in workflow, f'missing workflow step {step_name}'
    tail = workflow.split(marker, 1)[1]
    body = tail.split('        run: |\n', 1)[1]
    lines = []
    for line in body.splitlines():
        if line and not line.startswith('          '):
            break
        lines.append(line)
    return textwrap.dedent('\n'.join(lines)) + '\n'


def _write_version_tree(root: Path, *, rust_v='2.0.0', py_v='2.0.0', web_v='2.0.0') -> None:
    (root / 'rust').mkdir(parents=True, exist_ok=True)
    (root / 'deck-tools').mkdir(parents=True, exist_ok=True)
    (root / 'frontend').mkdir(parents=True, exist_ok=True)
    (root / 'rust/Cargo.toml').write_text(f'[package]\nname = "deck"\nversion = "{rust_v}"\n', encoding='utf-8')
    (root / 'deck-tools/pyproject.toml').write_text(
        f'[project]\nname = "deck-tools"\nversion = "{py_v}"\n', encoding='utf-8'
    )
    (root / 'frontend/package.json').write_text(f'{{"name": "deck-master-webui", "version": "{web_v}"}}\n', encoding='utf-8')


@pytest.mark.parametrize(
    'tag,expected_notes',
    [
        ('v2.0.0-rc1', 'docs/releases/2.0.0-rc1.md'),
        ('v2.0.0', 'docs/releases/2.0.0.md'),
    ],
)
def test_version_alignment_accepts_rc_and_ga_tags_and_derives_distinct_notes(tmp_path, tag, expected_notes):
    import sys

    script = _extract_step_script('Verify version alignment')
    _write_version_tree(tmp_path)
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'python3').symlink_to(sys.executable)
    result = subprocess.run(
        ['bash', '-e', '-c', script],
        cwd=tmp_path,
        env={
            **os.environ,
            'PATH': f'{bin_dir}:{os.environ["PATH"]}',
            'GITHUB_EVENT_NAME': 'push',
            'GITHUB_REF_TYPE': 'tag',
            'GITHUB_REF_NAME': tag,
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert f'notes={expected_notes}' in result.stdout
    assert 'base=2.0.0' in result.stdout


@pytest.mark.parametrize(
    'rust_v,py_v,web_v,tag,expected_token',
    [
        ('2.0.1', '2.0.0', '2.0.0', 'v2.0.0', '2.0.1'),
        ('2.0.0', '2.0.1', '2.0.0', 'v2.0.0', '2.0.1'),
        ('2.0.0', '2.0.0', '2.0.1', 'v2.0.0', '2.0.1'),
        ('2.0.0', '2.0.0', '2.0.0', 'v2.1.0-rc1', '2.1.0'),
    ],
)
def test_version_alignment_stops_on_any_package_or_tag_mismatch(tmp_path, rust_v, py_v, web_v, tag, expected_token):
    import sys

    script = _extract_step_script('Verify version alignment')
    _write_version_tree(tmp_path, rust_v=rust_v, py_v=py_v, web_v=web_v)
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'python3').symlink_to(sys.executable)
    result = subprocess.run(
        ['bash', '-e', '-c', script],
        cwd=tmp_path,
        env={
            **os.environ,
            'PATH': f'{bin_dir}:{os.environ["PATH"]}',
            'GITHUB_EVENT_NAME': 'push',
            'GITHUB_REF_TYPE': 'tag',
            'GITHUB_REF_NAME': tag,
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert expected_token in result.stderr


@pytest.mark.parametrize('tag', ['v2.0.0-rc1', 'v2.0.0'])
def test_sha256sums_verification_requires_unique_two_platform_entries_and_rejects_anomalies(tmp_path, tag):
    import hashlib
    import sys

    script = _extract_step_script('Verify and combine SHA256SUMS')
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'python3').symlink_to(sys.executable)

    def run_check(assets_dir: Path):
        return subprocess.run(
            ['bash', '-e', '-c', script],
            cwd=assets_dir,
            env={
                **os.environ,
                'PATH': f'{bin_dir}:{os.environ["PATH"]}',
                'GITHUB_REF_NAME': tag,
            },
            capture_output=True,
            text=True,
        )

    def make_valid(dirname: str) -> Path:
        d = tmp_path / dirname
        d.mkdir()
        for target in ('darwin-arm64', 'linux-x86_64'):
            archive = d / f'deck-master-{tag}-{target}.tar.gz'
            payload = f'synthetic-{tag}-{target}'.encode()
            archive.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            (d / f'{archive.name}.sha256').write_text(f'{digest}  {archive.name}\n', encoding='utf-8')
        return d

    # 1. Valid two-platform set succeeds and emits sorted 2-line SHA256SUMS.
    valid = make_valid(f'valid-{tag}')
    ok = run_check(valid)
    assert ok.returncode == 0, ok.stderr
    sums = (valid / 'SHA256SUMS').read_text(encoding='utf-8').splitlines()
    assert len(sums) == 2
    assert sums[0].endswith(f'deck-master-{tag}-darwin-arm64.tar.gz')
    assert sums[1].endswith(f'deck-master-{tag}-linux-x86_64.tar.gz')

    # 2. Missing platform fails.
    missing = make_valid(f'missing-{tag}')
    (missing / f'deck-master-{tag}-linux-x86_64.tar.gz').unlink()
    (missing / f'deck-master-{tag}-linux-x86_64.tar.gz.sha256').unlink()
    assert run_check(missing).returncode != 0

    # 3. Duplicate checksum line fails.
    dup = make_valid(f'dup-{tag}')
    sha_file = dup / f'deck-master-{tag}-darwin-arm64.tar.gz.sha256'
    sha_file.write_text(sha_file.read_text() * 2, encoding='utf-8')
    assert run_check(dup).returncode != 0

    # 4. Wrong platform archive fails.
    wrong_plat = make_valid(f'wrong-plat-{tag}')
    (wrong_plat / f'deck-master-{tag}-windows-x86_64.tar.gz').write_bytes(b'extra')
    assert run_check(wrong_plat).returncode != 0

    # 5. Wrong checksum digest fails.
    bad_hash = make_valid(f'bad-hash-{tag}')
    sha_file = bad_hash / f'deck-master-{tag}-linux-x86_64.tar.gz.sha256'
    sha_file.write_text(f'{"0" * 64}  deck-master-{tag}-linux-x86_64.tar.gz\n', encoding='utf-8')
    assert run_check(bad_hash).returncode != 0


@pytest.mark.parametrize(
    'tag,status,present_notes,expected_calls',
    [
        (
            'v2.0.0-rc1',
            '404',
            ['2.0.0-rc1.md', '2.0.0.md'],
            [
                'api repos/synthetic/repo/releases/tags/v2.0.0-rc1',
                'release create v2.0.0-rc1 release-assets/* --title Deck Master v2.0.0-rc1 --prerelease --latest=false --notes-file docs/releases/2.0.0-rc1.md',
            ],
        ),
        (
            'v2.0.0-rc1',
            '404',
            ['2.0.0.md'],
            [
                'api repos/synthetic/repo/releases/tags/v2.0.0-rc1',
                'release create v2.0.0-rc1 release-assets/* --title Deck Master v2.0.0-rc1 --prerelease --latest=false --generate-notes',
            ],
        ),
        (
            'v2.0.0-rc1',
            '200',
            ['2.0.0-rc1.md', '2.0.0.md'],
            [
                'api repos/synthetic/repo/releases/tags/v2.0.0-rc1',
                'release upload v2.0.0-rc1 release-assets/* --clobber',
                'release edit v2.0.0-rc1 --prerelease --latest=false --notes-file docs/releases/2.0.0-rc1.md',
            ],
        ),
        (
            'v2.0.0-rc1',
            '200',
            ['2.0.0.md'],
            [
                'api repos/synthetic/repo/releases/tags/v2.0.0-rc1',
                'release upload v2.0.0-rc1 release-assets/* --clobber',
                'release edit v2.0.0-rc1 --prerelease --latest=false',
            ],
        ),
        (
            'v2.0.0',
            '404',
            ['2.0.0-rc1.md', '2.0.0.md'],
            [
                'api repos/synthetic/repo/releases/tags/v2.0.0',
                'release create v2.0.0 release-assets/* --title Deck Master v2.0.0 --notes-file docs/releases/2.0.0.md',
            ],
        ),
        (
            'v2.0.0',
            '404',
            ['2.0.0-rc1.md'],
            [
                'api repos/synthetic/repo/releases/tags/v2.0.0',
                'release create v2.0.0 release-assets/* --title Deck Master v2.0.0 --generate-notes',
            ],
        ),
        (
            'v2.0.0',
            '200',
            ['2.0.0-rc1.md', '2.0.0.md'],
            [
                'api repos/synthetic/repo/releases/tags/v2.0.0',
                'release upload v2.0.0 release-assets/* --clobber',
                'release edit v2.0.0 --notes-file docs/releases/2.0.0.md',
            ],
        ),
        (
            'v2.0.0',
            '200',
            ['2.0.0-rc1.md'],
            [
                'api repos/synthetic/repo/releases/tags/v2.0.0',
                'release upload v2.0.0 release-assets/* --clobber',
            ],
        ),
    ],
)
def test_publish_separates_prerelease_flags_and_exact_notes_file_matching(
    tmp_path, tag, status, present_notes, expected_calls
):
    script = _extract_step_script('Publish GitHub Release assets')
    notes_dir = tmp_path / 'docs' / 'releases'
    notes_dir.mkdir(parents=True)
    for filename in present_notes:
        (notes_dir / filename).write_text(f'# {filename}\n', encoding='utf-8')

    gh = tmp_path / 'gh'
    gh.write_text(
        '''#!/bin/sh
printf '%s\\n' "$*" >> "$CALLS"
if [ "$1" = api ]; then
  [ "$2" = "repos/synthetic/repo/releases/tags/$GITHUB_REF_NAME" ] || exit 9
  if [ "$TEST_STATUS" = 200 ]; then exit 0; fi
  echo "gh: failure (HTTP $TEST_STATUS)" >&2
  exit 1
fi
''',
        encoding='utf-8',
    )
    gh.chmod(0o755)
    calls = tmp_path / 'calls'
    result = subprocess.run(
        ['bash', '-e', '-c', script],
        cwd=tmp_path,
        env={
            **os.environ,
            'PATH': f'{tmp_path}:{os.environ["PATH"]}',
            'GH_REPO': 'synthetic/repo',
            'GITHUB_REF_NAME': tag,
            'TEST_STATUS': status,
            'CALLS': str(calls),
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert calls.read_text(encoding='utf-8').splitlines() == expected_calls


@pytest.mark.parametrize('tag', ['v2.0.0-rc1', 'v2.0.0'])
@pytest.mark.parametrize('status', ['403', 'network'])
def test_publish_stops_on_auth_or_network_error_for_both_rc_and_ga(tmp_path, tag, status):
    script = _extract_step_script('Publish GitHub Release assets')
    gh = tmp_path / 'gh'
    gh.write_text(
        '''#!/bin/sh
printf '%s\\n' "$*" >> "$CALLS"
if [ "$1" = api ]; then
  [ "$2" = "repos/synthetic/repo/releases/tags/$GITHUB_REF_NAME" ] || exit 9
  if [ "$TEST_STATUS" = network ]; then
    echo 'connection reset' >&2
  else
    echo "gh: failure (HTTP $TEST_STATUS)" >&2
  fi
  exit 1
fi
''',
        encoding='utf-8',
    )
    gh.chmod(0o755)
    calls = tmp_path / 'calls'
    result = subprocess.run(
        ['bash', '-e', '-c', script],
        cwd=tmp_path,
        env={
            **os.environ,
            'PATH': f'{tmp_path}:{os.environ["PATH"]}',
            'GH_REPO': 'synthetic/repo',
            'GITHUB_REF_NAME': tag,
            'TEST_STATUS': status,
            'CALLS': str(calls),
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert calls.read_text(encoding='utf-8').splitlines() == [
        f'api repos/synthetic/repo/releases/tags/{tag}'
    ]


def test_release_bundle_assembly_excludes_platform_metadata_files(tmp_path):
    import shutil
    import sys
    import tarfile

    repo = Path(__file__).resolve().parents[2]
    workflow = (repo / '.github/workflows/release.yml').read_text(encoding='utf-8')
    tail = workflow.split('      - name: Assemble self-contained bundle\n', 1)[1]
    body = tail.split('        run: |\n', 1)[1]
    lines = []
    for line in body.splitlines():
        if line and not line.startswith('          '):
            break
        lines.append(line)
    script = textwrap.dedent('\n'.join(lines)) + '\n'

    # Prepare synthetic repo tree matching the bundle assembly inputs with nested OS metadata.
    (tmp_path / 'rust/target/release').mkdir(parents=True)
    fake_deck = tmp_path / 'rust/target/release/deck'
    fake_deck.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    fake_deck.chmod(0o755)
    (tmp_path / 'dist/wheels').mkdir(parents=True)
    (tmp_path / 'dist/wheels/deck_tools-2.0.0-py3-none-any.whl').write_bytes(b'wheel')
    (tmp_path / 'deck-tools').mkdir(parents=True)
    (tmp_path / 'deck-tools/requirements.lock').write_text('lxml==6.1.3\n', encoding='utf-8')
    shutil.copytree(repo / 'deck-skill', tmp_path / 'deck-skill', symlinks=True)
    (tmp_path / 'deck-skill/.DS_Store').write_bytes(b'junk')
    (tmp_path / 'deck-skill/deck-content/.DS_Store').write_bytes(b'junk')
    (tmp_path / 'deck-skill/assets/._logo.svg').write_bytes(b'junk')
    (tmp_path / 'deck-skill/references/.keep').write_text('keep', encoding='utf-8')

    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'python3').symlink_to(sys.executable)
    result = subprocess.run(
        ['bash', '-e', '-c', script],
        cwd=tmp_path,
        env={
            **os.environ,
            'PATH': f'{bin_dir}:{os.environ["PATH"]}',
            'GITHUB_EVENT_NAME': 'push',
            'GITHUB_REF_TYPE': 'tag',
            'GITHUB_REF_NAME': 'v2.0.0-rc1',
            'TARGET': 'darwin-arm64',
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    archive = tmp_path / 'dist/deck-master-v2.0.0-rc1-darwin-arm64.tar.gz'
    assert archive.is_file()
    with tarfile.open(archive, 'r:gz') as tar:
        names = tar.getnames()
    basenames = [Path(n).name for n in names]
    assert '.DS_Store' not in basenames
    assert not any(b.startswith('._') for b in basenames)
    assert 'deck-skill/references/.keep' in names
    assert 'deck-skill/deck-master/SKILL.md' in names
    assert (tmp_path / 'deck-skill/.DS_Store').exists()
