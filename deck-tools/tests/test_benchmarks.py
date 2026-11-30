"""Regression tests for the v2 repeatable synthetic benchmark suite."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess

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
    retention = native["object_icon_retention"]
    assert retention["icons_planned"] > 0
    assert retention["icon_retention_rate"] == 1.0
    assert retention["cropped_images_planned"] == 7
    assert retention["cropped_image_retention_rate"] == 1.0
    assert retention["tables_planned"] == 6
    assert retention["table_retention_rate"] == 1.0
    assert retention["text_atom_retention_rate"] == 1.0
    if shutil.which("rsvg-convert"):
        assert retention["svg_png_fallback_warnings"] == 0
    else:
        assert retention["svg_png_fallback_warnings"] == retention["icons_planned"]
    assert retention["overall_object_icon_retention_rate"] == 1.0

    findings = native["readback_findings"]
    assert findings["status"] == "pass"
    assert findings["total"] == 0
    assert findings["shared_layout_warned_pages"] == []

    fidelity = native["color_font_fidelity"]
    assert fidelity["zero_silent_substitution"] is True
    assert fidelity["declared_fonts"] == [host_font]
    assert fidelity["emitted_fonts"] == [host_font]
    assert fidelity["unexpected_colors"] == []
    assert fidelity["unexpected_fonts"] == []


def test_blind_review_template_covers_two_stage_q1a_protocol() -> None:
    template = (BENCHMARKS / "blind-review-template.md").read_text(encoding="utf-8")
    for token in ("Q1-A", "D1", "D2", "D3", "D4", "D5", "D6", "D7", "第一段", "第二段"):
        assert token in template
