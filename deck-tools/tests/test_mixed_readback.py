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


def _make_4x3_template(path: Path) -> Path:
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    prs.slide_width = Inches(10)
    prs.slide_height = Inches(7.5)
    prs.save(path)
    return path


def _flush_native_page(tmp_path: Path, pid: str, family: str) -> dict:
    plan_path = tmp_path / f'{pid}-flush.json'
    write_json(
        plan_path,
        {
            'schema': 'deck.native_plan.v1',
            'page': pid,
            'background': 'FFFFFF',
            'canvas_px': {'w': 800, 'h': 450},
            'ops': [
                {'op': 'shape', 'type': 'rect', 'bbox': [0, 0, 800, 90], 'fill': 'EEF2F7'},
                {'op': 'shape', 'type': 'rect', 'bbox': [400, 90, 400, 180], 'fill': 'F7F9FC'},
                {'op': 'text', 'text': f'Title {pid}', 'atom_id': f'atom:{pid}:title', 'bbox': [20, 20, 500, 50], 'size': 28, 'font': family},
                {
                    'op': 'table',
                    'font': family,
                    'bbox': [0, 300, 800, 150],
                    'col_widths': [300, 500],
                    'row_heights': [70, 80],
                    'cells': [
                        [
                            {'atom_id': f'atom:{pid}:column:tbl:k:label', 'text': '项'},
                            {'atom_id': f'atom:{pid}:column:tbl:v:label', 'text': '值'},
                        ],
                        [
                            {'atom_id': f'atom:{pid}:cell:tbl:r1:k:display_text', 'text': '甲'},
                            {'atom_id': f'atom:{pid}:cell:tbl:r1:v:display_text', 'text': '100'},
                        ],
                    ],
                },
            ],
        },
    )
    return {
        'id': pid,
        'content': {
            'title': f'Title {pid}',
            'body_blocks': [
                {
                    'type': 'table',
                    'id': 'tbl',
                    'columns': [{'id': 'k', 'label': '项'}, {'id': 'v', 'label': '值'}],
                    'rows': [{'id': 'r1', 'cells': [{'column_id': 'k', 'display_text': '甲'}, {'column_id': 'v', 'display_text': '100'}]}],
                }
            ],
        },
        'notes': f'notes-{pid}',
        'plan': str(plan_path),
    }


