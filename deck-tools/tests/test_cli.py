import json
from pathlib import Path
import subprocess
import sys

import pytest

from deck_tools.sources import read_source


def invoke(tmp_path, path):
    job = tmp_path / "job.json"
    job.write_text(json.dumps({"path": str(path)}), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "deck_tools", "read-source", str(job)],
        capture_output=True, text=True, check=False,
    )


@pytest.mark.parametrize("suffix", ["txt", "md", "json"])
def test_subprocess_keeps_text_locators_and_zero(tmp_path, suffix):
    text = '{"a/b~c":0}' if suffix == "json" else "合成材料\n末尾约束\n"
    source = tmp_path / f"source.{suffix}"
    source.write_text(text, encoding="utf-8")
    output = invoke(tmp_path, source)
    assert output.returncode == 0, output.stderr
    data = json.loads(output.stdout)
    assert data["status"] == "read"
    assert data["locators"]
    if suffix == "json":
        assert data["locators"][0] == {"locator": "/a~1b~0c", "kind": "value", "text": "0"}
    else:
        assert data["text"] == text
    assert source.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("suffix,data", [("json", b"{broken"), ("txt", b"\xff"), ("docx", b"not a zip"), ("docx", b"PK")])
def test_reader_failure_has_no_success_json(tmp_path, suffix, data):
    source = tmp_path / f"source.{suffix}"
    source.write_bytes(data)
    output = invoke(tmp_path, source)
    assert output.returncode == 2
    assert not output.stdout
    assert output.stderr


def test_pptx_table_and_notes_are_read_without_project_kernel(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    table = slide.shapes.add_table(1, 2, 0, 0, Inches(4), Inches(1)).table
    table.cell(0, 0).text = "合成项"
    table.cell(0, 1).text = "0"
    slide.notes_slide.notes_text_frame.text = "合成讲稿"
    source = tmp_path / "source.pptx"
    presentation.save(source)
    output = invoke(tmp_path, source)
    assert output.returncode == 0, output.stderr
    result = json.loads(output.stdout)
    assert "合成项" in result["text"] and "合成讲稿" in result["text"]
    assert result["locators"][0]["locator"] == "slide-1"


def test_missing_pdf_dependency_preserves_needs_tool(tmp_path, monkeypatch):
    monkeypatch.setattr("deck_tools.sources.shutil.which", lambda name: None)
    source = tmp_path / "source.pdf"
    source.write_bytes(b"synthetic pdf input")
    result = read_source(source)
    assert result.status == "needs_tool"
    assert "pdftotext" in result.detail


def test_image_reports_visual_work_and_unknown_format_reports_missing_reader(tmp_path):
    source = tmp_path / "source.svg"
    source.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
    assert json.loads(invoke(tmp_path, source).stdout)["status"] == "pending_visual"
    unknown = tmp_path / "source.xyz"
    unknown.write_text("synthetic unknown format", encoding="utf-8")
    assert json.loads(invoke(tmp_path, unknown).stdout)["status"] == "needs_tool"


def test_non_object_job_is_input_error(tmp_path):
    job = tmp_path / "job.json"
    job.write_text("null", encoding="utf-8")
    output = subprocess.run([sys.executable, "-m", "deck_tools", "read-source", str(job)], capture_output=True, text=True, check=False)
    assert output.returncode == 2 and not output.stdout


def test_read_source_rejects_high_ratio_zip_bomb(tmp_path):
    import zipfile

    bomb = tmp_path / "bomb.docx"
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"A" * (2 * 1024 * 1024))
    output = invoke(tmp_path, bomb)
    assert output.returncode == 2
    assert not output.stdout
    assert "压缩" in output.stderr or "上限" in output.stderr


def test_read_source_pptx_ignores_unrelated_large_media(tmp_path):
    import zipfile
    from pptx import Presentation

    src = tmp_path / "with-media.pptx"
    pres = Presentation()
    slide = pres.slides.add_slide(pres.slide_layouts[6])
    slide.shapes.add_textbox(0, 0, 1000000, 500000).text_frame.text = "只读幻灯片正文"
    pres.save(src)
    with zipfile.ZipFile(src, "a", compression=zipfile.ZIP_DEFLATED) as archive:
        # Simulate a large video entry that would bloat memory if python-pptx loaded all parts.
        archive.writestr("ppt/media/video1.mp4", b"\x00" * (4 * 1024 * 1024))
    output = invoke(tmp_path, src)
    assert output.returncode == 0, output.stderr
    data = json.loads(output.stdout)
    assert "只读幻灯片正文" in data["text"]


