"""Native PPTX readback and non-blocking missing-visual-object detection."""

from __future__ import annotations

from collections import deque
from pathlib import Path
import posixpath
import zipfile

from lxml import etree
from PIL import Image

from ..atoms import column_cell_ids, visible_atoms
from ..jobs import projection
from ..readback_core import (
    DRAWING_NS,
    check_notes_and_count,
    check_shapes_outside_slide,
    normalize_text,
)
from ..readback_text import _color_alpha
from .plan import read_json

_ANALYSIS_WIDTH = 320
_DIFF_CHANNEL_THRESHOLD = 42
_SOURCE_CONTRAST_THRESHOLD = 32
_MIN_COMPONENT_CELLS = 16
_MIN_COMPONENT_SIDE = 3
_MAX_VISUAL_WARNINGS = 8
_MASK_PAD_PX = 6


def _source_has_foreground_object(
    src_bytes: bytes,
    grid_w: int,
    grid_h: int,
    gx: int,
    gy: int,
    gw: int,
    gh: int,
) -> bool:
    """Confirm the source image actually has a distinct visual object in this box.

    Avoids false positives when the source image is flat/blank and the plan
    intentionally added a background or container shape in that region.
    """
    x0 = max(0, gx - 2)
    y0 = max(0, gy - 2)
    x1 = min(grid_w - 1, gx + gw + 1)
    y1 = min(grid_h - 1, gy + gh + 1)
    border_r = border_g = border_b = 0
    border_count = 0
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if gx <= x < gx + gw and gy <= y < gy + gh:
                continue
            base = (y * grid_w + x) * 3
            border_r += src_bytes[base]
            border_g += src_bytes[base + 1]
            border_b += src_bytes[base + 2]
            border_count += 1
    if border_count == 0:
        return False
    br = border_r / border_count
    bg = border_g / border_count
    bb = border_b / border_count
    contrasting = 0
    for y in range(gy, min(grid_h, gy + gh)):
        row = y * grid_w
        for x in range(gx, min(grid_w, gx + gw)):
            base = (row + x) * 3
            if (
                max(
                    abs(src_bytes[base] - br),
                    abs(src_bytes[base + 1] - bg),
                    abs(src_bytes[base + 2] - bb),
                )
                >= _SOURCE_CONTRAST_THRESHOLD
            ):
                contrasting += 1
                if contrasting >= _MIN_COMPONENT_CELLS:
                    return True
    return False


def _omitted_column_label_ids(page, plan=None):
    """Column labels the plan lists as not drawn. Other omitted ids stay required."""
    if plan is None:
        plan = read_json(page["plan"])
    labels = set(column_cell_ids(projection(page)))
    return {
        item["atom_id"]
        for item in plan.get("omitted") or []
        if isinstance(item, dict) and item.get("atom_id") in labels
    }


def _native_text_locations(root, plan):
    # Export strips shape names. Native generation emits one text box or table
    # per matching op in order, including empty cells and repeated labels.
    boxes = iter(root.xpath(".//p:sp[p:nvSpPr/p:cNvSpPr[@txBox='1']]", namespaces=DRAWING_NS))
    tables = iter(root.iterfind(".//a:tbl", DRAWING_NS))
    table_number = 0
    for op in plan["ops"]:
        if op["op"] == "text":
            yield op["atom_id"], next(boxes, None), {}
        elif op["op"] == "table":
            table_number += 1
            table = next(tables, None)
            rows = iter(table.iterfind("a:tr", DRAWING_NS)) if table is not None else iter(())
            for r, planned in enumerate(op["cells"]):
                row = next(rows, None)
                cells = iter(row.iterfind("a:tc", DRAWING_NS)) if row is not None else iter(())
                for c, cell in enumerate(planned):
                    yield cell["atom_id"], next(cells, None), {
                        "table_id": str(table_number), "row": r, "column": c,
                    }


