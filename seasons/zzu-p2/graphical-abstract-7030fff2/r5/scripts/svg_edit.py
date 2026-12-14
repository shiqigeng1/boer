#!/usr/bin/env python3
"""Apply auditable, source-preserving text/style edits to an existing SVG."""

from __future__ import annotations

import argparse
import html
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from figure_tool import FigureError, png_details, read_json, sha256_file, write_json

TOOL_VERSION = "1.0.0"
GEOMETRY_ATTRIBUTES = {
    "x",
    "y",
    "x1",
    "x2",
    "y1",
    "y2",
    "cx",
    "cy",
    "r",
    "rx",
    "ry",
    "d",
    "points",
    "width",
    "height",
    "viewBox",
    "transform",
}
STYLE_ATTRIBUTES = {
    "fill",
    "stroke",
    "stroke-width",
    "stroke-linecap",
    "stroke-linejoin",
    "opacity",
    "fill-opacity",
    "stroke-opacity",
    "font-size",
    "font-family",
    "font-weight",
    "font-style",
    "text-anchor",
}


def parse_svg(path: Path) -> tuple[ET.ElementTree, ET.Element]:
    namespaces = []
    for _, item in ET.iterparse(path, events=("start-ns",)):
        if item not in namespaces:
            namespaces.append(item)
    for prefix, uri in namespaces:
        ET.register_namespace(prefix, uri)
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    tree = ET.parse(path, parser=parser)
    root = tree.getroot()
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise FigureError(f"Source is not an SVG document: {path}")
    return tree, root


def local_name(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1] if isinstance(element.tag,str) else "#comment"


def element_text(element: ET.Element) -> str:
    return "".join(element.itertext())


def geometry_snapshot(root: ET.Element) -> list:
    snapshot = []
    for element in root.iter():
        identity = (
            element.tag,
            element.attrib.get("id"),
            tuple(sorted((key, value) for key, value in element.attrib.items() if key in GEOMETRY_ATTRIBUTES)),
        )
        snapshot.append(identity)
    return snapshot


def find_targets(root: ET.Element, operation: dict, index: int) -> list[ET.Element]:
    match = operation.get("match")
    if not isinstance(match, dict) or len(match) != 1:
        raise FigureError(f"Operation {index + 1}: match must contain exactly one of id or text_exact.")
    if "id" in match:
        targets = [element for element in root.iter() if element.attrib.get("id") == str(match["id"])]
    elif "text_exact" in match:
        targets = [
            element
            for element in root.iter()
            if local_name(element) in {"text", "tspan"} and not len(element) and element_text(element) == str(match["text_exact"])
        ]
    else:
        raise FigureError(f"Operation {index + 1}: unsupported selector.")
    expected = int(operation.get("expected_count", 1))
    if len(targets) != expected:
        raise FigureError(
            f"Operation {index + 1}: selector matched {len(targets)} elements; expected {expected}. "
            "No output was written."
        )
    return targets


def set_style_property(element: ET.Element, key: str, value: str) -> dict:
    old_attributes = {key: element.attrib.get(key)}
    old_style = element.attrib.get("style")
    element.set(key, value)
    declarations = [item.strip() for item in (old_style or "").split(";") if item.strip()]
    replaced = False
    updated = []
    for declaration in declarations:
        property_name, separator, current_value = declaration.partition(":")
        if separator and property_name.strip() == key:
            updated.append(f"{key}: {value}")
            replaced = True
        else:
            updated.append(declaration)
    if not replaced:
        updated.append(f"{key}: {value}")
    element.set("style", "; ".join(updated))
    return {
        "tag": local_name(element),
        "id": element.attrib.get("id"),
        "old_attributes": old_attributes,
        "new_attributes": {key: value},
        "old_style": old_style,
        "new_style": element.attrib.get("style"),
    }


