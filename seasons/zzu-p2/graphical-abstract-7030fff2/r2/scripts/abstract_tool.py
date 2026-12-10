#!/usr/bin/env python3
"""Render and independently verify a source-bound editable graphical abstract."""

from __future__ import annotations

import argparse
import copy
import html
import importlib.util
import json
import math
import platform
import re
import struct
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

from figure_tool import (
    FigureError,
    check_glyphs,
    choose_font,
    png_details,
    read_json,
    sha256_file,
    write_json,
)
from svg_edit import find_browser

TOOL_VERSION = "1.1.0"
SPEC_SCHEMA = "editable-graphical-abstract/v1"
SVG_NS = "http://www.w3.org/2000/svg"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"
ET.register_namespace("", SVG_NS)
ET.register_namespace("inkscape", INKSCAPE_NS)
SOURCE_ROLES = {"claim", "data", "entity", "relation", "method", "limit"}
DRAWABLE = {"rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "bar", "arrow"}


def local_name(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def number(value, name: str, minimum: float | None = None) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise FigureError(f"{name} must be numeric.") from exc
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        raise FigureError(f"{name} is outside its permitted range.")
    return result


def safe_id(value: str, label: str = "id") -> str:
    text = str(value)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", text):
        raise FigureError(f"Unsafe {label}: {text!r}; use an ASCII XML-safe identifier.")
    return text


def resolve_file(spec_path: Path, value: str) -> Path:
    path = Path(value)
    return (path if path.is_absolute() else spec_path.parent / path).resolve()


def normalize_text(value: str) -> str:
    text = unicodedata.normalize("NFC", value).replace("\u00ad", "")
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", text)
    return re.sub(r"\s+", " ", text).strip()


def find_key(value, wanted: str):
    if isinstance(value, dict):
        if wanted in value:
            return value[wanted]
        for child in value.values():
            found = find_key(child, wanted)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = find_key(child, wanted)
            if found is not None:
                return found
    return None


def auto_elements(spec: dict) -> list[dict]:
    elements = copy.deepcopy(spec.get("elements", []))
    if not isinstance(elements, list):
        raise FigureError("elements must be a list.")
    generated = []
    if spec.get("title"):
        generated.append({
            "id": "main-title", "type": "text", "text": spec["title"],
            "x": 48, "y": 28, "width": spec["canvas"]["width"] - 96,
            "size": spec.get("title_size", 44), "weight": "bold", "fill": "#12304A",
            "role": spec.get("title_role", "decorative"), "evidence": spec.get("title_evidence", []), "layer": "text"
        })
    if spec.get("subtitle"):
        generated.append({
            "id": "main-subtitle", "type": "text", "text": spec["subtitle"],
            "x": 48, "y": 88, "width": spec["canvas"]["width"] - 96,
            "size": spec.get("subtitle_size", 24), "fill": "#425466",
            "role": spec.get("subtitle_role", "decorative"), "evidence": spec.get("subtitle_evidence", []), "layer": "text"
        })
    for panel in spec.get("panels", []):
        pid = safe_id(panel.get("id", ""), "panel id")
        x = number(panel.get("x"), f"panel {pid} x")
        y = number(panel.get("y"), f"panel {pid} y")
        width = number(panel.get("width"), f"panel {pid} width", 1)
        height = number(panel.get("height"), f"panel {pid} height", 1)
        generated.append({
            "id": f"panel-{pid}", "type": "rect", "x": x, "y": y,
            "width": width, "height": height, "rx": panel.get("rx", 18),
            "fill": panel.get("fill", "#FFFFFF"),
            "stroke": panel.get("accent", "#B8C4CE"), "stroke_width": panel.get("stroke_width", 2),
            "role": "decorative", "layer": "panels"
        })
        if panel.get("title"):
            generated.append({
                "id": f"panel-title-{pid}", "type": "text", "text": panel["title"],
                "x": x + panel.get("title_pad", 22), "y": y + panel.get("title_y", 18),
                "width": width - 2 * panel.get("title_pad", 22),
                "size": panel.get("title_size", 25), "weight": "bold",
                "fill": panel.get("accent", "#12304A"), "role": panel.get("title_role", "decorative"),
                "evidence": panel.get("title_evidence", []), "layer": "text"
            })
    return generated + elements


def choose_bold_font(font_name: str, regular_path: str) -> str:
    from matplotlib import font_manager as fm

    entries = []
    for item in fm.fontManager.ttflist:
        if item.name != font_name or str(item.style).lower() not in {"normal", "regular", "book"}:
            continue
        filename = item.fname.lower()
        if any(token in filename for token in ("narrow", "condensed")):
            continue
        try:
            weight = int(item.weight)
        except (TypeError, ValueError):
            continue
        if weight >= 600:
            entries.append((abs(weight - 700), filename, item.fname))
    return sorted(entries)[0][2] if entries else regular_path


def text_layout(element: dict, font_path: str, font_name: str) -> dict:
    from PIL import ImageFont

    size = number(element.get("size", 24), f"{element.get('id')} size", 1)
    x = number(element.get("x"), f"{element.get('id')} x")
    y = number(element.get("y"), f"{element.get('id')} y")
    max_width = number(element.get("width"), f"{element.get('id')} width", 1)
    anchor = element.get("anchor", "start")
    if anchor not in {"start", "middle", "end"}:
        raise FigureError(f"{element.get('id')}: invalid text anchor {anchor!r}.")
    weight = str(element.get("weight", "normal")).lower()
    is_bold = weight in {"bold", "bolder", "600", "700", "800", "900"}
    selected_font_path = choose_bold_font(font_name, font_path) if is_bold else font_path
    font = ImageFont.truetype(selected_font_path, max(1, round(size)))
    measurement_factor = 1.03
    def measure(text: str) -> float:
        return float(font.getlength(text)) * measurement_factor
    spacing = number(element.get("line_height", 1.2), "line_height", 0.8) * size
    lines = []
    raw_text = str(element.get("text", ""))
    if not raw_text.strip():
        raise FigureError(f"{element.get('id')}: visible text is empty.")
    for paragraph in raw_text.split("\n"):
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            candidate = current + " " + word
            if measure(candidate) <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    too_wide = [line for line in lines if measure(line) > max_width + 0.5]
    if too_wide:
        raise FigureError(f"{element.get('id')}: unbreakable text exceeds width: {too_wide[0]!r}")
    max_lines = element.get("max_lines")
    if max_lines is not None and len(lines) > int(max_lines):
        raise FigureError(f"{element.get('id')}: wrapped text needs {len(lines)} lines, max_lines={max_lines}.")
    measured_width = max(measure(line) for line in lines)
    left = x if anchor == "start" else x - measured_width / 2 if anchor == "middle" else x - measured_width
    height = size + max(0, len(lines) - 1) * spacing
    if element.get("max_height") is not None and height > number(element["max_height"], "max_height", 1):
        raise FigureError(f"{element.get('id')}: wrapped text height {height:.1f} exceeds max_height.")
    return {
        "lines": lines, "x": x, "y": y, "size": size, "spacing": spacing,
        "anchor": anchor, "font_path": selected_font_path, "font_sha256": sha256_file(Path(selected_font_path)),
        "bbox": [left, y, left + measured_width, y + height]
    }


def element_bbox(element: dict, text_layouts: dict) -> list[float] | None:
    kind = element.get("type")
    eid = element.get("id")
    if kind == "text":
        return text_layouts[eid]["bbox"]
    if kind == "rect" or kind == "bar":
        x = number(element.get("x"), f"{eid} x")
        y = number(element.get("y"), f"{eid} y")
        w = number(element.get("width"), f"{eid} width", 0)
        h = number(element.get("height"), f"{eid} height", 0)
        return [x, y, x + w, y + h]
    if kind == "circle":
        cx, cy, r = (number(element.get(k), f"{eid} {k}", 0 if k == "r" else None) for k in ("cx", "cy", "r"))
        return [cx - r, cy - r, cx + r, cy + r]
    if kind == "ellipse":
        cx, cy = number(element.get("cx"), "cx"), number(element.get("cy"), "cy")
        rx, ry = number(element.get("rx"), "rx", 0), number(element.get("ry"), "ry", 0)
        return [cx - rx, cy - ry, cx + rx, cy + ry]
    if kind in {"line", "arrow", "polyline", "polygon"}:
        if kind in {"line", "arrow"}:
            points = [[element.get("x1"), element.get("y1")], [element.get("x2"), element.get("y2")]]
        else:
            points = element.get("points")
        if not isinstance(points, list) or len(points) < 2:
            raise FigureError(f"{eid}: at least two points are required.")
        parsed = [(number(p[0], "point x"), number(p[1], "point y")) for p in points]
        xs, ys = [p[0] for p in parsed], [p[1] for p in parsed]
        pad = number(element.get("stroke_width", 2), "stroke_width", 0) + (12 if kind == "arrow" else 0)
        return [min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad]
    if kind == "path":
        bbox = element.get("bbox")
        if not isinstance(bbox, list) or len(bbox) != 4:
            raise FigureError(f"{eid}: custom paths require an explicit [x1,y1,x2,y2] bbox.")
        return [number(v, "path bbox") for v in bbox]
    raise FigureError(f"{eid}: unsupported element type {kind!r}.")


def validate_spec(spec: dict, spec_path: Path) -> tuple[list[dict], dict, dict]:
    if spec.get("schema_version") != SPEC_SCHEMA:
        raise FigureError(f"schema_version must be {SPEC_SCHEMA!r}.")
    if not spec.get("case_id"):
        raise FigureError("case_id is required.")
    for field in ("title", "summary"):
        if not isinstance(spec.get(field), str) or not spec[field].strip():
            raise FigureError(f"{field} must be a non-empty string.")
    if not isinstance(spec.get("panels"), list) or not spec["panels"]:
        raise FigureError("panels must be a non-empty list.")
    if not isinstance(spec.get("elements"), list) or not spec["elements"]:
        raise FigureError("elements must be a non-empty list.")
    probe = spec.get("probe")
    if not isinstance(probe, dict) or not probe.get("text_id") or not probe.get("geometry_id"):
        raise FigureError("probe.text_id and probe.geometry_id are required.")
    canvas = spec.get("canvas")
    if not isinstance(canvas, dict):
        raise FigureError("canvas must be an object.")
    width = number(canvas.get("width"), "canvas.width", 100)
    height = number(canvas.get("height"), "canvas.height", 100)
    if width > 10000 or height > 10000:
        raise FigureError("Canvas exceeds 10000 px in at least one dimension.")
    style = spec.get("style", {})
    font_name, font_path = choose_font(style)
    elements = auto_elements(spec)
    ids = []
    for element in elements:
        ids.append(safe_id(element.get("id", ""), "element id"))
    if len(ids) != len(set(ids)):
        duplicates = sorted({eid for eid in ids if ids.count(eid) > 1})
        raise FigureError(f"Duplicate element IDs: {duplicates}")
    element_by_id = {element["id"]: element for element in elements}
    if probe["text_id"] not in element_by_id or element_by_id[probe["text_id"]].get("type") != "text":
        raise FigureError("probe.text_id must identify a text element.")
    if probe["geometry_id"] not in element_by_id or element_by_id[probe["geometry_id"]].get("type") not in DRAWABLE:
        raise FigureError("probe.geometry_id must identify a vector element.")
    layouts = {}
    for element in elements:
        if element.get("type") == "text":
            layouts[element["id"]] = text_layout(element, font_path, font_name)
    export = spec.get("export", {})
    shrink = number(export.get("shrink_scale", 0.5), "export.shrink_scale", 0.1)
    if shrink >= 1:
        raise FigureError("export.shrink_scale must be below 1.")
    min_font = number(export.get("min_font_px", 20), "export.min_font_px", 1)
    min_shrink = number(export.get("min_shrink_font_px", 12), "export.min_shrink_font_px", 1)
    for element in elements:
        if element.get("type") == "text":
            size = layouts[element["id"]]["size"]
            if size < min_font or size * shrink < min_shrink:
                raise FigureError(
                    f"{element['id']}: font {size:g}px fails full/minified thresholds "
                    f"({min_font:g}px and {min_shrink:g}px at scale {shrink:g})."
                )
    check_glyphs(font_path, ["\n".join(v["lines"]) for v in layouts.values()])
    evidence = spec.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        raise FigureError("A non-empty evidence list is required.")
    evidence_by_id = {}
    for item in evidence:
        eid = safe_id(item.get("id", ""), "evidence id")
        if eid in evidence_by_id:
            raise FigureError(f"Duplicate evidence id {eid}.")
        for field in ("claim", "locator", "element_ids"):
            if not item.get(field):
                raise FigureError(f"Evidence {eid}: {field} is required.")
        source = item.get("source")
        if not isinstance(source, dict) or not source.get("document"):
            raise FigureError(f"Evidence {eid}: source.document is required.")
        document = source["document"]
        if not re.match(r"^https?://", document):
            source_path = resolve_file(spec_path, document)
            if not source_path.is_file():
                raise FigureError(f"Evidence {eid}: source file is missing: {source_path}")
            measured = sha256_file(source_path)
            if source.get("sha256") and source["sha256"] != measured:
                raise FigureError(f"Evidence {eid}: source SHA-256 does not match {source_path}.")
            item["source"]["resolved_path"] = str(source_path)
            item["source"]["document"] = str(source_path)
            item["source"]["sha256"] = measured
        if item.get("text_file"):
            text_path = resolve_file(spec_path, item["text_file"])
            if not text_path.is_file():
                raise FigureError(f"Evidence {eid}: text_file is missing: {text_path}")
            if not item.get("quote"):
                raise FigureError(f"Evidence {eid}: quote is required when text_file is used.")
            haystack = normalize_text(text_path.read_text(encoding="utf-8-sig", errors="replace"))
            needle = normalize_text(str(item["quote"]))
            if needle not in haystack:
                raise FigureError(f"Evidence {eid}: quote was not found verbatim after whitespace/dehyphenation normalization.")
            item["text_file"] = str(text_path)
            item["quote_check"] = "passed"
        else:
            item["quote_check"] = "not_mechanically_checked"
        for target in item["element_ids"]:
            if target not in ids:
                raise FigureError(f"Evidence {eid}: unknown element id {target!r}.")
        evidence_by_id[eid] = item
    for element in elements:
        refs = element.get("evidence", [])
        if element.get("role") in SOURCE_ROLES and not refs:
            raise FigureError(f"{element['id']}: source-bearing role {element['role']!r} needs evidence IDs.")
        for ref in refs:
            if ref not in evidence_by_id:
                raise FigureError(f"{element['id']}: unknown evidence id {ref!r}.")
            if element["id"] not in evidence_by_id[ref]["element_ids"]:
                raise FigureError(f"{element['id']}: evidence {ref} does not list this element in element_ids.")
    boxes = {}
    for element in elements:
        box = element_bbox(element, layouts)
        boxes[element["id"]] = box
        if box and (box[0] < -0.5 or box[1] < -0.5 or box[2] > width + 0.5 or box[3] > height + 0.5):
            raise FigureError(f"{element['id']}: bounding box {box} exceeds the canvas.")
    text_ids = [element["id"] for element in elements if element.get("type") == "text"]
    overlaps = []
    for index, first in enumerate(text_ids):
        for second in text_ids[index + 1:]:
            a, b = boxes[first], boxes[second]
            area = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
            if area > 16:
                overlaps.append({"first": first, "second": second, "intersection_px2": round(area, 2)})
    if overlaps:
        raise FigureError(f"Text bounding boxes overlap: {overlaps[:5]}")
    return elements, {"name": font_name, "path": font_path, "sha256": sha256_file(Path(font_path))}, {"layouts": layouts, "boxes": boxes}


def add_attributes(node: ET.Element, element: dict, names: list[str]) -> None:
    for name in names:
        if name in element:
            node.set(name.replace("_", "-"), str(element[name]))


def add_arrow_def(root: ET.Element, element: dict) -> None:
    defs = root.find(f"{{{SVG_NS}}}defs")
    marker = ET.SubElement(defs, f"{{{SVG_NS}}}marker", {
        "id": f"arrowhead-{element['id']}", "markerWidth": "14", "markerHeight": "14",
        "refX": "11", "refY": "6", "orient": "auto", "markerUnits": "userSpaceOnUse"
    })
    ET.SubElement(marker, f"{{{SVG_NS}}}path", {
        "d": "M0,0 L12,6 L0,12 Z", "fill": element.get("stroke", "#12304A")
    })


def build_svg(spec: dict, elements: list[dict], layouts: dict) -> ET.ElementTree:
    canvas = spec["canvas"]
    root = ET.Element(f"{{{SVG_NS}}}svg", {
        "width": str(canvas["width"]), "height": str(canvas["height"]),
        "viewBox": f"0 0 {canvas['width']} {canvas['height']}", "version": "1.1",
        "role": "img", "aria-labelledby": "figure-title figure-description"
    })
    ET.SubElement(root, f"{{{SVG_NS}}}title", {"id": "figure-title"}).text = spec.get("title", "Graphical abstract")
    ET.SubElement(root, f"{{{SVG_NS}}}desc", {"id": "figure-description"}).text = spec.get("summary", spec.get("title", "Source-bound graphical abstract"))
    ET.SubElement(root, f"{{{SVG_NS}}}defs")
    layers = {}
    ordered = list(dict.fromkeys(["panels", "graphics", "data", "text"] + [e.get("layer", "text" if e.get("type") == "text" else "graphics") for e in elements]))
    for layer in ordered:
        lid = safe_id(f"layer-{layer}", "layer id")
        layers[layer] = ET.SubElement(root, f"{{{SVG_NS}}}g", {
            "id": lid, f"{{{INKSCAPE_NS}}}groupmode": "layer", f"{{{INKSCAPE_NS}}}label": layer
        })
    background = ET.Element(f"{{{SVG_NS}}}rect", {
        "id": "canvas-background", "x": "0", "y": "0", "width": str(canvas["width"]),
        "height": str(canvas["height"]), "fill": canvas.get("background", "#FFFFFF")
    })
    layers["panels"].insert(0, background)
    for element in elements:
        kind = element["type"]
        eid = element["id"]
        layer = element.get("layer", "text" if kind == "text" else "graphics")
        parent = layers[layer]
        if kind == "text":
            layout = layouts[eid]
            node = ET.SubElement(parent, f"{{{SVG_NS}}}text", {
                "id": eid, "font-family": element.get("font_family", spec.get("style", {}).get("selected_font", "Arial")),
                "font-size": str(layout["size"]), "font-weight": str(element.get("weight", "normal")),
                "font-style": str(element.get("style", "normal")), "fill": element.get("fill", "#12304A"),
                "text-anchor": layout["anchor"], "data-role": element.get("role", "decorative"),
                "data-evidence": " ".join(element.get("evidence", []))
            })
            for index, line in enumerate(layout["lines"]):
                ET.SubElement(node, f"{{{SVG_NS}}}tspan", {
                    "id": f"{eid}-line-{index + 1}", "x": str(layout["x"]),
                    "y": str(layout["y"] + layout["size"] + index * layout["spacing"])
                }).text = line
            continue
        attrs = {"id": eid, "data-role": element.get("role", "decorative"), "data-evidence": " ".join(element.get("evidence", []))}
        if kind in {"rect", "bar"}:
            if kind == "bar":
                value = number(element.get("value"), f"{eid} value", 0)
                maximum = number(element.get("max_value"), f"{eid} max_value", 0.000001)
                if value > maximum:
                    raise FigureError(f"{eid}: value exceeds max_value; rescale only with an explicit source-bound rule.")
                full_width = number(element.get("width"), f"{eid} width", 0)
                track = copy.deepcopy(attrs)
                track["id"] = f"{eid}-track"
                track.update({"x": str(element["x"]), "y": str(element["y"]), "width": str(full_width), "height": str(element["height"]), "rx": str(element.get("rx", 0)), "fill": element.get("track_fill", "#E8EEF2")})
                ET.SubElement(parent, f"{{{SVG_NS}}}rect", track)
                attrs.update({"x": str(element["x"]), "y": str(element["y"]), "width": str(full_width * value / maximum), "height": str(element["height"]), "rx": str(element.get("rx", 0)), "fill": element.get("fill", "#0072B2")})
                ET.SubElement(parent, f"{{{SVG_NS}}}rect", attrs)
            else:
                attrs.update({k: str(element[k]) for k in ("x", "y", "width", "height")})
                add_attributes(ET.SubElement(parent, f"{{{SVG_NS}}}rect", attrs), element, ["rx", "fill", "stroke", "stroke_width", "opacity"])
        elif kind == "circle":
            attrs.update({k: str(element[k]) for k in ("cx", "cy", "r")})
            add_attributes(ET.SubElement(parent, f"{{{SVG_NS}}}circle", attrs), element, ["fill", "stroke", "stroke_width", "opacity"])
        elif kind == "ellipse":
            attrs.update({k: str(element[k]) for k in ("cx", "cy", "rx", "ry")})
            add_attributes(ET.SubElement(parent, f"{{{SVG_NS}}}ellipse", attrs), element, ["fill", "stroke", "stroke_width", "opacity"])
        elif kind in {"line", "arrow"}:
            attrs.update({k: str(element[k]) for k in ("x1", "y1", "x2", "y2")})
            node = ET.SubElement(parent, f"{{{SVG_NS}}}line", attrs)
            add_attributes(node, element, ["stroke", "stroke_width", "opacity", "stroke_dasharray"])
            if kind == "arrow":
                add_arrow_def(root, element)
                node.set("marker-end", f"url(#arrowhead-{eid})")
        elif kind in {"polyline", "polygon"}:
            attrs["points"] = " ".join(f"{p[0]},{p[1]}" for p in element["points"])
            node = ET.SubElement(parent, f"{{{SVG_NS}}}{kind}", attrs)
            add_attributes(node, element, ["fill", "stroke", "stroke_width", "opacity"])
        elif kind == "path":
            attrs["d"] = element["d"]
            node = ET.SubElement(parent, f"{{{SVG_NS}}}path", attrs)
            add_attributes(node, element, ["fill", "stroke", "stroke_width", "opacity"])
        else:
            raise FigureError(f"Unsupported element type {kind!r}.")
    return ET.ElementTree(root)


def render_browser_png(browser: str, svg_path: Path, png_path: Path, width: int, height: int) -> None:
    with tempfile.TemporaryDirectory(prefix="ga-browser-png-") as profile:
        wrapper = Path(profile) / "preview.html"
        uri = html.escape(svg_path.resolve().as_uri(), quote=True)
        wrapper.write_text(
            "<!doctype html><html><head><meta charset='utf-8'><style>"
            f"html,body{{margin:0;padding:0;width:{width}px;height:{height}px;overflow:hidden}}"
            f"img{{display:block;width:{width}px;height:{height}px}}</style></head><body>"
            f"<img src='{uri}' alt='Graphical abstract'></body></html>", encoding="utf-8"
        )
        command = [browser, "--headless", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
                   "--force-device-scale-factor=1", f"--user-data-dir={profile}",
                   f"--window-size={width},{height}", f"--screenshot={png_path}", wrapper.resolve().as_uri()]
        completed = subprocess.run(command, capture_output=True, text=True, timeout=90)
        if completed.returncode != 0 or not png_path.is_file():
            raise FigureError(f"Browser PNG export failed: {completed.stderr.strip()[-1000:]}")


def export_svg(svg_path: Path, png_path: Path, pdf_path: Path, width: int, height: int, dpi: int, renderer: str) -> str:
    pixel_width = max(1, round(width * dpi / 96))
    pixel_height = max(1, round(height * dpi / 96))
    selected = renderer
    if selected == "auto":
        selected = "cairosvg" if importlib.util.find_spec("cairosvg") else "browser"
    if selected == "cairosvg":
        if not importlib.util.find_spec("cairosvg"):
            raise FigureError("CairoSVG is not installed.")
        import cairosvg
        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), output_width=pixel_width, output_height=pixel_height)
        cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path), output_width=width, output_height=height)
        engine = "cairosvg"
    elif selected == "browser":
        browser = find_browser()
        if not browser:
            raise FigureError("No supported Chromium/Chrome/Edge executable was found.")
        render_browser_png(browser, svg_path, png_path, pixel_width, pixel_height)
        with tempfile.TemporaryDirectory(prefix="ga-browser-pdf-") as profile:
            wrapper = Path(profile) / "preview.html"
            uri = html.escape(svg_path.resolve().as_uri(), quote=True)
            wrapper.write_text(
                "<!doctype html><html><head><meta charset='utf-8'><style>"
                f"@page{{size:{width}px {height}px;margin:0}}html,body{{margin:0;padding:0;width:{width}px;height:{height}px;overflow:hidden}}"
                f"img{{display:block;width:{width}px;height:{height}px}}</style></head><body>"
                f"<img src='{uri}' alt='Graphical abstract'></body></html>", encoding="utf-8"
            )
            command = [browser, "--headless", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
                       f"--user-data-dir={profile}", "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", wrapper.resolve().as_uri()]
            completed = subprocess.run(command, capture_output=True, text=True, timeout=90)
            if completed.returncode != 0 or not pdf_path.is_file():
                raise FigureError(f"Browser PDF export failed: {completed.stderr.strip()[-1000:]}")
        engine = f"headless-browser:{Path(browser).name}"
    else:
        raise FigureError("Renderer must be auto, browser, or cairosvg.")
    from PIL import Image
    with Image.open(png_path) as image:
        image.save(png_path, dpi=(dpi, dpi))
    return engine