def _native_text_findings(root, page):
    plan = read_json(page["plan"])
    atoms = {a["atom_id"]: a["text"] for a in visible_atoms(projection(page)) if a["text"] is not None}
    covered = _omitted_column_label_ids(page, plan)
    for atom_id, node, location in _native_text_locations(root, plan):
        covered.add(atom_id)
        actual = "" if node is None else "\n".join(
            "".join(t.text or "" for t in p.iterfind(".//a:t", DRAWING_NS))
            for p in node.iterfind(".//a:p", DRAWING_NS)
        )
        expected = atoms.get(atom_id, "")
        if normalize_text(actual) == normalize_text(expected):
            continue
        finding = {"page_id": page["id"], "atom_id": atom_id, "actual": actual}
        if location:
            yield {**finding, **location, "code": "table_cell_text_mismatch", "expected": expected}
        elif expected:
            yield {**finding, "code": "missing_visible_atom", "text": expected}
        else:
            yield {**finding, "code": "unverifiable_text_mapping"}
    for atom_id, expected in atoms.items():
        if atom_id not in covered and normalize_text(expected):
            yield {"page_id": page["id"], "code": "missing_visible_atom", "atom_id": atom_id, "text": expected}


def _shape_bbox(sp):
    xfrm = sp.find("p:spPr/a:xfrm", DRAWING_NS)
    if xfrm is None:
        return None
    rot = xfrm.get("rot")
    if rot not in (None, "", "0"):
        return None
    off = xfrm.find("a:off", DRAWING_NS)
    ext = xfrm.find("a:ext", DRAWING_NS)
    if off is None or ext is None:
        return None
    try:
        x = int(off.get("x"))
        y = int(off.get("y"))
        w = int(ext.get("cx"))
        h = int(ext.get("cy"))
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return (x, y, w, h)


def _is_opaque_rectangle(sp) -> bool:
    sp_pr = sp.find("p:spPr", DRAWING_NS)
    if sp_pr is None:
        return False
    geom = sp_pr.find("a:prstGeom", DRAWING_NS)
    if geom is None or geom.get("prst") != "rect":
        return False
    paints = [
        child
        for child in sp_pr
        if child.tag.rsplit("}", 1)[-1]
        in ("noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill")
    ]
    if len(paints) != 1 or paints[0].tag.rsplit("}", 1)[-1] != "solidFill":
        return False
    solid = paints[0]
    if len(solid) != 1:
        return False
    alpha = _color_alpha(solid[0])
    return alpha is not None and alpha >= 1.0