def apply_operations(root: ET.Element, operations: list[dict]) -> list[dict]:
    records = []
    parents = {child:p for p in root.iter() for child in p}
    shared = {v[1:] for n in root.iter() for k,v in n.attrib.items() if k.endswith("href") and v.startswith("#")}
    for index, operation in enumerate(operations):
        source_ref = operation.get("source_ref")
        if not isinstance(source_ref, dict) or not source_ref.get("document") or not source_ref.get("locator"):
            raise FigureError(
                f"Operation {index + 1}: source_ref.document and source_ref.locator are required."
            )
        if not operation.get("reason"):
            raise FigureError(f"Operation {index + 1}: a scientific/editorial reason is required.")
        targets = find_targets(root, operation, index)
        for target in targets:
            n=target
            while n is not None:
                if n.get("id") in shared:
                    raise FigureError("Target affects shared references. Edit an individual instance or isolate the shared definition first.")
                n=parents.get(n)
            if operation.get("scope")=="subtree" and any(n.get("id") in shared for n in target.iter()):
                raise FigureError("Subtree contains a shared definition.")
        kind = operation.get("op")
        if kind == "set_text":
            if "value" not in operation:
                raise FigureError(f"Operation {index + 1}: set_text requires value.")
            for target in targets:
                if local_name(target) not in {"text", "tspan"}:
                    raise FigureError(f"Operation {index + 1}: set_text targets must be text/tspan elements.")
                old = element_text(target)
                if len(target):
                    raise FigureError("Refusing to flatten rich text. Target a single leaf tspan by id or exact text.")
                for child in list(target):
                    target.remove(child)
                target.text = str(operation["value"])
                records.append(
                    {
                        "operation_index": index + 1,
                        "op": kind,
                        "target_id": target.attrib.get("id"),
                        "old": old,
                        "new": str(operation["value"]),
                        "source_ref": source_ref,
                        "reason": operation["reason"],
                    }
                )
        elif kind == "set_style":
            properties = operation.get("properties")
            if not isinstance(properties, dict) or not properties:
                raise FigureError(f"Operation {index + 1}: set_style requires non-empty properties.")
            forbidden = sorted(set(properties) - STYLE_ATTRIBUTES)
            if forbidden:
                raise FigureError(
                    f"Operation {index + 1}: properties are not permitted for source-preserving style edits: {forbidden}"
                )
            for target in targets:
                drawable_tags = {"g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan", "use"}
                if operation.get("scope","target") not in ("target","subtree"):
                    raise FigureError("Use scope target (default) or explicitly authorize subtree.")
                affected = [target] if operation.get("scope","target") == "target" else [target] + [
                    descendant
                    for descendant in target.iter()
                    if descendant is not target and local_name(descendant) in drawable_tags
                ]
                element_changes = []
                for element in affected:
                    for key, value in properties.items():
                        element_changes.append(set_style_property(element, key, str(value)))
                records.append(
                    {
                        "operation_index": index + 1,
                        "op": kind,
                        "target_id": target.attrib.get("id"),
                        "new": {key: str(value) for key, value in properties.items()},
                        "element_changes": element_changes,
                        "source_ref": source_ref,
                        "reason": operation["reason"],
                    }
                )
        else:
            raise FigureError(f"Operation {index + 1}: op must be set_text or set_style.")
    return records


def find_browser() -> str | None:
    for command in ("chromium", "chromium-browser", "google-chrome", "chrome", "msedge"):
        resolved = shutil.which(command)
        if resolved:
            return resolved
    if platform.system() == "Windows":
        candidates = [
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        ]
        for candidate in candidates:
            if Path(candidate).is_file():
                return candidate
    return None


def render_with_cairosvg(svg_path: Path, png_path: Path, pdf_path: Path, dpi: int) -> str:
    if importlib.util.find_spec("cairosvg") is None:
        raise FigureError("CairoSVG is not installed; use --renderer browser or install cairosvg.")
    import cairosvg

    cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), dpi=dpi)
    cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path), dpi=dpi)
    return "cairosvg"


