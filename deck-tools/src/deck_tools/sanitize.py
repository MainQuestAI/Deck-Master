"""Clean public export copies; immutable originals and visible slide text stay intact."""

from __future__ import annotations
import base64
import io
import re
import struct
import zipfile
import zlib
from lxml import etree as ET
from urllib.parse import urlparse, parse_qs
from pathlib import Path
from .zip_safety import BoundedZipFile

class OperationError(ValueError):
    pass

PRIVATE = re.compile(
    r"(?:file:/|/(?:Users|home|workspace|codex|root|mnt|opt|etc|var|private/tmp|tmp)/|(?<![A-Za-z])[A-Za-z]:/|[A-Za-z]:\\|(?<!\\)\\\\[A-Za-z0-9_.-]+\\[^\s<>\"'/\\]+|\bBearer\s+[A-Za-z0-9_.-]{8,}|\bsk-[A-Za-z0-9_-]{16,})", re.I
)
HTTP_URL = re.compile(r'https?://[^\s<>"\']+', re.I)
# Directory prefixes such as /home/products, and a query such as ?src=/Users/x,
# are ordinary site paths. file:/ covers one or more slashes. A Windows drive
# uses either slash, and UNC paths start with \\server\share. The forward-slash
# letter must not continue a word, so the :// of an http(s) scheme is not a drive.
LOCAL_URL_EMBED = re.compile(r"^(?:file:/|[A-Za-z]:[/\\]|\\\\)", re.I)


def reject(where, reason):
    raise OperationError(f"{where}：{reason}")


def text_safe(value, where):
    if not value:
        return
    urls = [match.span() for match in HTTP_URL.finditer(value)]
    for match in PRIVATE.finditer(value):
        token = match.group()
        credential = token.lower().startswith(("bearer", "sk-"))
        inside_http = any(start <= match.start() and match.end() <= end for start, end in urls)
        if not credential and not LOCAL_URL_EMBED.match(token) and inside_http:
            continue
        rule = "凭据样式" if credential else "本机路径"
        reject(where, f"命中{rule}规则；请修改该字段后重试")


def link_safe(value, where):
    text_safe(value, where)
    parsed = urlparse(value)
    if parsed.scheme and parsed.scheme not in ("https", "http", "mailto"):
        reject(where, "命中不允许的链接协议规则；请修改链接后重试")
    if (
        parsed.username
        or parsed.password
        or {key.lower() for key in parse_qs(parsed.query)} & {"token", "access_token", "api_key", "signature", "authorization"}
    ):
        reject(where, "链接含认证信息；请移除认证信息后重试")


def _copy_text(value, where, *, links):
    """Slide body and speaker notes reuse the external-link authentication rule."""
    text_safe(value, where)
    if links and value:
        for url in HTTP_URL.findall(value):
            link_safe(url, where + "/link")


def _slide_or_notes_part(name):
    return re.fullmatch(r"ppt/slides/slide[0-9]+\.xml", name) is not None or re.fullmatch(
        r"ppt/notesSlides/notesSlide[0-9]+\.xml", name
    ) is not None


def _run_text(node):
    parts = []
    for child in node.iter():
        if child.tag.rsplit("}", 1)[-1] == "t" and child.text:
            parts.append(child.text)
    return "".join(parts)


def _paragraph_run_segments(paragraph):
    """Join styled runs so one URL reaches the existing link check.

    A hard line break ends the segment. The break is not a character of the
    URL, and joining across it would check a token the paragraph does not
    contain. The next paragraph stays a separate boundary.
    """
    segments = []
    chunks = []

    def flush():
        if chunks:
            segments.append("".join(chunks))
            chunks.clear()

    for child in paragraph:
        kind = child.tag.rsplit("}", 1)[-1]
        if kind == "br":
            flush()
        elif kind in ("r", "fld"):
            text = _run_text(child)
            if text:
                chunks.append(text)
    flush()
    return segments


