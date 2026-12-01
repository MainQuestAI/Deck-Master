"""Repeatable synthetic quality benchmark runner for Deck Master v2.

Verifies frozen content-comparison fixtures (F1-F3) and runs the 27-page
pure-synthetic native PPTX reconstruction benchmark covering row icons,
card icons, cropped illustrations, and complex native tables.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import posixpath
import re
import statistics
import sys
import time
import zipfile

from lxml import etree
from PIL import Image, ImageDraw

from deck_tools.atoms import visible_atoms
from deck_tools.jobs import projection
from deck_tools.native import assemble, crop, render, validate_plan

BENCHMARKS_ROOT = Path(__file__).resolve().parent
CASES_ROOT = BENCHMARKS_ROOT / "cases"
CONTENT_CASES = ("content-f1", "content-f2", "content-f3")
NATIVE_SPEC_PATH = CASES_ROOT / "native-27p" / "spec.json"

_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
_ASVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_LOCAL_PATH_PATTERNS = (
    re.compile(r"/Users/[^\s\"']+"),
    re.compile(r"/home/[^\s\"']+"),
    re.compile(r"\b[A-Za-z]:[\\/][^\s\"']+"),
    re.compile(r"~/deck-master-local-benchmarks"),
)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hex_rgb(color: str) -> tuple[int, int, int]:
    cleaned = color.lstrip("#")
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def _norm_hex(color: str) -> str:
    return color.lstrip("#").upper()


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = int(round((len(ordered) - 1) * pct))
    return round(ordered[max(0, min(index, len(ordered) - 1))], 2)


def _timing_summary(samples_ms: list[float]) -> dict[str, float]:
    if not samples_ms:
        return {"min": 0.0, "median": 0.0, "p95": 0.0, "max": 0.0, "total": 0.0}
    return {
        "min": round(min(samples_ms), 2),
        "median": round(statistics.median(samples_ms), 2),
        "p95": _percentile(samples_ms, 0.95),
        "max": round(max(samples_ms), 2),
        "total": round(sum(samples_ms), 2),
    }


def _scan_forbidden_local_paths(paths: list[Path]) -> list[str]:
    hits = []
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for pattern in _LOCAL_PATH_PATTERNS:
            match = pattern.search(text)
            if match:
                rel = path.resolve().relative_to(BENCHMARKS_ROOT.resolve())
                hits.append(f"{rel}: {match.group(0)}")
    return hits


def run_content_suite() -> dict[str, object]:
    results = []
    scanned_files: list[Path] = []
    all_verified = True
    all_anchors_verified = True

    for case_name in CONTENT_CASES:
        case_dir = (CASES_ROOT / case_name).resolve()
        if not case_dir.is_relative_to(CASES_ROOT.resolve()):
            raise ValueError(f"Case path escaped benchmark root: {case_name}")
        manifest_path = case_dir / "case.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        scanned_files.append(manifest_path)

        expected_hashes = manifest.get("frozen_input_sha256", {})
        file_checks = {}
        case_ok = set(manifest.get("inputs", [])) == {"brief.md", "material.md"}
        for filename in manifest.get("inputs", []):
            file_path = (case_dir / filename).resolve()
            if not file_path.is_relative_to(case_dir) or not file_path.is_file():
                file_checks[filename] = {"ok": False, "reason": "missing"}
                case_ok = False
                continue
            scanned_files.append(file_path)
            actual = _sha256_file(file_path)
            expected = expected_hashes.get(filename)
            matched = actual == expected
            file_checks[filename] = {
                "ok": matched,
                "sha256": actual,
            }
            if not matched:
                case_ok = False

        if not case_ok:
            all_verified = False

        material_path = (case_dir / "material.md").resolve()
        material = (
            material_path.read_text(encoding="utf-8")
            if material_path.is_relative_to(case_dir) and material_path.is_file()
            else ""
        )
        anchors = manifest.get("evaluation_anchors") or {}
        missing_anchors: dict[str, list[str]] = {}
        for key in ("required_hard_gaps", "forbidden_internal_notes"):
            values = anchors.get(key)
            if not isinstance(values, list) or not values:
                missing_anchors[key] = ["必须为非空列表"]
                continue
            missing = [
                value if isinstance(value, str) else repr(value)
                for value in values
                if not isinstance(value, str) or not value.strip() or value not in material
            ]
            if missing:
                missing_anchors[key] = missing

        template = anchors.get("blind_review_template")
        template_ok = False
        if isinstance(template, str) and template.strip() and not Path(template).is_absolute():
            template_path = (case_dir / template).resolve()
            template_ok = (
                template_path.is_relative_to(BENCHMARKS_ROOT.resolve())
                and template_path.is_file()
            )
        if not template_ok:
            missing_anchors["blind_review_template"] = [str(template)]
        anchors_verified = not missing_anchors
        all_anchors_verified = all_anchors_verified and anchors_verified
        results.append(
            {
                "case_id": manifest["case_id"],
                "synthetic": bool(manifest.get("synthetic")),
                "task_type": manifest.get("task_type", ""),
                "expected_page_count": manifest.get("expected_page_count", 0),
                "sha_verified": case_ok,
                "anchors_verified": anchors_verified,
                "missing_anchors": missing_anchors,
                "files": file_checks,
            }
        )

    local_path_hits = _scan_forbidden_local_paths(scanned_files)
    return {
        "cases": results,
        "all_sha_verified": all_verified,
        "all_anchors_verified": all_anchors_verified,
        "local_path_leaks": local_path_hits,
        "passed": all_verified and all_anchors_verified and not local_path_hits,
    }


def _build_page_content(spec_page: dict[str, object]) -> dict[str, object]:
    archetype = spec_page["archetype"]
    if archetype == "row_icons":
        return {
            "title": spec_page["title"],
            "subtitle": spec_page["subtitle"],
            "body_blocks": [
                {
                    "id": "b1",
                    "type": "bullets",
                    "items": [
                        {"id": f"i{idx}", "text": text}
                        for idx, text in enumerate(spec_page["items"], 1)
                    ],
                }
            ],
            "footnotes": [{"id": "fn1", "text": spec_page["footnote"]}],
        }
    if archetype == "card_icons":
        blocks = []
        for idx, card in enumerate(spec_page["cards"], 1):
            blocks.append(
                {
                    "id": f"b{idx}",
                    "type": "bullets",
                    "heading": card["heading"],
                    "items": [{"id": f"c{idx}i1", "text": card["body"]}],
                }
            )
        return {
            "title": spec_page["title"],
            "subtitle": spec_page["subtitle"],
            "body_blocks": blocks,
            "footnotes": [{"id": "fn1", "text": spec_page["footnote"]}],
        }
    if archetype == "cropped_illustrations":
        return {
            "title": spec_page["title"],
            "subtitle": spec_page["subtitle"],
            "body_blocks": [
                {
                    "id": "b1",
                    "type": "bullets",
                    "items": [
                        {"id": f"pt{idx}", "text": text}
                        for idx, text in enumerate(spec_page["points"], 1)
                    ],
                }
            ],
            "footnotes": [{"id": "fn1", "text": spec_page["footnote"]}],
        }
    if archetype == "complex_tables":
        columns = [
            {"id": f"col{idx}", "label": label}
            for idx, label in enumerate(spec_page["columns"], 1)
        ]
        rows = []
        for r_idx, row_vals in enumerate(spec_page["rows"], 1):
            rows.append(
                {
                    "id": f"r{r_idx}",
                    "cells": [
                        {"id": f"r{r_idx}c{c_idx}", "column_id": f"col{c_idx}", "display_text": val}
                        for c_idx, val in enumerate(row_vals, 1)
                    ],
                }
            )
        return {
            "title": spec_page["title"],
            "subtitle": spec_page["subtitle"],
            "body_blocks": [
                {
                    "id": "t1",
                    "type": "table",
                    "columns": columns,
                    "rows": rows,
                }
            ],
            "callouts": [{"id": "co1", "text": spec_page["callout"]}],
        }
    raise ValueError(f"Unknown archetype: {archetype}")


def _draw_synthetic_scene(
    draw: ImageDraw.ImageDraw,
    box: list[int],
    palette: dict[str, str],
    seed: int,
) -> None:
    """Draw a deterministic non-text geometric illustration inside crop box."""
    x, y, w, h = box
    draw.rounded_rectangle(
        [x, y, x + w, y + h],
        radius=16,
        fill=_hex_rgb(palette["surface"]),
        outline=_hex_rgb(palette["border"]),
        width=2,
    )
    # Stylized persona / facility silhouette + telemetry bars (zero text).
    accent = palette["primary"] if seed % 2 == 0 else palette["teal"]
    secondary = palette["amber"]
    cx = x + w // 3
    cy = y + h // 3
    r = min(w, h) // 7
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=_hex_rgb(accent))
    draw.rounded_rectangle(
        [cx - r * 2, cy + r + 8, cx + r * 2, y + h - 28],
        radius=18,
        fill=_hex_rgb(accent),
    )
    bar_x = x + int(w * 0.58)
    for bar_idx in range(4):
        bar_h = 40 + ((seed + bar_idx * 29) % 110)
        bx0 = bar_x + bar_idx * 32
        by0 = y + h - 32 - bar_h
        color = secondary if bar_idx == 2 else palette["primary"]
        draw.rounded_rectangle([bx0, by0, bx0 + 22, y + h - 32], radius=4, fill=_hex_rgb(color))


def _header_accent_op(palette: dict[str, str]) -> tuple[dict[str, object], list[int]]:
    accent_op = {
        "op": "shape",
        "type": "rect",
        "bbox": [44, 32, 14, 42],
        "fill": palette["primary"],
    }
    title_bbox = [72, 30, 1120, 46]
    return accent_op, title_bbox


def _render_source_for_plan(
    source_path: Path,
    canvas: dict[str, int],
    palette: dict[str, str],
    ops: list[dict[str, object]],
    scene_box: list[int] | None = None,
    scene_seed: int = 0,
) -> None:
    """Create synthetic shapes/crops; text and icons are deliberately not drawn."""
    img = Image.new("RGB", (canvas["w"], canvas["h"]), _hex_rgb(palette["white"]))
    draw = ImageDraw.Draw(img)
    for op in ops:
        kind = op["op"]
        if kind == "shape":
            bx, by, bw, bh = op["bbox"]
            fill_hex = op.get("fill")
            fill = None if (not fill_hex or fill_hex == "none") else _hex_rgb(fill_hex)
            line_spec = op.get("line") or {}
            outline = _hex_rgb(line_spec["color"]) if line_spec.get("color") else None
            width = int(line_spec.get("width", 1))
            if op.get("type") == "custom" and op.get("points"):
                pts = [(bx + px, by + py) for px, py in op["points"]]
                if op.get("closed"):
                    draw.polygon(pts, fill=fill, outline=outline)
                else:
                    draw.line(pts, fill=outline or fill, width=width)
            elif op.get("type") == "ellipse":
                draw.ellipse([bx, by, bx + bw, by + bh], fill=fill, outline=outline, width=width)
            else:
                draw.rectangle([bx, by, bx + bw, by + bh], fill=fill, outline=outline, width=width)
        elif kind == "arrow":
            sx, sy = op["start"]
            ex, ey = op["end"]
            draw.line([sx, sy, ex, ey], fill=_hex_rgb(op["color"]), width=int(op.get("width", 2)))
        elif kind == "table":
            bx, by, bw, bh = op["bbox"]
            draw.rectangle(
                [bx, by, bx + bw, by + bh],
                fill=_hex_rgb(palette["surface"]),
                outline=_hex_rgb(palette["border"]),
                width=1,
            )
    if scene_box is not None:
        _draw_synthetic_scene(draw, scene_box, palette, scene_seed)
    source_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(source_path, format="PNG")


def _build_page_plan(
    spec_page: dict[str, object],
    content: dict[str, object],
    canvas: dict[str, int],
    palette: dict[str, str],
    font: str,
    page_work_dir: Path,
) -> tuple[dict[str, object], Path]:
    pid = spec_page["id"]
    archetype = spec_page["archetype"]
    atoms = visible_atoms(projection({"id": pid, "content": content, "notes": spec_page["notes"]}))
    by_pointer = {
        atom["pointer"].removeprefix("/customer_visible"): atom
        for atom in atoms
    }

    accent_op, title_bbox = _header_accent_op(palette)
    ops: list[dict[str, object]] = [accent_op]
    omitted: list[dict[str, str]] = []
    scene_box: list[int] | None = None

    title_atom = by_pointer["/title"]
    ops.append(
        {
            "op": "text",
            "atom_id": title_atom["atom_id"],
            "text": title_atom["text"],
            "bbox": title_bbox,
            "size": 24,
            "color": palette["primary"],
            "weight": "bold",
            "align": "left",
            "valign": "center",
            "font": font,
        }
    )

    subtitle_atom = by_pointer["/subtitle"]
    ops.append(
        {
            "op": "text",
            "atom_id": subtitle_atom["atom_id"],
            "text": subtitle_atom["text"],
            "bbox": [title_bbox[0], 86, title_bbox[2], 32],
            "size": 15,
            "color": palette["muted"],
            "weight": 400,
            "align": "left",
            "valign": "center",
            "font": font,
        }
    )

    if archetype == "row_icons":
        for idx, icon_id in enumerate(spec_page["icons"]):
            row_y = 148 + idx * 124
            ops.append(
                {
                    "op": "shape",
                    "type": "roundRect",
                    "bbox": [56, row_y, 1168, 98],
                    "fill": palette["surface"],
                    "line": {"color": palette["border"], "width": 1},
                    "radius": 10,
                }
            )
            ops.append(
                {
                    "op": "icon",
                    "icon_id": icon_id,
                    "bbox": [82, row_y + 25, 48, 48],
                    "color": palette["primary"] if idx % 2 == 0 else palette["teal"],
                }
            )
            item_atom = by_pointer[f"/body_blocks/0/items/{idx}/text"]
            ops.append(
                {
                    "op": "text",
                    "atom_id": item_atom["atom_id"],
                    "text": item_atom["text"],
                    "bbox": [152, row_y + 20, 1044, 58],
                    "size": 17,
                    "color": palette["ink"],
                    "weight": 400,
                    "align": "left",
                    "valign": "center",
                    "font": font,
                }
            )
            if idx < len(spec_page["icons"]) - 1:
                ops.append(
                    {
                        "op": "arrow",
                        "start": [106, row_y + 98],
                        "end": [106, row_y + 124],
                        "color": palette["amber"],
                        "width": 2,
                        "arrowheads": {"end": "triangle"},
                    }
                )
        fn_atom = by_pointer["/footnotes/0/text"]
        ops.append(
            {
                "op": "text",
                "atom_id": fn_atom["atom_id"],
                "text": fn_atom["text"],
                "bbox": [56, 654, 1168, 34],
                "size": 12,
                "color": palette["muted"],
                "weight": 400,
                "align": "left",
                "valign": "center",
                "font": font,
            }
        )

    elif archetype == "card_icons":
        card_w = 352
        gap = 56
        for idx, card in enumerate(spec_page["cards"]):
            cx = 56 + idx * (card_w + gap)
            ops.append(
                {
                    "op": "shape",
                    "type": "roundRect",
                    "bbox": [cx, 152, card_w, 420],
                    "fill": palette["surface"],
                    "line": {"color": palette["border"], "width": 1},
                    "radius": 12,
                }
            )
            ops.append(
                {
                    "op": "shape",
                    "type": "custom",
                    "bbox": [cx + 22, 174, 54, 54],
                    "points": [[27, 0], [54, 27], [27, 54], [0, 27]],
                    "closed": True,
                    "fill": palette["white"],
                    "line": {"color": palette["teal"], "width": 2},
                }
            )
            ops.append(
                {
                    "op": "icon",
                    "icon_id": card["icon"],
                    "bbox": [cx + 33, 185, 32, 32],
                    "color": palette["primary"],
                }
            )
            heading_atom = by_pointer[f"/body_blocks/{idx}/heading"]
            ops.append(
                {
                    "op": "text",
                    "atom_id": heading_atom["atom_id"],
                    "text": heading_atom["text"],
                    "bbox": [cx + 22, 246, card_w - 44, 56],
                    "size": 18,
                    "color": palette["primary"],
                    "weight": "bold",
                    "align": "left",
                    "valign": "top",
                    "font": font,
                }
            )
            body_atom = by_pointer[f"/body_blocks/{idx}/items/0/text"]
            ops.append(
                {
                    "op": "text",
                    "atom_id": body_atom["atom_id"],
                    "text": body_atom["text"],
                    "bbox": [cx + 22, 316, card_w - 44, 224],
                    "size": 16,
                    "color": palette["ink"],
                    "weight": 400,
                    "align": "left",
                    "valign": "top",
                    "font": font,
                }
            )
            if idx < 2:
                ops.append(
                    {
                        "op": "arrow",
                        "start": [cx + card_w + 4, 362],
                        "end": [cx + card_w + gap - 4, 362],
                        "color": palette["amber"],
                        "width": 3,
                        "arrowheads": {"end": "stealth"},
                    }
                )
        fn_atom = by_pointer["/footnotes/0/text"]
        ops.append(
            {
                "op": "text",
                "atom_id": fn_atom["atom_id"],
                "text": fn_atom["text"],
                "bbox": [56, 650, 1168, 36],
                "size": 12,
                "color": palette["muted"],
                "weight": 400,
                "align": "left",
                "valign": "center",
                "font": font,
            }
        )

    elif archetype == "cropped_illustrations":
        side = spec_page["illustration_side"]
        # 480x420 = 201,600 px^2 (~21.9% of 1280x720 canvas, safely <= 40%).
        if side == "left":
            scene_box = [56, 152, 480, 420]
            text_x = 576
            text_w = 648
        else:
            scene_box = [744, 152, 480, 420]
            text_x = 56
            text_w = 648

        ops.append(
            {
                "op": "image",
                "file": "assets/scene.png",
                "bbox": scene_box,
            }
        )
        ops.append(
            {
                "op": "icon",
                "icon_id": spec_page["icon"],
                "bbox": [text_x, 152, 40, 40],
                "color": palette["teal"],
            }
        )
        for idx in range(len(spec_page["points"])):
            py = 208 + idx * 126
            ops.append(
                {
                    "op": "shape",
                    "type": "roundRect",
                    "bbox": [text_x, py, text_w, 104],
                    "fill": palette["surface"],
                    "line": {"color": palette["border"], "width": 1},
                    "radius": 8,
                }
            )
            pt_atom = by_pointer[f"/body_blocks/0/items/{idx}/text"]
            ops.append(
                {
                    "op": "text",
                    "atom_id": pt_atom["atom_id"],
                    "text": pt_atom["text"],
                    "bbox": [text_x + 20, py + 14, text_w - 40, 76],
                    "size": 16,
                    "color": palette["ink"],
                    "weight": 400,
                    "align": "left",
                    "valign": "center",
                    "font": font,
                }
            )
        fn_atom = by_pointer["/footnotes/0/text"]
        ops.append(
            {
                "op": "text",
                "atom_id": fn_atom["atom_id"],
                "text": fn_atom["text"],
                "bbox": [56, 650, 1168, 36],
                "size": 12,
                "color": palette["muted"],
                "weight": 400,
                "align": "left",
                "valign": "center",
                "font": font,
            }
        )

    elif archetype == "complex_tables":
        ops.append(
            {
                "op": "icon",
                "icon_id": spec_page["icon"],
                "bbox": [1180, 36, 44, 44],
                "color": palette["teal"],
            }
        )
        col_count = len(spec_page["columns"])
        row_count = len(spec_page["rows"])
        if spec_page.get("use_omitted"):
            # Render 3 columns as a native table and fold column 4 cells into right summary cards,
            # declaring column 4's column label in omitted to exercise omitted validation.
            col_widths = [210, 290, 290]
            row_heights = [52, 92, 92, 92, 92]
            header_cells = []
            for c_idx in range(3):
                col_atom = by_pointer[f"/body_blocks/0/columns/{c_idx}/label"]
                header_cells.append({"text": col_atom["text"], "atom_id": col_atom["atom_id"]})
            table_cells = [header_cells]
            for r_idx in range(row_count):
                row_cells = []
                for c_idx in range(3):
                    cell_atom = by_pointer[f"/body_blocks/0/rows/{r_idx}/cells/{c_idx}/display_text"]
                    row_cells.append({"text": cell_atom["text"], "atom_id": cell_atom["atom_id"]})
                table_cells.append(row_cells)
            ops.append(
                {
                    "op": "table",
                    "bbox": [56, 148, sum(col_widths), sum(row_heights)],
                    "col_widths": col_widths,
                    "row_heights": row_heights,
                    "size": 14,
                    "color": palette["ink"],
                    "font": font,
                    "align": "left",
                    "valign": "center",
                    "margin": [6, 10, 6, 10],
                    "line": {"color": palette["border"], "width": 1},
                    "header_style": {
                        "size": 15,
                        "color": palette["white"],
                        "fill": palette["primary"],
                        "weight": "bold",
                        "align": "left",
                        "valign": "center",
                        "margin": [6, 10, 6, 10],
                    },
                    "cells": table_cells,
                }
            )
            omitted_col = by_pointer["/body_blocks/0/columns/3/label"]
            omitted.append(
                {
                    "atom_id": omitted_col["atom_id"],
                    "reason": "原图将第四列证据说明转为右侧独立核验卡，未单独绘制列名",
                }
            )
            for r_idx in range(row_count):
                card_y = 200 + r_idx * 92
                ops.append(
                    {
                        "op": "shape",
                        "type": "roundRect",
                        "bbox": [870, card_y + 4, 354, 80],
                        "fill": palette["surface"],
                        "line": {"color": palette["border"], "width": 1},
                        "radius": 6,
                    }
                )
                cell_atom = by_pointer[f"/body_blocks/0/rows/{r_idx}/cells/3/display_text"]
                ops.append(
                    {
                        "op": "text",
                        "atom_id": cell_atom["atom_id"],
                        "text": cell_atom["text"],
                        "bbox": [884, card_y + 12, 326, 64],
                        "size": 14,
                        "color": palette["ink"],
                        "weight": 400,
                        "align": "left",
                        "valign": "center",
                        "font": font,
                    }
                )
        else:
            col_widths = [200, 328, 320, 320]
            row_heights = [54, 92, 92, 92, 92]
            header_cells = []
            for c_idx in range(col_count):
                col_atom = by_pointer[f"/body_blocks/0/columns/{c_idx}/label"]
                header_cells.append({"text": col_atom["text"], "atom_id": col_atom["atom_id"]})
            table_cells = [header_cells]
            for r_idx in range(row_count):
                row_cells = []
                for c_idx in range(col_count):
                    cell_atom = by_pointer[f"/body_blocks/0/rows/{r_idx}/cells/{c_idx}/display_text"]
                    row_cells.append({"text": cell_atom["text"], "atom_id": cell_atom["atom_id"]})
                table_cells.append(row_cells)
            ops.append(
                {
                    "op": "table",
                    "bbox": [56, 148, sum(col_widths), sum(row_heights)],
                    "col_widths": col_widths,
                    "row_heights": row_heights,
                    "size": 14,
                    "color": palette["ink"],
                    "font": font,
                    "align": "left",
                    "valign": "center",
                    "margin": [6, 10, 6, 10],
                    "line": {"color": palette["border"], "width": 1},
                    "header_style": {
                        "size": 15,
                        "color": palette["white"],
                        "fill": palette["primary"],
                        "weight": "bold",
                        "align": "left",
                        "valign": "center",
                        "margin": [6, 10, 6, 10],
                    },
                    "cells": table_cells,
                }
            )

        co_atom = by_pointer["/callouts/0/text"]
        ops.append(
            {
                "op": "shape",
                "type": "roundRect",
                "bbox": [56, 596, 1168, 56],
                "fill": palette["surface"],
                "line": {"color": palette["amber"], "width": 2},
                "radius": 8,
            }
        )
        ops.append(
            {
                "op": "text",
                "atom_id": co_atom["atom_id"],
                "text": co_atom["text"],
                "bbox": [76, 606, 1128, 36],
                "size": 14,
                "color": palette["ink"],
                "weight": "bold",
                "align": "left",
                "valign": "center",
                "font": font,
            }
        )
        if spec_page.get("use_repeat"):
            ops.append(
                {
                    "op": "text",
                    "atom_id": co_atom["atom_id"],
                    "text": co_atom["text"],
                    "bbox": [76, 662, 1128, 28],
                    "size": 12,
                    "color": palette["muted"],
                    "weight": 400,
                    "align": "left",
                    "valign": "center",
                    "font": font,
                    "repeat": True,
                }
            )

    source_path = page_work_dir / "source.png"
    _render_source_for_plan(
        source_path,
        canvas,
        palette,
        ops,
        scene_box=scene_box,
        scene_seed=int(spec_page.get("scene_seed", 0)),
    )

    if scene_box is not None:
        crop(
            {
                "work": str(page_work_dir.parent.parent),
                "output_dir": str(page_work_dir / "assets"),
                "page": {"id": pid, "source_image": str(source_path)},
                "id": "scene",
                "box": scene_box,
            }
        )

    plan: dict[str, object] = {
        "schema": "deck.native_plan.v1",
        "page": pid,
        "canvas_px": canvas,
        "background": _norm_hex(palette["white"]),
        "ops": ops,
    }
    if omitted:
        plan["omitted"] = omitted
    return plan, source_path


def _shared_layout_warned_pages(plans: list[dict[str, object]]) -> list[str]:
    """Mirror Rust shared_layout header-key grouping across the 27-page deck."""
    groups: dict[tuple[object, ...], list[str]] = {}
    for plan in plans:
        title_box = None
        first_shape = None
        for op in plan.get("ops", []):
            if title_box is None and op.get("op") == "text":
                atom_id = str(op.get("atom_id", ""))
                if atom_id.rsplit(":", 1)[-1] == "title":
                    title_box = tuple(int(round(v)) for v in op["bbox"])
            if first_shape is None and op.get("op") == "shape":
                first_shape = (op.get("type"), tuple(int(round(v)) for v in op["bbox"]))
        if title_box is not None:
            key = (title_box, first_shape)
            groups.setdefault(key, []).append(str(plan["page"]))
    warned = []
    for page_ids in groups.values():
        if len(page_ids) >= 3:
            warned.extend(page_ids)
    return sorted(warned)


def _image_fingerprint(source: Path | io.BytesIO) -> tuple[int, int, str]:
    # Sanitization may rewrite PNG metadata without changing any pixels.
    with Image.open(source) as image:
        return image.width, image.height, hashlib.sha256(image.convert("RGBA").tobytes()).hexdigest()


def _part_relationships(archive: zipfile.ZipFile, part_name: str) -> dict[str, str]:
    directory, filename = posixpath.split(part_name)
    rels_name = posixpath.join(directory, "_rels", filename + ".rels")
    if rels_name not in archive.namelist():
        return {}
    root = etree.fromstring(archive.read(rels_name))
    targets = {}
    for rel in root:
        if rel.get("TargetMode") == "External":
            continue
        target = rel.get("Target", "")
        targets[rel.get("Id")] = posixpath.normpath(
            target.lstrip("/") if target.startswith("/") else posixpath.join(directory, target)
        )
    return targets


def _audit_pptx_xml(
    pptx_path: Path,
    planned_pages: list[dict[str, object]],
    allowed_colors: set[str],
    allowed_fonts: set[str],
) -> dict[str, object]:
    icons_emitted_svg = 0
    invalid_icon_media = 0
    cropped_images_emitted = 0
    unmatched_raster_images = 0
    tables_emitted = 0
    emitted_colors: set[str] = set()
    emitted_fonts: set[str] = set()
    slide_count = 0

    with zipfile.ZipFile(pptx_path) as archive:
        members = set(archive.namelist())
        if "ppt/presentation.xml" in members:
            presentation = etree.fromstring(archive.read("ppt/presentation.xml"))
            relationships = _part_relationships(archive, "ppt/presentation.xml")
            slide_names = [
                relationships[slide_id.get(f"{{{_R_NS}}}id")]
                for slide_id in presentation.findall(f"{{{_P_NS}}}sldIdLst/{{{_P_NS}}}sldId")
            ]
        else:
            slide_names = sorted(
                (name for name in members if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)),
                key=lambda name: int(re.search(r"slide(\d+)\.xml$", name).group(1)),
            )
        slide_count = len(slide_names)
        for index, name in enumerate(slide_names):
            root = etree.fromstring(archive.read(name))
            relationships = _part_relationships(archive, name)
            expected_crops = Counter(
                planned_pages[index]["cropped_images"] if index < len(planned_pages) else []
            )
            for pic in root.findall(f".//{{{_P_NS}}}pic"):
                svg = pic.find(f".//{{{_ASVG_NS}}}svgBlip")
                blip = svg if svg is not None else pic.find(f".//{{{_A_NS}}}blip")
                media_name = (
                    relationships.get(blip.get(f"{{{_R_NS}}}embed"), "")
                    if blip is not None else ""
                )
                media = (
                    archive.read(media_name)
                    if media_name.startswith("ppt/media/") and media_name in members
                    else None
                )
                if svg is not None:
                    svg_data = media.lstrip() if media is not None else b""
                    if media is not None and (
                        media_name.lower().endswith(".svg")
                        or svg_data.startswith(b"<svg")
                        or (svg_data.startswith(b"<?xml") and b"<svg" in svg_data)
                    ):
                        icons_emitted_svg += 1
                    else:
                        invalid_icon_media += 1
                    continue
                fingerprint = None
                if media is not None:
                    try:
                        fingerprint = _image_fingerprint(io.BytesIO(media))
                    except (OSError, ValueError):
                        pass
                if fingerprint is not None and expected_crops[fingerprint] > 0:
                    expected_crops[fingerprint] -= 1
                    cropped_images_emitted += 1
                else:
                    unmatched_raster_images += 1
            tables_emitted += len(root.findall(f".//{{{_A_NS}}}tbl"))

            for color_el in root.findall(f".//{{{_A_NS}}}srgbClr"):
                val = color_el.get("val")
                if val:
                    emitted_colors.add(val.upper())

            for tag in ("latin", "ea", "cs"):
                for font_el in root.findall(f".//{{{_A_NS}}}{tag}"):
                    face = font_el.get("typeface")
                    if face:
                        emitted_fonts.add(face)

    unexpected_colors = sorted(emitted_colors - allowed_colors)
    unexpected_fonts = sorted(emitted_fonts - allowed_fonts)

    icons_planned = sum(page["icons"] for page in planned_pages)
    crops_planned = sum(len(page["cropped_images"]) for page in planned_pages)
    tables_planned = sum(page["tables"] for page in planned_pages)
    total_visual_planned = icons_planned + crops_planned + tables_planned
    total_visual_emitted = icons_emitted_svg + cropped_images_emitted + tables_emitted

    return {
        "slide_count": slide_count,
        "object_counts": {
            "icons_planned": icons_planned,
            "icons_emitted_svg": icons_emitted_svg,
            "invalid_icon_media": invalid_icon_media,
            "icon_count_ratio": round(icons_emitted_svg / icons_planned, 4) if icons_planned else 1.0,
            "cropped_images_planned": crops_planned,
            "cropped_images_emitted": cropped_images_emitted,
            "unmatched_raster_images": unmatched_raster_images,
            "cropped_image_count_ratio": (
                round(cropped_images_emitted / crops_planned, 4) if crops_planned else 1.0
            ),
            "tables_planned": tables_planned,
            "tables_emitted": tables_emitted,
            "table_count_ratio": round(tables_emitted / tables_planned, 4) if tables_planned else 1.0,
            "overall_visual_count_ratio": (
                round(total_visual_emitted / total_visual_planned, 4) if total_visual_planned else 1.0
            ),
        },
        "explicit_value_sets": {
            "declared_colors": sorted(allowed_colors),
            "emitted_colors": sorted(emitted_colors),
            "unexpected_colors": unexpected_colors,
            "declared_fonts": sorted(allowed_fonts),
            "emitted_fonts": sorted(emitted_fonts),
            "unexpected_fonts": unexpected_fonts,
            "has_any_explicit_font": bool(emitted_fonts),
            "font_check_scope": "document_level_presence_and_declared_set_only",
            "missing_declared_fonts": sorted(allowed_fonts - emitted_fonts),
            "all_emitted_values_declared": not unexpected_colors and not unexpected_fonts,
        },
    }


def run_native_27p_suite(
    work_dir: Path,
    *,
    skip_render: bool = False,
    theme_path: Path | None = None,
    font_override: str | None = None,
) -> dict[str, object]:
    total_start = time.perf_counter()
    spec = json.loads(NATIVE_SPEC_PATH.read_text(encoding="utf-8"))
    canvas = spec["canvas_px"]
    palette = spec["palette"]
    font = font_override.strip() if font_override and font_override.strip() else spec["font"]
    work_root = work_dir.resolve()
    work_root.mkdir(parents=True, exist_ok=True)

    page_jobs = []
    plans = []
    validate_ms: list[float] = []
    single_render_ms: list[float] = []
    plan_warnings_counter: Counter[str] = Counter()
    single_render_findings: Counter[str] = Counter()
    single_render_warnings: Counter[str] = Counter()
    planned_pages = []
    text_atoms_expected = 0
    archetype_counts: Counter[str] = Counter()

    for spec_page in spec["pages"]:
        pid = spec_page["id"]
        archetype_counts[spec_page["archetype"]] += 1
        page_dir = work_root / "pages" / pid
        page_dir.mkdir(parents=True, exist_ok=True)
        content = _build_page_content(spec_page)
        plan, source_path = _build_page_plan(spec_page, content, canvas, palette, font, page_dir)
        plan_path = page_dir / "plan.json"
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        planned_pages.append({
            "icons": sum(op["op"] == "icon" for op in plan["ops"]),
            "tables": sum(op["op"] == "table" for op in plan["ops"]),
            "cropped_images": [
                _image_fingerprint(page_dir / op["file"])
                for op in plan["ops"] if op["op"] == "image"
            ],
        })
        omitted_ids = {item["atom_id"] for item in plan.get("omitted", [])}
        expected_atoms = [
            a
            for a in visible_atoms(projection({"id": pid, "content": content, "notes": spec_page["notes"]}))
            if a["atom_id"] not in omitted_ids
        ]
        text_atoms_expected += len(expected_atoms)

        page_entry = {
            "id": pid,
            "content": content,
            "notes": spec_page["notes"],
            "source_image": str(source_path),
            "plan": str(plan_path),
        }
        t0 = time.perf_counter()
        validation = validate_plan(plan, page_entry)
        validate_ms.append((time.perf_counter() - t0) * 1000.0)
        for warning in validation.get("warnings") or []:
            plan_warnings_counter[warning.get("code", "unknown")] += 1

        if not skip_render:
            rt0 = time.perf_counter()
            rendered = render({"work": str(work_root), "page": page_entry})
            single_render_ms.append((time.perf_counter() - rt0) * 1000.0)
            rendered_report = rendered.get("findings") or {}
            for finding in rendered_report.get("findings") or []:
                single_render_findings[finding.get("code", "unknown")] += 1
            for warning in rendered_report.get("warnings") or []:
                single_render_warnings[warning.get("code", "unknown")] += 1

        page_jobs.append(page_entry)
        plans.append(plan)

    assemble_job: dict[str, object] = {
        "work": str(work_root),
        "pages": page_jobs,
        "preview": not skip_render,
    }
    if theme_path is not None:
        assemble_job["theme"] = str(theme_path.resolve())

    at0 = time.perf_counter()
    assembled = assemble(assemble_job)
    deck_assemble_ms = round((time.perf_counter() - at0) * 1000.0, 2)

    pptx_path = Path(assembled["pptx"]).resolve()
    findings_report = assembled["findings"]
    readback_items = findings_report.get("findings") or []
    readback_by_code = Counter(item.get("code", "unknown") for item in readback_items)
    assemble_warnings = findings_report.get("warnings") or []
    assemble_warnings_by_code = Counter(item.get("code", "unknown") for item in assemble_warnings)

    allowed_colors = {_norm_hex(v) for v in palette.values()}
    allowed_fonts = {font}
    xml_audit = _audit_pptx_xml(pptx_path, planned_pages, allowed_colors, allowed_fonts)

    missing_atoms = readback_by_code.get("missing_visible_atom", 0)
    counts = xml_audit["object_counts"]
    counts["text_atoms_expected"] = text_atoms_expected
    counts["text_atoms_missing"] = missing_atoms
    counts["text_atom_coverage_ratio"] = (
        round((text_atoms_expected - missing_atoms) / text_atoms_expected, 4)
        if text_atoms_expected
        else 1.0
    )
    counts["svg_png_fallback_warnings"] = assemble_warnings_by_code.get("svg_png_fallback", 0)
    counts["missing_visual_object_findings"] = (
        None if skip_render else single_render_findings.get("missing_visual_object", 0)
    )
    counts["missing_visual_object_warnings"] = (
        None if skip_render else single_render_warnings.get("missing_visual_object", 0)
    )

    shared_layout_pages = _shared_layout_warned_pages(plans)
    total_ms = round((time.perf_counter() - total_start) * 1000.0, 2)

    passed = (
        xml_audit["slide_count"] == 27
        and findings_report.get("status") == "pass"
        and len(readback_items) == 0
        and all(counts[key] == 1.0 for key in ("icon_count_ratio", "cropped_image_count_ratio", "table_count_ratio"))
        and counts["svg_png_fallback_warnings"] == 0
        and counts["unmatched_raster_images"] == 0
        and counts["invalid_icon_media"] == 0
        and xml_audit["explicit_value_sets"]["all_emitted_values_declared"]
        and xml_audit["explicit_value_sets"]["has_any_explicit_font"]
    )

    return {
        "case_id": spec["case_id"],
        "synthetic": True,
        "render_mode": "skip_render" if skip_render else "full_render",
        "measurement_scope": {
            "object_identity_and_attributes": "not_assessed",
            "cropped_image_matching": "per_page_one_to_one_rgba_pixel_fingerprints",
            "font_check_scope": "document_level_presence_and_declared_set_only",
            "source_text_and_icons_drawn": False,
            "visual_diff_masks_table_bboxes": True,
            "header_layout": "uniform_grid_unscripted_shared_layout_observed",
            "host_output_quality": "not_assessed",
            "visual_warnings_and_layout": "observations_only",
        },
        "pages_total": len(page_jobs),
        "slides_emitted": xml_audit["slide_count"],
        "rendered_deck_pngs": len(assembled.get("render_pngs") or []),
        "archetypes": dict(sorted(archetype_counts.items())),
        "object_counts": counts,
        "readback_findings": {
            "status": findings_report.get("status"),
            "total": len(readback_items),
            "by_code": dict(sorted(readback_by_code.items())),
            "plan_warnings_total": sum(plan_warnings_counter.values()),
            "plan_warnings_by_code": dict(sorted(plan_warnings_counter.items())),
            "assemble_warnings_total": len(assemble_warnings),
            "assemble_warnings_by_code": dict(sorted(assemble_warnings_by_code.items())),
            "shared_layout_warned_pages": shared_layout_pages,
        },
        "explicit_value_sets": xml_audit["explicit_value_sets"],
        "timings_ms": {
            "validate_per_page": _timing_summary(validate_ms),
            "single_page_render": None if skip_render else _timing_summary(single_render_ms),
            "deck_assemble_ms": deck_assemble_ms,
            "total_ms": total_ms,
        },
        "passed": passed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Deck Master v2 repeatable synthetic quality benchmarks."
    )
    parser.add_argument(
        "--suite",
        choices=("all", "content", "native"),
        default="all",
        help="Benchmark suite to run (default: all)",
    )
    parser.add_argument(
        "--skip-render",
        action="store_true",
        help="Skip soffice/pdftoppm rendering while still running plan validation, 27-page PPTX assembly, sanitize, readback, and XML audit.",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=None,
        help="Temporary working directory for generated source images, plans, and PPTX (defaults to benchmarks/benchmark_runs/<utc-timestamp>).",
    )
    parser.add_argument(
        "--theme",
        type=Path,
        default=None,
        help="Optional cleaned corporate .pptx template to test during 27-page assembly.",
    )
    parser.add_argument(
        "--font",
        type=str,
        default=None,
        help="Explicitly override the declared font family across all 27 pages (defaults to spec.json font; never silently falls back).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional JSON path to write the structured benchmark metrics report.",
    )
    args = parser.parse_args(argv)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    work_dir = args.work_dir or (BENCHMARKS_ROOT / "benchmark_runs" / f"run-{timestamp}")

    report: dict[str, object] = {
        "schema": "deck.benchmark.report.v2",
        "generated_at_utc": timestamp,
        "suite": args.suite,
        "skip_render": bool(args.skip_render),
    }

    overall_ok = True
    if args.suite in ("all", "content"):
        content_res = run_content_suite()
        report["content_fixtures"] = content_res
        overall_ok = overall_ok and bool(content_res["passed"])

    if args.suite in ("all", "native"):
        native_res = run_native_27p_suite(
            work_dir / "native-27p",
            skip_render=bool(args.skip_render),
            theme_path=args.theme,
            font_override=args.font,
        )
        report["native_27p"] = native_res
        overall_ok = overall_ok and bool(native_res["passed"])

    report["overall_passed"] = overall_ok

    rendered_json = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered_json, encoding="utf-8")
    sys.stdout.write(rendered_json)
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