def make_thumbnail(png_path: Path, small_path: Path, scale: float, dpi: int) -> None:
    from PIL import Image
    with Image.open(png_path) as image:
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        resized = image.resize(size, Image.Resampling.LANCZOS)
        resized.save(small_path, dpi=(dpi, dpi))


def make_target(png_path: Path, target_path: Path, target_width: int, dpi: int) -> None:
    from PIL import Image
    with Image.open(png_path) as image:
        size = (target_width, max(1, round(image.height * target_width / image.width)))
        resized = image.resize(size, Image.Resampling.LANCZOS)
        resized.save(target_path, dpi=(dpi, dpi))


def geometry_snapshot(root: ET.Element) -> list:
    result = []
    for element in root.iter():
        if local_name(element) not in {"text", "tspan", "title", "desc", "metadata"}:
            result.append((element.tag, element.attrib.get("id"), tuple(sorted(element.attrib.items()))))
    return result


def text_snapshot(root: ET.Element) -> list:
    return [(element.attrib.get("id"), "".join(element.itertext())) for element in root.iter() if local_name(element) in {"text", "tspan"}]


def full_svg_snapshot(root: ET.Element) -> list:
    return [
        (element.tag, element.attrib.get("id"), tuple(sorted(element.attrib.items())), element.text or "")
        for element in root.iter()
    ]