def _native_title_occlusion_findings(root, page, slide_index: int, *, tolerance_emu: int = 2):
    """Report a title textbox completely covered by a later opaque rectangle.

    Only direct p:spTree children without rotation and with deterministically
    opaque solid-filled rect geometry are checked; groups, rotations, partial
    overlaps, and transparent or complex fills are left to visual review.
    """
    plan = read_json(page["plan"])
    title_atom_id = f"atom:{page['id']}:title"
    sp_tree = root.find("p:cSld/p:spTree", DRAWING_NS)
    if sp_tree is None:
        return []

    children = list(sp_tree)
    sp_tag = f"{{{DRAWING_NS['p']}}}sp"
    text_ops = [
        (idx, op) for idx, op in enumerate(plan.get("ops", [])) if op.get("op") == "text"
    ]
    shape_ops = [
        (idx, op) for idx, op in enumerate(plan.get("ops", [])) if op.get("op") == "shape"
    ]

    text_cursor = 0
    shape_cursor = 0
    title_entries = []
    rect_entries = []

    for draw_order, child in enumerate(children):
        if child.tag != sp_tag:
            continue
        nv_sp = child.find("p:nvSpPr/p:cNvSpPr", DRAWING_NS)
        is_textbox = nv_sp is not None and nv_sp.get("txBox") in ("1", "true")
        cnvpr = child.find("p:nvSpPr/p:cNvPr", DRAWING_NS)
        shape_name = cnvpr.get("name") if cnvpr is not None else None
        if is_textbox:
            op_idx, op = text_ops[text_cursor] if text_cursor < len(text_ops) else (None, None)
            text_cursor += 1
            if op is not None and op.get("atom_id") == title_atom_id:
                text_value = "\n".join(
                    "".join(t.text or "" for t in p.iterfind(".//a:t", DRAWING_NS))
                    for p in child.iterfind(".//a:p", DRAWING_NS)
                )
                bbox = _shape_bbox(child)
                if normalize_text(text_value) and bbox is not None:
                    title_entries.append(
                        (
                            draw_order,
                            f"native_{op_idx}" if op_idx is not None else shape_name,
                            shape_name,
                            text_value,
                            bbox,
                        )
                    )
            continue

        is_placeholder = child.find("p:nvSpPr/p:nvPr/p:ph", DRAWING_NS) is not None
        if is_placeholder:
            continue
        op_idx = shape_ops[shape_cursor][0] if shape_cursor < len(shape_ops) else None
        shape_cursor += 1
        if not _is_opaque_rectangle(child):
            continue
        bbox = _shape_bbox(child)
        if bbox is None:
            continue
        element = f"native_{op_idx}" if op_idx is not None else shape_name
        rect_entries.append((draw_order, element, shape_name, bbox))

    findings = []
    for title_order, title_element, _title_shape, title_text, (tx, ty, tw, th) in title_entries:
        for rect_order, rect_element, rect_shape, (rx, ry, rw, rh) in rect_entries:
            if rect_order <= title_order:
                continue
            if (
                rx <= tx + tolerance_emu
                and ry <= ty + tolerance_emu
                and rx + rw >= tx + tw - tolerance_emu
                and ry + rh >= ty + th - tolerance_emu
            ):
                finding = {
                    "page_id": page["id"],
                    "slide": slide_index,
                    "code": "title_occluded",
                    "atom_id": title_atom_id,
                    "text": title_text,
                    "element": rect_element,
                    "title_element": title_element,
                    "detail": f"标题文本框被后绘制的不透明矩形 {rect_element} 完全遮挡",
                }
                if rect_shape and rect_shape != rect_element:
                    finding["shape_name"] = rect_shape
                findings.append(finding)
    return findings


def _presentation_slide_geometry(archive: zipfile.ZipFile):
    """Read physical slide dimensions and ordered slide paths from presentation.xml."""
    presentation = etree.fromstring(archive.read("ppt/presentation.xml"))
    sld_sz = presentation.find("p:sldSz", DRAWING_NS)
    slide_size = None
    if sld_sz is not None:
        try:
            slide_size = (int(sld_sz.get("cx")), int(sld_sz.get("cy")))
        except (TypeError, ValueError):
            slide_size = None

    slide_paths: list[str] = []
    if "ppt/_rels/presentation.xml.rels" in archive.namelist():
        rels = etree.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
        targets = {
            rel.get("Id"): rel.get("Target")
            for rel in rels
            if rel.get("TargetMode") != "External"
        }
        rel_attr = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        for slide_id in presentation.findall("p:sldIdLst/p:sldId", DRAWING_NS):
            target = targets.get(slide_id.get(rel_attr), "")
            if target:
                slide_paths.append(
                    target.lstrip("/")
                    if target.startswith("/")
                    else posixpath.normpath(posixpath.join("ppt", target))
                )
    return slide_size, slide_paths


