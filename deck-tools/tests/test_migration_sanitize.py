import json
import subprocess
import sys

import pytest

from legacy_pptx_fixture import PRIVATE_PATH, inspect_pptx, make_pptx
from deck_tools.sanitize import OperationError, public_projection_safe


@pytest.mark.parametrize("value", [
    "https://example.com/home/products",
    '资料见 "https://example.com/Users/guide"，正文继续。',
    "参考 https://example.com/root/guide 和 http://example.com/opt/catalog",
])
def test_public_urls_are_not_local_paths(value):
    public_projection_safe({"title": value}, "page")


@pytest.mark.parametrize("value", [
    "https://example.com/home/products /Users/example/document.txt",
    "/home/example/document.txt https://example.com/home/products",
    "https://example.com/sk-abcdefghijklmnop123456",
    "https://example.com/home/products Bearer abcdefghijklmnop",
    "https://example.com/home/products?api_key=secret",
    "https://user:password@example.com/home/products",
    "file:///Users/example/document.txt",
])
def test_url_exemption_preserves_path_and_credential_checks(value):
    with pytest.raises(OperationError):
        public_projection_safe({"title": value}, "page")


def clean(tmp_path, source, name, **options):
    output = tmp_path / name
    job = tmp_path / (name + ".json")
    job.write_text(json.dumps({"path": str(source), "output": str(output), **options}))
    result = subprocess.run([sys.executable, "-m", "deck_tools", "sanitize", str(job)],
                            capture_output=True, text=True)
    return result, output


def test_migration_cleanup_preserves_historical_notes_and_unnamed_slides(tmp_path):
    source = tmp_path / "old.pptx"
    make_pptx(source)
    original = source.read_bytes()
    before = inspect_pptx(source)
    result, output = clean(tmp_path, source, "clean.pptx", preserve_notes=True)
    assert result.returncode == 0, result.stderr
    after = inspect_pptx(output)
    assert after["slides"] == before["slides"]
    assert after["notes"] == before["notes"]
    assert not after["private"] and not after["atoms"]
    assert source.read_bytes() == original
    result, repeated = clean(tmp_path, output, "again.pptx", preserve_notes=True)
    assert result.returncode == 0, result.stderr
    assert inspect_pptx(repeated) == after
    result, reading = clean(tmp_path, source, "reading.pptx")
    assert result.returncode == 0, result.stderr
    assert all(not row["notes"] for row in inspect_pptx(reading)["notes"])


@pytest.mark.parametrize("variant,field", [("private-notes", "讲稿第 3 段"),
                                           ("private-title", "cNvPr.title")])
def test_cleanup_rejection_names_actual_slide_field_and_rule(tmp_path, variant, field):
    source = tmp_path / "old.pptx"
    make_pptx(source, variant)
    result, output = clean(tmp_path, source, "clean.pptx", preserve_notes=True)
    assert result.returncode == 4, result.stderr
    assert "第 2 页" in result.stderr and field in result.stderr
    assert "本机路径" in result.stderr
    assert PRIVATE_PATH not in result.stderr
    assert "TypeError" not in result.stderr
    assert not output.exists()


def test_damaged_pptx_reports_a_tool_failure_without_a_download_file(tmp_path):
    source = tmp_path / "old.pptx"
    source.write_bytes(b"PK damaged historical package")
    result, output = clean(tmp_path, source, "clean.pptx", preserve_notes=True)
    assert result.returncode == 4, result.stderr
    assert "PPTX" in result.stderr and "Traceback" not in result.stderr
    assert not output.exists()


def test_text_safe_rejects_unc_share_path():
    from deck_tools.sanitize import OperationError, text_safe

    with pytest.raises(OperationError, match="本机路径"):
        text_safe(r"见 \\fileserver\share\budget.xlsx", "slide1")


def test_export_and_template_svg_sanitization_stays_strict_on_relative_links():
    import io
    import zipfile
    from pptx import Presentation
    from deck_tools.sanitize import OperationError, sanitize_template, svg as sanitize_svg

    linked_svg = (
        b'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12">'
        b'<image href="sibling.png" width="12" height="12"/>'
        b"</svg>"
    )
    with pytest.raises(OperationError, match="not self-contained"):
        sanitize_svg(linked_svg, "export.svg")

    buf = io.BytesIO()
    Presentation().save(buf)
    tmpl_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as src, zipfile.ZipFile(
        tmpl_buf, "w", zipfile.ZIP_DEFLATED
    ) as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == "ppt/slideMasters/_rels/slideMaster1.xml.rels":
                rel_tag = (
                    b'<Relationship Id="rId99" '
                    b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                    b'Target="../media/logo.svg"/></Relationships>'
                )
                data = data.replace(b"</Relationships>", rel_tag)
            dst.writestr(info, data)
        dst.writestr("ppt/media/logo.svg", linked_svg)
    with pytest.raises(OperationError, match="not self-contained"):
        sanitize_template(tmpl_buf.getvalue(), "theme.pptx")
