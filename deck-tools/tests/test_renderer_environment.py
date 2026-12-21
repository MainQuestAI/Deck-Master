"""Renderer subprocesses must see the same full font configuration as fc-match."""
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from deck_tools import render as pipeline


@pytest.fixture
def renderer_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline.sys, 'platform', 'darwin')
    monkeypatch.delenv('FONTCONFIG_FILE', raising=False)
    monkeypatch.delenv('FONTCONFIG_PATH', raising=False)
    monkeypatch.setattr(pipeline, 'executable', lambda name: name)
    calls = []
    listing = {'stdout': b''}

    def run(args, **kwargs):
        calls.append((args, kwargs))
        if args[0] == 'fc-conflist':
            return SimpleNamespace(stdout=listing['stdout'])
        if args[0] == 'soffice':
            output = Path(args[args.index('--outdir') + 1])
            (output / 'deck.pdf').write_bytes(b'%PDF-fake')
        elif args[0] == 'pdftoppm':
            Path(args[-1] + '-1.png').write_bytes(b'fake PNG')
        return SimpleNamespace(stdout=b'')

    monkeypatch.setattr(pipeline, 'run', run)
    return calls, listing


def test_macos_render_children_use_full_active_host_config(tmp_path, renderer_calls):
    calls, listing = renderer_calls
    config = tmp_path / 'host fonts' / 'fonts.conf'
    config.parent.mkdir()
    config.write_text('<fontconfig/>')
    listing['stdout'] = (f'- /inactive/fonts.conf: Inactive\n'
                         f'+ {config.parent}/conf.d/10-hinting.conf: Hinting\n'
                         f'+ {config}: Default configuration file\n').encode()
    before = dict(os.environ)
    images = pipeline.render_deck(tmp_path / 'deck.pptx', tmp_path / 'out', fonts={})
    assert [image.name for image in images] == ['page-1.png']
    assert [args[0] for args, _ in calls] == ['fc-conflist', 'soffice', 'pdftoppm']
    for _, kwargs in calls[1:]:
        assert kwargs['env'] == {**before, 'FONTCONFIG_FILE': str(config)}
    assert dict(os.environ) == before


@pytest.mark.parametrize('platform,explicit', [
    ('linux', {}), ('win32', {}),
    ('darwin', {'FONTCONFIG_FILE': '/user/custom.conf'}),
    ('darwin', {'FONTCONFIG_PATH': '/user/configs'}),
])
def test_existing_environment_is_inherited_without_discovery(
        tmp_path, monkeypatch, renderer_calls, platform, explicit):
    calls, _ = renderer_calls
    monkeypatch.setattr(pipeline.sys, 'platform', platform)
    for key, value in explicit.items():
        monkeypatch.setenv(key, value)
    before = dict(os.environ)
    pipeline.render_deck(tmp_path / 'deck.pptx', tmp_path / 'out', fonts={})
    assert [args[0] for args, _ in calls] == ['soffice', 'pdftoppm']
    assert all(kwargs['env'] is None for _, kwargs in calls)
    assert dict(os.environ) == before


@pytest.mark.parametrize('listing', [b'', b'- /inactive/fonts.conf: Inactive\n',
    b'+ /one/fonts.conf: One\n+ /two/fonts.conf: Two\n',
    b'+ /missing/fonts.conf: Missing\n'])
def test_bad_discovery_stops_before_rendering(tmp_path, renderer_calls, listing):
    calls, response = renderer_calls
    response['stdout'] = listing
    with pytest.raises(pipeline.NeedsTool, match='FONTCONFIG_FILE') as caught:
        pipeline.render_deck(tmp_path / 'deck.pptx', tmp_path / 'out', fonts={})
    assert any('\u4e00' <= char <= '\u9fff' for char in str(caught.value))
    assert [args[0] for args, _ in calls] == ['fc-conflist']