def _reject_urls_split_across_runs(root, where):
    """Check each visible slide paragraph segment as one string.

    A styled run can hold only part of a URL (for example a bold /home/products
    after a plain https://example.com). Checking runs one by one would see a
    bare local path, so the joined segment is the unit for both the local-path
    rule and the link rule. Returns the text nodes this check already covered.
    """
    drawing_paragraph = "{http://schemas.openxmlformats.org/drawingml/2006/main}p"
    covered = set()
    for paragraph in root.iter(drawing_paragraph):
        field = where + "/" + root.getroottree().getpath(paragraph)
        for child in paragraph:
            if child.tag.rsplit("}", 1)[-1] in ("r", "fld"):
                covered.update(
                    node for node in child.iter() if node.tag.rsplit("}", 1)[-1] == "t"
                )
        for segment in _paragraph_run_segments(paragraph):
            text_safe(segment, field + "/text")
            for url in HTTP_URL.findall(segment):
                link_safe(url, field + "/text/link")
    return covered


def public_projection_safe(value, where):
    """Scan every string in a public projection, including identity metadata."""
    if isinstance(value, str):
        text_safe(value, where)
        for url in HTTP_URL.findall(value):
            link_safe(url, where + '/link')
    elif isinstance(value, dict):
        for key, child in value.items():
            text_safe(str(key), where + '/key')
            public_projection_safe(child, where + '/' + str(key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            public_projection_safe(child, where + '/' + str(index))


def png(data, where):
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        reject(where, "invalid PNG payload")
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as original:
            if original.getexif().get(274, 1) != 1:
                reject(where, "PNG 含未转正的 EXIF 方向标记，无法直接导出；请重新导入素材以自动转正")
    except OperationError:
        raise
    except Exception:
        reject(where, "invalid PNG metadata")
    # Preserve compressed pixels/palette/color interpretation, discard metadata chunks.
    keep = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"cHRM", b"gAMA", b"sBIT", b"sRGB", b"pHYs"}
    out = bytearray(data[:8])
    cursor = 8
    ended = False
    while cursor < len(data):
        if cursor + 12 > len(data):
            reject(where, "truncated PNG chunk")
        size = struct.unpack(">I", data[cursor : cursor + 4])[0]
        kind = data[cursor + 4 : cursor + 8]
        end = cursor + 12 + size
        if end > len(data):
            reject(where, "truncated PNG chunk")
        if kind in (b"acTL", b"fcTL", b"fdAT"):
            reject(where, "animated PNG export needs explicit handling")
        if kind == b"iCCP":
            payload = data[cursor + 8 : end - 4]
            try:
                label, compressed = payload.split(b"\0", 1)
                if not compressed or compressed[0] != 0:
                    reject(where, "invalid PNG color profile")
                decoder = zlib.decompressobj()
                profile = decoder.decompress(compressed[1:], 4_000_001)
                if not decoder.eof or len(profile) > 4_000_000:
                    reject(where, "invalid or oversized PNG color profile")
                text_safe((label + b" " + profile).decode("latin1"), where + "/color-profile")
            except (ValueError, zlib.error):
                reject(where, "invalid PNG color profile")
            out.extend(data[cursor:end])
        elif kind in keep:
            out.extend(data[cursor:end])
        elif kind[:1].isupper():
            reject(where, "unknown required PNG chunk")
        cursor = end
        if kind == b"IEND":
            ended = True
            break
    if not ended:
        reject(where, "missing PNG end marker")
    from PIL import Image

    try:
        with Image.open(io.BytesIO(out)) as image:
            image.verify()
    except Exception:
        reject(where, "PNG pixel stream cannot be verified")
    return bytes(out)


def jpeg(data, where):
    if not data.startswith(b"\xff\xd8"):
        reject(where, "invalid JPEG payload")
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as original:
            if original.getexif().get(274, 1) != 1:
                reject(where, "JPEG 含未转正的 EXIF 方向标记，无法直接导出；请重新导入素材以自动转正")
    except OperationError:
        raise
    except Exception:
        reject(where, "invalid JPEG metadata")
    out = bytearray(data[:2])
    cursor = 2
    ended = False
    while cursor < len(data):
        if data[cursor] != 255 or cursor + 1 >= len(data):
            reject(where, "invalid JPEG marker")
        start = cursor
        while cursor + 1 < len(data) and data[cursor + 1] == 255:
            cursor += 1
        marker = data[cursor + 1]
        if marker == 0xD9:
            out.extend(b"\xff\xd9")
            ended = True
            break
        if cursor + 4 > len(data):
            reject(where, "truncated JPEG segment")
        size = int.from_bytes(data[cursor + 2 : cursor + 4], "big")
        end = cursor + 2 + size
        if size < 2 or end > len(data):
            reject(where, "invalid JPEG segment length")
        payload = data[cursor + 4 : end]
        color = (marker == 0xE2 and payload.startswith(b"ICC_PROFILE\0")) or (marker == 0xEE and payload.startswith(b"Adobe"))
        if color:
            text_safe(payload.decode("latin1"), where + "/color-profile")
        if color or not (0xE0 <= marker <= 0xEF or marker == 0xFE):
            out.extend(data[start:end])
        cursor = end
        if marker == 0xDA:
            # Keep entropy-coded samples byte-for-byte, including byte stuffing
            # and restart markers. Metadata after a scan is still filtered.
            scan = cursor
            while cursor < len(data):
                if data[cursor] != 255:
                    cursor += 1
                    continue
                if cursor + 1 >= len(data):
                    reject(where, "truncated JPEG scan")
                following = data[cursor + 1]
                if following == 0 or 0xD0 <= following <= 0xD7:
                    cursor += 2
                    continue
                break
            out.extend(data[scan:cursor])
    if not ended:
        reject(where, "missing JPEG end marker")
    try:
        with Image.open(io.BytesIO(out)) as image:
            image.load()
    except Exception:
        reject(where, "JPEG pixel stream cannot be verified")
    return bytes(out)


SVG_TAGS = {
    "svg",
    "style",
    "g",
    "defs",
    "path",
    "rect",
    "circle",
    "ellipse",
    "line",
    "polyline",
    "polygon",
    "text",
    "tspan",
    "textPath",
    "use",
    "image",
    "a",
    "title",
    "linearGradient",
    "radialGradient",
    "stop",
    "clipPath",
    "mask",
    "pattern",
    "marker",
    "filter",
    "feGaussianBlur",
    "feOffset",
    "feBlend",
    "feColorMatrix",
    "feComposite",
    "feFlood",
    "feMerge",
    "feMergeNode",
}
SVG_ATTRS = set(
    "id class x y x1 x2 y1 y2 dx dy width height viewBox preserveAspectRatio d points cx cy r rx ry fill fill-opacity fill-rule stroke stroke-width stroke-opacity stroke-linecap stroke-linejoin stroke-dasharray stroke-dashoffset opacity transform font-family font-size font-weight font-style text-anchor dominant-baseline alignment-baseline letter-spacing word-spacing textLength lengthAdjust clip-path clip-rule mask filter offset stop-color stop-opacity gradientUnits gradientTransform spreadMethod fx fy patternUnits patternContentUnits patternTransform marker-start marker-mid marker-end markerWidth markerHeight refX refY orient style href startOffset method spacing version xmlns color visibility display vector-effect shape-rendering text-rendering stdDeviation in in2 result mode values type operator k1 k2 k3 k4 flood-color flood-opacity".split()
)


def xml(data, where):
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        reject(where, "XML declarations/entities are not allowed in public exports")
    try:
        root = ET.fromstring(data, parser=ET.XMLParser(resolve_entities=False, no_network=True, remove_comments=True, remove_pis=True))
        if root.getroottree().docinfo.doctype:
            reject(where, "XML declarations/entities are not allowed")
        return root
    except ET.ParseError:
        reject(where, "invalid XML payload")


def _css(value, where):
    # Keep ordinary local paint/styles. Escaped/remote CSS needs explicit review.
    if "\\" in value or re.search(r"@import|@font-face|expression\s*\(", value, re.I):
        reject(where, "unsupported external or active SVG style")
    for item in re.findall(r"url\s*\(([^)]*)\)", value, re.I):
        if not item.strip().strip("\"'").startswith("#"):
            reject(where, "external SVG style resource")
    text_safe(value, where)


def svg(data, where, depth=0):
    if depth > 4:
        reject(where, "nested embedded image limit exceeded")
    root = xml(data, where)
    icon_license = any(n.get('data-icon-license') == 'lucide-1.49.0' for n in root.iter())
    for parent in list(root.iter()):
        for child in list(parent):
            if child.tag.rsplit("}", 1)[-1] in ("metadata", "desc"):
                parent.remove(child)
    for parent in list(root.iter()):
        for child in list(parent):
            tag = child.tag.rsplit("}", 1)[-1]
            if tag in ("metadata", "desc"):
                parent.remove(child)
            elif tag not in SVG_TAGS:
                reject(where + "/" + tag, "unsupported or active SVG element")
        if parent.tag.rsplit("}", 1)[-1] == "style":
            _css(parent.text or "", where + "/style")
        for key, value in list(parent.attrib.items()):
            name = key.rsplit("}", 1)[-1]
            if name.lower().startswith("on"):
                reject(where + "/" + name, "active SVG attribute")
            if name not in SVG_ATTRS:
                del parent.attrib[key]
                continue
            if name == "href":
                if value.startswith("data:image/png;base64,"):
                    try:
                        raw = base64.b64decode(value.split(",", 1)[1], validate=True)
                    except ValueError:
                        reject(where, "invalid embedded PNG")
                    parent.attrib[key] = "data:image/png;base64," + base64.b64encode(png(raw, where + "/image")).decode()
                elif parent.tag.rsplit("}", 1)[-1] == "a":
                    link_safe(value, where + "/link")
                elif not value.startswith("#"):
                    reject(where + "/href", "external SVG assets are not self-contained")
            elif name == "style":
                _css(value, where + "/style")
            elif re.search(r"url\s*\(", value, re.I):
                resources = re.findall(r"url\s*\(([^)]*)\)", value, re.I)
                if not resources or any(not item.strip().strip("\"'").startswith("#") for item in resources):
                    reject(where + "/" + name, "external SVG style resource")
                text_safe(value, where + "/" + name)
            else:
                text_safe(value, where + "/" + name)
        text_safe(parent.text, where + "/text")
        text_safe(parent.tail, where + "/text")
    if root.tag.rsplit("}", 1)[-1] != "svg":
        reject(where, "expected SVG root")
    if icon_license:
        CATALOG = Path(__file__).parent / 'resources/icons/lucide'
        root.append(ET.Comment('\nLucide 1.49.0\n' + (CATALOG/'LICENSE.txt').read_text().replace('---','—').replace('--','—')))
    cleaned = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    text_safe(cleaned.decode("utf-8"), where + "/xml")
    return cleaned


def pptx(data, where, *, notes=None, include_notes=True, findings=None):
    """Build a public copy from trusted, already-compiled Page notes only.

    The default remains a pure reading copy. Original notes parts are always
    discarded; allowed body text is reconstructed, not copied with metadata.
    """
    from .compiler.native import attach_notes, notes_records, normalize_notes
    if notes is not None:
        actual = notes_records(data)
        if len(actual) != len(notes):
            reject(where, 'actual PPTX notes page count differs from selected Pages')
        for row, record in zip(actual, notes, strict=True):
            text = normalize_notes(record['notes'])
            if include_notes:
                for paragraph, body in enumerate(text.split('\n'), 1):
                    location = f"{where}/第 {row['slide']} 页/讲稿第 {paragraph} 段（notes.body）"
                    text_safe(body, location)
                    for url in re.findall(r'https?://[^\s<>]+', body, re.I):
                        link_safe(url, location + '/link')
            if row['notes'] != text or row['page_id'] != record['page_id']:
                reject(where, 'actual PPTX notes differ from selected Page text or stable identity')
    clean, found = _clean_pptx(data, where)
    if notes is not None:
        projected = [{**record, 'notes': record['notes'] if include_notes else ''} for record in notes]
        rebuilt = attach_notes(clean, projected)
        # Repair again if the notes rewrite reintroduces a collision. The
        # finding is for the original input, which the first pass already saw.
        clean, _again = _clean_pptx(rebuilt, where, keep_notes=True, page_ids=[r['page_id'] for r in notes])
        actual = notes_records(clean)
        if len(actual) != len(notes) or any(
                row['page_id'] != record['page_id'] or row['notes'] != normalize_notes(record['notes'])
                for row, record in zip(actual, projected, strict=True)):
            reject(where, 'final public PPTX failed full notes readback')
    if findings is not None:
        findings.extend(found)
    return clean


def _slide_locations(source, where):
    """Use presentation order, which need not match slide part filenames."""
    import posixpath

    ns = {'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
          'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
    presentation = xml(source.read('ppt/presentation.xml'), where + '/ppt/presentation.xml')
    relationships = xml(source.read('ppt/_rels/presentation.xml.rels'), where + '/presentation.xml.rels')
    targets = {item.get('Id'): item.get('Target') for item in relationships
               if item.get('TargetMode') != 'External'}
    locations = {}
    for index, slide in enumerate(presentation.findall('p:sldIdLst/p:sldId', ns), 1):
        target = targets.get(slide.get('{' + ns['r'] + '}id'))
        if target:
            part = posixpath.normpath(posixpath.join('ppt', target)).lstrip('/')
            locations[part] = f'{where}/第 {index} 页'
    return locations


def _local_name(element):
    return element.tag.rsplit("}", 1)[-1]


def _unsigned_id(value):
    """Integer value of a cNvPr id. Non-numeric tokens are not DrawingML ids."""
    if value and re.fullmatch(r"[0-9]+", value):
        return int(value)
    return None


# Attributes that cite a cNvPr/@id inside one slide part.
# OOXML (ECMA-376 / ISO/IEC 29500) and this repo were both checked.
# Updated here:
#   a:stCxn/@id, a:endCxn/@id — CT_Connection, the other shape's cNvPr id
#   p:spTgt/@spid, p:inkTgt/@spid — CT_TLShapeTargetElement
#   p:subSp/@spid — CT_TLSubShapeId, a grouped shape inside that target
#   p:bldP/@spid, p:bldDgm/@spid, p:bldGraphic/@spid, p:bldOleChart/@spid
# Left unchanged (not a cNvPr id, or not in this part):
#   cNvPr/@id itself; a:stCxn/@idx and a:endCxn/@idx (connection-site index)
#   r:id, r:embed, r:link; a:hlinkClick; a:blip
#   a:cxn in a:cxnLst (geometry site, no shape id)
#   a16:creationId; p14:modId
#   p:sndTgt; p:oleChartEl/@type; p:graphicEl chart/dgm build steps
#   p:sldId/@id (presentation.xml, not a shape)
#   v:shape/@id (VML)
#   cNvPr in notes, layouts, masters, charts, diagrams, and comments
#     (other parts; comments are dropped before this walk)
_SHAPE_ID_REFERENCES = {
    "stCxn": "id",
    "endCxn": "id",
    "spTgt": "spid",
    "inkTgt": "spid",
    "subSp": "spid",
    "bldP": "spid",
    "bldDgm": "spid",
    "bldGraphic": "spid",
    "bldOleChart": "spid",
}


def _element_id(element):
    """Return the cNvPr id attribute key and its written value."""
    key = _named_attribute(element, "id")
    if key is None:
        return None, None
    return key, element.get(key)


def _named_attribute(element, local_name):
    """Unqualified OOXML attribute, or the same local name in a namespace."""
    if local_name in element.attrib:
        return local_name
    suffix = "}" + local_name
    for key in element.attrib:
        if key.endswith(suffix):
            return key
    return None


def _repair_duplicate_cnvpr_ids(root, part):
    """Make cNvPr ids unique inside one slide part.

    The first occurrence of an id is kept. A later collision gets a new id
    above every id already used by a cNvPr or by a shape reference, so the
    new id cannot capture a connector or animation that still names another
    shape. References follow an old id only when that written id is no longer
    on any cNvPr. An exact duplicate stays on the shape that kept the id;
    retargeting it would point the connector at the other shape, or at the
    connector itself when its own id was the one that changed.
    """
    nodes = [element for element in root.iter() if _local_name(element) == "cNvPr"]
    occupied = set()
    for element in nodes:
        _id_attr, value = _element_id(element)
        number = _unsigned_id(value)
        if number is not None:
            occupied.add(number)
    for element in root.iter():
        attr_name = _SHAPE_ID_REFERENCES.get(_local_name(element))
        if not attr_name:
            continue
        key = _named_attribute(element, attr_name)
        if key is None:
            continue
        number = _unsigned_id(element.get(key))
        if number is not None:
            occupied.add(number)
    used_numbers = set(occupied)
    next_id = max(used_numbers, default=0) + 1
    seen = set()
    retained = set()
    collided = []
    remap = {}
    for element in nodes:
        id_key, old = _element_id(element)
        number = _unsigned_id(old)
        identity = ("n", number) if number is not None else ("t", old)
        if identity not in seen:
            seen.add(identity)
            if old is not None:
                retained.add(old)
            continue
        collided.append(old if old is not None else "")
        while next_id in used_numbers:
            next_id += 1
        new = str(next_id)
        element.set(id_key or "id", new)
        # Earlier sanitizer versions stored their fallback in both attributes.
        # Only that exact pair is identifiable as a generated name.
        fallback = "形状-" + (old or "")
        if element.get("name") == fallback and element.get("title") == fallback:
            element.set("name", "形状-" + new)
            element.set("title", "形状-" + new)
        used_numbers.add(next_id)
        seen.add(("n", next_id))
        next_id += 1
        if old is not None and old not in retained and old not in remap:
            remap[old] = new
    if remap:
        for element in root.iter():
            attr_name = _SHAPE_ID_REFERENCES.get(_local_name(element))
            if not attr_name:
                continue
            key = _named_attribute(element, attr_name)
            if key is None:
                continue
            updated = remap.get(element.get(key))
            if updated is not None:
                element.set(key, updated)
    if not collided:
        return []
    distinct = list(dict.fromkeys(collided))
    labels = [value if value else "空编号" for value in distinct]
    return [{
        "level": "hint",
        "code": "duplicate_cnvpr_id",
        "part": part,
        "ids": distinct,
        "detail": f"这一页的形状编号 {'、'.join(labels)} 重复，已改成页内唯一编号。",
    }]


def attach_hint_findings(report, hints):
    """Record repaired duplicate shape ids without changing pass/fail.

    Readback already decided status from its own findings. These hints
    describe ids that were repaired, so they must not flip that status or
    join the failing findings list.
    """
    if not hints or not isinstance(report, dict):
        return report
    report.setdefault("warnings", []).extend(hints)
    return report


def _clean_pptx(data, where, *, keep_notes=False, page_ids=None):
    import posixpath

    try:
        source = BoundedZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        reject(where, "invalid PPTX archive")
    names = source.namelist()
    icon_license = 'docProps/core.xml' in names and b'Lucide 1.49.0 icon license:' in source.read('docProps/core.xml')
    if len(set(names)) != len(names) or any(n.startswith("/") or ".." in n.split("/") for n in names):
        reject(where, "unsafe PPTX part names")
    if "[Content_Types].xml" not in names or "ppt/presentation.xml" not in names:
        reject(where, "PPTX presentation parts missing")
    if any(n.startswith("ppt/embeddings/") or "vbaProject" in n for n in names):
        reject(where, "embedded files or macros require separate review")
    hints = []
    removed = {
        n
        for n in names
        if n.startswith(
            (
                "docProps/",
                "ppt/comments/",
                "ppt/commentAuthors",
                "customXml/",
                "ppt/persons/",
                "ppt/printerSettings/",
            )
        )
    }
    if not keep_notes:
        removed.update(n for n in names if n.startswith(('ppt/notesSlides/', 'ppt/notesMasters/')))
    if icon_license: removed.discard('docProps/core.xml')
    output = io.BytesIO()
    with source, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        locations = _slide_locations(source, where)
        for name in names:
            if name in removed or name.endswith("/"):
                continue
            raw = source.read(name)
            if icon_license and name == 'docProps/core.xml':
                CATALOG = Path(__file__).parent / 'resources/icons/lucide'
                root = ET.Element('{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}coreProperties')
                ET.SubElement(root, '{http://purl.org/dc/elements/1.1/}description').text = 'Lucide 1.49.0 icon license:\n' + (CATALOG/'LICENSE.txt').read_text()
                raw = ET.tostring(root, encoding='utf-8', xml_declaration=True)
            if name.endswith((".xml", ".rels")):
                root = xml(raw, where + "/" + name)
                copy_links = _slide_or_notes_part(name)
                # Notes already join each paragraph before link_safe. Slide body
                # text is stored per run, so a styled URL is checked only after
                # those runs are joined.
                covered = set()
                if re.fullmatch(r"ppt/slides/slide[0-9]+\.xml", name):
                    covered = _reject_urls_split_across_runs(root, locations.get(name, where + "/" + name))
                    # Before the name rewrite. 形状-N is the id, so a repeated
                    # id would also repeat the name.
                    hints.extend(_repair_duplicate_cnvpr_ids(root, name))
                for parent in root.iter():
                    location = locations.get(name, where + '/' + name)
                    field = location + '/' + root.getroottree().getpath(parent)
                    local = parent.tag.rsplit("}", 1)[-1]
                    if local == "cNvPr":
                        # Non-visible shape labels and accessibility descriptions
                        # can contain generation prompts. Slide parts were given
                        # unique ids above, so their 形状-N fallback no longer collides.
                        readable_name = parent.get("title", "")
                        text_safe(readable_name, f"{location}/形状 {parent.get('id', '')}/cNvPr.title")
                        for key in ("name", "descr", "title"):
                            parent.attrib.pop(key, None)
                        parent.set("name", readable_name or "形状-" + parent.get("id", ""))
                        # Keep the scrubbed role through a later export pass.
                        parent.set("title", parent.get("name"))
                    if local == "cSld":
                        stable_name = parent.get('name') or None
                        parent.attrib.pop("name", None)
                        if keep_notes and re.fullmatch(r'ppt/slides/slide[0-9]+\.xml', name):
                            if stable_name not in page_ids:
                                reject(where, 'rebuilt notes lost stable Page identity')
                            if stable_name is not None:
                                parent.set('name', stable_name)
                        elif re.fullmatch(r'ppt/slideLayouts/slideLayout[0-9]+\.xml', name):
                            parent.set('name', '版式' + Path(name).stem.removeprefix('slideLayout'))
                    for child in list(parent):
                        local = child.tag.rsplit("}", 1)[-1]
                        if local == "Override" and child.get("PartName", "").lstrip("/") in removed:
                            parent.remove(child)
                        elif local == "Relationship":
                            uri = child.get("Target", "")
                            if child.get("TargetMode") == "External":
                                link_safe(uri, field + '/Target')
                            else:
                                base = posixpath.dirname(posixpath.dirname(name)) if "/_rels/" in name else ""
                                resolved = posixpath.normpath(posixpath.join(base, uri)).lstrip("/")
                                if resolved in removed:
                                    parent.remove(child)
                        elif not keep_notes and local in ("notesMasterIdLst", "notesMasterId"):
                            parent.remove(child)
                    if parent not in covered:
                        _copy_text(parent.text, field + '/text', links=copy_links)
                    _copy_text(parent.tail, field + '/tail', links=copy_links)
                    for key, value in parent.attrib.items():
                        text_safe(value, field + '/@' + key)
                raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                if covered:
                    # Whole-part scan without the run texts already checked as
                    # joined paragraph segments.
                    scan = ET.fromstring(raw)
                    originals = list(root.iter())
                    for node, twin in zip(originals, scan.iter()):
                        if node in covered:
                            twin.text = None
                    text_safe(ET.tostring(scan, encoding="utf-8").decode("utf-8"), where + "/" + name)
                else:
                    text_safe(raw.decode("utf-8"), where + "/" + name)
            elif name.lower().endswith(".png"):
                raw = png(raw, where + "/" + name)
            elif name.lower().endswith((".jpg", ".jpeg")):
                raw = jpeg(raw, where + "/" + name)
            elif name.lower().endswith(".svg"):
                raw = svg(raw, where + "/" + name)
            else:
                reject(where + "/" + name, "unsupported non-XML PPTX part requires explicit review")
            part = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            part.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(part, raw)
    return output.getvalue(), hints


def sanitize_template(data, where):
    """Strip all slides, notes, comments, author metadata, and private paths from a template PPTX.

    Retains only slide masters, slide layouts, theme colors/fonts, and media
    referenced by those masters/layouts so generated decks inherit corporate styling
    without leaking source presentation content.
    """
    import posixpath
    from pptx import Presentation

    try:
        source = BoundedZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        reject(where, "模板不是有效的 PPTX 文件")
    names = source.namelist()
    if len(set(names)) != len(names) or any(n.startswith("/") or ".." in n.split("/") for n in names):
        reject(where, "模板包含不安全的压缩包路径")
    if "[Content_Types].xml" not in names or "ppt/presentation.xml" not in names:
        reject(where, "模板缺少 PPTX 演示文稿核心部件")
    if any(n.startswith("ppt/embeddings/") or "vbaProject" in n for n in names):
        reject(where, "模板包含嵌入文件或宏，请清除后重试")

    drop_prefixes = (
        "docProps/",
        "ppt/slides/",
        "ppt/notesSlides/",
        "ppt/notesMasters/",
        "ppt/comments/",
        "ppt/commentAuthors",
        "customXml/",
        "ppt/persons/",
        "ppt/printerSettings/",
        "ppt/charts/",
        "ppt/diagrams/",
        "ppt/tags/",
    )
    removed = {n for n in names if n.startswith(drop_prefixes)}

    # Keep only ppt/media/* still referenced by retained slideMasters/slideLayouts/theme parts.
    kept_media = set()
    for name in names:
        if name in removed or name.endswith("/") or not name.endswith(".rels"):
            continue
        rels = xml(source.read(name), where + "/" + name)
        base = posixpath.dirname(posixpath.dirname(name)) if "/_rels/" in name else ""
        for rel in rels:
            if rel.get("TargetMode") == "External":
                continue
            uri = rel.get("Target", "")
            resolved = posixpath.normpath(posixpath.join(base, uri)).lstrip("/")
            if resolved.startswith("ppt/media/"):
                kept_media.add(resolved)
    for name in names:
        if name.startswith("ppt/media/") and not name.endswith("/") and name not in kept_media:
            removed.add(name)

    output = io.BytesIO()
    with source, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for name in names:
            if name in removed or name.endswith("/"):
                continue
            raw = source.read(name)
            if name.endswith((".xml", ".rels")):
                root = xml(raw, where + "/" + name)
                if name == "ppt/presentation.xml":
                    for child in list(root):
                        local = _local_name(child)
                        if local == "sldIdLst":
                            for slide_id in list(child):
                                child.remove(slide_id)
                        elif local == "notesMasterIdLst":
                            root.remove(child)
                for parent in root.iter():
                    local = _local_name(parent)
                    if local == "cNvPr":
                        parent.attrib.pop("descr", None)
                        for attr in ("name", "title"):
                            val = parent.get(attr)
                            if val:
                                text_safe(val, f"{where}/{name}/@{attr}")
                    for child in list(parent):
                        clocal = _local_name(child)
                        if clocal == "Override" and child.get("PartName", "").lstrip("/") in removed:
                            parent.remove(child)
                        elif clocal == "Relationship":
                            uri = child.get("Target", "")
                            if child.get("TargetMode") == "External":
                                link_safe(uri, f"{where}/{name}/Target")
                            else:
                                base = posixpath.dirname(posixpath.dirname(name)) if "/_rels/" in name else ""
                                resolved = posixpath.normpath(posixpath.join(base, uri)).lstrip("/")
                                if resolved in removed:
                                    parent.remove(child)
                        elif clocal in ("notesMasterIdLst", "notesMasterId"):
                            parent.remove(child)
                    text_safe(parent.text, f"{where}/{name}/text")
                    text_safe(parent.tail, f"{where}/{name}/tail")
                    for key, value in parent.attrib.items():
                        text_safe(value, f"{where}/{name}/@{key}")
                raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                text_safe(raw.decode("utf-8"), where + "/" + name)
            elif name.lower().endswith(".png"):
                raw = png(raw, where + "/" + name)
            elif name.lower().endswith((".jpg", ".jpeg")):
                raw = jpeg(raw, where + "/" + name)
            elif name.lower().endswith(".svg"):
                raw = svg(raw, where + "/" + name)
            else:
                reject(where + "/" + name, "模板包含不受支持的非 XML 部件")
            part = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            part.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(part, raw)

    cleaned = output.getvalue()
    try:
        prs = Presentation(io.BytesIO(cleaned))
        if len(prs.slides) != 0:
            reject(where, "模板清洗后仍残留幻灯片")
        layout_count = len(prs.slide_layouts)
        if layout_count == 0:
            reject(where, "模板缺少可用幻灯片版式")
    except OperationError:
        raise
    except Exception as exc:
        reject(where, f"清洗后的模板无法打开：{exc}")
    return cleaned, layout_count


def sanitize(data, suffix, where, *, preserve_notes=False, findings=None):
    handlers = {".png": png, ".jpg": jpeg, ".jpeg": jpeg, ".svg": svg, ".pptx": pptx}
    if suffix.lower() not in handlers:
        reject(where, "unsupported public artifact format")
    if suffix.lower() == '.pptx':
        from .compiler.native import notes_records

        try:
            notes = notes_records(data) if preserve_notes else None
            return pptx(data, where, notes=notes, findings=findings)
        except OperationError:
            raise
        except (zipfile.BadZipFile, KeyError, ValueError, ET.XMLSyntaxError) as exc:
            reject(where, f'PPTX 包无法读取：{exc}；请检查原文件后重试')
    return handlers[suffix.lower()](data, where)