def test_normalize_image_transposes_exif_and_rejects_non_image(tmp_path):
    from PIL import Image

    src = tmp_path / "portrait.jpg"
    im = Image.new("RGB", (20, 10), "teal")
    ex = im.getexif()
    ex[274] = 6
    im.save(src, format="JPEG", exif=ex.tobytes())
    out = tmp_path / "out.jpg"
    job = tmp_path / "job.json"
    job.write_text(json.dumps({"path": str(src), "output": str(out), "svg": False}), encoding="utf-8")
    res = subprocess.run([sys.executable, "-m", "deck_tools", "normalize-image", str(job)], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    assert payload["normalized"] is True
    assert payload["width"] == 10
    assert payload["height"] == 20
    with Image.open(out) as cleaned:
        assert cleaned.size == (10, 20)
        assert cleaned.getexif().get(274, 1) == 1

    bad = tmp_path / "not-image.png"
    bad.write_bytes(b"not a valid image")
    bad_job = tmp_path / "bad.json"
    bad_job.write_text(json.dumps({"path": str(bad), "output": str(tmp_path / "bad-out.png"), "svg": False}), encoding="utf-8")
    bad_res = subprocess.run([sys.executable, "-m", "deck_tools", "normalize-image", str(bad_job)], capture_output=True, text=True, check=False)
    assert bad_res.returncode == 2
    assert not bad_res.stdout


def test_svg_error_exits_2_with_structured_diagnostic_and_internal_bug_exits_4(tmp_path):
    svg = tmp_path / "bad.svg"
    svg.write_text("<svg viewBox='0 0 100 100'><script/></svg>", encoding="utf-8")
    job = tmp_path / "svg-job.json"
    job.write_text(
        json.dumps(
            {
                "output": str(tmp_path / "out"),
                "canvas": {"width_px": 1280, "height_px": 720, "slide_width_in": 13.333, "slide_height_in": 7.5},
                "fonts": [],
                "assets": {},
                "pages": [{"id": "p1", "svg": str(svg), "notes": "", "content": {"title": "测试"}}],
            }
        ),
        encoding="utf-8",
    )
    svg_out = subprocess.run(
        [sys.executable, "-m", "deck_tools", "check-page", str(job)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert svg_out.returncode == 2
    assert not svg_out.stdout
    diag = json.loads(svg_out.stderr)
    assert diag["code"] == "svg_subset"
    assert "message" in diag

    # Unexpected internal KeyError inside a tool must exit 4 (tool bug), never 2 (input error).
    code = (
        "import sys, deck_tools.__main__ as m\n"
        "m.diagnose = lambda fonts: (_ for _ in ()).throw(KeyError('internal_bug'))\n"
        "sys.argv = ['deck_tools', 'doctor', sys.argv[1]]\n"
        "sys.exit(m.main())\n"
    )
    doc_job = tmp_path / "doc.json"
    doc_job.write_text("{}", encoding="utf-8")
    bug_out = subprocess.run(
        [sys.executable, "-c", code, str(doc_job)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bug_out.returncode == 4
    assert "KeyError" in bug_out.stderr


def _run_normalize_svg(tmp_path, svg_path, out_name="out.png"):
    out = tmp_path / out_name
    job = tmp_path / f"{out_name}.job.json"
    job.write_text(json.dumps({"path": str(svg_path), "output": str(out), "svg": True}), encoding="utf-8")
    other_cwd = tmp_path / "isolated-cwd"
    other_cwd.mkdir(exist_ok=True)
    res = subprocess.run(
        [sys.executable, "-m", "deck_tools", "normalize-image", str(job)],
        cwd=other_cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    return res, out


def test_normalize_svg_accepts_self_contained_data_uri_and_same_dir_linked_images(tmp_path):
    import base64
    import io
    import shutil
    from PIL import Image

    if shutil.which("rsvg-convert") is None:
        pytest.skip("rsvg-convert not installed")

    asset_dir = tmp_path / "svg-assets"
    sub_dir = asset_dir / "nested"
    sub_dir.mkdir(parents=True)

    # 1. Self-contained vector SVG -> blue pixels.
    standalone = asset_dir / "standalone.svg"
    standalone.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12">'
        '<rect width="12" height="12" fill="#0000ff"/>'
        "</svg>",
        encoding="utf-8",
    )
    res, out = _run_normalize_svg(tmp_path, standalone, "standalone.png")
    assert res.returncode == 0, res.stderr
    with Image.open(out) as im:
        assert im.convert("RGB").getpixel((6, 6)) == (0, 0, 255)

    # 2. Same-dir relative linked PNG (plus nested subdir) -> red pixels rendered from sibling file.
    red_png = sub_dir / "red.png"
    Image.new("RGB", (12, 12), (255, 0, 0)).save(red_png)
    linked = asset_dir / "linked.svg"
    linked.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12">'
        '<image href="nested/red.png" width="12" height="12"/>'
        "</svg>",
        encoding="utf-8",
    )
    res, out = _run_normalize_svg(tmp_path, linked, "linked.png")
    assert res.returncode == 0, res.stderr
    with Image.open(out) as im:
        assert im.convert("RGB").getpixel((6, 6)) == (255, 0, 0)

    # 3. Embedded data: URI -> green pixels.
    buf = io.BytesIO()
    Image.new("RGB", (12, 12), (0, 200, 0)).save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    embedded = asset_dir / "embedded.svg"
    embedded.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12">'
        f'<image href="data:image/png;base64,{b64}" width="12" height="12"/>'
        "</svg>",
        encoding="utf-8",
    )
    res, out = _run_normalize_svg(tmp_path, embedded, "embedded.png")
    assert res.returncode == 0, res.stderr
    with Image.open(out) as im:
        assert im.convert("RGB").getpixel((6, 6)) == (0, 200, 0)


@pytest.mark.parametrize(
    "case_name,href_template,expected_hint",
    [
        ("missing", "missing.png", "不存在"),
        ("parent_escape", "../outside.png", "../"),
        ("symlink_escape", "link-out.png", "目录之外"),
        ("remote_https", "https://example.invalid/pic.png?token=secret-value", "远程"),
        ("remote_http", "http://example.invalid/pic.png", "远程"),
        ("file_scheme", "file:///etc/hosts", "file://"),
        ("absolute_path", "{outside_abs}", "绝对路径"),
        ("empty_href", "   ", "为空"),
        ("corrupt_sibling", "corrupt.png", "无法读取"),
    ],
)
def test_normalize_svg_rejects_missing_escaping_or_remote_linked_images(
    tmp_path, case_name, href_template, expected_hint
):
    from PIL import Image

    outside = tmp_path / "outside.png"
    Image.new("RGB", (8, 8), (255, 0, 0)).save(outside)

    asset_dir = tmp_path / f"case-{case_name}"
    asset_dir.mkdir()
    (asset_dir / "link-out.png").symlink_to(outside)
    (asset_dir / "corrupt.png").write_bytes(b"not-a-valid-png")

    href = href_template.format(outside_abs=str(outside.resolve()))
    svg = asset_dir / "bad.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12">'
        f'<image xlink:href="{href}" xmlns:xlink="http://www.w3.org/1999/xlink" width="12" height="12"/>'
        "</svg>",
        encoding="utf-8",
    )
    res, out = _run_normalize_svg(tmp_path, svg, f"{case_name}.png")
    assert res.returncode == 2, res.stderr
    assert not res.stdout
    assert expected_hint in res.stderr
    assert "secret-value" not in res.stderr
    assert not out.exists()


def test_normalize_svg_rejects_xml_base_override(tmp_path):
    from PIL import Image

    asset_dir = tmp_path / "xml-base"
    asset_dir.mkdir()
    Image.new("RGB", (8, 8), (255, 0, 0)).save(asset_dir / "pic.png")
    svg = asset_dir / "override.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" xml:base="file:///etc/" width="12" height="12">'
        '<image href="pic.png" width="12" height="12"/>'
        "</svg>",
        encoding="utf-8",
    )
    res, out = _run_normalize_svg(tmp_path, svg, "xml-base.png")
    assert res.returncode == 2, res.stderr
    assert "xml:base" in res.stderr
    assert not out.exists()
