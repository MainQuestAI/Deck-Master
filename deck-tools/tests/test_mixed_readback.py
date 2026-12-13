"""Mixed builds must preserve the checks of the corresponding single-page compiler."""

from pathlib import Path

import pytest
from PIL import Image

from deck_tools.compiler.svg import SvgError
from deck_tools.jobs import compile_job
from deck_tools.native import write_json
from hostenv import resolve_host_font


def job(tmp_path, text):
    family = resolve_host_font()
    svg = tmp_path / 's.svg'
    svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450">{text.format(font=family)}</svg>')
    return {'output': str(tmp_path / 'out'), 'canvas': {'slide_width_in': 13.333, 'slide_height_in': 7.5},
        'pages': [{'id': 's', 'content': {'title': 'AlphaBeta', 'body_blocks': [{'type': 'paragraph', 'id': 'body', 'text': 'Other'}]}, 'notes': '', 'svg': str(svg)}]}


def add_native(tmp_path, config):
    plan = tmp_path / 'plan.json'
    write_json(plan, {'schema': 'deck.native_plan.v1', 'page': 'n', 'background': 'FFFFFF', 'canvas_px': {'w': 800, 'h': 450},
        'ops': [{'op': 'text', 'text': 'Native', 'atom_id': 'atom:n:title', 'bbox': [20, 20, 500, 60], 'size': 30, 'font': resolve_host_font()}]})
    config['pages'].insert(0, {'id': 'n', 'content': {'title': 'Native'}, 'notes': '', 'plan': str(plan)})
    config['output'] = str(tmp_path / 'mixed')


@pytest.mark.parametrize("mixed", [False, True])
def test_page_assets_override_global_assets_even_when_empty(tmp_path, mixed):
    config = job(tmp_path,
        '<image href="logo" x="40" y="200" width="40" height="40"/>'
        '<text x="30" y="70" font-family="{font}" font-size="32" data-atom-id="atom:s:title">AlphaBeta</text>'
        '<text x="30" y="160" font-family="{font}" font-size="24" data-atom-id="atom:s:block:body:text">Other</text>')
    logo = tmp_path / "logo.png"
    Image.new("RGB", (12, 12), "teal").save(logo)
    page = config["pages"][0]
    page["assets"] = {"logo": str(logo)}
    if mixed:
        add_native(tmp_path, config)
    assert compile_job(config)["findings"]["status"] == "pass"
    config["assets"] = page["assets"]
    page["assets"] = {}
    with pytest.raises(SvgError) as error:
        compile_job(config)
    assert error.value.diagnostic["page_id"] == "s"
    assert error.value.diagnostic["feature"] == "image_href"


@pytest.mark.parametrize('style', ['fill-opacity="0"', 'font-size="2"'])
def test_mixed_svg_keeps_unreadable_text_failures(tmp_path, style):
    size = '' if 'font-size' in style else 'font-size="32"'
    config = job(tmp_path, f'<text x="30" y="70" font-family="{{font}}" {size} {style} data-atom-id="atom:s:title">AlphaBeta</text>'
        '<text x="30" y="160" font-family="{font}" font-size="24" data-atom-id="atom:s:block:body:text">Other</text>')
    pure = compile_job(config)['findings']
    add_native(tmp_path, config)
    mixed = compile_job(config)['findings']
    assert pure['status'] == mixed['status'] == 'fail'
    assert {item['code'] for item in pure['findings']} == {item['code'] for item in mixed['findings']}


def test_mixed_svg_reads_interleaved_fragments_before_names_are_cleaned(tmp_path):
    config = job(tmp_path,
        '<text x="30" y="70" font-family="{font}" font-size="32" data-atom-id="atom:s:title">Alpha</text>'
        '<text x="30" y="160" font-family="{font}" font-size="24" data-atom-id="atom:s:block:body:text">Other</text>'
        '<text x="150" y="70" font-family="{font}" font-size="32" data-atom-id="atom:s:title">Beta</text>')
    pure = compile_job(config)['findings']
    add_native(tmp_path, config)
    mixed = compile_job(config)['findings']
    assert pure['status'] == 'pass', pure
    assert mixed['status'] == 'pass', mixed