def test_run_failure_diagnostics_capture_stdout_stderr_empty_truncation_redaction_and_timeout(tmp_path):
    import sys

    # 1. stdout-only failure (empty stderr) preserves tool name, exit code, and stdout error.
    stdout_only = tmp_path / 'fake-soffice-stdout'
    stdout_only.write_text(
        f"#!{sys.executable}\nimport sys\nprint('Error: source file could not be loaded')\nsys.exit(1)\n"
    )
    stdout_only.chmod(0o755)
    with pytest.raises(pipeline.RendererError) as err_out:
        pipeline.run([str(stdout_only)])
    msg_out = str(err_out.value)
    assert 'fake-soffice-stdout' in msg_out
    assert '1' in msg_out
    assert 'stdout' in msg_out
    assert 'could not be loaded' in msg_out
    assert 'no stderr' not in msg_out

    # 2. mixed stdout + stderr preserves usable summaries from both streams.
    mixed = tmp_path / 'fake-soffice-mixed'
    mixed.write_text(
        f"#!{sys.executable}\nimport sys\nprint('stdout hint line')\nprint('stderr failure line', file=sys.stderr)\nsys.exit(2)\n"
    )
    mixed.chmod(0o755)
    with pytest.raises(pipeline.RendererError) as err_mixed:
        pipeline.run([str(mixed)])
    msg_mixed = str(err_mixed.value)
    assert 'stderr' in msg_mixed and 'stderr failure line' in msg_mixed
    assert 'stdout' in msg_mixed and 'stdout hint line' in msg_mixed

    # 3. both streams empty states missing diagnostics without guessing root cause, and gives retry guidance.
    empty = tmp_path / 'fake-soffice-empty'
    empty.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(77)\n")
    empty.chmod(0o755)
    with pytest.raises(pipeline.RendererError) as err_empty:
        pipeline.run([str(empty)])
    msg_empty = str(err_empty.value)
    assert 'fake-soffice-empty' in msg_empty
    assert '77' in msg_empty
    assert '缺少诊断信息' in msg_empty
    assert 'deck doctor' in msg_empty

    # 4. oversized + sensitive paths/tokens are redacted and truncated.
    leaky = tmp_path / 'fake-soffice-leaky'
    leaky.write_text(
        f"#!{sys.executable}\nimport sys\n"
        "print('failed /Users/alice/private/deck.pptx /data/客户项目/2026/deck.pptx file:///tmp/lo-profile C:\\\\Users\\\\bob\\\\a.pptx \\\\\\\\srv\\\\share\\\\b.pptx Bearer secret_tok_99 sk-secretkey12345678 https://alice:pw@example.com/x?token=abc ' + 'Z' * 600)\n"
        "sys.exit(3)\n"
    )
    leaky.chmod(0o755)
    with pytest.raises(pipeline.RendererError) as err_leaky:
        pipeline.run([str(leaky)])
    msg_leaky = str(err_leaky.value)
    for forbidden in (
        '/Users/alice',
        '/data/客户项目/2026/deck.pptx',
        '/tmp/lo-profile',
        'C:\\Users\\bob',
        '\\\\srv\\share',
        'secret_tok_99',
        'sk-secretkey12345678',
        'alice:pw',
        'token=abc',
    ):
        assert forbidden not in msg_leaky, f"leaked {forbidden!r} in {msg_leaky!r}"
    assert '<local-path>' in msg_leaky
    assert '<redacted>' in msg_leaky
    assert '输出已截断' in msg_leaky
    # Non-path ratios and public URLs without credentials remain readable.
    assert '16/9' in pipeline.sanitize_diagnostic('ratio 16/9 on https://example.com/a/b')
    assert 'https://example.com/a/b' in pipeline.sanitize_diagnostic('ratio 16/9 on https://example.com/a/b')

    # 5. timeout reports tool name, limit, and actionable retry guidance.
    slow = tmp_path / 'fake-soffice-slow'
    slow.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(5)\n")
    slow.chmod(0o755)
    with pytest.raises(pipeline.RendererError) as err_timeout:
        pipeline.run([str(slow)], timeout=0.2)
    msg_timeout = str(err_timeout.value)
    assert 'fake-soffice-slow' in msg_timeout
    assert '超时' in msg_timeout
    assert '最小合成稿' in msg_timeout


