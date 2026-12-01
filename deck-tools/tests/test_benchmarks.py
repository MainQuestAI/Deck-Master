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
    assert result["local_path_leaks"] == []
    assert result["passed"] is True
    assert [item["case_id"] for item in result["cases"]] == [
        "content-f1",
        "content-f2",
        "content-f3",
    ]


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


def test_native_27p_benchmark_skip_render_passes_xml_and_readback_audit(tmp_path: Path) -> None:
    runner = _load_runner()
    host_font = _host_regular_and_bold_font()
    out_file = tmp_path / "metrics.json"
    code = runner.main(
        [
            "--suite",
            "all",
            "--skip-render",
            "--font",
            host_font,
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
    assert counts["tables_planned"] == 6
    assert counts["table_count_ratio"] == 1.0
    assert counts["text_atom_coverage_ratio"] == 1.0
    if shutil.which("rsvg-convert"):
        assert counts["svg_png_fallback_warnings"] == 0
    else:
        assert counts["svg_png_fallback_warnings"] == counts["icons_planned"]
    assert counts["overall_visual_count_ratio"] == 1.0

    findings = native["readback_findings"]
    assert findings["status"] == "pass"
    assert findings["total"] == 0
    assert findings["shared_layout_warned_pages"] == []

    value_sets = native["explicit_value_sets"]
    assert value_sets["all_emitted_values_declared"] is True
    assert value_sets["has_explicit_fonts"] is True
    assert native["measurement_scope"]["object_identity_and_attributes"] == "not_assessed"
    assert value_sets["declared_fonts"] == [host_font]
    assert value_sets["emitted_fonts"] == [host_font]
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
        return runner._audit_pptx_xml(path, {"icons": 2, "cropped_images": 0, "tables": 0}, {"FF0000", "0000FF"}, {"Example Font"})

    original = audit("original.pptx", "rId2", ["FF0000", "0000FF"])
    duplicated = audit("duplicated-icon.pptx", "rId1", ["FF0000", "0000FF"])
    swapped = audit("swapped-colors.pptx", "rId2", ["0000FF", "FF0000"])
    assert duplicated == original
    assert swapped == original
    assert original["object_counts"]["icon_count_ratio"] == 1.0
    removed_fonts = audit("no-fonts.pptx", "rId2", ["FF0000", "0000FF"], fonts=False)
    assert removed_fonts["explicit_value_sets"]["has_explicit_fonts"] is False
    assert removed_fonts["explicit_value_sets"]["missing_declared_fonts"] == ["Example Font"]


@pytest.mark.parametrize("svg_available", [True, False])
def test_visual_observations_count_the_actual_warning_channel(tmp_path: Path, monkeypatch, svg_available) -> None:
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
    monkeypatch.setattr(runner, "render", lambda job: {"findings": {"warnings": [{"code": "missing_visual_object"}]}})
    monkeypatch.setattr(runner, "assemble", lambda job: assemble({**job, "preview": False}))
    report = runner.run_native_27p_suite(tmp_path, font_override=_host_regular_and_bold_font())
    assert report["object_counts"]["missing_visual_object_findings"] == 27
    assert report["measurement_scope"]["visual_warnings_and_layout"] == "observations_only"
    assert report["object_counts"]["svg_png_fallback_warnings"] == (0 if svg_available else 62)
    assert report["passed"] is svg_available
