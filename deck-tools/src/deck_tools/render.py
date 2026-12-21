from __future__ import annotations
import json
import math
import posixpath
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from copy import deepcopy
from .atoms import visible_atoms
from .readback_core import (
    DRAWING_NS,
    check_notes_and_count,
    check_shapes_outside_slide,
    missing_visible_atoms,
    normalize_text,
    slide_text_objects,
)
class NeedsTool(RuntimeError):
    pass


class RendererError(RuntimeError):
    pass


TOOL_PACKAGES = {
    "soffice": ("LibreOffice", "--cask libreoffice", "libreoffice-impress"),
    "pdftoppm": ("Poppler", "poppler", "poppler-utils"),
    "pdftotext": ("Poppler", "poppler", "poppler-utils"),
    "fc-match": ("Fontconfig", "fontconfig", "fontconfig"),
    "rsvg-convert": ("librsvg", "librsvg", "librsvg2-bin"),
}


def executable(name):
    env_name = "DECK_MASTER_" + name.upper().replace("-", "_")
    configured = os.environ.get(env_name)
    path = shutil.which(configured or name)
    if path:
        return path
    if configured:
        detail = f"请把 {env_name} 改为有效路径，或取消该设置后从 PATH 查找 {name}。"
    else:
        detail = f"请检查 PATH 或用 {env_name} 指定路径。"
    if name in TOOL_PACKAGES:
        package, brew, apt = TOOL_PACKAGES[name]
        detail += (
            f"如需安装 {package}，macOS 可运行 brew install {brew}，"
            f"Debian/Ubuntu 可运行 sudo apt-get install -y {apt}。"
        )
    if name == "soffice":
        detail += "恢复后重试原命令，不要用 compile_job 或手写 PPTX 代替 deck build 和 deck export pptx。"
    raise NeedsTool(f"找不到 {name}。{detail}")


_DIAGNOSTIC_MAX_CHARS = 300
_FILE_URL_RE = re.compile(r"file://[^\s'\"<>]+", re.IGNORECASE)
_UNC_PATH_RE = re.compile(r"\\\\[A-Za-z0-9._-]+\\[^\s'\"<>]+")
_WIN_PATH_RE = re.compile(r"\b[A-Za-z]:\\[^\s'\"<>]+")
_POSIX_ROOT_RE = re.compile(
    r"(?:(?<=^)|(?<=[\s:=('\",\[{]))/(?:Users|home|var|tmp|private|opt|etc|usr|Applications|Volumes|Library|System|root|mnt|srv)(?:/[^\s'\"<>:;)\]}]*)*"
)
_POSIX_DEEP_RE = re.compile(
    r"(?:(?<=^)|(?<=[\s:=('\",\[{]))/(?:[^\s'\"<>:;)\]}/]+/)+[^\s'\"<>:;)\]}/]+"
)
_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_SK_TOKEN_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b")
_KV_SECRET_RE = re.compile(
    r"\b(token|access_token|api[_-]?key|password|passwd|secret|authorization|signature)\s*([=:])\s*[^\s&;,\]})'\"]+",
    re.IGNORECASE,
)
_URL_USERINFO_RE = re.compile(r"(https?://)[^/\s@]+@", re.IGNORECASE)


def sanitize_diagnostic(raw: bytes | str | None, *, max_chars: int = _DIAGNOSTIC_MAX_CHARS) -> str:
    """Decode, redact local paths and credential patterns, and bound diagnostic length."""
    if raw is None:
        return ""
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    cleaned = " | ".join(lines)
    cleaned = _URL_USERINFO_RE.sub(r"\1<redacted>@", cleaned)
    cleaned = _BEARER_RE.sub("Bearer <redacted>", cleaned)
    cleaned = _SK_TOKEN_RE.sub("<redacted>", cleaned)
    cleaned = _KV_SECRET_RE.sub(r"\1\2<redacted>", cleaned)
    cleaned = _FILE_URL_RE.sub("<local-path>", cleaned)
    cleaned = _UNC_PATH_RE.sub("<local-path>", cleaned)
    cleaned = _WIN_PATH_RE.sub("<local-path>", cleaned)
    cleaned = _POSIX_ROOT_RE.sub("<local-path>", cleaned)
    cleaned = _POSIX_DEEP_RE.sub("<local-path>", cleaned)
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "…（输出已截断）"
    return cleaned


