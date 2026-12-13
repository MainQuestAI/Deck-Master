"""T11/AC-K11 render evidence: SVG and PPT are each rendered with the real
toolchain (rsvg-convert; soffice+pdftoppm) and the PNGs are checked for
semantic foreground content, not mere existence."""
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from deck_tools.compiler import CompileOptions, SvgInput, compile_deck
from deck_tools.render import NeedsTool, executable, render_deck, run

REQUIRED_TOOLS = ('rsvg-convert', 'soffice', 'pdftoppm', 'fc-match')


def resolve_font():
    from hostenv import host_fonts
    return host_fonts()


def assert_real_rendering(png_path):
    assert png_path.is_file() and png_path.stat().st_size > 0
    with Image.open(png_path) as image:
        assert image.size[0] > 50 and image.size[1] > 50
        gray = image.convert('L')
        lo, hi = gray.getextrema()
        # Foreground content present: the frame is not a single flat color.
        assert hi - lo > 20, f'{png_path.name} looks blank (extrema {lo},{hi})'
        assert len(image.convert('RGB').getcolors(maxcolors=1_000_000) or []) > 2


@pytest.mark.render
def test_renderers_available_on_this_machine():
    missing = [tool for tool in REQUIRED_TOOLS if shutil.which(
        __import__('os').environ.get('DECK_MASTER_' + tool.upper().replace('-', '_'), tool)) is None]
    assert missing == [], f'renderers missing on this machine: {missing}'


@pytest.mark.render
def test_svg_renders_with_rsvg_convert(tmp_path, resolvable_font_family):
    # SVG side of AC-K11: real rasterisation with rsvg-convert.
    svg = tmp_path / 'slide.svg'
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
                   '<rect width="200" height="100" fill="#ffffff"/>'
                   '<rect x="20" y="20" width="80" height="60" fill="#c00000"/>'
                   f'<text x="120" y="60" font-family="{resolvable_font_family}" font-size="18">渲染</text>'
                   '</svg>')
    png = tmp_path / 'slide.png'
    run([executable('rsvg-convert'), str(svg), '-o', str(png)])
    assert_real_rendering(png)


@pytest.mark.render
def test_ppt_renders_with_soffice_pdftoppm_chain(tmp_path, resolvable_font_family):
    # PPT side of AC-K11: real compile, then the render_deck chain
    # (soffice -> pdf -> pdftoppm) with semantic PNG evidence per slide.
    fonts = {resolvable_font_family: resolve_font()[resolvable_font_family]}
    svg = tmp_path / 'page.svg'
    svg.write_text('<svg viewBox="0 0 200 100"><rect width="200" height="100" fill="#ffffff"/>'
                   '<rect x="20" y="20" width="80" height="60" fill="#003399"/>'
                   f'<text x="120" y="60" font-family="{resolvable_font_family}" font-size="18">渲染证据</text>'
                   '</svg>')
    compiled = compile_deck([SvgInput('p1', svg)], CompileOptions(width_px=200, height_px=100, fonts=fonts),
                            tmp_path / 'compiled')
    renders = render_deck(compiled.pptx_path, tmp_path / 'rendered', fonts=fonts)
    assert len(renders) == 1
    assert_real_rendering(renders[0])


def test_missing_renderer_is_reported_not_silent(tmp_path, monkeypatch):
    # AC-K11: with renderers unavailable the pipeline reports NeedsTool
    # (recorded upstream as not evaluated) instead of fabricating previews.
    monkeypatch.setenv('PATH', '')
    for tool in REQUIRED_TOOLS:
        monkeypatch.delenv('DECK_MASTER_' + tool.upper().replace('-', '_'), raising=False)
        with pytest.raises(NeedsTool, match=tool):
            executable(tool)


def test_missing_soffice_names_the_install_and_forbids_bypass(monkeypatch):
    monkeypatch.setenv('PATH', '')
    monkeypatch.delenv('DECK_MASTER_SOFFICE', raising=False)
    with pytest.raises(NeedsTool, match='soffice') as caught:
        executable('soffice')
    text = str(caught.value)
    assert 'LibreOffice' in text
    assert 'brew install --cask libreoffice' in text
    assert 'DECK_MASTER_SOFFICE' in text
    assert 'SVG' not in text
    assert 'compile_job' in text
    assert 'deck build' in text
    assert 'deck export pptx' in text


def test_missing_pdftoppm_points_to_poppler_and_the_active_override(monkeypatch, tmp_path):
    from deck_tools import doctor

    missing = str(tmp_path / 'unavailable')
    monkeypatch.setenv('DECK_MASTER_PDFTOPPM', missing)
    monkeypatch.setattr(doctor, 'renderer_environment', lambda: None)
    with pytest.raises(NeedsTool) as caught:
        executable('pdftoppm')
    report = doctor.diagnose([])
    entry = next(item for item in report['checks'] if item['name'] == 'pdftoppm')
    assert report['status'] == 'needs_tool'
    assert not entry['available']
    for message in (str(caught.value), entry['detail']):
        assert 'pdftoppm' in message and 'DECK_MASTER_PDFTOPPM' in message
        assert 'brew install poppler' in message and 'poppler-utils' in message
        assert missing not in message