def run_editability_probes(svg_path: Path, probe_dir: Path, spec: dict, renderer: str, dpi: int) -> dict:
    probe_dir.mkdir(parents=True, exist_ok=True)
    probe_spec = spec.get("probe", {})
    text_id = probe_spec.get("text_id")
    geometry_id = probe_spec.get("geometry_id")
    if not text_id or not geometry_id:
        raise FigureError("probe.text_id and probe.geometry_id are required for separate edit checks.")
    original = ET.parse(svg_path, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    original_root = original.getroot()
    original_geometry = geometry_snapshot(original_root)
    original_text = text_snapshot(original_root)
    text_probes = [("text_only", text_id)]
    for probe_name, key in (("value_only", "value_id"), ("legend_only", "legend_id")):
        extra_id = probe_spec.get(key)
        if extra_id:
            text_probes.append((probe_name, str(extra_id)))
    probe_sources = []
    for probe_name, target_id in text_probes:
        text_tree = ET.parse(svg_path, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
        text_targets = [e for e in text_tree.getroot().iter() if e.attrib.get("id") == target_id and local_name(e) == "text"]
        if len(text_targets) != 1:
            raise FigureError(f"{probe_name} probe target {target_id!r} did not match exactly one SVG text element.")
        tspans = [e for e in text_targets[0] if local_name(e) == "tspan"]
        target = tspans[0] if tspans else text_targets[0]
        target.text = (target.text or "") + " [edited]"
        text_probe_svg = probe_dir / f"{probe_name.replace('_', '-')}-probe.svg"
        text_tree.write(text_probe_svg, encoding="utf-8", xml_declaration=True)
        reparsed_text = ET.parse(text_probe_svg).getroot()
        text_only = geometry_snapshot(reparsed_text) == original_geometry and text_snapshot(reparsed_text) != original_text
        probe_sources.append((probe_name, text_probe_svg, text_only))
    geometry_tree = ET.parse(svg_path, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    geometry_targets = [e for e in geometry_tree.getroot().iter() if e.attrib.get("id") == geometry_id and local_name(e) in DRAWABLE]
    if len(geometry_targets) != 1:
        raise FigureError(f"Geometry probe target {geometry_id!r} did not match exactly one vector element.")
    target = geometry_targets[0]
    target.set("transform", (target.attrib.get("transform", "") + " translate(9 0)").strip())
    geometry_probe_svg = probe_dir / "geometry-only-probe.svg"
    geometry_tree.write(geometry_probe_svg, encoding="utf-8", xml_declaration=True)
    reparsed_geometry = ET.parse(geometry_probe_svg).getroot()
    geometry_only = text_snapshot(reparsed_geometry) == original_text and geometry_snapshot(reparsed_geometry) != original_geometry
    probe_sources.append(("geometry_only", geometry_probe_svg, geometry_only))
    width, height = int(spec["canvas"]["width"]), int(spec["canvas"]["height"])
    probe_scale = min(0.5, 96 / dpi)
    probe_width, probe_height = max(1, round(width * probe_scale)), max(1, round(height * probe_scale))
    results = []
    for name, source, content_passed in probe_sources:
        png_path = probe_dir / f"{name}-probe.png"
        if renderer == "cairosvg" or (renderer == "auto" and importlib.util.find_spec("cairosvg")):
            import cairosvg
            cairosvg.svg2png(url=str(source), write_to=str(png_path), output_width=probe_width, output_height=probe_height)
            engine = "cairosvg"
        else:
            browser = find_browser()
            if not browser:
                raise FigureError("No browser is available for edit-probe rendering.")
            render_browser_png(browser, source, png_path, probe_width, probe_height)
            engine = f"headless-browser:{Path(browser).name}"
        details = png_details(png_path)
        results.append({
            "name": name, "source": str(source), "rendered_png": str(png_path),
            "content_separation_passed": content_passed,
            "real_render_passed": details["nonwhite_fraction"] > 0.0001 and details["pixel_std"] > 0.001,
            "render_engine": engine
        })
    return {
        "schema_version": "editable-abstract-editability/v1",
        "status": "passed" if all(r["content_separation_passed"] and r["real_render_passed"] for r in results) else "failed",
        "text_target": text_id, "geometry_target": geometry_id,
        "value_target": probe_spec.get("value_id"), "legend_target": probe_spec.get("legend_id"),
        "original_svg_sha256": sha256_file(svg_path), "probes": results,
        "note": "Probe SVGs are QA copies, not scientifically valid revised abstracts. Label, numeric-value and legend probes are separate text-only edits with unchanged geometry."
    }


def mechanical_report(spec: dict, elements: list[dict], artifacts: dict, out_dir: Path, expected_layouts: dict) -> dict:
    checks = []
    svg_path = out_dir / artifacts["svg"]
    root = ET.parse(svg_path).getroot()
    ids = [e.attrib["id"] for e in root.iter() if e.attrib.get("id")]
    missing = sorted({e["id"] for e in elements} - set(ids))
    checks.append({"name": "mapped_element_ids_exist", "passed": not missing, "missing": missing})
    checks.append({"name": "element_ids_unique", "passed": len(ids) == len(set(ids))})
    actual_lines = ["".join(e.itertext()) for e in root.iter() if local_name(e) == "tspan"]
    expected_lines = [line for layout in expected_layouts.values() for line in layout["lines"]]
    missing_text = [line for line in expected_lines if line not in actual_lines]
    text_nodes = [e for e in root.iter() if local_name(e) == "text"]
    checks.append({"name": "labels_remain_live_svg_text", "passed": not missing_text and len(text_nodes) >= len(expected_layouts), "text_nodes": len(text_nodes), "missing_lines": missing_text})
    images = [e for e in root.iter() if local_name(e) == "image"]
    checks.append({"name": "no_raster_substitute", "passed": not images, "image_nodes": len(images)})
    shapes = [e for e in root.iter() if local_name(e) in DRAWABLE]
    checks.append({"name": "vector_shapes_present", "passed": len(shapes) > 0, "shape_nodes": len(shapes)})
    checks.append({"name": "evidence_quotes_checked", "passed": all(item.get("quote_check") == "passed" for item in spec["evidence"] if item.get("text_file")), "evidence_count": len(spec["evidence"])})
    artifact_hashes = {}
    for key in ("svg", "png", "small_png", "pdf", "target_png"):
        if key not in artifacts:
            continue
        path = out_dir / artifacts[key]
        if path.is_file():
            artifact_hashes[key] = sha256_file(path)
    dpi = int(spec.get("export", {}).get("dpi", 144))
    scale = float(spec.get("export", {}).get("shrink_scale", 0.5))
    main_dimensions = [round(spec["canvas"]["width"] * dpi / 96), round(spec["canvas"]["height"] * dpi / 96)]
    small_dimensions = [round(main_dimensions[0] * scale), round(main_dimensions[1] * scale)]
    target_width = spec.get("export", {}).get("target_width_px")
    target_dimensions = None
    if target_width:
        target_dimensions = [int(target_width), round(main_dimensions[1] * int(target_width) / main_dimensions[0])]
    raster_keys = ["png", "small_png", "pdf"] + (["target_png"] if "target_png" in artifacts else [])
    for key in raster_keys:
        path = out_dir / artifacts[key]
        checks.append({"name": f"{key}_exists", "passed": path.is_file()})
        if not path.is_file():
            continue
        if key == "pdf":
            checks.append({"name": "pdf_signature", "passed": path.read_bytes()[:8].startswith(b"%PDF-")})
        else:
            try:
                details = png_details(path)
                expected = {"png": main_dimensions, "small_png": small_dimensions, "target_png": target_dimensions}[key]
                dimensions_passed = [details["width_px"], details["height_px"]] == expected
                nonblank = details["nonwhite_fraction"] > 0.0001 and details["pixel_std"] > 0.001
                checks.append({"name": f"{key}_dimensions_and_nonblank", "passed": dimensions_passed and nonblank, "expected_dimensions": expected, "dimensions_passed": dimensions_passed, **details})
            except (ValueError, OSError, struct.error) as exc:
                checks.append({"name": f"{key}_readable", "passed": False, "error": str(exc)})
    return {
        "schema_version": "editable-abstract-validation/v1",
        "status": "passed" if all(check["passed"] for check in checks) else "failed",
        "checks": checks,
        "artifact_sha256": artifact_hashes,
        "minimum_font_check": "Validated against export.min_font_px and export.min_shrink_font_px before rendering.",
        "mechanical_limit": "Source quotation, XML, exact pixel dimensions and nonblank-export checks do not replace scientific and visual review."
    }


def standard_result(spec: dict, artifacts: dict, status: str, validation_name: str, editability_name: str | None) -> dict:
    sources = []
    for item in spec["evidence"]:
        sources.append({"evidence_id": item["id"], "source": item["source"], "locator": item["locator"], "quote": item.get("quote"), "element_ids": item["element_ids"], "claim_type": item.get("claim_type", "reported")})
    export_keys = ["svg", "png", "pdf", "small_png"] + (["target_png"] if "target_png" in artifacts else [])
    return {
        "case_id": spec["case_id"], "input_id": spec["case_id"], "status": status,
        "main_result": {"title": spec.get("title"), "summary": spec.get("summary")},
        "title": spec.get("title"), "summary": spec.get("summary"),
        "figure_svg": artifacts["svg"], "editable_source": artifacts["svg"],
        "figure_png": artifacts["png"], "figure_pdf": artifacts["pdf"], "small_png": artifacts["small_png"],
        "target_png": artifacts.get("target_png"),
        "exports": [artifacts[key] for key in export_keys],
        "source_mapping": artifacts["provenance"], "provenance": artifacts["provenance"],
        "export_checks": validation_name, "validation": validation_name,
        "editability_checks": editability_name,
        "sources": sources, "uncertainty": spec.get("uncertainty", []),
        "change_records": spec.get("changes", []), "changes": spec.get("changes", []),
        "source_version": spec.get("source_version"), "output_contract": spec.get("output_contract", {})
    }


def deep_merge(base, override):
    if isinstance(base, dict) and isinstance(override, dict):
        merged = copy.deepcopy(base)
        for key, value in override.items():
            merged[key] = deep_merge(merged[key], value) if key in merged else copy.deepcopy(value)
        return merged
    return copy.deepcopy(override)


def value_for_contract(key: str, original, standard: dict, path: str, issues: list[dict]):
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    aliases = {
        "caseid": "case_id", "inputid": "input_id", "status": "status", "mainresult": "main_result",
        "title": "title", "summary": "summary",
        "figuresvg": "figure_svg", "editablesource": "editable_source", "sourcesvg": "figure_svg", "svg": "figure_svg",
        "figurepng": "figure_png", "exportpng": "figure_png", "png": "figure_png", "smallpng": "small_png", "thumbnail": "small_png",
        "targetpng": "target_png", "targetsizepng": "target_png", "readabilitypng": "target_png",
        "figurepdf": "figure_pdf", "exportpdf": "figure_pdf", "pdf": "figure_pdf", "exports": "exports", "artifacts": "exports",
        "sourcemapping": "source_mapping", "provenance": "provenance", "sources": "sources", "evidence": "sources",
        "exportchecks": "export_checks", "renderreport": "validation", "validation": "validation", "editabilitychecks": "editability_checks",
        "uncertainty": "uncertainty", "limitations": "uncertainty", "changerecords": "change_records", "changes": "changes",
        "sourceversion": "source_version", "outputcontract": "output_contract"
    }
    candidate = standard.get(aliases[normalized]) if normalized in aliases else None
    if isinstance(original, dict):
        if not original and normalized in aliases and isinstance(candidate, dict):
            return copy.deepcopy(candidate)
        if not original:
            issues.append({"path": path or "/", "issue": "empty_required_object"})
        return {k: value_for_contract(k, v, standard, f"{path}/{k}", issues) for k, v in original.items()}
    if normalized in aliases:
        if original is None:
            return copy.deepcopy(candidate)
        if isinstance(original, list):
            if isinstance(candidate, list):
                return copy.deepcopy(candidate)
            issues.append({"path": path, "issue": "contract_type_mismatch", "expected": type(original).__name__, "produced": type(candidate).__name__})
            return copy.deepcopy(original)
        if original == "":
            if isinstance(candidate, str):
                return candidate
            issues.append({"path": path, "issue": "unknown_required_type", "produced_type": type(candidate).__name__})
            return original
        if type(original) is type(candidate):
            return copy.deepcopy(candidate)
        issues.append({"path": path, "issue": "contract_type_mismatch", "expected": type(original).__name__, "produced": type(candidate).__name__})
        return copy.deepcopy(original)
    if isinstance(original, list):
        if not original:
            issues.append({"path": path, "issue": "unresolved_required_list"})
        return [value_for_contract(str(index), item, standard, f"{path}/{index}", issues) for index, item in enumerate(original)]
    if original is None or original == "":
        issues.append({"path": path, "issue": "unresolved_required_field"})
    if isinstance(original, str) and original.strip().lower() in {"todo", "tbd", "required", "string", "object", "array", "path", "..."}:
        issues.append({"path": path, "issue": "placeholder_required_field", "placeholder": original})
    return copy.deepcopy(original)


def result_for_spec(spec: dict, artifacts: dict, status: str, validation_name: str, editability_name: str | None) -> tuple[dict, list[dict]]:
    standard = standard_result(spec, artifacts, status, validation_name, editability_name)
    overrides = spec.get("contract_values")
    contract = deep_merge(spec.get("output_contract", {}), overrides) if overrides else copy.deepcopy(spec.get("output_contract", {}))
    issues: list[dict] = []
    if isinstance(contract, dict) and contract:
        result = {key: value_for_contract(key, value, standard, f"/{key}", issues) for key, value in contract.items()}
        for key, value in standard.items():
            result.setdefault(key, value)
    elif isinstance(contract, list) and contract:
        result = {str(key): value_for_contract(str(key), None, standard, f"/{key}", issues) for key in contract}
        for key, value in standard.items():
            result.setdefault(key, value)
    else:
        result = standard
    result["contract_issues"] = issues
    if issues and result.get("status") == "passed":
        result["status"] = "partial"
    return result, issues


def render(spec_path: Path, out_dir: Path, probe_dir: Path, renderer: str, overwrite: bool) -> None:
    spec = read_json(spec_path)
    case_path_value = spec.get("case_file")
    case_file_resolved = None
    if case_path_value:
        case_file_resolved = resolve_file(spec_path, case_path_value)
        case = read_json(case_file_resolved)
        case_id = find_key(case, "case_id")
        if case_id and case_id != spec.get("case_id"):
            raise FigureError(f"case_id mismatch: spec={spec.get('case_id')!r}, case={case_id!r}.")
        contract = find_key(case, "output_contract")
        if contract is not None:
            spec["output_contract"] = contract
        spec.pop("case_file", None)
    elements, font, computed = validate_spec(spec, spec_path)
    spec.setdefault("style", {})["selected_font"] = font["name"]
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = spec.get("output_stem", "graphical_abstract")
    safe_id(stem, "output_stem")
    artifacts = {key: f"{stem}{suffix}" for key, suffix in (("svg", ".svg"), ("png", ".png"), ("pdf", ".pdf"), ("small_png", ".small.png"), ("provenance", ".provenance.json"), ("validation", ".validation.json"), ("editability", ".editability.json"), ("reproduce", ".reproduce.json"))}
    target_width = spec.get("export", {}).get("target_width_px")
    if target_width is not None:
        target_width = int(number(target_width, "export.target_width_px", minimum=50))
        if target_width > 6000:
            raise FigureError("export.target_width_px must be between 50 and 6000 pixels.")
        artifacts["target_png"] = f"{stem}.target.png"
        spec["export"]["target_width_px"] = target_width
    targets = [out_dir / name for name in artifacts.values()] + [out_dir / "result.json"]
    if not overwrite:
        existing = [str(path) for path in targets if path.exists()]
        if existing:
            raise FigureError("Refusing to overwrite existing outputs: " + ", ".join(existing))
    tree = build_svg(spec, elements, computed["layouts"])
    svg_path = out_dir / artifacts["svg"]
    tree.write(svg_path, encoding="utf-8", xml_declaration=True, short_empty_elements=True)
    write_json(out_dir / artifacts["reproduce"], spec)
    dpi = int(spec.get("export", {}).get("dpi", 144))
    if not 72 <= dpi <= 600:
        raise FigureError("export.dpi must be between 72 and 600.")
    provenance = {
        "schema_version": "editable-graphical-abstract-provenance/v1",
        "tool": {"name": "abstract_tool.py", "version": TOOL_VERSION},
        "runtime": {"python": platform.python_version()}, "case_id": spec["case_id"],
        "case_file": str(case_file_resolved) if case_file_resolved else None,
        "source_version": spec.get("source_version"), "artifacts": artifacts,
        "font": font, "export": {"dpi": dpi, "color_space": "RGB; no CMYK conversion claimed", "shrink_scale": spec.get("export", {}).get("shrink_scale", 0.5)},
        "evidence": spec["evidence"], "text_layouts": computed["layouts"], "element_boxes": computed["boxes"],
        "data_mappings": [
            {"element_id": e["id"], "type": e["type"], "role": e.get("role"), "evidence": e.get("evidence", []),
             "value": e.get("value"), "max_value": e.get("max_value"), "text": e.get("text")}
            for e in elements if e.get("role") == "data" or e.get("type") == "bar"
        ],
        "changes": spec.get("changes", []), "uncertainty": spec.get("uncertainty", []),
        "reproduce_spec": artifacts["reproduce"], "visual_review": "not yet supplied"
    }
    write_json(out_dir / artifacts["provenance"], provenance)
    export_error = None
    try:
        engine = export_svg(svg_path, out_dir / artifacts["png"], out_dir / artifacts["pdf"], int(spec["canvas"]["width"]), int(spec["canvas"]["height"]), dpi, renderer)
        make_thumbnail(out_dir / artifacts["png"], out_dir / artifacts["small_png"], float(provenance["export"]["shrink_scale"]), dpi)
        if "target_png" in artifacts:
            make_target(out_dir / artifacts["png"], out_dir / artifacts["target_png"], int(spec["export"]["target_width_px"]), dpi)
            provenance["export"]["target_width_px"] = int(spec["export"]["target_width_px"])
        provenance["export"]["engine"] = engine
        editability = run_editability_probes(svg_path, probe_dir, spec, renderer, dpi)
        write_json(out_dir / artifacts["editability"], editability)
        provenance["editability_status"] = editability["status"]
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        export_error = str(exc)
        provenance["export_error"] = export_error
    write_json(out_dir / artifacts["provenance"], provenance)
    report = mechanical_report(spec, elements, artifacts, out_dir, computed["layouts"])
    if export_error:
        report["status"] = "failed"
        report["export_error"] = export_error
    if provenance.get("editability_status") != "passed":
        report["status"] = "failed"
        report["editability_error"] = "Separate edit probes did not all pass; inspect the editability report/probe directory."
    write_json(out_dir / artifacts["validation"], report)
    status = "awaiting_visual_review" if report["status"] == "passed" else "partial"
    result, contract_issues = result_for_spec(spec, artifacts, status, artifacts["validation"], artifacts["editability"] if (out_dir / artifacts["editability"]).exists() else None)
    result["contract_issues"] = contract_issues
    result["reader_review"] = "not yet supplied"
    write_json(out_dir / "result.json", result)
    print(json.dumps({"status": status, "svg": str(svg_path), "validation": str(out_dir / artifacts['validation'])}, ensure_ascii=False))
    if export_error:
        raise FigureError(export_error)


def review_reader_comprehension(review: dict, report: dict) -> list[str]:
    """Validate the record of an independent reader who saw only the reduced image.

    The program cannot read the figure for a human. It therefore checks that the
    submitted record is complete and bound to the exact reduced artifact, and the
    agent remains responsible for the reader actually having answered the questions.
    """
    failures = []
    if review.get("passed") is not True:
        failures.append("passed is not true")
    for key in ("independent_reader", "only_reduced_image", "target_png_inspected"):
        if review.get(key) is not True:
            failures.append(f"{key} is not true")
    for key in ("reviewer", "research_object", "main_findings", "applicability_conditions",
                "source_comparison", "observed_misread", "revision_made",
                "post_revision_recheck", "terminology_check", "claim_calibration_check"):
        value = review.get(key)
        if isinstance(value, str):
            present = bool(value.strip())
        elif isinstance(value, list):
            present = bool(value) and all(str(item).strip() for item in value)
        else:
            present = False
        if not present:
            failures.append(f"{key} is missing")
    reduced = review.get("reduced_artifact")
    if reduced not in {"target_png", "small_png"}:
        failures.append("reduced_artifact must be target_png or small_png")
    else:
        expected = report["artifact_sha256"].get(reduced)
        hashes = review.get("artifact_sha256")
        if not expected:
            failures.append(f"{reduced} was not exported; set export.target_width_px and re-render")
        elif not isinstance(hashes, dict) or hashes.get(reduced) != expected:
            failures.append(f"artifact_sha256.{reduced} does not match the image shown to the reader")
    return failures


def verify(provenance_path: Path, review_path: Path, out_path: Path, probe_dir: Path, renderer: str, reader_path: Path) -> None:
    provenance = read_json(provenance_path)
    out_dir = provenance_path.parent
    spec = read_json(out_dir / provenance["reproduce_spec"])
    elements, _, computed = validate_spec(spec, out_dir / provenance["reproduce_spec"])
    report = mechanical_report(spec, elements, provenance["artifacts"], out_dir, computed["layouts"])
    canonical = build_svg(spec, elements, computed["layouts"])
    current = ET.parse(out_dir / provenance["artifacts"]["svg"]).getroot()
    canonical_match = full_svg_snapshot(canonical.getroot()) == full_svg_snapshot(current)
    report["checks"].append({"name": "svg_matches_reproduce_spec", "passed": canonical_match})
    if not canonical_match:
        report["status"] = "failed"

    editability_name = provenance["artifacts"]["editability"]
    editability = run_editability_probes(out_dir / provenance["artifacts"]["svg"], probe_dir, spec, renderer, int(spec.get("export", {}).get("dpi", 144)))
    editability_passed = (
        editability.get("status") == "passed"
        and editability.get("original_svg_sha256") == sha256_file(out_dir / provenance["artifacts"]["svg"])
    )
    write_json(out_dir / editability_name, editability)
    report["editability_status"] = "passed" if editability_passed else "failed"
    if not editability_passed:
        report["status"] = "failed"

    review = read_json(review_path)
    failures = []
    required_flags = ("main_png_inspected", "small_png_inspected", "pdf_render_inspected", "edit_probes_inspected")
    if not review.get("passed"):
        failures.append("passed is not true")
    for key in required_flags:
        if review.get(key) is not True:
            failures.append(f"{key} is not true")
    if not str(review.get("reviewer", "")).strip():
        failures.append("reviewer is missing")
    if not isinstance(review.get("inspected_files"), list) or not review["inspected_files"]:
        failures.append("inspected_files is empty")
    required_checks = ("scientific_content", "small_label_readability", "clipping_and_overlap", "pdf_appearance", "separate_editability")
    checks = review.get("checks")
    if not isinstance(checks, dict):
        failures.append("checks object is missing")
    else:
        for key in required_checks:
            if not checks.get(key):
                failures.append(f"checks.{key} is missing")
    review_hashes = review.get("artifact_sha256")
    if not isinstance(review_hashes, dict):
        failures.append("artifact_sha256 is missing")
    else:
        for key in ("png", "small_png", "pdf"):
            expected = report["artifact_sha256"].get(key)
            if not expected or review_hashes.get(key) != expected:
                failures.append(f"artifact_sha256.{key} does not match the inspected artifact")
    visual_passed = not failures
    report["visual_review"] = {"passed": visual_passed, "failures": failures, "review": review}
    if not visual_passed:
        report["status"] = "failed"
    if any(not check["passed"] for check in report["checks"]):
        report["status"] = "failed"

    reader_review = read_json(reader_path)
    reader_failures = review_reader_comprehension(reader_review, report)
    report["reader_review"] = {"passed": not reader_failures, "failures": reader_failures, "review": reader_review}
    if reader_failures:
        report["status"] = "failed"

    preliminary_status = "passed" if report["status"] == "passed" else "partial"
    result, contract_issues = result_for_spec(spec, provenance["artifacts"], preliminary_status, out_path.name, editability_name)
    result["reader_review"] = reader_path.name
    result["comprehension_status"] = "passed" if not reader_failures else "failed"
    if contract_issues:
        report["status"] = "failed"
        report["contract_issues"] = contract_issues
        result["status"] = "partial"
    provenance["visual_review"] = review
    provenance["reader_review"] = reader_review
    provenance["independent_editability"] = editability
    write_json(provenance_path, provenance)
    write_json(out_path, report)
    write_json(out_dir / "result.json", result)
    status = result["status"]
    print(json.dumps({"status": status, "result": str(out_dir / 'result.json'), "validation": str(out_path)}, ensure_ascii=False))
    if status != "passed":
        raise FigureError("Independent verification, visual review, or output-contract validation did not pass.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    render_parser = subparsers.add_parser("render", help="Render SVG/PNG/PDF, a reduced PNG and edit probes.")
    render_parser.add_argument("--spec", type=Path, required=True)
    render_parser.add_argument("--out", type=Path, required=True)
    render_parser.add_argument("--probe-dir", type=Path, required=True)
    render_parser.add_argument("--renderer", choices=("auto", "browser", "cairosvg"), default="auto")
    render_parser.add_argument("--overwrite", action="store_true")
    verify_parser = subparsers.add_parser("verify", help="Recheck retained artifacts after actual visual inspection.")
    verify_parser.add_argument("--provenance", type=Path, required=True)
    verify_parser.add_argument("--visual-review", type=Path, required=True)
    verify_parser.add_argument("--out", type=Path, required=True)
    verify_parser.add_argument("--probe-dir", type=Path, required=True)
    verify_parser.add_argument("--renderer", choices=("auto", "browser", "cairosvg"), default="auto")
    verify_parser.add_argument("--reader-review", type=Path, required=True,
                               help="Record of an independent reader who answered object/finding/conditions from the reduced image only.")
    args = parser.parse_args()
    try:
        if args.command == "render":
            render(args.spec.resolve(), args.out.resolve(), args.probe_dir.resolve(), args.renderer, args.overwrite)
        else:
            verify(args.provenance.resolve(), args.visual_review.resolve(), args.out.resolve(), args.probe_dir.resolve(), args.renderer, args.reader_review.resolve())
    except (ValueError, OSError, KeyError, TypeError, ET.ParseError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