def test_cli_render_exit_codes_distinguish_missing_tool_and_stdout_only_failure_without_path_leak(tmp_path, monkeypatch):
    import json
    import subprocess
    import sys

    from pptx import Presentation

    pptx_path = tmp_path / 'tiny.pptx'
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[6])
    prs.save(pptx_path)

    from hostenv import resolve_host_font

    family = resolve_host_font()
    svg_path = tmp_path / 'page.svg'
    svg_path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450">'
        f'<text x="20" y="60" font-family="{family}" font-size="28" data-atom-id="atom:p1:title">Hello</text>'
        '</svg>'
    )
    job_missing = tmp_path / 'job-missing.json'
    job_missing.write_text(
        json.dumps(
            {
                'output': str(tmp_path / 'out-missing'),
                'canvas': {'slide_width_in': 13.333, 'slide_height_in': 7.5},
                'pages': [{'id': 'p1', 'content': {'title': 'Hello'}, 'notes': '', 'svg': str(svg_path)}],
            }
        )
    )
    job_fail = tmp_path / 'job-fail.json'
    job_fail.write_text(
        json.dumps(
            {
                'output': str(tmp_path / 'out-fail'),
                'canvas': {'slide_width_in': 13.333, 'slide_height_in': 7.5},
                'pages': [{'id': 'p1', 'content': {'title': 'Hello'}, 'notes': '', 'svg': str(svg_path)}],
            }
        )
    )

    # Missing soffice -> exit 3.
    env_missing = {**os.environ, 'DECK_MASTER_SOFFICE': str(tmp_path / 'missing-soffice')}
    missing = subprocess.run(
        [sys.executable, '-m', 'deck_tools', 'check-page', str(job_missing)],
        capture_output=True,
        text=True,
        env=env_missing,
    )
    assert missing.returncode == 3

    # Failing soffice that only prints to stdout with a local path -> exit 4 and path redacted.
    fake_soffice = tmp_path / 'soffice'
    fake_soffice.write_text(
        f"#!{sys.executable}\nimport sys\nprint('Error converting /Users/alice/secret/deck.pptx')\nsys.exit(1)\n"
    )
    fake_soffice.chmod(0o755)
    env_fail = {**os.environ, 'DECK_MASTER_SOFFICE': str(fake_soffice)}
    failed = subprocess.run(
        [sys.executable, '-m', 'deck_tools', 'check-page', str(job_fail)],
        capture_output=True,
        text=True,
        env=env_fail,
    )
    assert failed.returncode == 4
    assert 'soffice' in failed.stderr
    assert 'Error converting' in failed.stderr
    assert '/Users/alice/secret/deck.pptx' not in failed.stderr
    assert '<local-path>' in failed.stderr


def test_normalize_image_svg_timeout_is_formatted_without_leaking_local_path(tmp_path, monkeypatch):
    import subprocess
    from deck_tools import __main__ as main_mod

    svg_path = tmp_path / 'secret-logo.svg'
    svg_path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>')
    out_path = tmp_path / 'logo.png'
    monkeypatch.setattr('deck_tools.render.executable', lambda _name: '/opt/fake/bin/rsvg-convert')

    def slow_run(cmd, **_kwargs):
        raise subprocess.TimeoutExpired(
            cmd=cmd,
            timeout=120,
            output=b'converting /Users/alice/private/logo.svg',
            stderr=b'',
        )

    monkeypatch.setattr(main_mod.subprocess, 'run', slow_run)
    with pytest.raises(pipeline.RendererError) as exc_info:
        main_mod._normalize_image({'svg': True, 'path': str(svg_path), 'output': str(out_path)})
    message = str(exc_info.value)
    assert 'rsvg-convert' in message
    assert '超时' in message
    assert str(svg_path) not in message
    assert '/Users/alice/private/logo.svg' not in message
    assert '/opt/fake/bin/rsvg-convert' not in message
    assert '<local-path>' in message



