"""Synthetic file-only reconstruction, including the actual Node generator."""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import zipfile

from lxml import etree
from PIL import Image, ImageDraw
from pptx import Presentation
import pytest

from deck_tools import native
from deck_tools.atoms import visible_atoms
from deck_tools.compiler.native import notes_records
from deck_tools.sanitize import OperationError, pptx as sanitize_pptx
from deck_tools.render import RendererError
from deck_tools.jobs import projection
from deck_tools.vendor.cyberppt.test_select_icon import SelectIconTests  # noqa: F401


@pytest.fixture
def sample(tmp_path):
    directory = tmp_path / 'native' / 'p1'
    directory.mkdir(parents=True)
    source = tmp_path / 'source.png'
    image = Image.new('RGB', (800, 450), 'white')
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 80, 200, 200), fill='#225588')
    image.save(source)
    asset = directory / 'assets' / 'sample.png'
    asset.parent.mkdir()
    image.crop((10, 80, 110, 180)).save(asset)
    page = {'id': 'p1', 'content': {'title': '合成方案', 'body_blocks': [
        {'id': 'matrix', 'type': 'table', 'columns': [{'id': 'a', 'label': '合成项目'}, {'id': 'b', 'label': '合成数值'}],
         'rows': [{'id': 'one', 'cells': [{'column_id': 'a', 'display_text': '试验甲'}, {'column_id': 'b', 'display_text': '42'}]}]}]},
        'notes': '合成讲稿第一行\n合成讲稿第二行', 'source_image': str(source), 'plan': str(directory / 'plan.json')}
    atoms = visible_atoms(projection(page))
    cell = lambda a: {'text': a['text'], 'atom_id': a['atom_id']}
    plan = {'schema': 'deck.native_plan.v1', 'page': 'p1', 'canvas_px': {'w': 800, 'h': 450}, 'background': 'FFFFFF', 'ops': [
        {'op': 'shape', 'type': 'rect', 'bbox': [10, 10, 600, 50], 'fill': 'CCDDEE', 'line': {'color': '225588', 'width': 2}, 'radius': 8, 'flip': {'h': True}},
        {'op': 'text', **cell(atoms[0]), 'bbox': [20, 15, 500, 40], 'size': 28, 'color': '225588', 'weight': 'bold', 'align': 'left', 'valign': 'center'},
        {'op': 'icon', 'icon_id': 'tabler-outline/anchor', 'bbox': [650, 10, 40, 40], 'color': '225588'},
        {'op': 'image', 'file': 'assets/sample.png', 'bbox': [650, 70, 100, 100]},
        {'op': 'arrow', 'start': [620, 200], 'end': [720, 220], 'color': '225588', 'width': 2, 'arrowheads': {'end': 'triangle'}},
        {'op': 'table', 'bbox': [20, 100, 550, 120], 'col_widths': [350, 200], 'row_heights': [45, 75], 'size': 18, 'valign': 'center',
         'header_style': {'fill': '225588', 'color': 'FFFFFF', 'weight': 'bold', 'valign': 'center'},
         'cells': [[cell(atoms[1]), cell(atoms[2])], [cell(atoms[3]), cell(atoms[4])]]},
        {'op': 'shape', 'type': 'custom', 'bbox': [20, 260, 550, 60], 'points': [[550, 0], [550, 45], [530, 60], [20, 60], [0, 45], [0, 0]],
         'fill': 'none', 'line': {'color': '225588', 'width': 2, 'arrowheads': {'end': 'triangle'}}},
    ]}
    native.write_json(page['plan'], plan)
    return tmp_path, page, plan


def _second_page(page, plan):
    second = {**page, 'id': 'p2', 'plan': str(Path(page['plan']).with_name('second.json')),
              'notes': '整套第二页合成讲稿'}
    atoms = dict(zip(
        (a['atom_id'] for a in visible_atoms(projection(page))),
        (a['atom_id'] for a in visible_atoms(projection(second))), strict=True))
    plan = deepcopy(plan)
    plan['page'] = second['id']
    for op in plan['ops']:
        items = [cell for row in op['cells'] for cell in row] if op['op'] == 'table' else [op]
        for item in items:
            if 'atom_id' in item:
                item['atom_id'] = atoms[item['atom_id']]
    native.write_json(second['plan'], plan)
    return second


def test_validate_plan_covers_current_content(sample):
    _, page, plan = sample
    assert native.validate_plan(plan, page) == {'page': 'p1', 'atoms': 5}


def test_canvas_not_original_warns_only_when_pixels_differ(tmp_path):
    source = tmp_path / 'source.png'
    Image.new('RGB', (1672, 941), 'white').save(source)
    page, plan = _plan(
        {'title': '合成页'},
        [_text('atom:p1:title', '合成页', [20, 20, 400, 40])],
    )
    page['source_image'] = str(source)
    plan['canvas_px'] = {'w': 1280, 'h': 720}
    result = native.validate_plan(plan, page)
    assert [item['code'] for item in result['warnings']] == ['canvas_not_original']
    warning = result['warnings'][0]
    assert warning['level'] == 'warning'
    assert warning['plan_px'] == {'w': 1280, 'h': 720}
    assert warning['image_px'] == {'w': 1672, 'h': 941}
    plan['canvas_px'] = {'w': 1672, 'h': 941}
    matched = native.validate_plan(plan, page)
    assert 'canvas_not_original' not in [item['code'] for item in matched.get('warnings', [])]
    assert 'warnings' not in matched
    plan['canvas_px'] = {'w': 1280, 'h': 720}
    page['source_image'] = str(tmp_path / 'missing.png')
    skipped = native.validate_plan(plan, page)
    assert 'canvas_not_original' not in [item['code'] for item in skipped.get('warnings', [])]
    unread = tmp_path / 'notes.txt'
    unread.write_text('not an image', encoding='utf-8')
    page['source_image'] = str(unread)
    skipped = native.validate_plan(plan, page)
    assert 'canvas_not_original' not in [item['code'] for item in skipped.get('warnings', [])]


def _plan(content, ops, omitted=None):
    plan = {
        'schema': 'deck.native_plan.v1', 'page': 'p1',
        'canvas_px': {'w': 800, 'h': 450}, 'background': 'FFFFFF', 'ops': ops,
    }
    if omitted is not None:
        plan['omitted'] = omitted
    return {'id': 'p1', 'content': content, 'notes': ''}, plan


def _text(atom_id, text, bbox, size=24, **extra):
    return {'op': 'text', 'text': text, 'atom_id': atom_id, 'bbox': bbox, 'size': size,
            'color': '225588', **extra}


def _warning_codes(page, plan):
    result = native.validate_plan(plan, page)
    return result, [item['code'] for item in result.get('warnings', [])]


def test_fragment_points_to_text_op_and_accepts_independent_label():
    page, plan = _plan(
        {'title': '接单后进入排队'},
        [
            _text('atom:p1:title', '接单后进入排队', [20, 20, 300, 40]),
            _text('atom:p1:title', '排队', [20, 80, 100, 40]),
        ],
    )
    with pytest.raises(ValueError) as error:
        native.validate_plan(plan, page)
    assert 'ops[1]' in str(error.value)
    assert 'atom:p1:title' in str(error.value)

    page['content']['labels'] = [{'id': 'queue', 'text': '排队'}]
    plan['ops'][1]['atom_id'] = 'atom:p1:label:queue:text'
    native.validate_plan(plan, page)


def test_cell_mismatch_points_to_row_column_and_atom(sample):
    _, page, plan = sample
    index = next(i for i, op in enumerate(plan['ops']) if op['op'] == 'table')
    cell = plan['ops'][index]['cells'][1][1]
    cell['text'] = '4'
    with pytest.raises(ValueError) as error:
        native.validate_plan(plan, page)
    assert f'ops[{index}].cells[1][1]' in str(error.value)
    assert cell['atom_id'] in str(error.value)


