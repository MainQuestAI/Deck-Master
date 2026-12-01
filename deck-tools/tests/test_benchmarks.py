"""Regression tests for the v2 repeatable synthetic benchmark suite."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

import pytest
from PIL import Image

from deck_tools.render import NeedsTool, resolve_fonts
from hostenv import FONT_CANDIDATES

REPO = Path(__file__).resolve().parents[2]
BENCHMARKS = REPO / "benchmarks"


def _load_runner():
    spec = importlib.util.spec_from_file_location("run_benchmark", BENCHMARKS / "run_benchmark.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _host_regular_and_bold_font() -> str:
    """Resolve an installed font family that satisfies both regular and bold fc-match queries."""
    candidates = list(FONT_CANDIDATES)
    probe = subprocess.run(
        ["fc-match", "-f", "%{family}", "sans-serif"],
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode == 0:
        fallback = probe.stdout.strip().split(",")[0].strip()
        if fallback and fallback not in candidates:
            candidates.append(fallback)
    for family in candidates:
        try:
            resolve_fonts(
                [
                    {
                        "shapes": [
                            {"kind": "text", "font_family": family, "bold": False},
                            {"kind": "text", "font_family": family, "bold": True},
                        ]
                    }
                ]
            )
            return family
        except NeedsTool:
            continue
    raise AssertionError(f"no installed host font resolved both regular and bold among {candidates}")


def test_content_fixtures_match_frozen_sha_and_have_no_local_paths() -> None:
    runner = _load_runner()
    result = runner.run_content_suite()
    assert result["all_sha_verified"] is True
    assert result["all_anchors_verified"] is True
    assert all(case["anchors_verified"] is True for case in result["cases"])
    assert all(case["missing_anchors"] == {} for case in result["cases"])
    assert result["local_path_leaks"] == []
    assert result["passed"] is True
    assert [item["case_id"] for item in result["cases"]] == [
        "content-f1",
        "content-f2",
        "content-f3",
    ]


def _copy_content_fixtures(tmp_path, monkeypatch):
    runner = _load_runner()
    root = tmp_path / "benchmarks"
    shutil.copytree(BENCHMARKS / "cases", root / "cases")
    shutil.copy2(BENCHMARKS / "blind-review-template.md", root / "blind-review-template.md")
    monkeypatch.setattr(runner, "BENCHMARKS_ROOT", root)
    monkeypatch.setattr(runner, "CASES_ROOT", root / "cases")
    return runner


@pytest.mark.parametrize("case_name", ["content-f1", "content-f2"])
@pytest.mark.parametrize("key", ["required_hard_gaps", "forbidden_internal_notes"])
def test_content_suite_rejects_noncontiguous_anchors(tmp_path, monkeypatch, case_name, key):
    runner = _copy_content_fixtures(tmp_path, monkeypatch)
    path = runner.CASES_ROOT / case_name / "case.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    anchor = manifest["evaluation_anchors"][key][0]
    distorted = anchor[:5] + anchor[7:]
    manifest["evaluation_anchors"][key] = [distorted]
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    result = runner.run_content_suite()
    case = next(item for item in result["cases"] if item["case_id"] == case_name)
    assert result["all_sha_verified"] is True
    assert result["all_anchors_verified"] is False
    assert result["passed"] is False
    assert case["anchors_verified"] is False
    assert case["missing_anchors"] == {key: [distorted]}


@pytest.mark.parametrize("anchors", [[], "not-a-list", [""], ["   "], [None], [42]])
def test_content_suite_rejects_empty_or_invalid_anchor_values(tmp_path, monkeypatch, anchors):
    runner = _copy_content_fixtures(tmp_path, monkeypatch)
    path = runner.CASES_ROOT / "content-f1" / "case.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["evaluation_anchors"]["required_hard_gaps"] = anchors
    path.write_text(json.dumps(manifest), encoding="utf-8")
    report = runner.run_content_suite()
    assert report["passed"] is False
    assert report["all_anchors_verified"] is False
    assert "required_hard_gaps" in report["cases"][0]["missing_anchors"]


@pytest.mark.parametrize("kind", ["outside", "missing", "symlink"])
def test_content_suite_requires_review_template_inside_benchmark_root(tmp_path, monkeypatch, kind):
    runner = _copy_content_fixtures(tmp_path, monkeypatch)
    outside = tmp_path / "outside.md"
    outside.write_text("Synthetic review template", encoding="utf-8")
    path = runner.CASES_ROOT / "content-f1" / "case.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    template = "../../missing.md" if kind == "missing" else "../../../outside.md"
    if kind == "symlink":
        (runner.BENCHMARKS_ROOT / "linked.md").symlink_to(outside)
        template = "../../linked.md"
    manifest["evaluation_anchors"]["blind_review_template"] = template
    path.write_text(json.dumps(manifest), encoding="utf-8")
    result = runner.run_content_suite()
    assert result["passed"] is False
    assert result["all_anchors_verified"] is False
    assert result["cases"][0]["missing_anchors"] == {"blind_review_template": [template]}


@pytest.mark.parametrize("path", [r"C:\synthetic\project\brief.md", r"D:\\synthetic\\project\\brief.md", "C:/synthetic/project/brief.md"])
def test_fixture_scan_rejects_plain_and_json_escaped_windows_paths(tmp_path: Path, monkeypatch, path) -> None:
    runner = _load_runner()
    monkeypatch.setattr(runner, "BENCHMARKS_ROOT", tmp_path)
    fixture = tmp_path / "brief.md"
    fixture.write_text(f"Synthetic source: {path}\n", encoding="utf-8")
    assert runner._scan_forbidden_local_paths([fixture]) == [f"brief.md: {path}"]
    fixture.write_text("Synthetic source: cases/content-f1/brief.md\n", encoding="utf-8")
    assert runner._scan_forbidden_local_paths([fixture]) == []
    fixture.write_text("Synthetic source: https://example.test/brief.md\n", encoding="utf-8")
    assert runner._scan_forbidden_local_paths([fixture]) == []


@pytest.mark.parametrize("inputs", [None, []])
def test_content_suite_rejects_missing_required_inputs(tmp_path: Path, monkeypatch, inputs) -> None:
    runner = _load_runner()
    cases = tmp_path / "cases"
    shutil.copytree(runner.CASES_ROOT, cases)
    monkeypatch.setattr(runner, "BENCHMARKS_ROOT", tmp_path)
    monkeypatch.setattr(runner, "CASES_ROOT", cases)
    manifest_path = cases / "content-f1" / "case.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.pop("inputs")
    if inputs is not None:
        manifest["inputs"] = inputs
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    for filename in ("brief.md", "material.md"):
        (manifest_path.parent / filename).unlink()
    report = runner.run_content_suite()
    assert report["cases"][0]["sha_verified"] is False
    assert report["all_sha_verified"] is False
    assert report["passed"] is False


@pytest.mark.render
def test_native_27p_benchmark_full_render_passes_xml_and_readback_audit(tmp_path: Path) -> None:
    runner = _load_runner()
    out_file = tmp_path / "metrics.json"
    code = runner.main(
        [
            "--suite",
            "all",
            "--work-dir",
            str(tmp_path / "work"),
            "--out",
            str(out_file),
        ]
    )
    assert code == 0
    report = json.loads(out_file.read_text(encoding="utf-8"))
    assert report["overall_passed"] is True

    native = report["native_27p"]
    assert native["render_mode"] == "full_render"
    assert native["rendered_deck_pngs"] == 27
    assert native["pages_total"] == 27
    assert native["slides_emitted"] == 27
    assert native["archetypes"] == {
        "card_icons": 7,
        "complex_tables": 6,
        "cropped_illustrations": 7,
        "row_icons": 7,
    }
    counts = native["object_counts"]
    assert counts["icons_planned"] > 0
    assert counts["icon_count_ratio"] == 1.0
    assert counts["cropped_images_planned"] == 7
    assert counts["cropped_image_count_ratio"] == 1.0
    assert counts["unmatched_raster_images"] == 0
    assert counts["invalid_icon_media"] == 0
    assert counts["tables_planned"] == 6
    assert counts["table_count_ratio"] == 1.0
    assert counts["text_atom_coverage_ratio"] == 1.0
    assert counts["svg_png_fallback_warnings"] == 0
    assert counts["overall_visual_count_ratio"] == 1.0

    findings = native["readback_findings"]
    assert findings["status"] == "pass"
    assert findings["total"] == 0
    assert findings["shared_layout_warned_pages"] == [f"p{index:02}" for index in range(1, 28)]

    value_sets = native["explicit_value_sets"]
    assert value_sets["all_emitted_values_declared"] is True
    assert value_sets["has_any_explicit_font"] is True
    assert value_sets["font_check_scope"] == "document_level_presence_and_declared_set_only"
    assert native["measurement_scope"]["object_identity_and_attributes"] == "not_assessed"
    assert value_sets["declared_fonts"] == ["Noto Sans CJK SC"]
    assert value_sets["emitted_fonts"] == ["Noto Sans CJK SC"]
    assert value_sets["unexpected_colors"] == []
    assert value_sets["unexpected_fonts"] == []


def test_blind_review_template_covers_two_stage_q1a_protocol() -> None:
    template = (BENCHMARKS / "blind-review-template.md").read_text(encoding="utf-8")
    for token in ("Q1-A", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "第一段", "第二段"):
        assert token in template


def test_count_and_value_set_metrics_do_not_claim_object_correspondence(tmp_path: Path) -> None:
    runner = _load_runner()
    def audit(name, second_icon, colors, fonts=True):
        font_xml = '<a:latin typeface="Example Font"/>' if fonts else ''
        xml = f'''<p:sld xmlns:p="{runner._P_NS}" xmlns:a="{runner._A_NS}"
            xmlns:asvg="{runner._ASVG_NS}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
            <p:spTree><p:pic><asvg:svgBlip r:embed="rId1"/></p:pic>
            <p:pic><asvg:svgBlip r:embed="{second_icon}"/></p:pic>
            <p:sp><a:srgbClr val="{colors[0]}"/>{font_xml}</p:sp>
            <p:sp><a:srgbClr val="{colors[1]}"/>{font_xml}</p:sp></p:spTree></p:sld>'''
        path = tmp_path / name
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("ppt/slides/slide1.xml", xml)
            archive.writestr("ppt/slides/_rels/slide1.xml.rels", '''
                <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
                <Relationship Id="rId1" Target="../media/icon1.svg"/>
                <Relationship Id="rId2" Target="../media/icon2.svg"/>
                </Relationships>''')
            for index in (1, 2):
                archive.writestr(f"ppt/media/icon{index}.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')
        return runner._audit_pptx_xml(path, [{"icons": 2, "cropped_images": [], "tables": 0}], {"FF0000", "0000FF"}, {"Example Font"})

    original = audit("original.pptx", "rId2", ["FF0000", "0000FF"])
    duplicated = audit("duplicated-icon.pptx", "rId1", ["FF0000", "0000FF"])
    swapped = audit("swapped-colors.pptx", "rId2", ["0000FF", "FF0000"])
    assert duplicated == original
    assert swapped == original
    assert original["object_counts"]["icon_count_ratio"] == 1.0
    removed_fonts = audit("no-fonts.pptx", "rId2", ["FF0000", "0000FF"], fonts=False)
    assert removed_fonts["explicit_value_sets"]["has_any_explicit_font"] is False
    assert removed_fonts["explicit_value_sets"]["missing_declared_fonts"] == ["Example Font"]


@pytest.mark.parametrize("svg_available", [True, False])
def test_mocked_rasterizer_and_render_warning_channel_mechanism(tmp_path: Path, monkeypatch, svg_available) -> None:
    """8×8 PNGs isolate channel counts and fallback failure; they do not verify real rendering."""
    runner = _load_runner()
    assemble = runner.assemble
    emitter = importlib.import_module("deck_tools.native.generate")
    png = io.BytesIO()
    Image.new("RGB", (8, 8), "navy").save(png, format="PNG")

    def rasterize(_svg, _extent):
        if not svg_available:
            raise NeedsTool("rsvg-convert unavailable in this fixture")
        return png.getvalue()

    monkeypatch.setenv("DECK_MASTER_RSVG_CONVERT", str(tmp_path / "missing-rsvg-convert"))
    monkeypatch.setattr(emitter, "_render_svg_png", rasterize)
    monkeypatch.setattr(runner, "render", lambda job: {"findings": {
        "warnings": [{"code": "missing_visual_object"}, {"code": "unrelated_warning"}],
        "findings": [{"code": "missing_visual_object"}] * 2 + [{"code": "unrelated_finding"}],
    }})
    monkeypatch.setattr(runner, "assemble", lambda job: assemble({**job, "preview": False}))
    report = runner.run_native_27p_suite(tmp_path, font_override=_host_regular_and_bold_font())
    assert report["object_counts"]["missing_visual_object_warnings"] == 27
    assert report["object_counts"]["missing_visual_object_findings"] == 54
    assert report["measurement_scope"]["visual_warnings_and_layout"] == "observations_only"
    assert report["object_counts"]["svg_png_fallback_warnings"] == (0 if svg_available else 62)
    assert report["passed"] is svg_available


def test_native_27p_skip_render_rejects_svg_png_fallback(tmp_path, monkeypatch):
    runner = _load_runner()
    emitter = importlib.import_module("deck_tools.native.generate")

    def unavailable(_svg, _extent):
        raise NeedsTool("rsvg-convert unavailable in this fixture")

    monkeypatch.setenv("DECK_MASTER_RSVG_CONVERT", str(tmp_path / "missing-rsvg-convert"))
    monkeypatch.setattr(emitter, "_render_svg_png", unavailable)
    report = runner.run_native_27p_suite(
        tmp_path / "work", skip_render=True, font_override=_host_regular_and_bold_font()
    )
    assert report["object_counts"]["svg_png_fallback_warnings"] == 62
    assert report["object_counts"]["missing_visual_object_warnings"] is None
    assert report["object_counts"]["missing_visual_object_findings"] is None
    assert report["passed"] is False
    monkeypatch.setattr(runner, "run_native_27p_suite", lambda *args, **kwargs: report)
    assert runner.main(["--suite", "native", "--skip-render"]) == 1


def _png_bytes(color):
    stream = io.BytesIO()
    Image.new("RGBA", (20, 12), color).save(stream, format="PNG")
    return stream.getvalue()


def _planned_page(*fingerprints, icons=0):
    return {"icons": icons, "tables": 0, "cropped_images": list(fingerprints)}


def _write_picture_deck(path, runner, slides, media, order=None):
    """Write minimal slide parts with real relationships and image payloads."""
    rels_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    with zipfile.ZipFile(path, "w") as archive:
        for number, pictures in slides.items():
            pics = []
            rels = []
            for index, (target, svg) in enumerate(pictures, 1):
                tag = "asvg:svgBlip" if svg else "a:blip"
                pics.append(f'<p:pic><{tag} r:embed="rId{index}"/></p:pic>')
                rels.append(f'<Relationship Id="rId{index}" Target="../media/{target}"/>')
            archive.writestr(f"ppt/slides/slide{number}.xml", f'''
                <p:sld xmlns:p="{runner._P_NS}" xmlns:a="{runner._A_NS}"
                    xmlns:asvg="{runner._ASVG_NS}" xmlns:r="{runner._R_NS}">
                <p:spTree>{''.join(pics)}</p:spTree></p:sld>''')
            archive.writestr(f"ppt/slides/_rels/slide{number}.xml.rels",
                f'<Relationships xmlns="{rels_ns}">{"".join(rels)}</Relationships>')
        for name, payload in media.items():
            archive.writestr(f"ppt/media/{name}", payload)
        if order is not None:
            ids = ''.join(f'<p:sldId id="{256 + index}" r:id="rId{number}"/>'
                          for index, number in enumerate(order))
            rels = ''.join(f'<Relationship Id="rId{number}" Target="slides/slide{number}.xml"/>'
                           for number in order)
            archive.writestr("ppt/presentation.xml", f'''
                <p:presentation xmlns:p="{runner._P_NS}" xmlns:r="{runner._R_NS}">
                <p:sldIdLst>{ids}</p:sldIdLst></p:presentation>''')
            archive.writestr("ppt/_rels/presentation.xml.rels",
                f'<Relationships xmlns="{rels_ns}">{rels}</Relationships>')


def test_crop_audit_rejects_same_size_png_with_different_pixels(tmp_path):
    runner = _load_runner()
    expected = runner._image_fingerprint(io.BytesIO(_png_bytes("red")))
    path = tmp_path / "replaced.pptx"
    _write_picture_deck(path, runner, {1: [("crop.png", False)]}, {"crop.png": _png_bytes("blue")})
    counts = runner._audit_pptx_xml(path, [_planned_page(expected)], set(), set())["object_counts"]
    assert counts["cropped_images_emitted"] == 0
    assert counts["cropped_image_count_ratio"] == 0.0
    assert counts["unmatched_raster_images"] == 1


@pytest.mark.parametrize("wrong_page", [False, True])
def test_crop_audit_rejects_raster_on_page_without_crop_plan(tmp_path, wrong_page):
    runner = _load_runner()
    payload = _png_bytes("red")
    expected = runner._image_fingerprint(io.BytesIO(payload))
    path = tmp_path / "wrong-page.pptx"
    slides = {1: [("crop.png", False)]}
    plans = [_planned_page()]
    if wrong_page:
        slides[2] = []
        plans.append(_planned_page(expected))
    _write_picture_deck(path, runner, slides, {"crop.png": payload})
    counts = runner._audit_pptx_xml(path, plans, set(), set())["object_counts"]
    assert counts["cropped_images_emitted"] == 0
    assert counts["unmatched_raster_images"] == 1
    if wrong_page:
        assert counts["cropped_image_count_ratio"] == 0.0


@pytest.mark.parametrize("order", [None, [10, 2]])
def test_crop_audit_uses_numeric_or_presentation_order_and_consumes_each_plan_once(tmp_path, order):
    runner = _load_runner()
    red = _png_bytes("red")
    blue = _png_bytes("blue")
    path = tmp_path / "ordered.pptx"
    _write_picture_deck(path, runner,
        {10: [("blue.png", False), ("blue.png", False)], 2: [("red.png", False)]},
        {"blue.png": blue, "red.png": red}, order=order)
    fingerprints = [runner._image_fingerprint(io.BytesIO(payload)) for payload in (red, blue)]
    if order is not None:
        fingerprints.reverse()
    counts = runner._audit_pptx_xml(path, [_planned_page(fp) for fp in fingerprints], set(), set())["object_counts"]
    assert counts["cropped_images_emitted"] == 2
    assert counts["cropped_image_count_ratio"] == 1.0
    assert counts["unmatched_raster_images"] == 1


@pytest.mark.parametrize("payload", [None, b"not an image"])
def test_crop_audit_rejects_missing_or_undecodable_media(tmp_path, payload):
    runner = _load_runner()
    path = tmp_path / "broken.pptx"
    _write_picture_deck(path, runner, {1: [("broken.png", False)]},
        {} if payload is None else {"broken.png": payload})
    counts = runner._audit_pptx_xml(path, [_planned_page()], set(), set())["object_counts"]
    assert counts["cropped_images_emitted"] == 0
    assert counts["unmatched_raster_images"] == 1


@pytest.mark.parametrize("payload,valid", [
    (None, False), (_png_bytes("red"), False),
    (b'<svg xmlns="http://www.w3.org/2000/svg"/>', True),
    (b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"/>', True),
])
def test_icon_audit_requires_existing_svg_media(tmp_path, payload, valid):
    runner = _load_runner()
    path = tmp_path / "icon.pptx"
    _write_picture_deck(path, runner, {1: [("icon.bin", True)]},
        {} if payload is None else {"icon.bin": payload})
    counts = runner._audit_pptx_xml(path, [_planned_page(icons=1)], set(), set())["object_counts"]
    assert counts["icons_emitted_svg"] == int(valid)
    assert counts["invalid_icon_media"] == int(not valid)
    assert counts["cropped_images_emitted"] == 0
    assert counts["unmatched_raster_images"] == 0


def test_generated_crop_matches_pixels_after_sanitize_and_rejects_media_replacement(tmp_path):
    runner = _load_runner()
    page_dir = tmp_path / "page"
    page_dir.mkdir()
    source = page_dir / "source.png"
    Image.new("RGB", (100, 80), "navy").save(source)
    runner.crop({"work": str(tmp_path), "output_dir": str(page_dir / "assets"),
        "page": {"id": "p01", "source_image": str(source)}, "id": "scene", "box": [10, 10, 40, 30]})
    plan = {"schema": "deck.native_plan.v1", "page": "p01", "canvas_px": {"w": 100, "h": 80},
        "background": "FFFFFF", "ops": [{"op": "image", "file": "assets/scene.png", "bbox": [10, 10, 40, 30]}]}
    plan_path = page_dir / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    generated = runner.assemble({"work": str(tmp_path), "preview": False,
        "pages": [{"id": "p01", "plan": str(plan_path), "source_image": str(source), "content": {}}]})
    path = Path(generated["pptx"])
    plans = [_planned_page(runner._image_fingerprint(page_dir / "assets" / "scene.png"))]
    counts = runner._audit_pptx_xml(path, plans, set(), set())["object_counts"]
    assert counts["cropped_image_count_ratio"] == 1.0
    assert counts["unmatched_raster_images"] == 0
    with zipfile.ZipFile(path) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    crop_part = next(name for name in parts if name.startswith("ppt/media/") and name.endswith(".png"))
    replacement = io.BytesIO()
    Image.new("RGB", (40, 30), "orange").save(replacement, format="PNG")
    parts[crop_part] = replacement.getvalue()
    with zipfile.ZipFile(path, "w") as archive:
        for name, payload in parts.items():
            archive.writestr(name, payload)
    counts = runner._audit_pptx_xml(path, plans, set(), set())["object_counts"]
    assert counts["cropped_image_count_ratio"] < 1.0
    assert counts["unmatched_raster_images"] >= 1
