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


@pytest.mark.parametrize('failure', ['missing_tool', 'renderer_error'])
def test_mixed_svg_png_fallback_warnings_distinguish_two_pages_with_same_icon_part(tmp_path, monkeypatch, failure):
    import importlib
    from deck_tools.render import NeedsTool, RendererError

    native_generate = importlib.import_module('deck_tools.native.generate')

    config = job(
        tmp_path,
        '<text x="30" y="70" font-family="{font}" font-size="32" data-atom-id="atom:s:title">AlphaBeta</text>'
        '<text x="30" y="160" font-family="{font}" font-size="24" data-atom-id="atom:s:block:body:text">Other</text>',
    )
    family = resolve_host_font()
    for page_id in ('n1', 'n2'):
        plan_path = tmp_path / f'{page_id}.json'
        write_json(
            plan_path,
            {
                'schema': 'deck.native_plan.v1',
                'page': page_id,
                'background': 'FFFFFF',
                'canvas_px': {'w': 800, 'h': 450},
                'ops': [
                    {'op': 'shape', 'type': 'rect', 'bbox': [0, 0, 800, 90], 'fill': 'F4F6F9'},
                    {'op': 'shape', 'type': 'rect', 'bbox': [20, 120, 300, 120], 'fill': 'EEF2F7'},
                    {'op': 'shape', 'type': 'rect', 'bbox': [340, 120, 300, 120], 'fill': 'EEF2F7'},
                    {'op': 'text', 'text': f'Title {page_id}', 'atom_id': f'atom:{page_id}:title', 'bbox': [20, 20, 500, 50], 'size': 28, 'font': family},
                    {'op': 'icon', 'icon_id': 'tabler-outline/check', 'bbox': [40, 140, 32, 32], 'color': '1B365D'},
                ],
            },
        )
        config['pages'].append({'id': page_id, 'content': {'title': f'Title {page_id}'}, 'notes': '', 'plan': str(plan_path)})
    config['output'] = str(tmp_path / f'mixed-fallback-{failure}')

    native_generate._render_svg_png_cached.cache_clear()
    if failure == 'missing_tool':
        def fail_render(_svg, _extent):
            raise NeedsTool('找不到 rsvg-convert')
    else:
        def fail_render(_svg, _extent):
            raise RendererError('rsvg-convert exited 1')
    monkeypatch.setattr(native_generate, '_render_svg_png', fail_render)

    report = compile_job(config)['findings']
    warnings = [w for w in report.get('warnings', []) if w.get('code') == 'svg_png_fallback']
    assert len(warnings) == 2
    assert [(w['page_id'], w['part']) for w in warnings] == [('n1', 'native_4'), ('n2', 'native_4')]
    assert all(w['detail'] for w in warnings)


def test_mixed_readback_locates_occluded_native_title_with_real_slide_index(tmp_path):
    config = job(
        tmp_path,
        '<text x="30" y="70" font-family="{font}" font-size="32" data-atom-id="atom:s:title">AlphaBeta</text>'
        '<text x="30" y="160" font-family="{font}" font-size="24" data-atom-id="atom:s:block:body:text">Other</text>',
    )
    family = resolve_host_font()
    clean_plan = tmp_path / 'n1.json'
    write_json(
        clean_plan,
        {
            'schema': 'deck.native_plan.v1',
            'page': 'n1',
            'background': 'FFFFFF',
            'canvas_px': {'w': 800, 'h': 450},
            'ops': [
                {'op': 'shape', 'type': 'rect', 'bbox': [10, 10, 540, 80], 'fill': 'EEF2F7'},
                {'op': 'text', 'text': 'Native Clean', 'atom_id': 'atom:n1:title', 'bbox': [20, 20, 500, 60], 'size': 30, 'font': family},
            ],
        },
    )
    occluded_plan = tmp_path / 'n2.json'
    write_json(
        occluded_plan,
        {
            'schema': 'deck.native_plan.v1',
            'page': 'n2',
            'background': 'FFFFFF',
            'canvas_px': {'w': 800, 'h': 450},
            'ops': [
                {'op': 'text', 'text': 'Native Hidden', 'atom_id': 'atom:n2:title', 'bbox': [20, 20, 500, 60], 'size': 30, 'font': family},
                {'op': 'shape', 'type': 'rect', 'bbox': [10, 10, 540, 80], 'fill': '1B365D'},
            ],
        },
    )
    # Slide 1: SVG 's', Slide 2: clean native 'n1', Slide 3: occluded native 'n2'
    config['pages'].append({'id': 'n1', 'content': {'title': 'Native Clean'}, 'notes': '', 'plan': str(clean_plan)})
    config['pages'].append({'id': 'n2', 'content': {'title': 'Native Hidden'}, 'notes': '', 'plan': str(occluded_plan)})
    config['output'] = str(tmp_path / 'mixed-occlusion')

    result = compile_job(config)
    report = result['findings']
    assert report['status'] == 'fail'
    occluded = [item for item in report['findings'] if item['code'] == 'title_occluded']
    assert len(occluded) == 1
    assert occluded[0]['page_id'] == 'n2'
    assert occluded[0]['slide'] == 3
    assert occluded[0]['element'] == 'native_1'
    assert Path(result['pptx']).is_file()