def test_native_bounds_flush_edges_templates_mixed_and_overflow(tmp_path):
    import zipfile
    from lxml import etree
    from deck_tools.native import assemble, readback as native_readback
    from deck_tools.readback_core import DRAWING_NS

    family = resolve_host_font()
    template = _make_4x3_template(tmp_path / 'theme-4x3.pptx')
    n1 = _flush_native_page(tmp_path, 'n1', family)

    # 1. Pure native flush-edge shape + flush-bottom table pass on both default 16:9 and 4:3 template.
    default_res = assemble({
        'work': str(tmp_path / 'native-default'),
        'canvas': {'slide_width_in': 13.333, 'slide_height_in': 7.5},
        'pages': [n1],
    })
    assert default_res['findings']['status'] == 'pass', default_res['findings']
    assert default_res['findings']['findings'] == []

    tmpl_res = assemble({
        'work': str(tmp_path / 'native-4x3'),
        'theme': str(template),
        'pages': [n1],
    })
    assert tmpl_res['findings']['status'] == 'pass', tmpl_res['findings']
    assert tmpl_res['findings']['findings'] == []

    # 2. Push one shape past right edge and one table past bottom edge in the built PPTX -> both flagged.
    mutated = tmp_path / 'mutated.pptx'
    with zipfile.ZipFile(tmpl_res['pptx']) as src, zipfile.ZipFile(mutated, 'w', zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == 'ppt/slides/slide1.xml':
                root = etree.fromstring(data)
                sp_tree = root.find('p:cSld/p:spTree', DRAWING_NS)
                shapes = sp_tree.findall('p:sp', DRAWING_NS)
                shapes[1].find('p:spPr/a:xfrm/a:off', DRAWING_NS).set('x', '9000000')
                table = sp_tree.find('p:graphicFrame', DRAWING_NS)
                table.find('p:xfrm/a:off', DRAWING_NS).set('y', '6500000')
                data = etree.tostring(root, xml_declaration=True, encoding='UTF-8')
            dst.writestr(info, data)
    mutated_report = native_readback(mutated, [n1])
    assert mutated_report['status'] == 'fail'
    outside = [f for f in mutated_report['findings'] if f['code'] == 'shape_outside_slide']
    assert len(outside) == 2
    assert all(f['page_id'] == 'n1' and f['slide'] == [9_144_000, 6_858_000] for f in outside)
    assert len({f['element'] for f in outside}) == 2

    # 3. Mixed build with 4:3 template: SVG slide 1 overflows once (no duplicate), native slide 2 is clean.
    mixed_cfg = job(
        tmp_path,
        '<rect id="svg_overflow" x="760" y="20" width="120" height="40" fill="#1b365d"/>'
        '<text x="30" y="70" font-family="{font}" font-size="32" data-atom-id="atom:s:title">AlphaBeta</text>'
        '<text x="30" y="160" font-family="{font}" font-size="24" data-atom-id="atom:s:block:body:text">Other</text>',
    )
    mixed_cfg['pages'][0]['notes'] = 'svg-note'
    mixed_cfg['pages'].append(n1)
    mixed_cfg['theme'] = str(template)
    mixed_cfg['output'] = str(tmp_path / 'mixed-4x3')
    mixed_report = compile_job(mixed_cfg)['findings']
    outside_mixed = [f for f in mixed_report['findings'] if f['code'] == 'shape_outside_slide']
    assert len(outside_mixed) == 1
    assert outside_mixed[0]['page_id'] == 's'
    assert outside_mixed[0]['element'] == 'svg_overflow'
    assert not any(f['code'] == 'speaker_notes_mismatch' for f in mixed_report['findings'])


@pytest.mark.render
def test_native_bounds_render_default_and_4x3_template(tmp_path):
    from deck_tools.native import assemble

    family = resolve_host_font()
    template = _make_4x3_template(tmp_path / 'render-4x3.pptx')
    n1 = _flush_native_page(tmp_path, 'n1', family)

    res_default = assemble({
        'work': str(tmp_path / 'render-default'),
        'canvas': {'slide_width_in': 13.333, 'slide_height_in': 7.5},
        'pages': [n1],
        'preview': True,
    })
    res_4x3 = assemble({
        'work': str(tmp_path / 'render-4x3-out'),
        'theme': str(template),
        'pages': [n1],
        'preview': True,
    })
    assert res_default['findings']['status'] == 'pass'
    assert res_4x3['findings']['status'] == 'pass'
    with Image.open(res_default['render_pngs'][0]) as im_def, Image.open(res_4x3['render_pngs'][0]) as im_4x3:
        assert im_def.width / im_def.height > 1.7
        assert 1.3 < im_4x3.width / im_4x3.height < 1.36


def test_mixed_build_preserves_bound_rect_arrow_connections_after_sanitize(tmp_path):
    import zipfile
    from lxml import etree
    from deck_tools.native.plan import NS

    family = resolve_host_font()
    config = job(
        tmp_path,
        '<text x="30" y="70" font-family="{font}" font-size="32" data-atom-id="atom:s:title">AlphaBeta</text>'
        '<text x="30" y="160" font-family="{font}" font-size="24" data-atom-id="atom:s:block:body:text">Other</text>',
    )
    plan_path = tmp_path / 'bound-native.json'
    write_json(
        plan_path,
        {
            'schema': 'deck.native_plan.v1',
            'page': 'n1',
            'background': 'FFFFFF',
            'canvas_px': {'w': 800, 'h': 450},
            'ops': [
                {
                    'op': 'arrow',
                    'start': [220, 200],
                    'end': [440, 200],
                    'from': {'ref': 'left_card', 'site': 'right'},
                    'to': {'ref': 'right_card', 'site': 'left'},
                    'color': '1B365D',
                    'width': 2,
                    'arrowheads': {'end': 'triangle'},
                },
                {'op': 'shape', 'id': 'left_card', 'type': 'rect', 'bbox': [40, 150, 180, 100], 'fill': 'EEF2F7'},
                {'op': 'shape', 'id': 'right_card', 'type': 'roundRect', 'bbox': [440, 150, 180, 100], 'fill': 'EEF2F7'},
                {'op': 'arrow', 'start': [40, 320], 'end': [220, 320], 'color': '555555', 'width': 1},
                {'op': 'text', 'text': 'Native Flow', 'atom_id': 'atom:n1:title', 'bbox': [40, 20, 400, 50], 'size': 28, 'font': family},
            ],
        },
    )
    config['pages'].append({'id': 'n1', 'content': {'title': 'Native Flow'}, 'notes': '', 'plan': str(plan_path)})
    config['output'] = str(tmp_path / 'mixed-arrows')

    result = compile_job(config)
    assert result['findings']['status'] == 'pass', result['findings']
    with zipfile.ZipFile(result['pptx']) as archive:
        # Slide 1 is SVG 's', Slide 2 is native 'n1'.
        root = etree.fromstring(archive.read('ppt/slides/slide2.xml'))
    sp_tree = root.find('p:cSld/p:spTree', NS)
    shapes = sp_tree.findall('p:sp', NS)
    cxns = sp_tree.findall('p:cxnSp', NS)
    assert len(cxns) == 2
    shape_ids = [sp.find('p:nvSpPr/p:cNvPr', NS).get('id') for sp in shapes]
    # Bound arrow (first connector) references the two rectangles; free arrow (second) has no bindings.
    st = cxns[0].find('p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn', NS)
    en = cxns[0].find('p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn', NS)
    assert st is not None and en is not None
    assert st.attrib == {'id': shape_ids[0], 'idx': '3'}
    assert en.attrib == {'id': shape_ids[1], 'idx': '1'}
    assert cxns[1].find('p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn', NS) is None
    assert cxns[1].find('p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn', NS) is None