def render_with_browser(browser: str, svg_path: Path, png_path: Path, pdf_path: Path, width: int, height: int) -> str:
    with tempfile.TemporaryDirectory(prefix="sourcebound-svg-browser-") as profile:
        wrapper = Path(profile) / "preview.html"
        svg_uri = html.escape(svg_path.resolve().as_uri(), quote=True)
        wrapper.write_text(
            "<!doctype html><html><head><meta charset=\"utf-8\"><style>"
            f"@page {{ size: {width}px {height}px; margin: 0; }}"
            f"html, body {{ margin: 0; padding: 0; width: {width}px; height: {height}px; overflow: hidden; }}"
            f"img {{ display: block; width: {width}px; height: {height}px; }}"
            f"</style></head><body><img src=\"{svg_uri}\" alt=\"SVG export preview\"></body></html>",
            encoding="utf-8",
        )
        common = [
            browser,
            "--headless",
            "--disable-gpu",
            "--no-first-run",
            "--hide-scrollbars",
            f"--user-data-dir={profile}",
        ]
        screenshot = common + [
            f"--window-size={width},{height}",
            f"--screenshot={png_path}",
            wrapper.resolve().as_uri(),
        ]
        printed = common + [
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}",
            wrapper.resolve().as_uri(),
        ]
        for command in (screenshot, printed):
            completed = subprocess.run(command, capture_output=True, text=True, timeout=90)
            if completed.returncode != 0:
                raise FigureError(f"Browser renderer failed: {completed.stderr.strip()[-1000:]}")
    return f"headless-browser:{Path(browser).name}"