def test_repeated_long_atom_warns_and_keeps_exit_code(tmp_path):
    sentence = '一二三 四五六七八'
    page, plan = _plan(
        {'title': '合成页', 'body_blocks': [{'id': 'note', 'type': 'paragraph', 'text': sentence}]},
        [
            _text('atom:p1:title', '合成页', [20, 20, 300, 40]),
            _text('atom:p1:block:note:text', sentence, [20, 80, 400, 40]),
            _text('atom:p1:block:note:text', sentence, [20, 140, 400, 40]),
        ],
    )
    result, codes = _warning_codes(page, plan)
    assert codes == ['repeated_atom']
    assert result['warnings'][0]['level'] == 'warning'
    assert result['warnings'][0]['count'] == 2
    assert result['warnings'][0]['atom_id'] == 'atom:p1:block:note:text'
    plan['ops'][2]['repeat'] = True
    result, codes = _warning_codes(page, plan)
    assert codes == []
    assert 'warnings' not in result
    job = tmp_path / 'job.json'
    native.write_json(tmp_path / 'plan.json', plan)
    page['plan'] = str(tmp_path / 'plan.json')
    plan['ops'][2].pop('repeat')
    native.write_json(page['plan'], plan)
    native.write_json(job, {'page': page})
    completed = subprocess.run(
        [sys.executable, '-m', 'deck_tools', 'validate-plan', str(job)],
        capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 0, completed.stderr
    answer = json.loads(completed.stdout)
    assert [item['code'] for item in answer['warnings']] == ['repeated_atom']


def test_short_repeat_and_per_card_column_titles_are_not_repeated_atoms():
    label = '合成列的分组标题'
    left = '左侧卡片里的合成说明'
    right = '右侧卡片里的合成说明'
    page, plan = _plan(
        {'title': '短名', 'body_blocks': [{
            'id': 'matrix', 'type': 'table',
            'columns': [{'id': 'name', 'label': label}],
            'rows': [
                {'id': 'left', 'cells': [{'column_id': 'name', 'display_text': left}]},
                {'id': 'right', 'cells': [{'column_id': 'name', 'display_text': right}]},
            ],
        }]},
        [
            _text('atom:p1:title', '短名', [20, 16, 200, 36]),
            _text('atom:p1:title', '短名', [240, 16, 200, 36]),
            _text('atom:p1:column:matrix:name:label', label, [160, 70, 200, 30], size=22),
            _text('atom:p1:column:matrix:name:label', label, [480, 70, 200, 30], size=22),
            _text('atom:p1:cell:matrix:left:name:display_text', left, [160, 120, 200, 40], size=28),
            _text('atom:p1:cell:matrix:right:name:display_text', right, [480, 120, 200, 40], size=28),
        ],
    )
    result, codes = _warning_codes(page, plan)
    assert codes == []
    assert 'warnings' not in result
    plan['ops'][3]['bbox'] = [160, 110, 200, 30]
    result, codes = _warning_codes(page, plan)
    assert codes == ['repeated_atom']
    assert result['warnings'][0]['atom_id'] == 'atom:p1:column:matrix:name:label'


def test_card_above_table_can_mark_the_second_drawing():
    sentence = '上图和下表各画一次的合成句子'
    page, plan = _plan(
        {'title': '合成页', 'body_blocks': [{
            'id': 'matrix', 'type': 'table',
            'columns': [{'id': 'item', 'label': '项目'}],
            'rows': [{'id': 'one', 'cells': [{'column_id': 'item', 'display_text': sentence}]}],
        }]},
        [
            _text('atom:p1:title', '合成页', [20, 16, 300, 36]),
            _text('atom:p1:cell:matrix:one:item:display_text', sentence, [40, 70, 360, 40]),
            {'op': 'table', 'bbox': [40, 200, 360, 80], 'col_widths': [360], 'row_heights': [36, 44],
             'cells': [[
                 {'text': '项目', 'atom_id': 'atom:p1:column:matrix:item:label'},
             ], [
                 {'text': sentence, 'atom_id': 'atom:p1:cell:matrix:one:item:display_text'},
             ]]},
        ],
    )
    _result, codes = _warning_codes(page, plan)
    assert codes == ['repeated_atom']
    plan['ops'][1]['repeat'] = True
    _result, codes = _warning_codes(page, plan)
    assert codes == []


def test_orphan_column_label_warns_for_a_small_label_over_separate_groups():
    left = '左侧卡片标题'
    right = '右侧卡片标题'
    content = {'title': '合成页', 'body_blocks': [{
        'id': 'matrix', 'type': 'table',
        'columns': [{'id': 'name', 'label': '模块'}],
        'rows': [
            {'id': 'left', 'cells': [{'column_id': 'name', 'display_text': left}]},
            {'id': 'right', 'cells': [{'column_id': 'name', 'display_text': right}]},
        ],
    }]}
    label = _text('atom:p1:column:matrix:name:label', '模块', [20, 80, 80, 24], size=14)
    ops = [
        _text('atom:p1:title', '合成页', [20, 16, 300, 36]),
        label,
        _text('atom:p1:cell:matrix:left:name:display_text', left, [160, 80, 200, 40], size=32),
        _text('atom:p1:cell:matrix:right:name:display_text', right, [480, 80, 200, 40], size=32),
    ]
    _result, codes = _warning_codes(*_plan(content, ops))
    assert codes == ['orphan_column_label']
    label['size'] = 36
    _result, codes = _warning_codes(*_plan(content, ops))
    assert codes == []
    label['size'] = 14
    ops[3]['bbox'] = [160, 140, 200, 40]
    _result, codes = _warning_codes(*_plan(content, ops))
    assert codes == []


def test_column_label_can_be_omitted_with_a_reason_and_other_atoms_cannot():
    sentence = '仍然要画出来的合成单元格'
    content = {'title': '合成页', 'body_blocks': [{
        'id': 'matrix', 'type': 'table',
        'columns': [{'id': 'name', 'label': '模块'}],
        'rows': [{'id': 'one', 'cells': [{'column_id': 'name', 'display_text': sentence}]}],
    }]}
    drawn = [
        _text('atom:p1:title', '合成页', [20, 16, 300, 36]),
        _text('atom:p1:cell:matrix:one:name:display_text', sentence, [40, 80, 360, 40]),
    ]
    omitted = [{'atom_id': 'atom:p1:column:matrix:name:label', 'reason': '原图没有单独画出这一列名'}]
    result, codes = _warning_codes(*_plan(content, drawn, omitted))
    assert codes == []
    assert result['atoms'] == 2
    cell_page, cell_plan = _plan(
        content, drawn,
        [{'atom_id': 'atom:p1:cell:matrix:one:name:display_text', 'reason': '想省掉正文'}],
    )
    with pytest.raises(ValueError, match='只有表格列名'):
        native.validate_plan(cell_plan, cell_page)
    blank_page, blank_plan = _plan(
        content, drawn,
        [{'atom_id': 'atom:p1:column:matrix:name:label', 'reason': '  '}],
    )
    with pytest.raises(ValueError, match='写明理由'):
        native.validate_plan(blank_plan, blank_page)
    missing_page, missing_plan = _plan(content, drawn)
    with pytest.raises(ValueError, match='缺少正文 atom'):
        native.validate_plan(missing_plan, missing_page)


@pytest.mark.parametrize('radius', [0, 8])
def test_validate_plan_rejects_radius_on_ellipse(sample, radius):
    _, page, plan = sample
    plan['ops'][0].update(type='ellipse', radius=radius)
    with pytest.raises(ValueError):
        native.validate_plan(plan, page)


@pytest.mark.parametrize('shape_type', ['rect', 'roundRect'])
@pytest.mark.parametrize('dimension', [2, 3])
def test_generator_skips_radius_adjustment_for_zero_size(sample, shape_type, dimension):
    work, page, plan = sample
    plan['ops'][0]['type'] = shape_type
    plan['ops'][0]['bbox'][dimension] = 0
    native.write_json(page['plan'], plan)
    output, _, _ = native.generate([page], work / 'zero-size.pptx', mode='single')
    with zipfile.ZipFile(output) as archive:
        root = etree.fromstring(archive.read('ppt/slides/slide1.xml'))
    shape = root.xpath('//p:sp[p:nvSpPr/p:cNvPr/@name="native_0"]', namespaces=native.NS)[0]
    geometry = shape.find('p:spPr/a:prstGeom', native.NS)
    assert geometry.get('prst') == shape_type
    assert geometry.find('a:avLst/a:gd', native.NS) is None


@pytest.mark.parametrize('target', ['table', 'header', 'cell'])
@pytest.mark.parametrize('value', [-1, [1, 2, 3], [1, 2, -3, 4], '8', True, None, float('inf'), [0, 0, float('nan'), 0]])
def test_validate_plan_rejects_invalid_table_margin(sample, target, value):
    _, page, plan = sample
    table = next(op for op in plan['ops'] if op['op'] == 'table')
    item = {'table': table, 'header': table['header_style'], 'cell': table['cells'][1][0]}[target]
    item['margin'] = value
    with pytest.raises(ValueError):
        native.validate_plan(plan, page)


@pytest.mark.parametrize('fault', ['missing_atom', 'outside', 'background_image', 'unknown_icon', 'changed_text', 'image_text', 'composite'])
def test_validate_plan_rejects_invalid_input(sample, fault):
    _, page, original = sample
    plan = deepcopy(original)
    if fault == 'missing_atom':
        del plan['ops'][1]
    elif fault == 'outside':
        plan['ops'][1]['bbox'][0] = 790
    elif fault == 'background_image':
        plan['ops'][3]['bbox'] = [0, 0, 800, 450]
    elif fault == 'unknown_icon':
        plan['ops'][2]['icon_id'] = 'tabler-outline/synthetic-missing-icon'
    elif fault == 'changed_text':
        page['content']['title'] = '修改后的合成标题'
    elif fault == 'image_text':
        plan['ops'][3]['text'] = '图里不能放正文'
    else:
        plan['ops'].append({'op': 'loop', 'bbox': [20, 250, 500, 50]})
    with pytest.raises(ValueError):
        native.validate_plan(plan, page)


@pytest.mark.parametrize('mode', ['single', 'deck'])
def test_generator_readback_and_shared_xml_postprocessing(sample, mode):
    work, page, plan = sample
    pages = [page] if mode == 'single' else [page, _second_page(page, plan)]
    output, _, _ = native.generate(pages, work / f'{mode}.pptx', mode=mode)
    presentation = Presentation(output)
    assert len(presentation.slides) == len(pages)
    with zipfile.ZipFile(output) as archive:
        assert 'ppt/embeddings/' not in archive.namelist()
        for i, (slide, expected) in enumerate(zip(presentation.slides, pages), 1):
            root = etree.fromstring(archive.read(f'ppt/slides/slide{i}.xml'))
            assert root.findall('.//a:t', native.NS)
            assert [e.text for e in root.findall('.//a:t', native.NS)] == [a['text'] for a in visible_atoms(projection(page))]
            assert len(root.findall('.//p:pic', native.NS)) == sum(op['op'] in ('icon', 'image') for op in plan['ops'])
            assert slide.notes_slide.notes_text_frame.text == expected['notes']
            assert slide.name == expected['id']
            assert {e.get('typeface') for e in root.findall('.//a:rPr/a:latin', native.NS)} == {'Noto Sans CJK SC'}
            assert {tc.get('anchor') for tc in root.findall('.//a:tcPr', native.NS)} == {'ctr'}
            for row, margins in zip(root.findall('.//a:tr', native.NS), ([5, 8, 5, 8], [7, 9, 7, 9])):
                for tc in row.findall('a:tc/a:tcPr', native.NS):
                    assert int(tc.get('marL')) > 0
                    for side, px in zip(('marT', 'marR', 'marB', 'marL'), margins):
                        assert int(tc.get(side)) == pytest.approx(px * native.emu_per_px(plan), abs=2)
            body = root.find('.//p:sp/p:txBody/a:bodyPr', native.NS)
            assert [int(body.get(side)) for side in ('tIns', 'rIns', 'bIns', 'lIns')] == [0, 0, 0, 0]
            assert [int(tr.get('h')) for tr in root.findall('.//a:tr', native.NS)] == [round(h * native.emu_per_px(plan)) for h in [45, 75]]
            custom = root.xpath('//p:sp[p:nvSpPr/p:cNvPr/@name="native_6"]', namespaces=native.NS)[0]
            assert custom.find('p:spPr/a:custGeom', native.NS) is not None
            assert custom.find('p:spPr/a:ln/a:tailEnd', native.NS).get('type') == 'triangle'
        theme = archive.read('ppt/theme/theme1.xml').decode()
        assert theme.count('typeface="Noto Sans CJK SC"') >= 2
        pres = etree.fromstring(archive.read('ppt/presentation.xml'))
        notes_master = pres.find('p:notesMasterIdLst', native.NS)
        if notes_master is not None:
            assert list(pres).index(notes_master) < list(pres).index(pres.find('p:sldIdLst', native.NS))


@pytest.mark.parametrize('canvas_width', [800, 1672])
@pytest.mark.parametrize('table_margin,header_margin,cell_margin', [
    (4, None, None),
    ([1, 2, 3, 4], 6, [0, 2, 3, 4]),
    (3, 0, 0),
    (None, None, [140, 3, 4, 5]),
])
def test_generator_table_margin_overrides(sample, canvas_width, table_margin, header_margin, cell_margin):
    work, page, plan = sample
    plan['canvas_px']['w'] = canvas_width
    table = next(op for op in plan['ops'] if op['op'] == 'table')
    if table_margin is not None:
        table['margin'] = table_margin
    if header_margin is not None:
        table['header_style']['margin'] = header_margin
    if cell_margin is not None:
        table['cells'][0][0]['margin'] = cell_margin
        table['cells'][1][0]['margin'] = cell_margin
    native.write_json(page['plan'], plan)
    output, _, _ = native.generate([page], work / 'margins.pptx', mode='single')
    with zipfile.ZipFile(output) as archive:
        root = etree.fromstring(archive.read('ppt/slides/slide1.xml'))
    for r, row in enumerate(root.findall('.//a:tr', native.NS)):
        expected = [5, 8, 5, 8] if r == 0 else [7, 9, 7, 9]
        if table_margin is not None:
            expected = table_margin
        if r == 0 and header_margin is not None:
            expected = header_margin
        for c, tc in enumerate(row.findall('a:tc/a:tcPr', native.NS)):
            pixels = cell_margin if c == 0 and cell_margin is not None else expected
            margins = pixels if isinstance(pixels, list) else [pixels] * 4
            for side, px in zip(('marT', 'marR', 'marB', 'marL'), margins):
                assert int(tc.get(side)) == pytest.approx(px * native.emu_per_px(plan), abs=2)



def _with_canvas(page, plan, w, h, name):
    path = Path(page['plan']).parent / f'{name}.json'
    native.write_json(path, {**plan, 'canvas_px': {'w': w, 'h': h}})
    return {**page, 'plan': str(path)}


def test_generator_fixes_slide_width_and_keeps_source_aspect(sample):
    work, page, plan = sample
    wide = _with_canvas(page, plan, 1672, 941, 'wide')
    output, _, _ = native.generate([wide], work / 'wide.pptx', mode='single')
    presentation = Presentation(output)
    assert presentation.slide_width == pytest.approx(native.SLIDE_WIDTH_EMU, abs=2)
    assert presentation.slide_height == pytest.approx(native.SLIDE_WIDTH_EMU * 941 / 1672, abs=2)
    table = next(shape for shape in presentation.slides[0].shapes if shape.has_table)
    assert table.left == pytest.approx(20 * native.SLIDE_WIDTH_EMU / 1672, abs=2)


def test_deck_mode_fits_each_canvas_to_the_target(sample):
    work, page, plan = sample
    other = _with_canvas(page, plan, 1672, 941, 'other')
    output, _, _ = native.generate([page, other], work / 'mixed.pptx', mode='deck')
    prs = Presentation(output)
    assert len(prs.slides) == 2
    for slide in prs.slides:
        for shape in slide.shapes:
            assert shape.left >= 0 and shape.top >= 0
            assert shape.left + shape.width <= prs.slide_width + 1
            assert shape.top + shape.height <= prs.slide_height + 1

def test_python_pptx_emitter_writes_clean_ppr_anchor_and_east_asian_fonts(sample):
    work, page, plan = sample
    output, _, _ = native.generate([page], work / 'clean.pptx', mode='single')
    with zipfile.ZipFile(output) as archive:
        root = etree.fromstring(archive.read('ppt/slides/slide1.xml'))
    assert all(len(p.findall('a:pPr', native.NS)) <= 1 for p in root.findall('.//a:p', native.NS))
    assert root.find('.//a:tcPr', native.NS).get('anchor') == 'ctr'
    assert int(root.find('.//a:tr', native.NS).get('h')) == round(45 * native.emu_per_px(plan))
    assert {e.get('typeface') for e in root.findall('.//a:rPr/a:ea', native.NS)} == {native.DEFAULT_FONT}
    assert {e.get('typeface') for e in root.findall('.//a:rPr/a:cs', native.NS)} == {native.DEFAULT_FONT}


def test_crop_and_validate_plan_json_entrypoint(sample):
    work, page, _ = sample
    def invoke(command, job):
        path = work / 'job.json'
        native.write_json(path, job)
        result = subprocess.run([sys.executable, '-m', 'deck_tools', command, str(path)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)
    cropped = invoke('crop', {'work': str(work), 'page': page, 'id': 'cropped', 'box': [10, 80, 100, 100]})
    with Image.open(cropped['file']) as image:
        assert image.size == (100, 100)
        assert image.getpixel((1, 1)) == (34, 85, 136)
    assert invoke('validate-plan', {'page': page})['atoms'] == 5


def _available_font():
    result = subprocess.run(['fc-match', '-f', '%{family}', 'sans-serif'], capture_output=True, text=True, check=False)
    family = result.stdout.strip().split(',')[0].strip() if result.returncode == 0 else ''
    return family or 'DejaVu Sans'


@pytest.mark.parametrize('existing_deck', [None, b'synthetic existing deck'])
def test_assemble_rejects_private_notes_with_adapter_error(sample, existing_deck):
    work, page, original = sample
    font = _available_font()
    plan = deepcopy(original)
    for op in plan['ops']:
        if op.get('op') in ('text', 'table'):
            op['font'] = font
    native.write_json(page['plan'], plan)
    page['notes'] = '合成路径 /Users/x/demo'
    job = work / 'job.json'
    native.write_json(job, {'work': str(work), 'pages': [page]})
    output = work / 'native' / 'deck.pptx'
    if existing_deck is not None:
        output.write_bytes(existing_deck)
    result = subprocess.run([sys.executable, '-m', 'deck_tools', 'assemble', str(job)], capture_output=True, text=True)
    assert result.returncode == 4
    assert 'notes.body' in result.stderr
    assert 'Traceback' not in result.stderr
    assert not result.stdout
    if existing_deck is None:
        assert not output.exists()
        assert not list(output.parent.glob('*.pptx'))
    else:
        assert output.read_bytes() == existing_deck
        assert list(output.parent.glob('*.pptx')) == [output]


def test_icon_only_assemble_sanitizes_png_companions(tmp_path):
    """Icon-only decks emit valid PNG companions and native SVG blips without Node/PptxGenJS."""
    plan_path = tmp_path / 'plan.json'
    page = {'id': 'p1', 'content': {'title': '合成图标页'}, 'notes': '合成讲稿', 'plan': str(plan_path)}
    plan = {'schema': 'deck.native_plan.v1', 'page': 'p1', 'canvas_px': {'w': 800, 'h': 450},
            'background': 'FFFFFF', 'ops': [
                {'op': 'icon', 'icon_id': 'tabler-outline/anchor', 'bbox': [20, 20, 40, 40], 'color': '225588'}]}
    native.write_json(plan_path, plan)
    second_plan = tmp_path / 'second.json'
    second = {**page, 'id': 'p2', 'plan': str(second_plan), 'notes': '第二页讲稿'}
    native.write_json(second_plan, {**plan, 'page': 'p2'})
    pages = [page, second]

    result = native.assemble({'work': str(tmp_path), 'pages': pages})
    output = Path(result['pptx'])
    assert output == (tmp_path / 'native' / 'deck.pptx').resolve()
    assert result['render_pngs'] == []
    source = etree.fromstring(native.icon_file('tabler-outline/anchor').read_bytes())
    with zipfile.ZipFile(output) as archive:
        names = archive.namelist()
        pngs = [name for name in names if name.startswith('ppt/media/') and name.endswith('.png')]
        svgs = [name for name in names if name.startswith('ppt/media/') and name.endswith('.svg')]
        assert pngs and svgs
        for name in pngs:
            assert archive.read(name).startswith(b'\x89PNG\r\n\x1a\n')
        for name in svgs:
            icon = etree.fromstring(archive.read(name))
            assert icon.xpath('//*[local-name()="path"]/@d') == source.xpath('//*[local-name()="path"]/@d')
    raster = tmp_path / 'raster.png'
    Image.new('RGB', (8, 8), '#225588').save(raster)
    plan['ops'].append({'op': 'image', 'file': 'raster.png', 'bbox': [80, 20, 8, 8]})
    native.write_json(plan_path, plan)
    mixed, _, _ = native.generate([page], tmp_path / 'mixed.pptx', mode='deck')
    payload = raster.read_bytes()
    with zipfile.ZipFile(mixed) as archive:
        stored = [archive.read(name) for name in archive.namelist()
                  if name.startswith('ppt/media/') and name.endswith('.png')]
        assert payload in stored
        assert all(item.startswith(b'\x89PNG\r\n\x1a\n') for item in stored)


def test_generate_rejects_xml_disguised_as_png_image_asset(tmp_path):
    plan_path = tmp_path / 'plan.json'
    bad = tmp_path / 'bad.png'
    bad.write_bytes(b'<!-- not a png -->')
    page = {'id': 'p1', 'content': {'title': '合成图标页'}, 'notes': '合成讲稿', 'plan': str(plan_path)}
    plan = {'schema': 'deck.native_plan.v1', 'page': 'p1', 'canvas_px': {'w': 800, 'h': 450},
            'background': 'FFFFFF', 'ops': [
                {'op': 'icon', 'icon_id': 'tabler-outline/anchor', 'bbox': [20, 20, 40, 40], 'color': '225588'},
                {'op': 'image', 'file': 'bad.png', 'bbox': [80, 20, 8, 8]}]}
    native.write_json(plan_path, plan)
    with pytest.raises(Exception):
        native.generate([page], tmp_path / 'mixed.pptx', mode='deck')


@pytest.mark.render
def test_svg_icon_png_fallback_is_rendered_not_the_red_x(tmp_path):
    """Icons include both a real rasterized PNG companion and the native SVG blip."""
    plan_path = tmp_path / 'plan.json'
    raster = tmp_path / 'raster.png'
    Image.new('RGB', (8, 8), '#225588').save(raster)
    page = {'id': 'p1', 'content': {}, 'notes': '合成讲稿', 'plan': str(plan_path)}
    plan = {'schema': 'deck.native_plan.v1', 'page': 'p1', 'canvas_px': {'w': 800, 'h': 450},
            'background': 'FFFFFF', 'ops': [
                {'op': 'icon', 'icon_id': 'tabler-outline/anchor', 'bbox': [20, 20, 60, 30], 'color': '225588'},
                {'op': 'image', 'file': 'raster.png', 'bbox': [100, 20, 8, 8]}]}
    native.write_json(plan_path, plan)

    result = native.assemble({'work': str(tmp_path), 'pages': [page]})
    assert result['findings']['status'] == 'pass'
    assert 'warnings' not in result['findings']
    with zipfile.ZipFile(result['pptx']) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    svgs = [name for name in files if name.startswith('ppt/media/') and name.endswith('.svg')]
    pngs = [name for name in files if name.startswith('ppt/media/') and name.endswith('.png')]
    assert len(svgs) == 1
    assert len(pngs) == 2
    sizes = []
    for name in pngs:
        data = files[name]
        assert data.startswith(b'\x89PNG\r\n\x1a\n')
        assert not hashlib.sha1(data).hexdigest().startswith('7fb30585')
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            assert image.format == 'PNG'
            sizes.append((image.size, image.convert('RGBA').getchannel('A').getextrema()[1]))
    assert any(size == (8, 8) for size, _ in sizes)
    expected_w = max(1, round(60 * native.SLIDE_WIDTH_EMU / 800 / 914400 * 192))
    assert any(size == (expected_w, expected_w) and max_alpha > 0 for size, max_alpha in sizes), sizes
    source = etree.fromstring(native.icon_file('tabler-outline/anchor').read_bytes())
    icon = etree.fromstring(files[svgs[0]])
    assert icon.xpath('//*[local-name()="path"]/@d') == source.xpath('//*[local-name()="path"]/@d')


def test_omitted_column_label_passes_assemble_readback_and_other_atoms_stay_required(tmp_path, monkeypatch):
    label = '模块'
    cell = '仍然要画出来的合成单元格'
    page = {'id': 'p1', 'content': {'title': '合成页', 'body_blocks': [{
        'id': 'matrix', 'type': 'table',
        'columns': [{'id': 'name', 'label': label}],
        'rows': [{'id': 'one', 'cells': [{'column_id': 'name', 'display_text': cell}]}],
    }]}, 'notes': '合成讲稿', 'plan': str(tmp_path / 'plan.json')}
    atoms = {atom['text']: atom for atom in visible_atoms(projection(page))}

    font = _available_font()

    def drawn(texts):
        return [{
            'op': 'text', 'text': text, 'atom_id': atoms[text]['atom_id'], 'font': font,
            'bbox': [20, 20 + index * 60, 400, 40], 'size': 24, 'color': '225588',
        } for index, text in enumerate(texts)]

    plan = {
        'schema': 'deck.native_plan.v1', 'page': 'p1', 'canvas_px': {'w': 800, 'h': 450},
        'background': 'FFFFFF',
        'omitted': [{'atom_id': atoms[label]['atom_id'], 'reason': '原图没有单独画出这一列名'}],
        'ops': drawn(['合成页', cell]),
    }
    native.write_json(page['plan'], plan)

    def fake_render(pptx, directory, fonts):
        assert Path(pptx).is_file()
        image = Path(directory) / 'slide.png'
        image.write_bytes(b'\x89PNG\r\n\x1a\nunused')
        return [image]

    monkeypatch.setattr(native, 'render_deck', fake_render)
    passed = native.assemble({'work': str(tmp_path), 'pages': [page]})
    assert passed['findings'] == {'status': 'pass', 'findings': []}
    plan['ops'] = drawn(['合成页'])
    native.write_json(page['plan'], plan)
    missed = native.assemble({'work': str(tmp_path), 'pages': [page]})
    missing = [item['atom_id'] for item in missed['findings']['findings']
               if item['code'] == 'missing_visible_atom']
    assert missing == [atoms[cell]['atom_id']]
    assert missed['findings']['status'] == 'fail'


def test_readback_reports_short_atom_hidden_inside_longer_text(tmp_path, monkeypatch):
    plan_path = tmp_path / 'plan.json'
    page = {'id': 'p1', 'content': {'title': '甲', 'body_blocks': [
        {'id': 'body', 'type': 'paragraph', 'text': '试验甲'}]}, 'notes': '合成讲稿', 'plan': str(plan_path)}
    atoms = {atom['text']: atom for atom in visible_atoms(projection(page))}
    longer = atoms['试验甲']
    font = _available_font()
    plan = {'schema': 'deck.native_plan.v1', 'page': 'p1', 'canvas_px': {'w': 800, 'h': 450},
            'background': 'FFFFFF', 'ops': [
                {'op': 'text', 'text': longer['text'], 'atom_id': longer['atom_id'], 'font': font,
                 'bbox': [20, 20, 400, 48], 'size': 28, 'color': '225588'}]}
    native.write_json(plan_path, plan)
    with pytest.raises(ValueError):
        native.validate_plan(plan, page)

    def fake_render(pptx, directory, fonts):
        assert Path(pptx).is_file()
        image = Path(directory) / 'slide.png'
        image.write_bytes(b'\x89PNG\r\n\x1a\nunused')
        return [image]

    monkeypatch.setattr(native, 'render_deck', fake_render)
    result = native.assemble({'work': str(tmp_path), 'pages': [page]})
    assert Path(result['pptx']).is_file()
    missing = [item['text'] for item in result['findings']['findings']
               if item['code'] == 'missing_visible_atom']
    assert missing == ['甲']
    both = deepcopy(plan)
    both['ops'].append({'op': 'text', 'text': atoms['甲']['text'], 'atom_id': atoms['甲']['atom_id'],
                        'bbox': [20, 80, 80, 40], 'size': 28, 'color': '225588'})
    native.write_json(plan_path, both)
    output, deck_findings, _ = native.generate([page], tmp_path / 'both.pptx', mode='deck')
    assert deck_findings == []
    report = native.readback(output, [page])
    assert not any(item['code'] == 'missing_visible_atom' for item in report['findings'])


def _text_page(tmp_path, blocks, ops):
    plan_path = tmp_path / 'plan.json'
    page = {'id': 'p1', 'content': {'body_blocks': blocks}, 'notes': '合成讲稿', 'plan': str(plan_path)}
    native.write_json(plan_path, {'schema': 'deck.native_plan.v1', 'page': 'p1',
                                   'canvas_px': {'w': 800, 'h': 450}, 'background': 'FFFFFF', 'ops': ops})
    output, deck_findings, _ = native.generate([page], tmp_path / 'page.pptx', mode='deck')
    assert deck_findings == []
    return page, output


def test_readback_matches_overlapping_values_inside_separate_text_objects(tmp_path):
    blocks = [{'id': name, 'type': 'paragraph', 'text': text}
              for name, text in (('wide', '202'), ('mid', '20'), ('narrow', '2'))]
    page = {'id': 'p1', 'content': {'body_blocks': blocks}, 'notes': '', 'plan': ''}
    ops = []
    for index, atom in enumerate(visible_atoms(projection(page))):
        ops.append({'op': 'text', 'text': atom['text'], 'atom_id': atom['atom_id'],
                    'bbox': [20, 20 + index * 60, 160, 40], 'size': 24, 'color': '225588'})
    page, output = _text_page(tmp_path, blocks, ops)
    report = native.readback(output, [page])
    assert not any(item['code'] == 'missing_visible_atom' for item in report['findings'])


def test_native_readback_checks_current_text_in_the_planned_row(tmp_path):
    rows = [{'id': key, 'cells': [{'column_id': 'time', 'display_text': text}]}
            for key, text in [('urgent', '15 分钟'), ('normal', '1 小时')]]
    table = {'type': 'table', 'id': 'response', 'columns': [{'id': 'time', 'label': '时限'}], 'rows': rows}
    atoms = visible_atoms(projection({'id': 'p1', 'content': {'body_blocks': [table]}}))
    cells = [[{'atom_id': item['atom_id'], 'text': item['text']}] for item in atoms]
    page, output = _text_page(tmp_path, [table], [{
        'op': 'table', 'bbox': [20, 20, 300, 150], 'col_widths': [300],
        'row_heights': [50, 50, 50], 'cells': cells,
    }])
    assert native.readback(output, [page])['status'] == 'pass'
    rows[0]['cells'][0]['display_text'] = '5 分钟'
    report = native.readback(output, [page])
    assert report['status'] == 'fail'
    finding, = report['findings']
    assert (finding['row'], finding['column'], finding['expected'], finding['actual']) == (1, 0, '5 分钟', '15 分钟')

    rows[0]['cells'][0]['display_text'] = '1 小时'
    rows[1]['cells'][0]['display_text'] = '15 分钟'
    mismatches = native.readback(output, [page])['findings']
    assert [(item['row'], item['expected']) for item in mismatches] == [(1, '1 小时'), (2, '15 分钟')]

    # The file itself can disagree with both the plan and the current text.
    rows[0]['cells'][0]['display_text'] = '15 分钟'
    rows[1]['cells'][0]['display_text'] = '1 小时'
    edited = Presentation(output)
    grid = edited.slides[0].shapes[0].table
    grid.cell(1, 0).text = '1 小时'
    grid.cell(2, 0).text = '15 分钟'
    edited.save(output)
    assert [item['actual'] for item in native.readback(output, [page])['findings']] == ['1 小时', '15 分钟']


def test_native_readback_does_not_match_a_shortened_or_deleted_paragraph(tmp_path):
    paragraph = {'id': 'time', 'type': 'paragraph', 'text': '15 分钟'}
    page, output = _text_page(tmp_path, [paragraph], [
        _text('atom:p1:block:time:text', '15 分钟', [20, 20, 180, 40]),
    ])
    assert native.readback(output, [page])['status'] == 'pass'
    paragraph['text'] = '5 分钟'
    assert native.readback(output, [page])['status'] == 'fail'
    page['content']['body_blocks'] = []
    assert native.readback(output, [page])['status'] == 'fail'


def test_readback_does_not_join_characters_around_a_consumed_span(tmp_path):
    blocks = [{'id': 'gap', 'type': 'paragraph', 'text': '甲乙'}]
    page = {'id': 'p1', 'content': {'title': '中间', 'body_blocks': blocks}, 'notes': '合成讲稿', 'plan': ''}
    ops = [{'op': 'text', 'atom_id': 'atom:p1:title', 'text': '甲中间乙', 'bbox': [20, 20, 300, 40], 'size': 24, 'color': '225588'}]
    page, output = _text_page(tmp_path, [{'id': 'gap', 'type': 'paragraph', 'text': '甲乙'}], ops)
    page['content']['title'] = '中间'
    report = native.readback(output, [page])
    missing = [item['text'] for item in report['findings'] if item['code'] == 'missing_visible_atom']
    assert '甲乙' in missing


def test_assemble_skips_soffice_by_default_and_renders_when_preview_requested(tmp_path, monkeypatch):
    from deck_tools.render import NeedsTool

    plan_path = tmp_path / 'plan.json'
    font = _available_font()
    page = {'id': 'p1', 'content': {'title': '无渲染组装'}, 'notes': '讲稿内容', 'plan': str(plan_path)}
    plan = {'schema': 'deck.native_plan.v1', 'page': 'p1', 'canvas_px': {'w': 800, 'h': 450},
            'background': 'FFFFFF', 'ops': [
                {'op': 'text', 'atom_id': 'atom:p1:title', 'text': '无渲染组装',
                 'bbox': [20, 20, 300, 40], 'font': font, 'size': 24, 'color': '112233'}]}
    native.write_json(plan_path, plan)

    def fail_render(*_args, **_kwargs):
        raise NeedsTool('soffice unavailable')

    monkeypatch.setattr(native, 'render_deck', fail_render)
    assembled = native.assemble({'work': str(tmp_path), 'pages': [page]})
    assert Path(assembled['pptx']).is_file()
    assert assembled['render_pngs'] == []
    assert assembled['findings'] == {'status': 'pass', 'findings': []}

    def fake_render(pptx, directory, *, fonts, page_count=None):
        assert page_count == 1
        out = Path(directory) / 'page-1.png'
        out.write_bytes(b'\x89PNG\r\n\x1a\npreview')
        return [out]

    monkeypatch.setattr(native, 'render_deck', fake_render)
    previewed = native.assemble({'work': str(tmp_path), 'pages': [page], 'preview': True})
    assert len(previewed['render_pngs']) == 1
    assert Path(previewed['render_pngs'][0]).is_file()


@pytest.mark.render
def test_render_and_assemble_real_synthetic_source(sample):
    work, page, plan = sample
    pages = [page, _second_page(page, plan)]
    job = work / 'job.json'
    for current in pages:
        native.write_json(job, {'work': str(work), 'page': current})
        result = subprocess.run([sys.executable, '-m', 'deck_tools', 'render', str(job)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        answer = json.loads(result.stdout)
        for key in ('render_png', 'side_by_side'):
            with Image.open(answer[key]) as image:
                assert image.width > 0 and image.height > 0
        with Image.open(answer['side_by_side']) as image:
            assert image.size == (1600, 480)
        assert answer['findings']['page'] == current['id']
        assert answer['findings']['atoms'] == 5
        assert all(w['code'] == 'missing_visual_object' and w['level'] == 'warning'
                   for w in answer['findings'].get('warnings', []))
        assert not (native.page_directory(work, current['id']) / 'status.json').exists()
    native.write_json(job, {'work': str(work), 'pages': pages, 'preview': True})
    result = subprocess.run([sys.executable, '-m', 'deck_tools', 'assemble', str(job)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    answer = json.loads(result.stdout)
    assert Path(answer['pptx']) == work / 'native/deck.pptx'
    assert len(answer['render_pngs']) == 2
    report = answer['findings']
    assert report['status'] == 'pass'
    assert report['findings'] == []
    assert all(Path(image).is_file() for image in answer['render_pngs'])
    output = Path(answer['pptx'])
    assert [(r['page_id'], r['notes']) for r in notes_records(output.read_bytes())] == [
        (p['id'], p['notes']) for p in pages]
    presentation = Presentation(output)
    assert all(any(shape.has_table for shape in slide.shapes) for slide in presentation.slides)
    with zipfile.ZipFile(output) as archive:
        assert not any(name.startswith('docProps/') for name in archive.namelist())
        icons = [name for name in archive.namelist() if name.startswith('ppt/media/') and name.endswith('.svg')]
        assert len(icons) == 2
        for name in archive.namelist():
            if not name.startswith('ppt/slides/slide') or not name.endswith('.xml'):
                continue
            slide = etree.fromstring(archive.read(name))
            ids = [node.get('id') for node in slide.iter() if etree.QName(node).localname == 'cNvPr']
            assert ids and len(ids) == len(set(ids))
            for node in slide.iter():
                if etree.QName(node).localname != 'cNvPr':
                    continue
                if (node.get('name') or '').startswith('形状-'):
                    assert node.get('name') == '形状-' + node.get('id')
        source = etree.fromstring(native.icon_file('tabler-outline/anchor').read_bytes())
        for name in icons:
            icon = etree.fromstring(archive.read(name))
            assert icon.tag == source.tag
            assert icon.xpath('//*[local-name()="path"]/@d') == source.xpath('//*[local-name()="path"]/@d')


@pytest.mark.parametrize('bad_color', ['#FFF', 'white', '', None, '12345G'])
def test_validate_plan_rejects_invalid_colors_and_missing_background(sample, bad_color):
    _, page, original = sample
    plan = deepcopy(original)
    if bad_color is None:
        del plan['background']
    else:
        plan['background'] = bad_color
    with pytest.raises(ValueError):
        native.validate_plan(plan, page)

    plan2 = deepcopy(original)
    plan2['ops'][1]['color'] = bad_color if bad_color is not None else 'red'
    with pytest.raises(ValueError):
        native.validate_plan(plan2, page)


def test_native_render_checks_missing_fonts_with_needs_tool(sample):
    from deck_tools.render import NeedsTool

    tmp_path, page, original = sample
    plan = deepcopy(original)
    plan['ops'][1]['font'] = 'DeckMasterNonexistentFontXYZ'
    native.write_json(page['plan'], plan)
    with pytest.raises(NeedsTool):
        native.render({'work': str(tmp_path), 'page': page})


def test_validate_plan_rejects_escaped_and_non_png_jpeg_image_assets(sample):
    tmp_path, page, original = sample
    plan_dir = Path(page['plan']).parent
    outside = tmp_path / 'outside.png'
    Image.new('RGB', (16, 16), '#112233').save(outside)
    gif = plan_dir / 'assets' / 'anim.gif'
    Image.new('RGB', (16, 16), '#112233').save(gif, format='GIF')
    link = plan_dir / 'assets' / 'escape.png'
    link.symlink_to(outside)

    for bad_file in (str(outside), '../../outside.png', 'assets/escape.png', 'assets/anim.gif', 'assets/missing.png'):
        plan = deepcopy(original)
        plan['ops'][3]['file'] = bad_file
        with pytest.raises(ValueError):
            native.validate_plan(plan, page)


def test_icon_search_uses_svg_tags_and_chinese_commercial_synonyms(tmp_path):
    from deck_tools.vendor.cyberppt.select_icon import build_index, search_icons

    lib = tmp_path / 'tabler-outline'
    lib.mkdir()
    (lib / 'cargo-van.svg').write_text(
        '<!--\ntags: [logistics, delivery, freight]\ncategory: Vehicles\n-->\n'
        '<svg viewBox="0 0 24 24"><path d="M1 1h22v22H1z"/></svg>\n',
        encoding='utf-8',
    )
    index = build_index(tmp_path, icons_root_label='.')
    assert index['icons_root'] == '.'
    assert 'logistics' in index['icons'][0]['tags']
    assert index['icons'][0]['category'] == 'Vehicles'
    assert search_icons(index, 'freight', limit=5)[0]['icon_id'] == 'tabler-outline/cargo-van'

    zh = native.dispatch('icon-search', {'query': '供应链', 'limit': 5})
    assert zh['count'] > 0
    assert any('truck' in item['icon_id'] or 'package' in item['icon_id'] for item in zh['icons'])

    en = native.dispatch('icon-search', {'query': 'shield', 'limit': 5})
    assert en['icons'][0]['icon_id'] == 'tabler-outline/shield'


def test_crop_output_dir_exif_transpose_and_zero_size_rejection(tmp_path):
    source = tmp_path / 'rotated.jpg'
    img = Image.new('RGB', (120, 60), '#225588')
    exif = img.getexif()
    exif[274] = 6  # 90 deg CW -> transposed size is 60x120
    img.save(source, format='JPEG', exif=exif.tobytes())

    out_dir = tmp_path / 'assets'
    result = native.crop({
        'output_dir': str(out_dir),
        'id': 'portrait',
        'box': [5, 10, 40, 80],
        'page': {'id': 'p1', 'source_image': str(source)},
    })
    assert result['relative_path'] == 'assets/portrait.png'
    assert (result['width'], result['height']) == (40, 80)
    assert Path(result['file']).is_file()

    with pytest.raises(ValueError):
        native.crop({
            'output_dir': str(out_dir),
            'id': 'zero',
            'box': [0, 0, 0, 10],
            'page': {'id': 'p1', 'source_image': str(source)},
        })
    with pytest.raises(ValueError):
        native.crop({
            'output_dir': str(out_dir),
            'id': '../escape',
            'box': [0, 0, 10, 10],
            'page': {'id': 'p1', 'source_image': str(source)},
        })


def test_detect_missing_visual_objects_reports_omitted_icon_and_illustration_without_blocking(tmp_path):
    from PIL import ImageDraw

    canvas_w, canvas_h = 800, 450
    source = tmp_path / 'source.png'
    rendered = tmp_path / 'render.png'

    # Source image: clean white slide with a light card, a dark-blue row icon at [60, 140, 48, 48],
    # and a red/amber illustration portrait at [560, 120, 160, 180].
    src_img = Image.new('RGB', (canvas_w, canvas_h), '#FFFFFF')
    src_draw = ImageDraw.Draw(src_img)
    src_draw.rectangle([40, 110, 420, 340], fill='#F1F5F9', outline='#CBD5E1')
    src_draw.ellipse([60, 140, 108, 188], fill='#1D4ED8')
    src_draw.rectangle([560, 120, 720, 300], fill='#DC2626', outline='#7F1D1D')
    src_img.save(source)

    # Rendered image: card is drawn, text area has slight text rendering, but icon & illustration omitted!
    rnd_img = Image.new('RGB', (canvas_w, canvas_h), '#FFFFFF')
    rnd_draw = ImageDraw.Draw(rnd_img)
    rnd_draw.rectangle([40, 110, 420, 340], fill='#F1F5F9', outline='#CBD5E1')
    # Text region difference (must be masked out and NOT flagged as missing_visual_object).
    rnd_draw.rectangle([130, 145, 380, 185], fill='#0F172A')
    rnd_img.save(rendered)

    plan_omitting_objects = {
        'schema': 'deck.native_plan.v1',
        'page': 'p1',
        'canvas_px': {'w': canvas_w, 'h': canvas_h},
        'background': '#FFFFFF',
        'ops': [
            {'op': 'shape', 'type': 'rect', 'bbox': [40, 110, 380, 230], 'fill': '#F1F5F9'},
            {'op': 'text', 'atom_id': 'atom:p1:title', 'text': '标题', 'bbox': [130, 145, 250, 40]},
        ],
    }
    warnings = native.detect_missing_visual_objects(source, rendered, plan_omitting_objects)
    assert len(warnings) == 2
    assert all(w['code'] == 'missing_visual_object' and w['level'] == 'warning' for w in warnings)
    boxes = [w['bbox'] for w in warnings]
    # Larger illustration (~[560, 120, 160, 180]) and row icon (~[60, 140, 48, 48]) both located.
    assert any(520 <= b[0] <= 590 and 90 <= b[1] <= 150 and b[2] >= 120 for b in boxes), boxes
    assert any(40 <= b[0] <= 90 and 120 <= b[1] <= 170 and b[2] >= 30 for b in boxes), boxes

    # Once both objects are registered as icon/image in the plan, warnings disappear.
    plan_with_objects = deepcopy(plan_omitting_objects)
    plan_with_objects['ops'].extend([
        {'op': 'icon', 'icon_id': 'tabler-outline/shield', 'bbox': [60, 140, 48, 48], 'color': '#1D4ED8'},
        {'op': 'image', 'file': 'assets/portrait.png', 'bbox': [560, 120, 160, 180]},
    ])
    assert native.detect_missing_visual_objects(source, rendered, plan_with_objects) == []


def test_native_visual_check_ignores_margins_added_by_canvas_fit(tmp_path):
    from PIL import ImageDraw

    source = tmp_path / "source.png"
    rendered = tmp_path / "rendered.png"
    original = Image.new("RGB", (800, 450), "white")
    ImageDraw.Draw(original).rectangle((70, 100, 180, 250), fill="navy")
    original.save(source)
    slide = Image.new("RGB", (800, 600), "green")
    slide.paste(original, (0, 75))
    slide.save(rendered)
    assert native.detect_missing_visual_objects(source, rendered, {"canvas_px": {"w": 800, "h": 450}, "ops": []}) == []


@pytest.mark.render
def test_native_render_emits_missing_visual_object_warning_and_exits_cleanly(tmp_path):
    from PIL import ImageDraw

    source = tmp_path / 'source.png'
    src_img = Image.new('RGB', (800, 450), '#FFFFFF')
    draw = ImageDraw.Draw(src_img)
    draw.rectangle([540, 110, 720, 290], fill='#B91C1C')
    src_img.save(source)

    plan_path = tmp_path / 'plan.json'
    plan = {
        'schema': 'deck.native_plan.v1',
        'page': 'p1',
        'canvas_px': {'w': 800, 'h': 450},
        'background': '#FFFFFF',
        'ops': [
            {
                'op': 'text',
                'atom_id': 'atom:p1:title',
                'text': '合成标题',
                'bbox': [40, 40, 320, 48],
                'font': _available_font(),
                'size': 28,
                'color': '#0F172A',
            },
        ],
    }
    native.write_json(plan_path, plan)
    page = {
        'id': 'p1',
        'content': {'title': '合成标题', 'body_blocks': []},
        'notes': '',
        'source_image': str(source),
        'plan': str(plan_path),
    }
    result = native.render({'work': str(tmp_path), 'page': page})
    assert Path(result['pptx']).is_file()
    assert Path(result['render_png']).is_file()
    warnings = result['findings'].get('warnings', [])
    missing_obj = [w for w in warnings if w.get('code') == 'missing_visual_object']
    assert missing_obj, warnings
    assert missing_obj[0]['level'] == 'warning'
    x, y, w, h = missing_obj[0]['bbox']
    assert 500 <= x <= 570 and 80 <= y <= 140 and w >= 140 and h >= 140


def test_shared_readback_core_catches_short_atom_hidden_inside_longer_text_for_svg(tmp_path):
    from deck_tools.compiler import CompileOptions, SvgInput, compile_deck
    from deck_tools.render import readback, resolve_fonts

    family = _available_font()
    fonts = resolve_fonts([{'shapes': [{'kind': 'text', 'font_family': family, 'bold': False}]}])
    svg = tmp_path / 'p1.svg'
    svg.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450">'
        f'<text x="40" y="60" font-family="{family}" font-size="24" fill="#111111" data-atom-id="atom:p1:title">年度目标2026</text>'
        f'</svg>',
        encoding='utf-8',
    )
    compiled = compile_deck(
        [SvgInput('p1', svg)],
        CompileOptions(width_px=800, height_px=450, fonts=fonts),
        tmp_path / 'out',
    )
    manifest = native.read_json(compiled.manifest_path)
    expected = [{
        'page_id': 'p1',
        'customer_visible': {
            'title': '年度目标2026',
            'body_blocks': [{'id': 'b1', 'type': 'bullets', 'items': [{'id': 'i1', 'text': '2026'}]}],
        },
        'speaker_notes': '',
        'visual_spec': {'nodes': [], 'edges': []},
    }]
    report = readback(compiled.pptx_path, manifest['pages'], expected)
    assert report['status'] == 'fail'
    missing = [f for f in report['findings'] if f['code'] == 'missing_visible_atom']
    assert [f['atom_id'] for f in missing] == ['atom:p1:item:i1:text']


def test_mixed_svg_and_native_compile_job_builds_three_slide_editable_pptx(tmp_path):
    from deck_tools.jobs import compile_job

    family = _available_font()
    svg1 = tmp_path / 'p1.svg'
    svg1.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
        f'<rect x="0" y="0" width="1280" height="720" fill="#FFFFFF"/>'
        f'<text x="60" y="90" font-family="{family}" font-size="32" fill="#0F172A" data-atom-id="atom:p1:title">第一页 SVG 标题</text>'
        f'</svg>',
        encoding='utf-8',
    )
    svg2 = tmp_path / 'p2.svg'
    svg2.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
        f'<rect x="0" y="0" width="1280" height="720" fill="#F8FAFC"/>'
        f'<text x="60" y="90" font-family="{family}" font-size="32" fill="#0F172A" data-atom-id="atom:p2:title">第二页 SVG 标题</text>'
        f'</svg>',
        encoding='utf-8',
    )
    plan3 = tmp_path / 'p3-plan.json'
    native.write_json(
        plan3,
        {
            'schema': 'deck.native_plan.v1',
            'page': 'p3',
            'canvas_px': {'w': 1280, 'h': 720},
            'background': '#FFFFFF',
            'ops': [
                {
                    'op': 'text',
                    'atom_id': 'atom:p3:title',
                    'text': '第三页 Native 标题',
                    'bbox': [60, 50, 600, 60],
                    'font': family,
                    'size': 32,
                    'color': '#1D4ED8',
                }
            ],
        },
    )
    job = {
        'output': str(tmp_path / 'mixed-out'),
        'canvas': {'width_px': 1280, 'height_px': 720, 'slide_width_in': 13.333, 'slide_height_in': 7.5},
        'fonts': [family],
        'assets': {},
        'pages': [
            {'id': 'p1', 'svg': str(svg1), 'notes': '第一页讲稿', 'content': {'title': '第一页 SVG 标题', 'body_blocks': []}},
            {'id': 'p2', 'svg': str(svg2), 'notes': '第二页讲稿', 'content': {'title': '第二页 SVG 标题', 'body_blocks': []}},
            {'id': 'p3', 'plan': str(plan3), 'notes': '第三页讲稿', 'content': {'title': '第三页 Native 标题', 'body_blocks': []}},
        ],
    }
    result = compile_job(job, preview=False)
    assert result['findings']['status'] == 'pass', result['findings']
    assert result['findings']['findings'] == []
    pres = Presentation(result['pptx'])
    assert len(pres.slides) == 3
    notes = notes_records(Path(result['pptx']).read_bytes())
    assert [(n['page_id'], n['notes']) for n in notes] == [
        ('p1', '第一页讲稿'),
        ('p2', '第二页讲稿'),
        ('p3', '第三页讲稿'),
    ]


def test_sanitize_template_strips_slides_comments_author_and_keeps_master_theme(tmp_path):
    from deck_tools.sanitize import sanitize_template
    from pptx.util import Inches

    # Build a synthetic corporate template with:
    # - custom theme accent1 color (#123456)
    # - corporate master header shape ("企业页眉横幅")
    # - an old slide containing confidential text & speaker notes
    # - author core property & XML comment inside theme1.xml
    raw_template = tmp_path / 'corp-template.pptx'
    prs = Presentation()
    prs.core_properties.author = 'Confidential Author'
    prs.core_properties.comments = 'Internal draft'
    master = prs.slide_masters[0]
    master.placeholders[0].text_frame.text = '示例企业母版页眉'
    old_slide = prs.slides.add_slide(prs.slide_layouts[6])
    old_slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text_frame.text = '旧模板机密页面内容'
    old_slide.notes_slide.notes_text_frame.text = '旧模板私密讲稿'
    prs.save(raw_template)

    # Inject custom theme accent1 (#123456) and a comment part into the template archive.
    with zipfile.ZipFile(raw_template) as zin:
        items = {info.filename: zin.read(info.filename) for info in zin.infolist() if not info.is_dir()}
    theme_xml = items['ppt/theme/theme1.xml'].decode('utf-8')
    theme_xml = theme_xml.replace('4472C4', '123456').replace('4F81BD', '123456')
    theme_xml = theme_xml.replace('</a:theme>', '<!-- internal template comment --></a:theme>')
    items['ppt/theme/theme1.xml'] = theme_xml.encode('utf-8')
    items['ppt/comments/comment1.xml'] = b'<?xml version="1.0" encoding="UTF-8"?><p:cmLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:cm><p:text>secret comment</p:text></p:cm></p:cmLst>'
    with zipfile.ZipFile(raw_template, 'w', zipfile.ZIP_DEFLATED) as zout:
        for name, data in items.items():
            zout.writestr(name, data)

    cleaned_bytes, layout_count = sanitize_template(raw_template.read_bytes(), raw_template.name)
    assert layout_count >= 1
    cleaned_path = tmp_path / 'cleaned-theme.pptx'
    cleaned_path.write_bytes(cleaned_bytes)

    with zipfile.ZipFile(cleaned_path) as archive:
        names = archive.namelist()
        assert not any(n.startswith('ppt/slides/') for n in names)
        assert not any(n.startswith('ppt/notesSlides/') for n in names)
        assert not any(n.startswith('ppt/comments/') for n in names)
        assert not any(n.startswith('docProps/') for n in names)
        theme_out = archive.read('ppt/theme/theme1.xml').decode('utf-8')
        assert '123456' in theme_out
        assert 'internal template comment' not in theme_out
        master_out = archive.read('ppt/slideMasters/slideMaster1.xml').decode('utf-8')
        assert '示例企业母版页眉' in master_out

    # Build a native slide on top of the cleaned corporate template.
    family = _available_font()
    plan_path = tmp_path / 'plan.json'
    native.write_json(
        plan_path,
        {
            'schema': 'deck.native_plan.v1',
            'page': 'p1',
            'canvas_px': {'w': 1280, 'h': 720},
            'background': '#FFFFFF',
            'ops': [
                {
                    'op': 'text',
                    'atom_id': 'atom:p1:title',
                    'text': '新作品正文标题',
                    'bbox': [60, 100, 500, 60],
                    'font': family,
                    'size': 28,
                    'color': '#123456',
                }
            ],
        },
    )
    page = {'id': 'p1', 'content': {'title': '新作品正文标题', 'body_blocks': []}, 'notes': '正式讲稿', 'plan': str(plan_path)}
    assembled = native.assemble({'work': str(tmp_path), 'pages': [page], 'theme': str(cleaned_path)})
    assert assembled['findings'] == {'status': 'pass', 'findings': []}
    out_pptx = Path(assembled['pptx'])
    out_prs = Presentation(out_pptx)
    assert len(out_prs.slides) == 1
    with zipfile.ZipFile(out_pptx) as archive:
        joined = b''.join(archive.read(n) for n in archive.namelist() if n.endswith('.xml'))
        assert b'123456' in archive.read('ppt/theme/theme1.xml')
        assert '示例企业母版页眉'.encode('utf-8') in archive.read('ppt/slideMasters/slideMaster1.xml')
        assert '旧模板机密页面内容'.encode('utf-8') not in joined
        assert '旧模板私密讲稿'.encode('utf-8') not in joined
        assert b'secret comment' not in joined
        assert b'Confidential Author' not in joined

@pytest.mark.parametrize('dimensions', [(10, 7.5), (13.333333, 7.5)])
def test_template_dimensions_and_explicit_background_control_each_native_page(sample, dimensions):
    work, page, plan = sample
    from pptx.util import Inches
    from pptx.dml.color import RGBColor
    prs = Presentation()
    prs.slide_width, prs.slide_height = map(Inches, dimensions)
    prs.slide_master.background.fill.solid()
    prs.slide_master.background.fill.fore_color.rgb = RGBColor.from_string('113355')
    template = work / 'theme.pptx'
    prs.save(template)
    plan['background'] = 'none'
    native.write_json(page['plan'], plan)
    second = _second_page(page, plan)
    second_plan = native.read_json(second['plan'])
    second_plan['background'] = '#221144'
    native.write_json(second['plan'], second_plan)
    output, _, _ = native.generate([page, second], work / 'fit.pptx', mode='deck',
        template_path=template, canvas={'slide_width_in': 5, 'slide_height_in': 5})
    result = Presentation(output)
    assert (result.slide_width, result.slide_height) == (prs.slide_width, prs.slide_height)
    scale = min(prs.slide_width / 800, prs.slide_height / 450)
    shape = result.slides[0].shapes[0]
    assert shape.left == round((prs.slide_width - 800 * scale) / 2 + 10 * scale)
    assert shape.top == round((prs.slide_height - 450 * scale) / 2 + 10 * scale)
    assert result.slides[0]._element.find('p:cSld/p:bg', native.NS) is None
    assert result.slides[1]._element.find('p:cSld/p:bg/p:bgPr/a:solidFill/a:srgbClr', native.NS).get('val') == '221144'


def test_native_uses_requested_canvas_without_a_theme(sample):
    work, page, _plan = sample
    result, _, _ = native.generate([page], work / 'portrait.pptx', mode='deck',
        canvas={'slide_width_in': 7.5, 'slide_height_in': 10})
    prs = Presentation(result)
    assert (prs.slide_width, prs.slide_height) == (6858000, 9144000)
    assert prs.slides[0].shapes[0].top > 2_000_000


def test_blank_optional_atoms_can_be_omitted_or_kept(sample):
    _, page, plan = sample
    page['content']['subtitle'] = '  '
    page['content']['body_blocks'].append({'type': 'bullets', 'id': 'empty', 'heading': '', 'items': []})
    native.validate_plan(plan, page)
    plan['ops'].append({'op': 'text', 'atom_id': 'atom:p1:subtitle', 'text': '  ', 'bbox': [0, 0, 20, 20]})
    native.validate_plan(plan, page)


@pytest.mark.parametrize('field', ['canvas_px', 'ops', 'bbox', 'invalid_ops'])
@pytest.mark.parametrize('command', ['validate-plan', 'render', 'assemble', 'build'])
def test_missing_plan_fields_return_cli_input_error(sample, field, command):
    work, page, plan = sample
    if field == 'bbox':
        del plan['ops'][0]['bbox']
    elif field == 'invalid_ops':
        plan['ops'] = None
    else:
        del plan[field]
    native.write_json(page['plan'], plan)
    job = work / 'validate-job.json'
    native.write_json(job, {'page': page, 'pages': [page], 'work': str(work), 'output': str(work / 'output'), 'canvas': {'slide_width_in': 10, 'slide_height_in': 7.5}})
    result = subprocess.run([sys.executable, '-m', 'deck_tools', command, str(job)], capture_output=True, text=True)
    assert result.returncode == 2, result.stderr
    assert 'Traceback' not in result.stderr


def test_deck_icon_read_rejects_traversal_and_symlink(sample):
    work, page, plan = sample
    icons = work / 'icons'
    icons.mkdir()
    (work / 'private.svg').write_text('<svg/>')
    (icons / 'escaped.svg').symlink_to(work / 'private.svg')
    op = next(op for op in plan['ops'] if op['op'] == 'icon')
    for icon in ['tabler-outline/../private', 'tabler-outline/escaped']:
        op['icon_id'] = icon
        native.write_json(page['plan'], plan)
        with pytest.raises(ValueError, match='图标'):
            native.generate([page], work / 'bad-icon.pptx', mode='deck', icons_dir=icons)


def test_native_icon_does_not_replace_template_media(sample):
    work, page, _plan = sample
    from pptx.opc.package import Part
    from pptx.opc.packuri import PackURI
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    original = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10" fill="#113355"/></svg>'
    prs = Presentation()
    part = Part(PackURI('/ppt/media/icon-1.svg'), 'image/svg+xml', prs.part.package, original)
    prs.slide_master.part.relate_to(part, RT.IMAGE)
    template = work / 'icon-theme.pptx'
    prs.save(template)
    output, _, _ = native.generate([page], work / 'icons.pptx', mode='deck', template_path=template)
    with zipfile.ZipFile(output) as archive:
        assert b'#113355' in archive.read('ppt/media/icon-1.svg')
        icons = [name for name in archive.namelist() if name.startswith('ppt/media/icon-')]
        assert len(icons) == 2
        assert len(set(icons)) == 2

@pytest.mark.parametrize('count', [0, 1])
def test_legacy_raw_theme_is_cleaned_on_use_without_modifying_it(sample, count):
    work, page, _plan = sample
    template = work / 'legacy-theme.pptx'
    prs = Presentation()
    for _ in range(count):
        prs.slides.add_slide(prs.slide_layouts[6])
    prs.save(template)
    with zipfile.ZipFile(template, 'a') as archive:
        archive.writestr('ppt/tags/tag1.xml', '<tag>private-tag</tag>')
        archive.writestr('ppt/media/unused.bin', b'private-media')
    original = template.read_bytes()
    output, _, _ = native.generate([page], work / 'clean-theme.pptx', mode='deck', template_path=template)
    assert template.read_bytes() == original
    assert len(Presentation(output).slides) == 1
    with zipfile.ZipFile(output) as archive:
        assert 'ppt/tags/tag1.xml' not in archive.namelist()
        assert 'ppt/media/unused.bin' not in archive.namelist()


@pytest.mark.parametrize('failure', ['missing_tool', 'renderer_error'])
def test_svg_png_fallback_warnings_record_source_page_for_same_named_icons(sample, monkeypatch, failure):
    import importlib
    from deck_tools.render import NeedsTool, RendererError

    native_assemble = importlib.import_module('deck_tools.native.assemble')
    native_generate = importlib.import_module('deck_tools.native.generate')
    work, page, plan = sample
    second = _second_page(page, plan)
    monkeypatch.setattr(native_assemble, '_resolve_native_fonts', lambda _plans: {})
    native_generate._render_svg_png_cached.cache_clear()
    if failure == 'missing_tool':
        def fail_render(_svg, _extent):
            raise NeedsTool('找不到 rsvg-convert')
    else:
        def fail_render(_svg, _extent):
            raise RendererError('rsvg-convert exited 1')
    monkeypatch.setattr(native_generate, '_render_svg_png', fail_render)

    result = native.assemble({'work': str(work), 'pages': [page, second]})
    warnings = [w for w in result['findings'].get('warnings', []) if w.get('code') == 'svg_png_fallback']
    assert len(warnings) == 2
    assert [w['page_id'] for w in warnings] == [page['id'], second['id']]
    assert len({w['part'] for w in warnings}) == 1
    assert all(w['part'] and w['detail'] for w in warnings)
    if failure == 'missing_tool':
        assert all('rsvg-convert' in w['detail'] for w in warnings)
    else:
        assert all('重新构建' in w['detail'] for w in warnings)


def test_native_readback_flags_only_completely_occluded_title_by_later_opaque_rect(sample):
    from hostenv import resolve_host_font

    work, _page, _plan = sample
    family = resolve_host_font()

    def make_page(pid, ops):
        plan_path = work / f'{pid}.json'
        native.write_json(
            plan_path,
            {
                'schema': 'deck.native_plan.v1',
                'page': pid,
                'background': 'FFFFFF',
                'canvas_px': {'w': 800, 'h': 450},
                'ops': ops,
            },
        )
        return {'id': pid, 'content': {'title': '共享标题'}, 'notes': f'讲稿 {pid}', 'plan': str(plan_path)}

    # Page 1: background rect BEFORE title, plus transparent, noFill, and partial-overlap rects AFTER title -> clean.
    p1 = make_page(
        'p1',
        [
            {'op': 'shape', 'type': 'rect', 'bbox': [10, 10, 540, 80], 'fill': 'E8EEF5'},
            {'op': 'text', 'text': '共享标题', 'atom_id': 'atom:p1:title', 'bbox': [20, 20, 500, 60], 'size': 30, 'font': family, 'color': '111111'},
            {'op': 'shape', 'type': 'rect', 'bbox': [10, 10, 540, 80], 'fill': '1B365D', 'transparency': 40},
            {'op': 'shape', 'type': 'rect', 'bbox': [10, 10, 540, 80], 'fill': 'none', 'line': {'color': '1B365D', 'width': 2}},
            {'op': 'shape', 'type': 'rect', 'bbox': [20, 20, 200, 60], 'fill': '1B365D'},
        ],
    )
    # Page 2: opaque rect AFTER title completely covers title bbox -> flagged!
    p2 = make_page(
        'p2',
        [
            {'op': 'text', 'text': '共享标题', 'atom_id': 'atom:p2:title', 'bbox': [20, 20, 500, 60], 'size': 30, 'font': family, 'color': '111111'},
            {'op': 'shape', 'type': 'rect', 'bbox': [10, 10, 540, 80], 'fill': '1B365D'},
        ],
    )

    result = native.assemble({'work': str(work / 'occluded'), 'pages': [p1, p2]})
    report = result['findings']
    assert report['status'] == 'fail'
    occluded = [item for item in report['findings'] if item['code'] == 'title_occluded']
    assert len(occluded) == 1
    assert occluded[0]['page_id'] == 'p2'
    assert occluded[0]['slide'] == 2
    assert occluded[0]['element'] == 'native_1'
    assert occluded[0]['title_element'] == 'native_0'
    assert occluded[0]['atom_id'] == 'atom:p2:title'
    assert Path(result['pptx']).is_file()
    assert len(Presentation(result['pptx']).slides) == 2

    # Move the covering rectangle below the title -> finding disappears.
    p2_fixed = make_page(
        'p2',
        [
            {'op': 'text', 'text': '共享标题', 'atom_id': 'atom:p2:title', 'bbox': [20, 20, 500, 60], 'size': 30, 'font': family, 'color': '111111'},
            {'op': 'shape', 'type': 'rect', 'bbox': [10, 140, 540, 80], 'fill': '1B365D'},
        ],
    )
    fixed = native.assemble({'work': str(work / 'fixed'), 'pages': [p1, p2_fixed]})
    assert fixed['findings']['status'] == 'pass'
    assert fixed['findings']['findings'] == []


def test_native_title_occlusion_tolerates_sub_emu_rounding_without_false_positives(sample):
    from hostenv import resolve_host_font

    work, _page, _plan = sample
    family = resolve_host_font()
    default_canvas = {'slide_width_in': 13.333333333333334, 'slide_height_in': 7.5}

    def run_case(name, title_box, rect_box):
        plan_path = work / f'{name}.json'
        native.write_json(
            plan_path,
            {
                'schema': 'deck.native_plan.v1',
                'page': 'p1',
                'background': 'FFFFFF',
                'canvas_px': {'w': 1376, 'h': 768},
                'ops': [
                    {
                        'op': 'text',
                        'text': 'Edge Title',
                        'atom_id': 'atom:p1:title',
                        'bbox': title_box,
                        'size': 32,
                        'font': family,
                        'color': '111111',
                    },
                    {
                        'op': 'shape',
                        'type': 'rect',
                        'bbox': rect_box,
                        'fill': '112233',
                    },
                ],
            },
        )
        page = {'id': 'p1', 'content': {'title': 'Edge Title'}, 'notes': '', 'plan': str(plan_path)}
        pptx, _, _ = native.generate([page], work / f'{name}.pptx', mode='single', canvas=default_canvas)
        return native.readback(pptx, [page])

    # Full-slide cover where independent x/w rounding on 1376x768 differs by 1 EMU must still flag.
    full_cover = run_case('full-cover', [60, 40, 1316, 728], [0, 0, 1376, 768])
    assert full_cover['status'] == 'fail'
    assert [f['code'] for f in full_cover['findings']] == ['title_occluded']

    # Flush-edge cover ([2, 40, 100, 50] under [0, 0, 102, 90]) must also flag.
    flush_cover = run_case('flush-cover', [2, 40, 100, 50], [0, 0, 102, 90])
    assert flush_cover['status'] == 'fail'
    assert [f['code'] for f in flush_cover['findings']] == ['title_occluded']

    # Even 1 px uncovered on the right edge remains a partial overlap and must not flag.
    partial = run_case('partial-1px', [2, 40, 100, 50], [0, 0, 101, 90])
    assert partial['status'] == 'pass'
    assert partial['findings'] == []


@pytest.mark.render
def test_native_title_occlusion_matches_real_rendered_pixels(sample):
    from hostenv import resolve_host_font

    work, _page, _plan = sample
    family = resolve_host_font()

    def make_page(pid, ops):
        plan_path = work / f'render-{pid}.json'
        native.write_json(
            plan_path,
            {
                'schema': 'deck.native_plan.v1',
                'page': pid,
                'background': 'FFFFFF',
                'canvas_px': {'w': 800, 'h': 450},
                'ops': ops,
            },
        )
        return {'id': pid, 'content': {'title': 'VISIBLE TITLE'}, 'notes': '', 'plan': str(plan_path)}

    p1 = make_page(
        'p1',
        [
            {'op': 'shape', 'type': 'rect', 'bbox': [10, 10, 540, 80], 'fill': 'FFFFFF'},
            {'op': 'text', 'text': 'VISIBLE TITLE', 'atom_id': 'atom:p1:title', 'bbox': [20, 20, 500, 60], 'size': 36, 'font': family, 'color': '000000'},
        ],
    )
    p2 = make_page(
        'p2',
        [
            {'op': 'text', 'text': 'VISIBLE TITLE', 'atom_id': 'atom:p2:title', 'bbox': [20, 20, 500, 60], 'size': 36, 'font': family, 'color': '000000'},
            {'op': 'shape', 'type': 'rect', 'bbox': [10, 10, 540, 80], 'fill': '224488'},
        ],
    )
    result = native.assemble({'work': str(work / 'render-check'), 'pages': [p1, p2], 'preview': True})
    assert [f['page_id'] for f in result['findings']['findings'] if f['code'] == 'title_occluded'] == ['p2']

    with Image.open(result['render_pngs'][0]).convert('RGB') as img1, Image.open(result['render_pngs'][1]).convert('RGB') as img2:
        # Sample the title region (20..520, 20..80 in 800x450 canvas).
        box1 = (round(img1.width * 20 / 800), round(img1.height * 20 / 450), round(img1.width * 520 / 800), round(img1.height * 80 / 450))
        box2 = (round(img2.width * 20 / 800), round(img2.height * 20 / 450), round(img2.width * 520 / 800), round(img2.height * 80 / 450))
        crop1 = img1.crop(box1)
        crop2 = img2.crop(box2)
        pixels1 = crop1.get_flattened_data() if hasattr(crop1, 'get_flattened_data') else crop1.getdata()
        pixels2 = crop2.get_flattened_data() if hasattr(crop2, 'get_flattened_data') else crop2.getdata()
        dark_on_p1 = sum(1 for r, g, b in pixels1 if r < 80 and g < 80 and b < 80)
        dark_on_p2 = sum(1 for r, g, b in pixels2 if r < 20 and g < 20 and b < 20)
        # Page 1 renders visible black title pixels; Page 2 is uniformly covered by #224488.
        assert dark_on_p1 > 100
        assert dark_on_p2 == 0


@pytest.mark.parametrize(
    'mutate,expected_loc',
    [
        (lambda ops: ops[0].__setitem__('type', 'notARealShape'), 'ops[0].type'),
        (lambda ops: ops[0].__setitem__('type', 'bad-shape!'), 'ops[0].type'),
        (lambda ops: ops[0].__setitem__('radius', '8'), 'ops[0].radius'),
        (lambda ops: ops[0].__setitem__('radius', True), 'ops[0].radius'),
        (lambda ops: ops[0].__setitem__('radius', -2), 'ops[0].radius'),
        (lambda ops: ops[0].__setitem__('transparency', True), 'ops[0].transparency'),
        (lambda ops: ops[0].__setitem__('transparency', 'half'), 'ops[0].transparency'),
        (lambda ops: ops[0].__setitem__('transparency', 101), 'ops[0].transparency'),
        (lambda ops: ops[0].__setitem__('transparency', -1), 'ops[0].transparency'),
        (lambda ops: ops[0].__setitem__('line', 'solid'), 'ops[0].line'),
        (lambda ops: ops[0]['line'].__setitem__('width', True), 'ops[0].line.width'),
        (lambda ops: ops[0]['line'].__setitem__('width', 0), 'ops[0].line.width'),
        (lambda ops: ops[0]['line'].__setitem__('arrowheads', 'triangle'), 'ops[0].line.arrowheads'),
        (lambda ops: ops[0]['line'].__setitem__('arrowheads', {'end': []}), 'ops[0].line.arrowheads.end'),
        (lambda ops: ops[0].__setitem__('flip', 'horizontal'), 'ops[0].flip'),
        (lambda ops: ops[1].__setitem__('size', '28'), 'ops[1].size'),
        (lambda ops: ops[1].__setitem__('size', False), 'ops[1].size'),
        (lambda ops: ops[1].__setitem__('size', 0), 'ops[1].size'),
        (lambda ops: ops[1].__setitem__('font', 123), 'ops[1].font'),
        (lambda ops: ops[1].__setitem__('align', []), 'ops[1].align'),
        (lambda ops: ops[1].__setitem__('valign', 1), 'ops[1].valign'),
        (lambda ops: ops[4].__setitem__('width', True), 'ops[4].width'),
        (lambda ops: ops[4].__setitem__('width', -1), 'ops[4].width'),
        (lambda ops: ops[4].__setitem__('arrowheads', 'triangle'), 'ops[4].arrowheads'),
        (lambda ops: ops[4].__setitem__('arrowheads', {'start': 1}), 'ops[4].arrowheads.start'),
        (lambda ops: ops[5].__setitem__('size', '18'), 'ops[5].size'),
        (lambda ops: ops[5].__setitem__('font', 123), 'ops[5].font'),
        (lambda ops: ops[5].__setitem__('header_style', {'size': True}), 'ops[5].header_style.size'),
        (lambda ops: ops[5].__setitem__('header_style', {'font': 99}), 'ops[5].header_style.font'),
        (lambda ops: ops[5]['cells'][0][0].__setitem__('size', -5), 'ops[5].cells[0][0].size'),
        (lambda ops: ops[5]['cells'][0][0].__setitem__('font', 99), 'ops[5].cells[0][0].font'),
    ],
)
def test_invalid_optional_native_plan_fields_locate_op_and_return_exit_2(sample, mutate, expected_loc):
    work, page, plan = sample
    mutate(plan['ops'])
    native.write_json(page['plan'], plan)
    job = work / 'opt-job.json'
    native.write_json(job, {'page': page, 'pages': [page], 'work': str(work), 'output': str(work / 'out')})
    result = subprocess.run([sys.executable, '-m', 'deck_tools', 'validate-plan', str(job)], capture_output=True, text=True)
    assert result.returncode == 2, result.stderr
    assert expected_loc in result.stderr
    assert 'Traceback' not in result.stderr


def test_valid_optional_native_boundary_values_and_omissions_still_generate(sample):
    work, page, plan = sample
    # Boundary values: radius=0, transparency=0 and 100, omitted optional fields.
    plan['ops'][0]['radius'] = 0
    plan['ops'][0]['transparency'] = 100
    plan['ops'][1].pop('size', None)
    plan['ops'][4].pop('width', None)
    native.write_json(page['plan'], plan)
    report = native.validate_plan(plan, page)
    assert report['page'] == 'p1'
    output, _, _ = native.generate([page], work / 'boundary.pptx', mode='deck')
    assert output.is_file()
    assert len(Presentation(output).slides) == 1


def _arrow_plan_with_bindings(work, *, include_title=True):
    from hostenv import resolve_host_font

    font = resolve_host_font()
    plan_path = work / 'arrow-bindings.json'
    ops = [
        # Arrow placed BEFORE its target rectangles to verify layer order and forward resolution.
        {
            'op': 'arrow',
            'start': [220, 165],
            'end': [460, 165],
            'from': {'ref': 'box_a', 'site': 'right'},
            'to': {'ref': 'box_b', 'site': 'left'},
            'color': '225588',
            'width': 3,
            'arrowheads': {'end': 'triangle'},
        },
        {
            'op': 'shape',
            'id': 'box_a',
            'type': 'rect',
            'bbox': [40, 120, 180, 90],
            'fill': 'EEF2F7',
            'line': {'color': '225588', 'width': 2},
        },
        {
            'op': 'shape',
            'id': 'box_b',
            'type': 'roundRect',
            'bbox': [460, 120, 180, 90],
            'radius': 12,
            'fill': 'EEF2F7',
            'line': {'color': '225588', 'width': 2},
        },
        # Reverse auto-site arrow (right box -> left box): must keep stCxn=box_b, endCxn=box_a, flipH=1.
        {
            'op': 'arrow',
            'start': [460, 165],
            'end': [220, 165],
            'from': {'ref': 'box_b'},
            'to': {'ref': 'box_a', 'site': 'auto'},
            'color': '883322',
            'width': 2,
            'arrowheads': {'end': 'stealth'},
        },
        # Single-ended binding: start bound to box_a bottom, end free.
        {
            'op': 'arrow',
            'start': [130, 210],
            'end': [130, 320],
            'from': {'ref': 'box_a', 'site': 'bottom'},
            'color': '225588',
            'width': 2,
            'arrowheads': {'end': 'arrow'},
        },
        # Free coordinate arrow: must stay unbound (no stCxn/endCxn).
        {
            'op': 'arrow',
            'start': [40, 360],
            'end': [240, 360],
            'color': '444444',
            'width': 2,
            'arrowheads': {'end': 'triangle'},
        },
    ]
    if include_title:
        ops.append(
            {
                'op': 'text',
                'text': '连接箭头合成测试',
                'atom_id': 'atom:p1:title',
                'bbox': [40, 20, 420, 50],
                'size': 28,
                'font': font,
                'color': '112233',
            }
        )
    plan = {
        'schema': 'deck.native_plan.v1',
        'page': 'p1',
        'canvas_px': {'w': 800, 'h': 450},
        'background': 'FFFFFF',
        'ops': ops,
    }
    native.write_json(plan_path, plan)
    page = {
        'id': 'p1',
        'content': {'title': '连接箭头合成测试'} if include_title else {},
        'notes': '合成箭头讲稿',
        'plan': str(plan_path),
    }
    return page, plan


def _slide_connection_summary(pptx_bytes):
    with zipfile.ZipFile(io.BytesIO(pptx_bytes)) as archive:
        root = etree.fromstring(archive.read('ppt/slides/slide1.xml'))
    sp_tree = root.find('p:cSld/p:spTree', native.NS)
    children = [child for child in sp_tree if etree.QName(child).localname in ('sp', 'cxnSp')]
    order = []
    shapes = {}
    connectors = {}
    for child in children:
        tag = etree.QName(child).localname
        if tag == 'sp':
            cnv = child.find('p:nvSpPr/p:cNvPr', native.NS)
            name = cnv.get('name')
            order.append(name)
            shapes[name] = cnv.get('id')
        else:
            cnv = child.find('p:nvCxnSpPr/p:cNvPr', native.NS)
            cxn_pr = child.find('p:nvCxnSpPr/p:cNvCxnSpPr', native.NS)
            xfrm = child.find('p:spPr/a:xfrm', native.NS)
            tail = child.find('p:spPr/a:ln/a:tailEnd', native.NS)
            st = cxn_pr.find('a:stCxn', native.NS)
            en = cxn_pr.find('a:endCxn', native.NS)
            name = cnv.get('name')
            order.append(name)
            connectors[name] = {
                'id': cnv.get('id'),
                'st': (st.get('id'), st.get('idx')) if st is not None else None,
                'end': (en.get('id'), en.get('idx')) if en is not None else None,
                'flipH': xfrm.get('flipH') if xfrm is not None else None,
                'flipV': xfrm.get('flipV') if xfrm is not None else None,
                'tailEnd': tail.get('type') if tail is not None else None,
            }
    return order, shapes, connectors


@pytest.mark.parametrize('mode', ['single', 'deck'])
def test_arrow_endpoint_bindings_preserve_order_direction_sites_and_sanitize(tmp_path, mode):
    page, plan = _arrow_plan_with_bindings(tmp_path)
    report = native.validate_plan(plan, page)
    assert report == {'page': 'p1', 'atoms': 1}

    output, _, _ = native.generate([page], tmp_path / f'arrows-{mode}.pptx', mode=mode)
    raw = output.read_bytes()
    order, shapes, connectors = _slide_connection_summary(raw)

    # Layer order: connector native_0 emitted before rectangles native_1 and native_2.
    assert order.index('native_0') < order.index('native_1') < order.index('native_2')
    box_a_id = shapes['native_1']
    box_b_id = shapes['native_2']
    assert box_a_id != box_b_id

    # Forward arrow: box_a right (3) -> box_b left (1), no flipH, triangle tailEnd.
    assert connectors['native_0']['st'] == (box_a_id, '3')
    assert connectors['native_0']['end'] == (box_b_id, '1')
    assert connectors['native_0']['flipH'] is None
    assert connectors['native_0']['tailEnd'] == 'triangle'

    # Reverse auto arrow: box_b left (1) -> box_a right (3), flipH="1", stealth tailEnd intact.
    assert connectors['native_3']['st'] == (box_b_id, '1')
    assert connectors['native_3']['end'] == (box_a_id, '3')
    assert connectors['native_3']['flipH'] == '1'
    assert connectors['native_3']['tailEnd'] == 'stealth'

    # Single-ended binding: start bound to box_a bottom (2), end free.
    assert connectors['native_4']['st'] == (box_a_id, '2')
    assert connectors['native_4']['end'] is None

    # Free line: no stCxn / endCxn.
    assert connectors['native_5']['st'] is None
    assert connectors['native_5']['end'] is None

    # Native readback passes cleanly.
    readback_report = native.readback(output, [page])
    assert readback_report['status'] == 'pass', readback_report

    # Export sanitize keeps all stCxn/endCxn targets, indices, and flipH intact.
    cleaned = sanitize_pptx(raw, 'arrows.pptx')
    with zipfile.ZipFile(io.BytesIO(cleaned)) as archive:
        clean_root = etree.fromstring(archive.read('ppt/slides/slide1.xml'))
    clean_sp_tree = clean_root.find('p:cSld/p:spTree', native.NS)
    clean_cxns = clean_sp_tree.findall('p:cxnSp', native.NS)
    assert len(clean_cxns) == 4
    # Connectors appear in exact z-order: [0]=forward, [1]=reverse, [2]=single-ended, [3]=free.
    fwd, rev, single_end, free_line = clean_cxns
    assert fwd.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn', native.NS).attrib == {'id': box_a_id, 'idx': '3'}
    assert fwd.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn', native.NS).attrib == {'id': box_b_id, 'idx': '1'}
    assert rev.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn', native.NS).attrib == {'id': box_b_id, 'idx': '1'}
    assert rev.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn', native.NS).attrib == {'id': box_a_id, 'idx': '3'}
    assert rev.find('p:spPr/a:xfrm', native.NS).get('flipH') == '1'
    assert single_end.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn', native.NS).attrib == {'id': box_a_id, 'idx': '2'}
    assert single_end.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn', native.NS) is None
    assert free_line.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn', native.NS) is None
    assert free_line.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn', native.NS) is None


@pytest.mark.parametrize(
    'mutate,expected_loc',
    [
        (lambda ops: ops[0].__setitem__('id', ''), 'ops[0].id'),
        (lambda ops: ops[0].__setitem__('id', 123), 'ops[0].id'),
        (
            lambda ops: (
                ops[0].__setitem__('id', 'dup'),
                ops.append({'op': 'shape', 'id': 'dup', 'type': 'rect', 'bbox': [10, 70, 50, 30], 'fill': 'FFFFFF'}),
            ),
            'ops[7].id',
        ),
        (lambda ops: ops[4].__setitem__('from', 'box_a'), 'ops[4].from'),
        (lambda ops: ops[4].__setitem__('from', {'ref': 'missing_box'}), 'ops[4].from.ref'),
        (lambda ops: ops[4].__setitem__('to', {'ref': 'missing_box'}), 'ops[4].to.ref'),
        (
            lambda ops: (
                ops.append({'op': 'shape', 'id': 'oval_1', 'type': 'ellipse', 'bbox': [10, 70, 40, 40], 'fill': 'FFFFFF'}),
                ops[4].__setitem__('from', {'ref': 'oval_1'}),
            ),
            'ops[4].from.ref',
        ),
        (
            lambda ops: (
                ops[6].__setitem__('id', 'custom_1'),
                ops[4].__setitem__('to', {'ref': 'custom_1'}),
            ),
            'ops[4].to.ref',
        ),
        (
            lambda ops: (
                ops[0].__setitem__('id', 'box_a'),
                ops[4].__setitem__('from', {'ref': 'box_a', 'site': 'center'}),
            ),
            'ops[4].from.site',
        ),
        (
            lambda ops: (
                ops[0].__setitem__('id', 'box_a'),
                ops[4].__setitem__('from', {'ref': 'box_a', 'extra': True}),
            ),
            'ops[4].from',
        ),
        (
            lambda ops: (
                ops[0].__setitem__('id', 'box_a'),
                ops[4].__setitem__('from', {'ref': 'box_a', 'site': 'left'}),
                ops[4].__setitem__('to', {'ref': 'box_a', 'site': 'right'}),
            ),
            'ops[4].to.ref',
        ),
    ],
)
def test_invalid_arrow_endpoint_bindings_locate_op_and_return_exit_2(sample, mutate, expected_loc):
    work, page, plan = sample
    mutate(plan['ops'])
    native.write_json(page['plan'], plan)
    job = work / 'arrow-err-job.json'
    native.write_json(job, {'page': page})
    result = subprocess.run(
        [sys.executable, '-m', 'deck_tools', 'validate-plan', str(job)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2, result.stderr
    assert expected_loc in result.stderr
    assert 'Traceback' not in result.stderr


@pytest.mark.render
def test_bound_rect_arrow_survives_libreoffice_roundtrip_and_keeps_direction(tmp_path):
    from deck_tools.render import executable

    page, _plan = _arrow_plan_with_bindings(tmp_path)
    out_pptx, _, _ = native.generate([page], tmp_path / 'bound.pptx', mode='single')
    soffice = executable('soffice')
    profile = tmp_path / 'lo-profile'
    profile.mkdir()
    roundtrip_dir = tmp_path / 'roundtrip'
    roundtrip_dir.mkdir()
    res = subprocess.run(
        [
            soffice,
            f'-env:UserInstallation=file://{profile}',
            '--headless',
            '--convert-to',
            'pptx',
            '--outdir',
            str(roundtrip_dir),
            str(out_pptx),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert res.returncode == 0, res.stderr
    rt_pptx = roundtrip_dir / 'bound.pptx'
    assert rt_pptx.is_file()
    with zipfile.ZipFile(rt_pptx) as archive:
        root = etree.fromstring(archive.read('ppt/slides/slide1.xml'))
    sp_tree = root.find('p:cSld/p:spTree', native.NS)
    cxns = sp_tree.findall('p:cxnSp', native.NS)
    assert len(cxns) == 4
    fwd, rev, single_end, free_line = cxns
    fwd_st = fwd.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn', native.NS)
    fwd_end = fwd.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn', native.NS)
    rev_st = rev.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn', native.NS)
    rev_end = rev.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn', native.NS)
    assert fwd_st is not None and fwd_end is not None
    assert rev_st is not None and rev_end is not None
    # Forward and reverse connectors stay opposite and preserve exact site indices.
    assert fwd_st.get('idx') == '3'
    assert fwd_end.get('idx') == '1'
    assert rev_st.get('idx') == '1'
    assert rev_end.get('idx') == '3'
    assert fwd_st.get('id') == rev_end.get('id')
    assert fwd_end.get('id') == rev_st.get('id')
    assert fwd_st.get('id') != fwd_end.get('id')
    assert single_end.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn', native.NS).get('idx') == '2'
    assert single_end.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn', native.NS) is None
    assert free_line.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn', native.NS) is None
    assert free_line.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn', native.NS) is None
