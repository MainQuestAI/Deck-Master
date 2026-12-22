"""Pure-Python (python-pptx) native PPTX emitter and single-page renderer."""

from __future__ import annotations

import functools
import hashlib
import io
from pathlib import Path
import re
import struct
import tempfile
import zipfile
import zlib

from lxml import etree
from PIL import Image, ImageDraw, ImageOps
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part
from pptx.util import Emu, Pt

from ..render import NeedsTool, RendererError, executable, run
from .plan import (
    ARROW_CONNECTION_SITES,
    DEFAULT_FONT,
    ICONS,
    NS,
    SHAPE_PRST_ALIASES,
    SLIDE_WIDTH_EMU,
    _resolve_native_fonts,
    page_directory,
    read_json,
    validate_plan,
    validate_structure,
    icon_file,
)
from .readback import detect_missing_visual_objects

EMU_PER_PT = 12700

_A_NS = NS["a"]
_P_NS = NS["p"]
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_ASVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
_SVG_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"

_ALIGN_MAP = {
    "left": PP_ALIGN.LEFT,
    "center": PP_ALIGN.CENTER,
    "right": PP_ALIGN.RIGHT,
    "justify": PP_ALIGN.JUSTIFY,
}

_VALIGN_MAP = {
    "top": MSO_ANCHOR.TOP,
    "center": MSO_ANCHOR.MIDDLE,
    "mid": MSO_ANCHOR.MIDDLE,
    "bottom": MSO_ANCHOR.BOTTOM,
}

_TC_ANCHOR_MAP = {
    "top": "t",
    "center": "ctr",
    "mid": "ctr",
    "bottom": "b",
}

_ARROWHEAD_MAP = {
    "triangle": "triangle",
    "arrow": "arrow",
    "stealth": "stealth",
    "diamond": "diamond",
    "oval": "oval",
    "none": "none",
}

_PRST_ALIASES = SHAPE_PRST_ALIASES

_VALID_PRST = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")


