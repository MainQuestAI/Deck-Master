"""JSON subprocess entrypoint. Files are inputs; no project state is opened."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

from .errors import InputError, SourceUnreadable
from .sources import read_source
from .atoms import visible_atoms
from .doctor import diagnose
from .jobs import compile_job, projection
from .render import NeedsTool, RendererError
from .sanitize import attach_hint_findings, sanitize, sanitize_template, OperationError
from .compiler.svg import SvgError


def _require_str(job, key):
    value = job.get(key)
    if not isinstance(value, str) or not value:
        raise InputError(f"任务参数缺少有效的 {key}")
    return value


_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_XML_BASE = "{http://www.w3.org/XML/1998/namespace}base"
_CSS_URL_RE = re.compile(r"url\s*\(([^)]*)\)", re.IGNORECASE)
_CSS_IMPORT_RE = re.compile(r"@import\b", re.IGNORECASE)
_SVG_MAX_LINK_DEPTH = 4


def _validate_svg_relative_target(svg_dir, href, seen, depth):
    from PIL import Image, UnidentifiedImageError

    if href.startswith("//") or href.startswith("\\\\"):
        raise InputError(
            "SVG 素材包含远程或网络共享配图链接，素材导入不允许加载远程资源；"
            "请将配图下载到 SVG 同目录并改用相对路径，或改用内嵌 data: URI 后重试"
        )
    parsed = urlsplit(href)
    if parsed.scheme:
        scheme = parsed.scheme.lower()
        if scheme in ("http", "https", "ftp"):
            raise InputError(
                "SVG 素材包含远程配图链接，素材导入不允许加载远程资源；"
                "请将配图下载到 SVG 同目录并改用相对路径，或改用内嵌 data: URI 后重试"
            )
        if scheme == "file":
            raise InputError(
                "SVG 素材包含 file:// 本地路径配图，不允许跨目录引用；"
                "请将配图放入 SVG 同目录并改用相对路径，或改用内嵌 data: URI 后重试"
            )
        raise InputError(
            "SVG 素材包含不支持的配图路径或协议；"
            "请将配图放入 SVG 同目录并改用相对路径，或改用内嵌 data: URI 后重试"
        )
    raw_rel = unquote(parsed.path)
    if not raw_rel:
        raise InputError(
            "SVG 素材中的配图路径无效；请填写同目录相对路径或改用内嵌 data: URI 后重试"
        )
    rel_path = Path(raw_rel)
    if raw_rel.startswith(("/", "\\")) or "\\" in raw_rel or rel_path.is_absolute():
        raise InputError(
            "SVG 素材不允许绝对路径配图；请将配图放入 SVG 同目录并改用相对路径，或改用内嵌 data: URI 后重试"
        )
    if ".." in rel_path.parts:
        raise InputError(
            "SVG 素材不允许通过 ../ 引用目录外配图；请将配图放入 SVG 同目录并改用相对路径，或改用内嵌 data: URI 后重试"
        )
    candidate = (svg_dir / rel_path).resolve()
    if not candidate.is_relative_to(svg_dir):
        raise InputError(
            "SVG 素材的配图指向 SVG 所在目录之外（如目录外软链接）；"
            "请将配图放入 SVG 同目录内，或改用内嵌 data: URI 后重试"
        )
    if not candidate.is_file():
        raise InputError(
            f"SVG 素材引用的同目录配图不存在（{raw_rel}）；"
            "请补齐该配图文件，或改用内嵌 data: URI / 导出为 PNG 后重新添加"
        )
    if candidate.suffix.lower() == ".svg":
        _validate_svg_asset_links(candidate, _seen=seen, _depth=depth + 1)
        return
    try:
        with Image.open(candidate) as linked:
            linked.verify()
    except Image.DecompressionBombError as exc:
        raise InputError(f"SVG 配图像素超出安全上限：{exc}") from exc
    except (UnidentifiedImageError, OSError) as exc:
        raise InputError(
            f"SVG 素材引用的同目录配图无法读取（{raw_rel}）：{exc}；请更换有效图片或导出为 PNG 后重试"
        ) from exc


def _validate_svg_css_urls(css_text):
    if not css_text:
        return
    if _CSS_IMPORT_RE.search(css_text):
        raise InputError(
            "SVG 素材不允许外部 CSS @import；请将样式内联或导出为 PNG 后重新添加"
        )
    for match in _CSS_URL_RE.findall(css_text):
        target = match.strip().strip("\"'")
        if not target or target.startswith("#") or target.lower().startswith("data:"):
            continue
        raise InputError(
            "SVG 素材不允许引用外部样式资源；请改为内联样式或导出为 PNG 后重新添加"
        )


def _validate_svg_asset_links(svg_path, *, _seen=None, _depth=0):
    """Validate linked assets in an ordinary SVG before rsvg-convert rasterizes it.

    rsvg-convert silently skips missing or unreadable <image> files and produces
    a blank PNG; validating here fails loudly with exit code 2 while allowing
    self-contained SVGs, data: URIs, and existing relative files inside the SVG
    directory. Export and template sanitization remain strictly self-contained.
    """
    from lxml import etree as lxml_et

    if _depth > _SVG_MAX_LINK_DEPTH:
        raise InputError("SVG 素材的嵌套引用层级过深；请展平或导出为 PNG 后重新添加")
    resolved = svg_path.resolve()
    seen = set() if _seen is None else _seen
    if resolved in seen:
        return
    seen.add(resolved)
    try:
        raw = resolved.read_bytes()
    except OSError as exc:
        raise InputError(f"无法读取 SVG 素材文件：{exc}") from exc
    if b"<!ENTITY" in raw.upper():
        raise InputError("SVG 素材不能包含 XML 实体声明；请移除实体声明后重新添加")
    parser = lxml_et.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        root = lxml_et.fromstring(raw, parser=parser)
    except lxml_et.XMLSyntaxError:
        # Leave malformed XML to rsvg-convert so broken files keep existing tool-failure semantics.
        return
    svg_dir = resolved.parent
    for elem in root.iter():
        if not isinstance(elem.tag, str):
            continue
        if _XML_BASE in elem.attrib or "xml:base" in elem.attrib:
            raise InputError(
                "SVG 素材不允许使用 xml:base 改写资源基准路径；请移除 xml:base 并使用同目录相对路径后重试"
            )
        local = elem.tag.rsplit("}", 1)[-1]
        if local == "style":
            _validate_svg_css_urls(elem.text or "")
        style_attr = elem.get("style")
        if style_attr:
            _validate_svg_css_urls(style_attr)
        for attr_name, attr_val in elem.attrib.items():
            attr_local = attr_name.rsplit("}", 1)[-1]
            if attr_local != "style" and _CSS_URL_RE.search(attr_val):
                _validate_svg_css_urls(attr_val)
        if local not in ("image", "feImage", "use"):
            continue
        hrefs = []
        for key in ("href", _XLINK_HREF):
            if key in elem.attrib:
                hrefs.append(elem.attrib[key])
        if local in ("image", "feImage") and not hrefs:
            raise InputError(
                "SVG 素材中的配图元素缺少 href 引用；请填写同目录相对路径或改用内嵌 data: URI 后重试"
            )
        for raw_href in hrefs:
            href = raw_href.strip()
            if not href:
                raise InputError(
                    "SVG 素材中的配图引用为空；请填写同目录相对路径或改用内嵌 data: URI，也可导出为 PNG 后重新添加"
                )
            if href.startswith("#"):
                if local == "image":
                    raise InputError(
                        "SVG 素材的 <image> 不能使用页内 # 引用；请改用同目录相对路径、内嵌 data: URI 或导出为 PNG 后重新添加"
                    )
                continue
            if href.lower().startswith("data:"):
                continue
            _validate_svg_relative_target(svg_dir, href, seen, _depth)


def _normalize_image(job):
    from PIL import Image, ImageOps, UnidentifiedImageError
    from .render import executable

    path = Path(_require_str(job, "path"))
    output = Path(_require_str(job, "output"))
    if job.get("svg"):
        from .render import format_process_failure, format_process_timeout

        _validate_svg_asset_links(path)
        rsvg = executable("rsvg-convert")
        try:
            completed = subprocess.run(
                [rsvg, "--format=png", str(path)],
                capture_output=True,
                check=False,
                timeout=120,
            )
        except subprocess.TimeoutExpired as exc:
            detail = format_process_timeout(
                "rsvg-convert",
                exc.timeout,
                stdout=exc.stdout,
                stderr=exc.stderr,
            )
            raise RendererError(f"SVG 素材转 PNG 失败；请检查 SVG 后重新添加：{detail}") from exc
        if completed.returncode != 0 or not completed.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
            raw_out = b"" if completed.stdout.startswith(b"\x89PNG\r\n\x1a\n") else completed.stdout
            detail = format_process_failure(
                "rsvg-convert",
                completed.returncode,
                stdout=raw_out,
                stderr=completed.stderr,
            )
            raise RendererError(f"SVG 素材转 PNG 失败；请检查 SVG 后重新添加：{detail}")
        output.write_bytes(completed.stdout)
        try:
            with Image.open(output) as image:
                width, height = image.width, image.height
                image.verify()
        except Image.DecompressionBombError as exc:
            raise InputError(f"图片像素超出安全上限：{exc}") from exc
        return {"path": str(output), "format": "PNG", "normalized": True, "width": width, "height": height}

    try:
        with Image.open(path) as image:
            fmt = image.format
            if fmt not in ("PNG", "JPEG"):
                raise InputError("图片只支持 PNG 或 JPEG 格式")
            orientation = image.getexif().get(274, 1)
            if orientation != 1:
                transposed = ImageOps.exif_transpose(image)
                if fmt == "JPEG" and transposed.mode not in ("RGB", "L"):
                    transposed = transposed.convert("RGB")
                save_kwargs = {"quality": 95} if fmt == "JPEG" else {}
                transposed.save(output, format=fmt, **save_kwargs)
                width, height = transposed.width, transposed.height
                return {"path": str(output), "format": fmt, "normalized": True, "width": width, "height": height}
            width, height = image.width, image.height
            image.load()
            return {"path": str(path), "format": fmt, "normalized": False, "width": width, "height": height}
    except Image.DecompressionBombError as exc:
        raise InputError(f"图片像素超出安全上限：{exc}") from exc
    except (UnidentifiedImageError, OSError) as exc:
        raise InputError(f"无法读取图片文件：{exc}") from exc


def main():
    parser = argparse.ArgumentParser(description="Deck 文件工具")
    parser.add_argument(
        "command",
        choices=[
            "read-source",
            "atoms",
            "check-page",
            "build",
            "sanitize",
            "sanitize-template",
            "doctor",
            "image-info",
            "normalize-image",
            "validate-plan",
            "crop",
            "render",
            "assemble",
            "icon-search",
        ],
        help="文件工具子命令",
    )
    parser.add_argument("job", type=Path, help="包含任务参数的 JSON 文件")
    args = parser.parse_args()
    try:
        try:
            raw_job = args.job.read_text(encoding="utf-8")
        except OSError as exc:
            raise InputError(f"无法读取任务文件：{exc}") from exc
        try:
            job = json.loads(raw_job)
        except json.JSONDecodeError as exc:
            raise InputError(f"任务 JSON 格式无效：{exc}") from exc
        if not isinstance(job, dict):
            raise InputError("任务参数必须是 JSON 对象")

        if args.command in ("validate-plan", "crop", "render", "assemble", "icon-search"):
            from .native import dispatch
            result = dispatch(args.command, job)
        elif args.command == "read-source":
            result = asdict(read_source(Path(_require_str(job, "path"))))
        elif args.command == "image-info":
            from PIL import Image, UnidentifiedImageError
            path = Path(_require_str(job, "path"))
            try:
                with Image.open(path) as image:
                    if image.format not in ("PNG", "JPEG"):
                        raise InputError("生图文件必须是 PNG 或 JPEG")
                    result = {"format": image.format, "width": image.width, "height": image.height}
                    image.verify()
            except Image.DecompressionBombError as exc:
                raise InputError(f"图片像素超出安全上限：{exc}") from exc
            except (UnidentifiedImageError, OSError) as exc:
                raise InputError(f"无法读取图片文件：{exc}") from exc
        elif args.command == "normalize-image":
            result = _normalize_image(job)
        elif args.command == "atoms":
            if not isinstance(job.get("page"), dict):
                raise InputError("atoms 缺少 page 对象")
            result = visible_atoms(projection(job["page"]))
        elif args.command == "doctor":
            result = diagnose(job.get("fonts", []))
        elif args.command == "sanitize-template":
            path = Path(_require_str(job, "path"))
            output = Path(_require_str(job, "output"))
            cleaned, layouts = sanitize_template(path.read_bytes(), path.name)
            with output.open("xb") as stream:
                stream.write(cleaned)
            result = {"path": str(output), "layouts": layouts}
        elif args.command == "sanitize":
            path = Path(_require_str(job, "path"))
            output = Path(_require_str(job, "output"))
            found = []
            cleaned = sanitize(
                path.read_bytes(),
                path.suffix,
                path.name,
                preserve_notes=job.get("preserve_notes", False),
                findings=found,
            )
            with output.open("xb") as stream:
                stream.write(cleaned)
            result = {"path": str(output)}
            if found:
                result["findings"] = attach_hint_findings(
                    {"status": "pass", "findings": []},
                    found,
                )
        else:
            result = compile_job(job, preview=args.command == "check-page")
        print(json.dumps(result, ensure_ascii=False))
    except NeedsTool as exc:
        print(exc, file=sys.stderr)
        return 3
    except SvgError as exc:
        diagnostic = {
            **exc.diagnostic,
            "diagnostic_code": exc.diagnostic.get("code"),
            "code": "svg_subset",
            "message": exc.diagnostic.get("message")
            or exc.diagnostic.get("detail")
            or str(exc),
        }
        print(json.dumps(diagnostic, ensure_ascii=False), file=sys.stderr)
        return 2
    except SourceUnreadable as exc:
        print(str(exc), file=sys.stderr)
        return exc.exit_code
    except (
        RendererError,
        OperationError,
        RuntimeError,
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
    ) as exc:
        print(f"生产工具失败：{exc}；请修正输入或工具配置后重试", file=sys.stderr)
        return 4
    except (InputError, ValueError, FileNotFoundError, ET.ParseError) as exc:
        print(f"文件工具输入有误：{exc}；请检查输入文件后重试", file=sys.stderr)
        return 2
    except Exception as exc:
        # Unexpected internal bugs (KeyError, TypeError, AttributeError, etc.) must exit 4, never 2.
        print(f"生产工具内部异常（{type(exc).__name__}）：{exc}", file=sys.stderr)
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