def edit_svg(
    source_path: Path,
    operations_path: Path,
    out_dir: Path,
    stem: str,
    renderer: str,
    dpi: int,
    overwrite: bool,
) -> int:
    specification = read_json(operations_path)
    operations = specification.get("operations")
    if not isinstance(operations, list) or not operations:
        raise FigureError("The edit specification must contain a non-empty operations list.")
    if not (72 <= dpi <= 1200):
        raise FigureError("DPI must be between 72 and 1200.")
    if not stem or any(character in stem for character in "/\\"):
        raise FigureError("The output stem must be one safe filename stem.")
    out_dir.mkdir(parents=True, exist_ok=True)
    svg_path = out_dir / f"{stem}.svg"
    png_path = out_dir / f"{stem}.png"
    pdf_path = out_dir / f"{stem}.pdf"
    provenance_path = out_dir / f"{stem}.edit_provenance.json"
    report_path = out_dir / f"{stem}.edit_report.json"
    if not overwrite:
        existing = [str(path) for path in (svg_path, png_path, pdf_path, provenance_path, report_path) if path.exists()]
        if existing:
            raise FigureError("Refusing to overwrite existing outputs: " + ", ".join(existing))
    tree, root = parse_svg(source_path)
    original_geometry = geometry_snapshot(root)
    original_ids = {element.attrib["id"] for element in root.iter() if element.attrib.get("id")}
    original_images = sum(local_name(element) == "image" for element in root.iter())
    changes = apply_operations(root, operations)
    if geometry_snapshot(root) != original_geometry:
        raise FigureError("A requested edit changed geometric attributes; no output was written.")
    remaining_ids = {element.attrib["id"] for element in root.iter() if element.attrib.get("id")}
    if original_ids != remaining_ids:
        raise FigureError("Element IDs changed during editing; no output was written.")
    if sum(local_name(element) == "image" for element in root.iter()) != original_images:
        raise FigureError("Raster image nodes changed during editing; no output was written.")
    tree.write(svg_path, encoding="utf-8", xml_declaration=True, short_empty_elements=True)
    _, reparsed = parse_svg(svg_path)
    if geometry_snapshot(reparsed) != original_geometry:
        raise FigureError("SVG serialization changed geometry; inspect the retained SVG before use.")
    provenance = {
        "schema_version": "sourcebound-svg-edit-provenance/v1",
        "tool": {"name": "svg_edit.py", "version": TOOL_VERSION},
        "source": {
            "path": str(source_path),
            "sha256": sha256_file(source_path),
            "format": "SVG",
        },
        "source_version": specification.get("source_version"),
        "output": {"path": str(svg_path), "sha256": sha256_file(svg_path), "format": "SVG with editable text"},
        "case_id": specification.get("case_id"),
        "changes": changes,
        "source_preservation": {
            "geometry_unchanged": True,
            "element_ids_unchanged": True,
            "raster_image_count_unchanged": True,
        },
        "uncertainty": specification.get("uncertainty", []),
    }
    write_json(provenance_path, provenance)
    checks = [
        {"name": "editable_svg_reparsed", "passed": True},
        {"name": "source_geometry_unchanged", "passed": True},
        {"name": "source_element_ids_unchanged", "passed": True},
        {"name": "operation_count_matches", "passed": len(changes) > 0},
    ]
    engine = None
    render_error = None
    try:
        selected = renderer
        if selected == "auto":
            selected = "cairosvg" if importlib.util.find_spec("cairosvg") else "browser"
        if renderer=="auto" and selected=="cairosvg":
            try:
                import cairosvg
            except (ImportError,OSError):
                selected="browser"
        if selected == "cairosvg":
            engine = render_with_cairosvg(svg_path, png_path, pdf_path, dpi)
        elif selected == "browser":
            browser = find_browser()
            if not browser:
                raise FigureError("No supported headless Chromium/Chrome/Edge executable was found.")
            view_box = root.attrib.get("viewBox", "0 0 1200 800").split()
            base_width = max(1, int(float(view_box[2])))
            base_height = max(1, int(float(view_box[3])))
            scale = dpi / 96
            engine = render_with_browser(
                browser,
                svg_path,
                png_path,
                pdf_path,
                max(1, round(base_width * scale)),
                max(1, round(base_height * scale)),
            )
        elif selected == "none":
            raise FigureError("Rendering was disabled; only the editable SVG and audit records were produced.")
        else:
            raise FigureError("renderer must be auto, cairosvg, browser, or none.")
        details = png_details(png_path)
        checks.append(
            {
                "name": "png_preview_is_not_blank",
                "passed": details["nonwhite_fraction"] > 0.0001 and details["pixel_std"] > 0.001,
                **details,
            }
        )
        checks.append({"name": "pdf_preview_exists", "passed": pdf_path.read_bytes()[:8].startswith(b"%PDF-")})
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        render_error = str(exc)
        checks.append({"name": "real_png_pdf_render", "passed": False, "error": render_error})
    provenance["render_engine"] = engine
    provenance["render_error"] = render_error
    provenance["render_dpi_requested"] = dpi if engine else None
    write_json(provenance_path, provenance)
    report = {
        "schema_version": "sourcebound-svg-edit-report/v1",
        "status": "passed" if all(check["passed"] for check in checks) else "partial",
        "checks": checks,
        "editable_svg": str(svg_path),
        "mechanical_limit": "Open the rendered preview and compare it with the source; mechanical checks cannot judge scientific correctness or clipping.",
    }
    write_json(report_path, report)
    print(json.dumps({"status": report["status"], "report": str(report_path), "svg": str(svg_path)}, ensure_ascii=False))
    return 0 if report["status"] == "passed" else 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--operations", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stem", default="edited")
    parser.add_argument("--renderer", choices=("auto", "cairosvg", "browser", "none"), default="auto")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--overwrite", action="store_true")
    arguments = parser.parse_args()
    try:
        return edit_svg(
            arguments.source.resolve(),
            arguments.operations.resolve(),
            arguments.out.resolve(),
            arguments.stem,
            arguments.renderer,
            arguments.dpi,
            arguments.overwrite,
        )
    except (ValueError, OSError, ET.ParseError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