def format_process_failure(
    tool_name: str,
    returncode: int,
    *,
    stdout: bytes | str | None = None,
    stderr: bytes | str | None = None,
) -> str:
    err_text = sanitize_diagnostic(stderr)
    out_text = sanitize_diagnostic(stdout)
    parts = []
    if err_text:
        parts.append(f"stderr：{err_text}")
    if out_text:
        parts.append(f"stdout：{out_text}")
    if parts:
        return f"{tool_name} 执行失败（退出码 {returncode}）；" + "；".join(parts)
    return (
        f"{tool_name} 执行失败（退出码 {returncode}），未输出任何标准输出或错误输出（缺少诊断信息）；"
        "请在同一环境中运行 deck doctor 并用最小合成稿重试以排查环境问题。"
    )


def format_process_timeout(
    tool_name: str,
    timeout: float | int | None,
    *,
    stdout: bytes | str | None = None,
    stderr: bytes | str | None = None,
) -> str:
    err_text = sanitize_diagnostic(stderr)
    out_text = sanitize_diagnostic(stdout)
    parts = []
    if err_text:
        parts.append(f"stderr：{err_text}")
    if out_text:
        parts.append(f"stdout：{out_text}")
    suffix = ("；" + "；".join(parts)) if parts else ""
    limit = f"{timeout}s" if timeout is not None else "限制时间"
    return f"{tool_name} 执行超时（超过 {limit}）{suffix}；请检查本机环境并用同一环境重试最小合成稿。"