def readback(pptx, pages, *, slide_indices=None):
    from ..compiler.native import notes_records, normalize_notes

    notes = notes_records(Path(pptx).read_bytes())
    if slide_indices is not None:
        notes = [notes[index - 1] for index in slide_indices if index <= len(notes)]
    findings = check_notes_and_count(
        notes,
        [(page["id"], page.get("notes", "")) for page in pages],
        normalize_notes=normalize_notes,
    )
    with zipfile.ZipFile(pptx) as archive:
        slide_size, slide_paths = _presentation_slide_geometry(archive)
        names = set(archive.namelist())
        for index, (page, _actual) in enumerate(zip(pages, notes), 1):
            slide_index = slide_indices[index - 1] if slide_indices is not None else index
            slide_path = (
                slide_paths[slide_index - 1]
                if slide_index <= len(slide_paths)
                else f"ppt/slides/slide{slide_index}.xml"
            )
            if slide_path not in names:
                findings.append({"page_id": page["id"], "code": "missing_slide"})
                continue
            root = etree.fromstring(archive.read(slide_path))
            findings.extend(_native_text_findings(root, page))
            findings.extend(_native_title_occlusion_findings(root, page, slide_index))
            if slide_size is not None:
                findings.extend(
                    check_shapes_outside_slide(root, page["id"], slide_size[0], slide_size[1])
                )
    return {"status": "fail" if findings else "pass", "findings": findings}


def _mark_excluded_boxes(plan, grid_w: int, grid_h: int) -> bytearray:
    """Mask regions owned by text, table, icon, or image ops so text drift is ignored."""
    canvas_w = float(plan["canvas_px"]["w"])
    canvas_h = float(plan["canvas_px"]["h"])
    excluded = bytearray(grid_w * grid_h)
    sx = grid_w / canvas_w
    sy = grid_h / canvas_h
    pad_x = max(1, round(_MASK_PAD_PX * sx))
    pad_y = max(1, round(_MASK_PAD_PX * sy))
    for op in plan.get("ops", []):
        if op.get("op") not in ("text", "table", "icon", "image"):
            continue
        bbox = op.get("bbox")
        if not isinstance(bbox, list) or len(bbox) != 4:
            continue
        x0 = max(0, int(bbox[0] * sx) - pad_x)
        y0 = max(0, int(bbox[1] * sy) - pad_y)
        x1 = min(grid_w, int((bbox[0] + bbox[2]) * sx + 0.999) + pad_x)
        y1 = min(grid_h, int((bbox[1] + bbox[3]) * sy + 0.999) + pad_y)
        for gy in range(y0, y1):
            row_offset = gy * grid_w
            for gx in range(x0, x1):
                excluded[row_offset + gx] = 1
    return excluded


def _dilate_once(mask: bytearray, width: int, height: int) -> bytearray:
    """Bridge 1-cell gaps inside an omitted icon or thin illustration stroke."""
    out = bytearray(mask)
    for y in range(height):
        row = y * width
        for x in range(width):
            if not mask[row + x]:
                continue
            for dy in (-1, 0, 1):
                ny = y + dy
                if ny < 0 or ny >= height:
                    continue
                nrow = ny * width
                for dx in (-1, 0, 1):
                    nx = x + dx
                    if 0 <= nx < width:
                        out[nrow + nx] = 1
    return out


