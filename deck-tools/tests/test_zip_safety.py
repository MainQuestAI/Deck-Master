"""The existing archive limits apply across actual reads, including cleaning."""

import io
import zipfile

import pytest
from pptx import Presentation

from deck_tools import sanitize, sources, zip_safety
from deck_tools.errors import SourceUnreadable


def test_source_pptx_accumulates_across_slides_and_notes(tmp_path, monkeypatch):
    prs = Presentation()
    for _ in range(4):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        slide.shapes.add_textbox(0, 0, 10000, 10000).text = 'A' * 1200
    path = tmp_path / 'many.pptx'
    prs.save(path)
    monkeypatch.setattr(zip_safety, 'MAX_ZIP_MEMBER_BYTES', 20_000)
    monkeypatch.setattr(zip_safety, 'MAX_ZIP_TOTAL_BYTES', 5_000)
    with pytest.raises(SourceUnreadable, match='累计'):
        sources._read_pptx(path)


@pytest.mark.parametrize('cleaner', [sanitize.pptx, sanitize.sanitize_template])
def test_sanitizers_bound_cumulative_retained_parts(monkeypatch, cleaner):
    stream = io.BytesIO()
    Presentation().save(stream)
    monkeypatch.setattr(zip_safety, 'MAX_ZIP_MEMBER_BYTES', 30_000)
    monkeypatch.setattr(zip_safety, 'MAX_ZIP_TOTAL_BYTES', 15_000)
    with pytest.raises(ValueError, match='累计'):
        cleaner(stream.getvalue(), 'fixture.pptx')


def test_bounded_reader_does_not_count_the_same_part_twice(monkeypatch):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        archive.writestr('a', b'a' * 6)
        archive.writestr('b', b'b' * 6)
    monkeypatch.setattr(zip_safety, 'MAX_ZIP_TOTAL_BYTES', 10)
    with zip_safety.BoundedZipFile(stream) as archive:
        assert archive.read('a') == archive.read('a') == b'a' * 6
        with pytest.raises(ValueError, match='累计'):
            archive.read('b')