def run(args, *, timeout=120, **kwargs):
    tool_name = Path(args[0]).name
    try:
        return subprocess.run(args, check=True, capture_output=True, timeout=timeout, **kwargs)
    except subprocess.CalledProcessError as exc:
        raise RendererError(
            format_process_failure(
                tool_name,
                exc.returncode,
                stdout=exc.stdout,
                stderr=exc.stderr,
            )
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise RendererError(
            format_process_timeout(
                tool_name,
                exc.timeout,
                stdout=exc.stdout,
                stderr=exc.stderr,
            )
        ) from exc


class FontPath(str):
    def __new__(cls, path: str, face_index: int = 0):
        obj = super().__new__(cls, path)
        obj.face_index = face_index
        return obj


def _family_matches(requested: str, matched_families: str) -> bool:
    target = requested.strip().lower()
    return any(alias.strip().lower() == target for alias in matched_families.split(','))


def resolve_fonts(pages):
    fonts = {}
    for page in pages:
        for shape in [run for source in page['shapes']
                      for run in [source, *source.get('runs', [])]]:
            if 'kind' not in shape:
                shape = {**shape, 'kind': 'text'}
            if shape['kind'] != 'text':
                continue
            name = shape['font_family']
            key = name + (':bold' if shape['bold'] else '')
            if key in fonts:
                continue
            query = name + (':style=Bold' if shape['bold'] else '')
            parts = run([executable('fc-match'), '-f', '%{family}\n%{file}\n%{index}', query]).stdout.decode().split('\n', 2)
            if len(parts) < 2 or not _family_matches(name, parts[0]):
                raise NeedsTool(f'找不到字体 {name}。请安装字体或改用已安装的字体。')
            index = int(parts[2].strip()) if len(parts) == 3 and parts[2].strip().isdigit() else 0
            fonts[key] = FontPath(parts[1], index)
    return fonts


HOMEBREW_FONTCONFIG_CANDIDATES = (
    Path("/opt/homebrew/etc/fonts/fonts.conf"),
    Path("/usr/local/etc/fonts/fonts.conf"),
)


def _readable_file(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            stream.read(1)
        return True
    except OSError:
        return False


def discover_macos_fontconfig() -> Path:
    """Discover the active Fontconfig root on macOS.

    Uses fc-conflist when installed so an ambiguous or broken active Fontconfig
    configuration is never silently overridden. Falls back to standard Homebrew
    paths only when fc-conflist itself is unavailable.
    """
    try:
        conflist = executable("fc-conflist")
    except NeedsTool:
        for candidate in HOMEBREW_FONTCONFIG_CANDIDATES:
            if _readable_file(candidate):
                return candidate
        raise NeedsTool(
            "找不到本机 Fontconfig 配置。macOS 请运行 brew install fontconfig；"
            "若已安装，请把 FONTCONFIG_FILE 设为可读的 fonts.conf 后重试。"
        )
    try:
        listing = run([conflist]).stdout.decode()
    except (OSError, RendererError, UnicodeError) as exc:
        raise NeedsTool(
            "无法读取本机 Fontconfig（fc-conflist 执行失败）。"
            "macOS 请运行 brew install fontconfig 后重试；"
            "或把 FONTCONFIG_FILE 设为可读的 fonts.conf。"
        ) from exc
    configs = set()
    for line in listing.splitlines():
        match = re.match(r"^\+ (/.*/fonts\.conf): ", line)
        if match:
            configs.add(Path(match.group(1)))
    if len(configs) != 1:
        raise NeedsTool(
            "本机 Fontconfig 配置缺失，或同时有多份有效的 fonts.conf。"
            "请只保留一份有效配置，或把 FONTCONFIG_FILE 设为要使用的 fonts.conf。"
        )
    config = configs.pop()
    if not _readable_file(config):
        raise NeedsTool(
            "本机 Fontconfig 的 fonts.conf 无法读取。"
            "请检查该文件的权限，或把 FONTCONFIG_FILE 设为另一份可读的 fonts.conf。"
        )
    return config


def renderer_environment():
    """Use the host's full Fontconfig configuration in macOS render children.

    The macOS LibreOffice bundle can embed a different Fontconfig prefix from
    fc-match. Its default then silently substitutes fonts (or loses CJK glyphs).
    Discover the active host configuration, without changing global settings or
    replacing it with a partial font-directory configuration.
    """
    if sys.platform != "darwin" or any(
        os.environ.get(key) for key in ("FONTCONFIG_FILE", "FONTCONFIG_PATH")
    ):
        return None  # Inherit the caller's explicit configuration unchanged.
    config = discover_macos_fontconfig()
    return {**os.environ, "FONTCONFIG_FILE": str(config)}


def _pptx_slide_count(pptx_path):
    try:
        with zipfile.ZipFile(pptx_path) as archive:
            count = sum(
                1
                for name in archive.namelist()
                if re.fullmatch(r"ppt/slides/slide[0-9]+\.xml", name)
            )
            return max(1, count)
    except (OSError, zipfile.BadZipFile):
        return 1


def render_deck(pptx_path, output_dir, *, fonts, page_count=None):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    # resolve_fonts already verified these fonts using the host's Fontconfig.
    # Bridge the macOS bundle's different default prefix to that full config.
    # Linux and explicit caller configuration retain their existing behavior.
    environment = renderer_environment()
    pages = max(1, int(page_count)) if page_count is not None else _pptx_slide_count(pptx_path)
    timeout = max(120, 60 + 10 * pages)
    profile = (output_dir / "lo-profile").resolve().as_uri()
    run(
        [
            executable("soffice"),
            f"-env:UserInstallation={profile}",
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(output_dir),
            str(pptx_path),
        ],
        env=environment,
        timeout=timeout,
    )
    pdf = output_dir / (Path(pptx_path).stem + ".pdf")
    if not pdf.is_file():
        raise RuntimeError("renderer did not produce a PDF")
    run(
        [executable("pdftoppm"), "-r", "120", "-png", str(pdf), str(output_dir / "page")],
        env=environment,
        timeout=timeout,
    )
    return sorted(output_dir.glob("page-*.png"), key=lambda p: int(p.stem.split("-")[-1]))


def readback(pptx_path, pages, expected_pages, *, slide_indices=None):
    ns = DRAWING_NS
    stats = []
    from .compiler.native import notes_records, normalize_notes

    actual_notes = notes_records(pptx_path)
    if slide_indices is not None:
        actual_notes = [actual_notes[index - 1] for index in slide_indices if index <= len(actual_notes)]
    findings = check_notes_and_count(
        actual_notes,
        [(page["page_id"], page.get("speaker_notes", "")) for page in expected_pages],
        normalize_notes=normalize_notes,
        include_svg_inputs=len(pages),
    )
    normalize = normalize_text
    with zipfile.ZipFile(pptx_path) as z:
        presentation = ET.fromstring(z.read("ppt/presentation.xml"))
        slide_ids = presentation.findall("p:sldIdLst/p:sldId", ns)
        sld_sz = presentation.find("p:sldSz", ns)
        slide_cx = int(sld_sz.get("cx"))
        slide_cy = int(sld_sz.get("cy"))
        relationships = ET.fromstring(z.read("ppt/_rels/presentation.xml.rels"))
        targets = {
            r.get("Id"): r.get("Target")
            for r in relationships
            if r.get("TargetMode") != "External"
        }
        slide_paths = []
        for slide_id in slide_ids:
            target = targets.get(
                slide_id.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"),
                "",
            )
            slide_paths.append(
                posixpath.normpath(posixpath.join("ppt", target))
                if not target.startswith("/")
                else target.lstrip("/")
            )
        for index, (source, page) in enumerate(zip(pages, expected_pages), 1):
            slide_index = slide_indices[index - 1] if slide_indices is not None else index
            slide_path = slide_paths[slide_index - 1] if slide_index <= len(slide_paths) else ""
            if slide_path not in z.namelist():
                findings.append({"page_id": page["page_id"], "code": "missing_slide"})
                continue
            root = ET.fromstring(z.read(slide_path))
            texts = [e.text or "" for e in root.findall(".//a:t", ns)]
            tables = {s['table_id'] for s in source['shapes']
                      if s.get('native_table') and s.get('table_frame')}
            graphics = {graphic.find('p:nvGraphicFramePr/p:cNvPr', ns).get('name'): graphic
                        for graphic in root.findall('.//p:graphicFrame', ns)}
            for table_id in sorted(tables):
                graphic = graphics.get(table_id)
                members = [s for s in source['shapes'] if s.get('table_id') == table_id]
                frame = next(s for s in members if s.get('native_table'))
                xs = sorted({frame['x'], frame['x'] + frame['width'],
                             *(s['points'][0][0] for s in members if s['kind'] == 'line'
                               and s['points'][0][0] == s['points'][1][0])})
                ys = sorted({frame['y'], frame['y'] + frame['height'],
                             *(s['points'][0][1] for s in members if s['kind'] == 'line'
                               and s['points'][0][1] == s['points'][1][1])})
                cells = {}
                svg_findings = {}
                visibility_findings = {}
                native_rows = graphic.findall('.//a:tbl/a:tr', ns) if graphic is not None else []
                for r, row in enumerate(native_rows):
                    for c, cell in enumerate(row.findall('a:tc', ns)):
                        expected = sorted((s for s in members if s['kind'] == 'text'
                                           and r + 1 < len(ys) and c + 1 < len(xs)
                                           and xs[c] <= s['x'] < xs[c + 1] and ys[r] <= s['y'] < ys[r + 1]),
                                          key=lambda s: (s['y'], s['x']))
                        actual = ''.join(t.text or '' for t in cell.findall('.//a:t', ns))
                        cells[r, c] = {'text': actual, 'members': expected}
                        from .readback_text import _run_state
                        states = {_run_state(run.find('a:rPr', ns)) for run in cell.findall('.//a:r', ns)
                                  if normalize(''.join(t.text or '' for t in run.findall('a:t', ns)))}
                        if states - {'visible'}:
                            code = 'unreadable_text' if 'unreadable' in states else 'unverifiable_text_mapping'
                            visibility_findings[r, c] = {'page_id': page['page_id'], 'code': code,
                                             'table_id': table_id, 'element': table_id, 'row': r, 'column': c,
                                             'detail': 'table cell text has no provable readable native fill or size'}
                        if normalize(actual) != normalize(''.join(s['text'] for s in expected)):
                            svg_findings[r, c] = {'page_id': page['page_id'], 'code': 'svg_ppt_text_mismatch',
                                                  'element': table_id, 'row': r, 'column': c}
                from .readback_relations import check_native_table_content
                content_findings = check_native_table_content(page, table_id, cells)
                for finding in content_findings:
                    svg_findings.pop((finding['row'], finding['column']), None)
                    # Establish the required text's cell before judging its readability.
                    visibility_findings.pop((finding['row'], finding['column']), None)
                findings.extend(content_findings)
                findings.extend(svg_findings.values())
                findings.extend(visibility_findings.values())
            # Legacy geometry checks apply to drawn grids, not native cells.
            # Read native table text above without manufacturing shape XML.
            checked_source = {**source, 'shapes': [s for s in source['shapes'] if s.get('table_id') not in tables]}
            checked_page = deepcopy(page)
            # Native cells have their own reader, but table titles remain normal text.
            checked_page['customer_visible']['body_blocks'] = [
                {**b, 'columns': [], 'rows': []} if b.get('id') in tables else b
                for b in page['customer_visible'].get('body_blocks', [])]
            svg_texts = [s['text'] for s in checked_source['shapes'] if s['kind'] == 'text']
            native_texts = [''.join(t.text or '' for t in sp.findall('.//a:t', ns))
                            for sp in root.findall('.//p:sp', ns) if sp.findall('.//a:t', ns)]
            if native_texts != svg_texts:
                findings.append({'page_id':page['page_id'],'code':'svg_ppt_text_mismatch'})
            for atom in missing_visible_atoms(
                slide_text_objects(root, merge_same_atom=True),
                visible_atoms(checked_page),
                allow_split_spans=True,
            ):
                findings.append(
                    {
                        "page_id": page["page_id"],
                        "code": "missing_visible_atom",
                        "atom_id": atom["atom_id"],
                        "text": atom["text"],
                    }
                )
            from .readback_text import _check_required_text

            findings.extend(_check_required_text(root, checked_source, checked_page))
            from .readback_relations import check_native_relations

            findings.extend(check_native_relations(root, checked_source, checked_page))
            # AC-K10: a shape or native table leaving the slide bounds.
            findings.extend(check_shapes_outside_slide(root, page["page_id"], slide_cx, slide_cy))
            # AC-K08: verify declared node/edge relations against the actual
            # slide geometry, located via data-node-ref/data-edge-ref bindings.
            visual=page.get('visual_spec') or {}
            nodes=visual.get('nodes') or []
            edges=visual.get('edges') or []
            ppt_by_name={}
            for sp in root.findall('.//p:sp',ns):
                name_node=sp.find('p:nvSpPr/p:cNvPr',ns)
                if name_node is not None:ppt_by_name[name_node.get('name')]=sp
            def shape_name(s):return s.get('atom_id') or s['id']
            def sp_center(sp):
                off=sp.find('p:spPr/a:xfrm/a:off',ns);ext=sp.find('p:spPr/a:xfrm/a:ext',ns)
                if off is None or ext is None:return None
                return (int(off.get('x'))+int(ext.get('cx'))/2,int(off.get('y'))+int(ext.get('cy'))/2)
            def edge_endpoints(sp):
                path=sp.find('p:spPr/a:custGeom/a:pathLst/a:path',ns)
                if path is None:return None
                off=sp.find('p:spPr/a:xfrm/a:off',ns)
                if off is None:return None
                ox,oy=int(off.get('x')),int(off.get('y'))
                pts=[]
                for child in path:
                    op=child.tag.rsplit('}',1)[-1]
                    if op=='close':continue
                    pt=child.find('a:pt',ns)
                    if pt is None:return None
                    pts.append((ox+int(pt.get('x')),oy+int(pt.get('y'))))
                if len(pts)<2:return None
                return pts[0],pts[-1]
            node_centers={}
            for node in nodes:
                node_id=node.get('node_id')
                refs=[s for s in source['shapes'] if s.get('node_ref')==node_id]
                center=None
                for candidate in refs:
                    sp=ppt_by_name.get(shape_name(candidate))
                    if sp is not None:
                        center=sp_center(sp);break
                if center is None:
                    findings.append({'page_id':page['page_id'],'code':'missing_node','node_id':node_id})
                else:
                    node_centers[node_id]=center
            for edge in edges:
                edge_id=edge.get('edge_id')
                refs=[s for s in source['shapes'] if s.get('edge_ref')==edge_id]
                sp=next((ppt_by_name.get(shape_name(s)) for s in refs if shape_name(s) in ppt_by_name),None)
                if sp is None:
                    findings.append({'page_id':page['page_id'],'code':'missing_edge','edge_id':edge_id})
                    continue
                if edge.get('direction') in ('both','undirected'):continue
                endpoints=edge_endpoints(sp)
                if endpoints is None:
                    findings.append({'page_id':page['page_id'],'code':'unverifiable_edge_geometry',
                                     'edge_id':edge_id,'from':edge.get('from'),'to':edge.get('to')})
                    continue
                start,end=endpoints
                from_center=node_centers.get(edge.get('from'));to_center=node_centers.get(edge.get('to'))
                if start is None or from_center is None or to_center is None:continue
                # Native arrow decorations are visible semantics independent
                # of path point order. headEnd is the start decoration;
                # moving a triangle there reverses an otherwise unchanged line.
                head = sp.find('p:spPr/a:ln/a:headEnd', ns)
                tail = sp.find('p:spPr/a:ln/a:tailEnd', ns)
                head_arrow = head is not None and head.get('type', 'none') != 'none'
                if head_arrow:
                    findings.append({'page_id': page['page_id'], 'code': 'reversed_arrow',
                                     'edge_id': edge_id, 'from': edge.get('from'), 'to': edge.get('to'),
                                     'element': sp.find('p:nvSpPr/p:cNvPr', ns).get('name'),
                                     'detail': 'native start decoration points against the declared forward relationship',
                                     'native_arrow_endings': {'head': head.get('type'),
                                                              'tail': tail.get('type') if tail is not None else None}})
                    continue
                # P1-05: dual-endpoint verification with a declared tolerance.
                # Reversal is judged on the START point; reachability on both
                # ends (a short stub near A that never arrives at B fails).
                ENDPOINT_TOLERANCE_PX = 8.0  # connection slop vs node bbox centres
                tol2 = (ENDPOINT_TOLERANCE_PX * 9525) ** 2
                d_start_from = (start[0]-from_center[0])**2 + (start[1]-from_center[1])**2
                d_start_to = (start[0]-to_center[0])**2 + (start[1]-to_center[1])**2
                d_end_to = (end[0]-to_center[0])**2 + (end[1]-to_center[1])**2
                d_end_from = (end[0]-from_center[0])**2 + (end[1]-from_center[1])**2
                element = sp.find('p:nvSpPr/p:cNvPr', ns).get('name')
                if d_start_to < d_start_from:
                    findings.append({'page_id': page['page_id'], 'code': 'reversed_arrow',
                                     'edge_id': edge_id, 'from': edge.get('from'), 'to': edge.get('to'),
                                     'element': element})
                elif d_start_from > tol2 or d_end_to > tol2:
                    findings.append({'page_id': page['page_id'], 'code': 'edge_not_connected',
                                     'edge_id': edge_id, 'from': edge.get('from'), 'to': edge.get('to'),
                                     'element': element,
                                     'detail': f'endpoints miss their nodes: '
                                               f'd(start,from)={d_start_from**0.5/9525:.1f}px, '
                                               f'd(end,to)={d_end_to**0.5/9525:.1f}px '
                                               f'(tolerance {ENDPOINT_TOLERANCE_PX}px)'})
            stats.append({'page_id':page['page_id'],'text_runs':len(texts),'native_shapes':len(root.findall('.//p:sp',ns))})
    return {'status':'fail' if findings else 'pass','findings':findings,'pages':stats,
            'notes': actual_notes, 'notes_newlines': 'LF',
            'visual_review':'not_evaluated','desktop_editing':'not_evaluated'}