def detect_missing_visual_objects(
    source_image_path: str | Path | None,
    render_image_path: str | Path | None,
    plan: dict,
) -> list[dict]:
    """Compare source and rendered images outside text/table/icon/image boxes.

    Significant connected pixel diffs indicate icons, illustrations, or crops
    present in the original image but omitted from the plan. Always returns
    non-blocking warning dicts and never raises on unreadable images.
    """
    if not source_image_path or not render_image_path:
        return []
    try:
        canvas = plan.get("canvas_px") or {}
        canvas_w = float(canvas["w"])
        canvas_h = float(canvas["h"])
        if canvas_w <= 0 or canvas_h <= 0:
            return []
        with Image.open(source_image_path) as src_img, Image.open(render_image_path) as rnd_img:
            grid_w = min(_ANALYSIS_WIDTH, max(1, src_img.width))
            grid_h = max(1, round(grid_w * src_img.height / max(1, src_img.width)))
            src_rgb = src_img.convert("RGB").resize((grid_w, grid_h), Image.Resampling.BILINEAR)
            # The slide may have a different aspect ratio than this page's canvas.
            # Compare only the centered canvas region, excluding the added margins.
            scale = min(rnd_img.width / canvas_w, rnd_img.height / canvas_h)
            left = (rnd_img.width - canvas_w * scale) / 2
            top = (rnd_img.height - canvas_h * scale) / 2
            rendered_canvas = rnd_img.crop((round(left), round(top), round(left + canvas_w * scale), round(top + canvas_h * scale)))
            rnd_rgb = rendered_canvas.convert("RGB").resize((grid_w, grid_h), Image.Resampling.BILINEAR)
            src_bytes = src_rgb.tobytes()
            rnd_bytes = rnd_rgb.tobytes()
    except (OSError, ValueError, KeyError, TypeError):
        return []

    excluded = _mark_excluded_boxes(plan, grid_w, grid_h)
    raw_diff = bytearray(grid_w * grid_h)
    for idx in range(grid_w * grid_h):
        if excluded[idx]:
            continue
        base = idx * 3
        dr = abs(src_bytes[base] - rnd_bytes[base])
        dg = abs(src_bytes[base + 1] - rnd_bytes[base + 1])
        db = abs(src_bytes[base + 2] - rnd_bytes[base + 2])
        if max(dr, dg, db) >= _DIFF_CHANNEL_THRESHOLD:
            raw_diff[idx] = 1

    if not any(raw_diff):
        return []

    diff = _dilate_once(raw_diff, grid_w, grid_h)
    visited = bytearray(grid_w * grid_h)
    components: list[tuple[int, int, int, int, int]] = []
    for y in range(grid_h):
        for x in range(grid_w):
            start = y * grid_w + x
            if not diff[start] or visited[start]:
                continue
            visited[start] = 1
            queue = deque([(x, y)])
            min_x = max_x = x
            min_y = max_y = y
            raw_cells = 0
            while queue:
                cx, cy = queue.popleft()
                cidx = cy * grid_w + cx
                if raw_diff[cidx]:
                    raw_cells += 1
                if cx < min_x:
                    min_x = cx
                if cx > max_x:
                    max_x = cx
                if cy < min_y:
                    min_y = cy
                if cy > max_y:
                    max_y = cy
                for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                    if 0 <= nx < grid_w and 0 <= ny < grid_h:
                        nidx = ny * grid_w + nx
                        if diff[nidx] and not visited[nidx]:
                            visited[nidx] = 1
                            queue.append((nx, ny))
            bw = max_x - min_x + 1
            bh = max_y - min_y + 1
            if (
                raw_cells >= _MIN_COMPONENT_CELLS
                and bw >= _MIN_COMPONENT_SIDE
                and bh >= _MIN_COMPONENT_SIDE
                and _source_has_foreground_object(src_bytes, grid_w, grid_h, min_x, min_y, bw, bh)
            ):
                components.append((raw_cells, min_x, min_y, bw, bh))

    components.sort(key=lambda item: (-item[0], item[2], item[1]))
    warnings: list[dict] = []
    total_cells = float(grid_w * grid_h)
    scale_x = canvas_w / grid_w
    scale_y = canvas_h / grid_h
    for raw_cells, gx, gy, gw, gh in components[:_MAX_VISUAL_WARNINGS]:
        bx = max(0, round(gx * scale_x))
        by = max(0, round(gy * scale_y))
        bw_px = min(round(canvas_w) - bx, max(1, round(gw * scale_x)))
        bh_px = min(round(canvas_h) - by, max(1, round(gh * scale_y)))
        warnings.append(
            {
                "level": "warning",
                "code": "missing_visual_object",
                "bbox": [bx, by, bw_px, bh_px],
                "area_ratio": round(raw_cells / total_cells, 4),
                "message": (
                    f"原图区域 [{bx}, {by}, {bw_px}, {bh_px}] 与渲染图存在显著非文字视觉差异，"
                    "可能漏登记了图标、插画或局部裁图；请对照原图确认是否需要补 icon 或 crop。此提示不阻止交回或采用。"
                ),
            }
        )
    return warnings