def _transparent_png() -> bytes:
    """1×1 transparent PNG used only when an SVG companion cannot be rasterized."""

    def chunk(kind: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    pixels = zlib.compress(b"\x00\x00\x00\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


def _svg_png_width(extent) -> int:
    """Pixel width for the PNG fallback at 192 dpi (2x slide grid)."""
    if extent and extent[0] > 0:
        return max(1, round(extent[0] / 914400 * 192))
    return 256


@functools.lru_cache(maxsize=256)
def _render_svg_png_cached(svg_sha256: str, width: int, svg: bytes) -> bytes:
    with tempfile.TemporaryDirectory(prefix="deck-svg-png-") as temp:
        source = Path(temp) / "icon.svg"
        target = Path(temp) / "icon.png"
        source.write_bytes(svg)
        run([executable("rsvg-convert"), "-w", str(width), "-o", str(target), str(source)])
        data = target.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RendererError("rsvg-convert 没有写出 PNG")
    return data


def _render_svg_png(svg: bytes, extent) -> bytes:
    width = _svg_png_width(extent)
    digest = hashlib.sha256(svg).hexdigest()
    return _render_svg_png_cached(digest, width, svg)


def _hex(value: str) -> str:
    return str(value).lstrip("#").upper()


def _rgb(value: str) -> RGBColor:
    return RGBColor.from_string(_hex(value))


def _is_bold(weight) -> bool:
    if weight == "bold":
        return True
    if isinstance(weight, (int, float)) and not isinstance(weight, bool):
        return weight >= 600
    return False


def _set_run_fonts(run, family: str) -> None:
    run.font.name = family
    rpr = run._r.get_or_add_rPr()
    for tag in ("latin", "ea", "cs"):
        node = rpr.find(f"{{{_A_NS}}}{tag}")
        if node is None:
            node = etree.SubElement(rpr, f"{{{_A_NS}}}{tag}")
        node.set("typeface", family)


def _apply_line_xml(parent_elem, line_spec: dict | None, emu_per_px: float, *, tag: str = "ln") -> None:
    existing = parent_elem.find(f"{{{_A_NS}}}{tag}")
    if existing is not None:
        parent_elem.remove(existing)
    ln = etree.SubElement(parent_elem, f"{{{_A_NS}}}{tag}")
    if not line_spec or line_spec.get("color") == "none":
        etree.SubElement(ln, f"{{{_A_NS}}}noFill")
        return
    width_px = line_spec.get("width", 1)
    ln.set("w", str(max(1, round(width_px * emu_per_px))))
    solid = etree.SubElement(ln, f"{{{_A_NS}}}solidFill")
    etree.SubElement(solid, f"{{{_A_NS}}}srgbClr", val=_hex(line_spec.get("color", "000000")))
    arrowheads = line_spec.get("arrowheads") or {}
    start_head = arrowheads.get("start")
    end_head = arrowheads.get("end")
    if start_head and start_head != "none":
        etree.SubElement(
            ln,
            f"{{{_A_NS}}}headEnd",
            type=_ARROWHEAD_MAP.get(start_head, "triangle"),
            w="med",
            len="med",
        )
    if end_head and end_head != "none":
        etree.SubElement(
            ln,
            f"{{{_A_NS}}}tailEnd",
            type=_ARROWHEAD_MAP.get(end_head, "triangle"),
            w="med",
            len="med",
        )


def _apply_fill_xml(sp_pr, fill_color: str | None, transparency: float = 0) -> None:
    for tag in ("noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill"):
        node = sp_pr.find(f"{{{_A_NS}}}{tag}")
        if node is not None:
            sp_pr.remove(node)
    if fill_color == "none":
        etree.SubElement(sp_pr, f"{{{_A_NS}}}noFill")
        return
    solid = etree.SubElement(sp_pr, f"{{{_A_NS}}}solidFill")
    srgb = etree.SubElement(solid, f"{{{_A_NS}}}srgbClr", val=_hex(fill_color or "FFFFFF"))
    if transparency and transparency > 0:
        alpha = max(0, min(100000, round((100 - float(transparency)) * 1000)))
        etree.SubElement(srgb, f"{{{_A_NS}}}alpha", val=str(alpha))


def _set_slide_background(slide, hex_color: str) -> None:
    bg = slide.background
    bg.fill.solid()
    bg.fill.fore_color.rgb = _rgb(hex_color)


def _add_text_op(slide, op: dict, emu_per_px: float, object_name: str) -> None:
    x, y, w, h = op["bbox"]
    box = slide.shapes.add_textbox(
        Emu(round(x * emu_per_px)),
        Emu(round(y * emu_per_px)),
        Emu(round(w * emu_per_px)),
        Emu(round(h * emu_per_px)),
    )
    box.name = object_name
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = Emu(0)
    tf.margin_right = Emu(0)
    tf.margin_top = Emu(0)
    tf.margin_bottom = Emu(0)
    tf.vertical_anchor = _VALIGN_MAP.get(op.get("valign") or "top", MSO_ANCHOR.TOP)

    family = op.get("font") or DEFAULT_FONT
    size_pt = (op.get("size", 16) * emu_per_px) / EMU_PER_PT
    bold = _is_bold(op.get("weight"))
    color = _rgb(op.get("color") or "000000")
    align = _ALIGN_MAP.get(op.get("align") or "left", PP_ALIGN.LEFT)

    lines = str(op["text"]).split("\n")
    for idx, line_text in enumerate(lines):
        para = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        para.alignment = align
        para.space_before = Pt(0)
        para.space_after = Pt(0)
        run = para.add_run()
        run.text = line_text
        run.font.size = Pt(size_pt)
        run.font.bold = bold
        run.font.color.rgb = color
        _set_run_fonts(run, family)


def _add_shape_op(slide, op: dict, emu_per_px: float, object_name: str):
    x, y, w, h = op["bbox"]
    shape_type = op["type"]
    if shape_type != "custom":
        prst = _PRST_ALIASES.get(shape_type)
        if prst is None and not _VALID_PRST.match(str(shape_type)):
            raise ValueError(f"不支持的形状：{shape_type}")
        prst = prst or shape_type
    else:
        prst = "rect"

    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        Emu(round(x * emu_per_px)),
        Emu(round(y * emu_per_px)),
        Emu(round(w * emu_per_px)),
        Emu(round(h * emu_per_px)),
    )
    shape.name = object_name
    sp_pr = shape._element.spPr

    style_node = shape._element.find(f"{{{_P_NS}}}style")
    if style_node is not None:
        shape._element.remove(style_node)
    tx_body = shape._element.find(f"{{{_P_NS}}}txBody")
    if tx_body is not None:
        shape._element.remove(tx_body)

    xfrm = sp_pr.find(f"{{{_A_NS}}}xfrm")
    flip = op.get("flip") or {}
    if flip.get("h"):
        xfrm.set("flipH", "1")
    if flip.get("v"):
        xfrm.set("flipV", "1")

    for old in list(sp_pr):
        if etree.QName(old).localname in ("prstGeom", "custGeom"):
            sp_pr.remove(old)

    if shape_type == "custom":
        geometry = etree.Element(f"{{{_A_NS}}}custGeom")
        for tag in ("avLst", "gdLst", "ahLst", "cxnLst"):
            etree.SubElement(geometry, f"{{{_A_NS}}}{tag}")
        etree.SubElement(geometry, f"{{{_A_NS}}}rect", l="0", t="0", r="r", b="b")
        paths = etree.SubElement(geometry, f"{{{_A_NS}}}pathLst")
        path_elem = etree.SubElement(
            paths,
            f"{{{_A_NS}}}path",
            w=str(max(1, round(w * emu_per_px))),
            h=str(max(1, round(h * emu_per_px))),
            fill="none" if op.get("fill", "none") == "none" else "norm",
            stroke="1",
        )
        for idx, (px, py) in enumerate(op["points"]):
            cmd = etree.SubElement(path_elem, f"{{{_A_NS}}}{'moveTo' if idx == 0 else 'lnTo'}")
            etree.SubElement(
                cmd,
                f"{{{_A_NS}}}pt",
                x=str(round(px * emu_per_px)),
                y=str(round(py * emu_per_px)),
            )
        if op.get("closed"):
            etree.SubElement(path_elem, f"{{{_A_NS}}}close")
        sp_pr.insert(1, geometry)
    else:
        effective_prst = prst
        geometry = etree.Element(f"{{{_A_NS}}}prstGeom", prst=effective_prst)
        av_lst = etree.SubElement(geometry, f"{{{_A_NS}}}avLst")
        if effective_prst in ("rect", "roundRect") and op.get("radius") and min(w, h) > 0:
            geometry.set("prst", "roundRect")
            ratio = min(0.5, op["radius"] / min(w, h))
            etree.SubElement(av_lst, f"{{{_A_NS}}}gd", name="adj", fmla=f"val {round(ratio * 100000)}")
        sp_pr.insert(1, geometry)

    _apply_fill_xml(sp_pr, op.get("fill", "FFFFFF"), op.get("transparency", 0))
    _apply_line_xml(sp_pr, op.get("line"), emu_per_px)
    return shape


def _rect_site_point(bbox: list[float], site: str) -> tuple[float, float]:
    x, y, w, h = bbox
    if site == "top":
        return (x + w / 2, y)
    if site == "left":
        return (x, y + h / 2)
    if site == "bottom":
        return (x + w / 2, y + h)
    return (x + w, y + h / 2)


def _rect_site_idx(site: str, flip: dict | None) -> str:
    flip = flip or {}
    mapped = site
    if flip.get("h") and site == "left":
        mapped = "right"
    elif flip.get("h") and site == "right":
        mapped = "left"
    elif flip.get("v") and site == "top":
        mapped = "bottom"
    elif flip.get("v") and site == "bottom":
        mapped = "top"
    return ARROW_CONNECTION_SITES[mapped]


def _choose_auto_site(bbox: list[float], other_point: tuple[float, float]) -> str:
    ox, oy = other_point
    best_site = "right"
    best_dist = float("inf")
    for site in ("top", "left", "bottom", "right"):
        px, py = _rect_site_point(bbox, site)
        dist = (px - ox) ** 2 + (py - oy) ** 2
        if dist < best_dist:
            best_dist = dist
            best_site = site
    return best_site


def _resolve_arrow_endpoints(
    op: dict,
    shape_geoms: dict[str, tuple[list[float], dict | None]],
) -> tuple[list[float], list[float], tuple[str, str] | None, tuple[str, str] | None]:
    from_spec = op.get("from")
    to_spec = op.get("to")
    start_pt = (float(op["start"][0]), float(op["start"][1]))
    end_pt = (float(op["end"][0]), float(op["end"][1]))
    from_site = None
    to_site = None

    if from_spec is not None:
        raw_site = from_spec.get("site")
        if raw_site in ARROW_CONNECTION_SITES:
            from_site = raw_site
            start_pt = _rect_site_point(shape_geoms[from_spec["ref"]][0], from_site)
    if to_spec is not None:
        raw_site = to_spec.get("site")
        if raw_site in ARROW_CONNECTION_SITES:
            to_site = raw_site
            end_pt = _rect_site_point(shape_geoms[to_spec["ref"]][0], to_site)

    if from_spec is not None and from_site is None:
        from_bbox = shape_geoms[from_spec["ref"]][0]
        if to_spec is not None and to_site is None:
            tx, ty, tw, th = shape_geoms[to_spec["ref"]][0]
            other_pt = (tx + tw / 2, ty + th / 2)
        else:
            other_pt = end_pt
        from_site = _choose_auto_site(from_bbox, other_pt)
        start_pt = _rect_site_point(from_bbox, from_site)

    if to_spec is not None and to_site is None:
        to_bbox = shape_geoms[to_spec["ref"]][0]
        to_site = _choose_auto_site(to_bbox, start_pt)
        end_pt = _rect_site_point(to_bbox, to_site)

    from_binding = None
    if from_spec is not None and from_site is not None:
        ref = from_spec["ref"]
        from_binding = (ref, _rect_site_idx(from_site, shape_geoms[ref][1]))
    to_binding = None
    if to_spec is not None and to_site is not None:
        ref = to_spec["ref"]
        to_binding = (ref, _rect_site_idx(to_site, shape_geoms[ref][1]))
    return [start_pt[0], start_pt[1]], [end_pt[0], end_pt[1]], from_binding, to_binding


def _attach_connector_bindings(
    connector,
    from_binding: tuple[str, str] | None,
    to_binding: tuple[str, str] | None,
    shape_id_map: dict[str, int],
) -> None:
    cnv = connector._element.find(f"{{{_P_NS}}}nvCxnSpPr/{{{_P_NS}}}cNvCxnSpPr")
    if cnv is None:
        return
    for tag in ("stCxn", "endCxn"):
        existing = cnv.find(f"{{{_A_NS}}}{tag}")
        if existing is not None:
            cnv.remove(existing)
    ext_lst = cnv.find(f"{{{_A_NS}}}extLst")
    insert_at = list(cnv).index(ext_lst) if ext_lst is not None else len(cnv)
    if from_binding is not None:
        ref_id, site_idx = from_binding
        st_cxn = etree.Element(f"{{{_A_NS}}}stCxn", id=str(shape_id_map[ref_id]), idx=site_idx)
        cnv.insert(insert_at, st_cxn)
        insert_at += 1
    if to_binding is not None:
        ref_id, site_idx = to_binding
        end_cxn = etree.Element(f"{{{_A_NS}}}endCxn", id=str(shape_id_map[ref_id]), idx=site_idx)
        cnv.insert(insert_at, end_cxn)


def _add_arrow_op(slide, op: dict, emu_per_px: float, object_name: str):
    x1, y1 = op["start"]
    x2, y2 = op["end"]
    connector = slide.shapes.add_connector(
        MSO_CONNECTOR.STRAIGHT,
        Emu(round(x1 * emu_per_px)),
        Emu(round(y1 * emu_per_px)),
        Emu(round(x2 * emu_per_px)),
        Emu(round(y2 * emu_per_px)),
    )
    connector.name = object_name
    style_node = connector._element.find(f"{{{_P_NS}}}style")
    if style_node is not None:
        connector._element.remove(style_node)
    _apply_line_xml(
        connector._element.spPr,
        {
            "color": op.get("color", "000000"),
            "width": op.get("width", 1),
            "arrowheads": op.get("arrowheads"),
        },
        emu_per_px,
    )
    return connector


def _add_icon_op(
    slide,
    op: dict,
    emu_per_px: float,
    object_name: str,
    icons_dir: Path,
    warnings: list[dict],
    *,
    page_id: str | None = None,
) -> None:
    x, y, w, h = op["bbox"]
    cx = max(1, round(w * emu_per_px))
    cy = max(1, round(h * emu_per_px))
    svg_text = icon_file(op["icon_id"], icons_dir).read_text(encoding="utf-8").replace(
        "currentColor", f"#{_hex(op.get('color') or '000000')}"
    )
    svg_bytes = svg_text.encode("utf-8")

    try:
        png_bytes = _render_svg_png(svg_bytes, (cx, cy))
    except NeedsTool:
        png_bytes = _transparent_png()
        warning = {
            "level": "warning",
            "code": "svg_png_fallback",
            "part": object_name,
            "detail": "缺少 rsvg-convert，这张 SVG 的备用图保留透明占位。装好后重新构建。",
        }
        if page_id:
            warning["page_id"] = page_id
        warnings.append(warning)
    except (RendererError, OSError):
        png_bytes = _transparent_png()
        warning = {
            "level": "warning",
            "code": "svg_png_fallback",
            "part": object_name,
            "detail": "这张 SVG 的备用图没能渲染，已保留透明占位。请检查 rsvg-convert 与图标文件后重新构建。",
        }
        if page_id:
            warning["page_id"] = page_id
        warnings.append(warning)

    pic = slide.shapes.add_picture(
        io.BytesIO(png_bytes),
        Emu(round(x * emu_per_px)),
        Emu(round(y * emu_per_px)),
        Emu(cx),
        Emu(cy),
    )
    pic.name = object_name

    partname = slide.part.package.next_partname("/ppt/media/icon-%d.svg")
    svg_part = Part(partname, "image/svg+xml", slide.part.package, svg_bytes)
    rel_id = slide.part.relate_to(svg_part, RT.IMAGE)

    blip = pic._element.find(f".//{{{_A_NS}}}blip")
    ext_lst = blip.find(f"{{{_A_NS}}}extLst")
    if ext_lst is None:
        ext_lst = etree.SubElement(blip, f"{{{_A_NS}}}extLst")
    ext = etree.SubElement(ext_lst, f"{{{_A_NS}}}ext", uri=_SVG_EXT_URI)
    svg_blip = etree.SubElement(ext, f"{{{_ASVG_NS}}}svgBlip")
    svg_blip.set(f"{{{_R_NS}}}embed", rel_id)


def _add_image_op(slide, op: dict, emu_per_px: float, object_name: str, page: dict) -> None:
    plan_dir = Path(page["plan"]).resolve().parent
    asset_path = (plan_dir / op["file"]).resolve()
    if not asset_path.is_relative_to(plan_dir) or not asset_path.is_file():
        raise ValueError(f"image 素材路径越出当前任务目录或不存在：{op['file']}")
    with Image.open(asset_path) as image:
        if image.format not in ("PNG", "JPEG"):
            raise ValueError(f"image 素材只支持 PNG 或 JPEG：{op['file']}")
    x, y, w, h = op["bbox"]
    pic = slide.shapes.add_picture(
        str(asset_path),
        Emu(round(x * emu_per_px)),
        Emu(round(y * emu_per_px)),
        Emu(round(w * emu_per_px)),
        Emu(round(h * emu_per_px)),
    )
    pic.name = object_name


def _cell_margins_px(value) -> tuple[float, float, float, float]:
    if isinstance(value, list):
        return tuple(float(v) for v in value)
    v = float(value)
    return (v, v, v, v)


def _add_table_op(slide, op: dict, emu_per_px: float, object_name: str) -> None:
    x, y, w, h = op["bbox"]
    rows_data = op["cells"]
    row_count = len(rows_data)
    col_count = len(op["col_widths"])
    frame = slide.shapes.add_table(
        row_count,
        col_count,
        Emu(round(x * emu_per_px)),
        Emu(round(y * emu_per_px)),
        Emu(round(w * emu_per_px)),
        Emu(round(h * emu_per_px)),
    )
    frame.name = object_name
    table = frame.table

    tbl_pr = table._tbl.tblPr
    tbl_pr.set("firstRow", "0")
    tbl_pr.set("bandRow", "0")
    for style_id in tbl_pr.findall(f"{{{_A_NS}}}tableStyleId"):
        tbl_pr.remove(style_id)

    for col_idx, col_w in enumerate(op["col_widths"]):
        table.columns[col_idx].width = Emu(round(col_w * emu_per_px))
    for row_idx, row_h in enumerate(op["row_heights"]):
        table.rows[row_idx].height = Emu(round(row_h * emu_per_px))

    border_spec = op.get("line") if isinstance(op.get("line"), dict) else {"color": "000000", "width": 1}
    header_style = op.get("header_style") or {}

    for r_idx, row in enumerate(rows_data):
        for c_idx, cell_spec in enumerate(row):
            cell = table.cell(r_idx, c_idx)
            merged = {**op, **(header_style if r_idx == 0 else {}), **cell_spec}
            margin_src = (
                cell_spec.get("margin")
                if "margin" in cell_spec
                else (
                    header_style.get("margin")
                    if r_idx == 0 and "margin" in header_style
                    else (op.get("margin") if "margin" in op else ([5, 8, 5, 8] if r_idx == 0 else [7, 9, 7, 9]))
                )
            )
            mt, mr, mb, ml = _cell_margins_px(margin_src)
            tc_pr = cell._tc.get_or_add_tcPr()
            tc_pr.set("marT", str(round(mt * emu_per_px)))
            tc_pr.set("marR", str(round(mr * emu_per_px)))
            tc_pr.set("marB", str(round(mb * emu_per_px)))
            tc_pr.set("marL", str(round(ml * emu_per_px)))
            tc_pr.set("anchor", _TC_ANCHOR_MAP.get(merged.get("valign") or "top", "t"))

            for side in ("lnL", "lnR", "lnT", "lnB"):
                _apply_line_xml(tc_pr, border_spec, emu_per_px, tag=side)

            fill_val = cell_spec.get("fill") if "fill" in cell_spec else (header_style.get("fill") if r_idx == 0 else None)
            if fill_val and fill_val != "none":
                _apply_fill_xml(tc_pr, fill_val, 0)
            else:
                _apply_fill_xml(tc_pr, "none", 0)

            tf = cell.text_frame
            tf.word_wrap = True
            family = merged.get("font") or DEFAULT_FONT
            size_pt = (merged.get("size", 16) * emu_per_px) / EMU_PER_PT
            bold = _is_bold(merged.get("weight"))
            color = _rgb(merged.get("color") or "000000")
            align = _ALIGN_MAP.get(merged.get("align") or "left", PP_ALIGN.LEFT)

            lines = str(cell_spec["text"]).split("\n")
            for line_idx, line_text in enumerate(lines):
                para = tf.paragraphs[0] if line_idx == 0 else tf.add_paragraph()
                para.alignment = align
                para.space_before = Pt(0)
                para.space_after = Pt(0)
                run = para.add_run()
                run.text = line_text
                run.font.size = Pt(size_pt)
                run.font.bold = bold
                run.font.color.rgb = color
                _set_run_fonts(run, family)

    ext = frame._element.find(f"{{{_P_NS}}}xfrm/{{{_A_NS}}}ext")
    if ext is not None:
        ext.set("cy", str(round(h * emu_per_px)))


def select_blank_layout(prs: Presentation):
    """Choose the cleanest blank slide layout from a stock or corporate template."""
    layouts = list(prs.slide_layouts)
    for layout in layouts:
        if (layout.name or "").strip().lower() in ("blank", "空白"):
            return layout
    for layout in layouts:
        if len(layout.placeholders) == 0:
            return layout
    if len(layouts) > 6:
        return layouts[6]
    return layouts[-1]


def ensure_svg_content_type_and_notes_order(
    pptx_path: Path, *, set_default_theme_font: bool = True
) -> None:
    """Ensure [Content_Types].xml declares svg, notesMasterIdLst precedes sldIdLst, and stock theme uses DEFAULT_FONT."""
    with zipfile.ZipFile(pptx_path) as archive:
        files = {item.filename: archive.read(item) for item in archive.infolist() if not item.is_dir()}
    changed = False

    if any(name.lower().endswith(".svg") for name in files):
        ct_root = etree.fromstring(files["[Content_Types].xml"])
        ct_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
        existing = {
            node.get("Extension", "").lower() for node in ct_root.findall(f"{{{ct_ns}}}Default")
        }
        if "svg" not in existing:
            etree.SubElement(ct_root, f"{{{ct_ns}}}Default", Extension="svg", ContentType="image/svg+xml")
            files["[Content_Types].xml"] = etree.tostring(
                ct_root, xml_declaration=True, encoding="UTF-8", standalone=True
            )
            changed = True

    if set_default_theme_font and "ppt/theme/theme1.xml" in files:
        theme_root = etree.fromstring(files["ppt/theme/theme1.xml"])
        for slot in ("majorFont", "minorFont"):
            node = theme_root.find(f".//a:{slot}", NS)
            if node is None:
                continue
            for tag in ("latin", "ea", "cs"):
                font_el = node.find(f"a:{tag}", NS)
                if font_el is not None:
                    font_el.set("typeface", DEFAULT_FONT)
        files["ppt/theme/theme1.xml"] = etree.tostring(
            theme_root, xml_declaration=True, encoding="UTF-8", standalone=True
        )
        changed = True

    pres_root = etree.fromstring(files["ppt/presentation.xml"])
    notes = pres_root.find("p:notesMasterIdLst", NS)
    sld_list = pres_root.find("p:sldIdLst", NS)
    if notes is not None and sld_list is not None:
        children = list(pres_root)
        if children.index(notes) > children.index(sld_list):
            pres_root.remove(notes)
            master = pres_root.find("p:sldMasterIdLst", NS)
            insert_at = list(pres_root).index(master) + 1 if master is not None else 0
            pres_root.insert(insert_at, notes)
            files["ppt/presentation.xml"] = etree.tostring(
                pres_root, xml_declaration=True, encoding="UTF-8", standalone=True
            )
            changed = True

    if changed:
        with zipfile.ZipFile(pptx_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in files.items():
                archive.writestr(name, data)


def emit_native_slide(
    prs: Presentation,
    page: dict,
    plan: dict,
    *,
    emu_per_px_val: float | None = None,
    icons_dir: Path = ICONS,
    warnings: list[dict] | None = None,
    blank_layout=None,
) -> None:
    """Append one native plan slide to an existing python-pptx Presentation."""
    from ..compiler.native import _write_notes

    validate_structure(plan)
    if warnings is None:
        warnings = []
    layout = blank_layout if blank_layout is not None else select_blank_layout(prs)
    slide = prs.slides.add_slide(layout)
    slide._element.find(f"{{{_P_NS}}}cSld").set("name", plan["page"])
    if plan["background"] != "none":
        _set_slide_background(slide, plan["background"])

    scale = emu_per_px_val if emu_per_px_val is not None else min(
        int(prs.slide_width) / plan["canvas_px"]["w"],
        int(prs.slide_height) / plan["canvas_px"]["h"],
    )
    offset_x = (int(prs.slide_width) / scale - plan["canvas_px"]["w"]) / 2
    offset_y = (int(prs.slide_height) / scale - plan["canvas_px"]["h"]) / 2
    page_id = page.get("id") or plan.get("page")
    shape_geoms: dict[str, tuple[list[float], dict | None]] = {}
    for original in plan["ops"]:
        if original["op"] == "shape" and original.get("id") is not None:
            sx, sy, sw, sh = original["bbox"]
            shape_geoms[original["id"]] = ([sx + offset_x, sy + offset_y, sw, sh], original.get("flip"))
    shape_id_map: dict[str, int] = {}
    pending_bindings: list[tuple[object, tuple[str, str] | None, tuple[str, str] | None]] = []
    for idx, original in enumerate(plan["ops"]):
        op = dict(original)
        if op["op"] == "arrow":
            for key in ("start", "end"):
                op[key] = [original[key][0] + offset_x, original[key][1] + offset_y]
        else:
            x, y, w, h = original["bbox"]
            op["bbox"] = [x + offset_x, y + offset_y, w, h]
        object_name = f"native_{idx}"
        kind = op["op"]
        if kind == "text":
            _add_text_op(slide, op, scale, object_name)
        elif kind == "shape":
            shape = _add_shape_op(slide, op, scale, object_name)
            if op.get("id") is not None:
                shape_id_map[op["id"]] = shape.shape_id
        elif kind == "arrow":
            start_pt, end_pt, from_binding, to_binding = _resolve_arrow_endpoints(op, shape_geoms)
            op["start"] = start_pt
            op["end"] = end_pt
            connector = _add_arrow_op(slide, op, scale, object_name)
            if from_binding is not None or to_binding is not None:
                pending_bindings.append((connector, from_binding, to_binding))
        elif kind == "icon":
            _add_icon_op(slide, op, scale, object_name, icons_dir, warnings, page_id=page_id)
        elif kind == "image":
            _add_image_op(slide, op, scale, object_name, page)
        elif kind == "table":
            _add_table_op(slide, op, scale, object_name)
        else:
            raise ValueError(f"不支持的原语：{kind}")
    for connector, from_binding, to_binding in pending_bindings:
        _attach_connector_bindings(connector, from_binding, to_binding, shape_id_map)

    notes_text = page.get("notes") or ""
    _write_notes(slide, notes_text)


def template_presentation(template_path):
    # Historical attachments are immutable; clean a working copy at the use boundary.
    from ..sanitize import sanitize_template

    cleaned, _info = sanitize_template(Path(template_path).read_bytes(), "theme.pptx")
    return Presentation(io.BytesIO(cleaned))


def generate(
    pages: list[dict],
    output: Path | str,
    *,
    mode: str,
    icons_dir: Path = ICONS,
    template_path: Path | str | None = None,
    canvas: dict | None = None,
):
    """Emit a native PPTX purely via python-pptx without Node.js or pptxgenjs."""
    if mode not in ("single", "deck") or not pages or (mode == "single" and len(pages) != 1):
        raise ValueError("请选择单页或整套模式并传入对应页面")

    plans = [read_json(page["plan"]) for page in pages]
    findings = []
    if mode == "single":
        findings = [validate_plan(plan, page) for plan, page in zip(plans, pages)]

    for plan in plans:
        validate_structure(plan)
    source_canvas = plans[0]["canvas_px"]
    prs = template_presentation(template_path) if template_path else Presentation()
    if not template_path:
        prs.slide_width = Emu(round(canvas["slide_width_in"] * 914400)) if canvas else Emu(SLIDE_WIDTH_EMU)
        prs.slide_height = Emu(round(canvas["slide_height_in"] * 914400)) if canvas else Emu(round(SLIDE_WIDTH_EMU * source_canvas["h"] / source_canvas["w"]))
    blank_layout = select_blank_layout(prs)

    warnings: list[dict] = []
    for page, plan in zip(pages, plans):
        emit_native_slide(
            prs,
            page,
            plan,
            icons_dir=icons_dir,
            warnings=warnings,
            blank_layout=blank_layout,
        )

    output_path = Path(output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    ensure_svg_content_type_and_notes_order(
        output_path, set_default_theme_font=not bool(template_path)
    )

    if warnings and mode == "single" and findings:
        findings[0].setdefault("warnings", []).extend(warnings)
    return output_path, findings, warnings


def render(job):
    from . import render_deck as package_render_deck

    page = job["page"]
    directory = (
        Path(job["output"]).resolve() if "output" in job else page_directory(job["work"], page["id"])
    )
    plans = [read_json(page["plan"])]
    validate_structure(plans[0])
    resolved_fonts = _resolve_native_fonts(plans)
    pptx, findings, _warnings = generate([page], directory / "page.pptx", mode="single", template_path=job.get("theme"), canvas=job.get("canvas"))
    # Isolated conversion avoids picking up PNGs from an earlier, longer deck.
    with tempfile.TemporaryDirectory(prefix="deck-native-render-") as temp:
        images = package_render_deck(pptx, temp, fonts=resolved_fonts)
        if len(images) != 1:
            raise RuntimeError("单页渲染没有得到一张 PNG")
        preview = directory / "render.png"
        with Image.open(images[0]) as image:
            image.save(preview)
    comparison = directory / "side-by-side.png"
    with Image.open(page["source_image"]) as source, Image.open(preview) as rendered:
        source = source.convert("RGB")
        panel = (source.width, max(1, round(source.width * rendered.height / rendered.width)))
        source = ImageOps.contain(source, panel)
        rendered = ImageOps.contain(rendered.convert("RGB"), panel)
        combined = Image.new("RGB", (panel[0] * 2, panel[1] + 30), "white")
        combined.paste(source, ((panel[0] - source.width) // 2, 30 + (panel[1] - source.height) // 2))
        combined.paste(rendered, (panel[0], 30))
        labels = ImageDraw.Draw(combined)
        labels.text((10, 8), "source", fill="black")
        labels.text((panel[0] + 10, 8), "render", fill="black")
        combined.save(comparison)
    visual_warnings = detect_missing_visual_objects(page.get("source_image"), preview, plans[0])
    if visual_warnings:
        findings[0].setdefault("warnings", []).extend(visual_warnings)
    return {
        "pptx": str(pptx),
        "render_png": str(preview),
        "side_by_side": str(comparison),
        "findings": findings[0],
    }
