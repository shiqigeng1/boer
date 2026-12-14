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

TOOL_VERSION = "1.4.2"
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


VALUE_PATTERN = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}")


def resolve_values(spec: dict) -> dict:
    """Resolve the source-bound value table used by text, bars and data-positioned markers."""
    raw_values = spec.get("values", {})
    if not isinstance(raw_values, dict):
        raise FigureError("values must be an object keyed by value name.")
    resolved = {}
    for key, item in raw_values.items():
        safe_id(key, "value key")
        fmt, evidence, raw = "{:g}", None, item
        if isinstance(item, dict):
            raw = item.get("value")
            fmt = item.get("format", "{:g}")
            evidence = item.get("evidence")
        if isinstance(item,dict) and "derive" in item:
            op,left,right = item["derive"]
            if left not in resolved or right not in resolved or op not in ("difference","ratio") or "value" in item:
                raise FigureError(f"{key} needs difference/ratio and two earlier keys, without a cached value.")
            a,b=resolved[left]["value"],resolved[right]["value"]
            if op=="ratio" and b==0:
                raise FigureError("Undefined ratio with a zero reference.")
            raw=a-b if op=="difference" else a/b
        numeric = number(raw, f"values.{key}")
        try:
            text = fmt.format(numeric)
        except (ValueError, IndexError) as exc:
            raise FigureError(f"values.{key}: invalid format {fmt!r}.") from exc
        resolved[key] = {"value": numeric, "format": fmt, "text": text, "evidence": evidence}
    return resolved


def substitute_values(text, resolved: dict, label: str) -> str:
    def replace(match):
        key = match.group(1)
        if key not in resolved:
            raise FigureError(f"{label}: unknown value key {key!r}.")
        return resolved[key]["text"]
    return VALUE_PATTERN.sub(replace, str(text))


def numeric_field(element: dict, field: str, resolved: dict, minimum: float | None = None) -> float:
    raw = element.get(field)
    if isinstance(raw, str):
        key = VALUE_PATTERN.fullmatch(raw.strip())
        if key and key[1] in resolved:
            raw = resolved[key[1]]["value"]  # geometry never depends on display rounding
        else:
            raw = substitute_values(raw, resolved, f"{element.get('id')}.{field}")
    return number(raw, f"{element.get('id')} {field}", minimum)


def data_to_pixel(spec: dict, element: dict, field: str, resolved: dict) -> float:
    axis = spec.get("data_axis")
    if not isinstance(axis, dict):
        raise FigureError(f"{element['id']}: {field} requires a data_axis object.")
    value = numeric_field(element, field, resolved)
    v_min = number(axis.get("value_min"), "data_axis.value_min")
    v_max = number(axis.get("value_max"), "data_axis.value_max")
    p_min = number(axis.get("pixel_min"), "data_axis.pixel_min")
    p_max = number(axis.get("pixel_max"), "data_axis.pixel_max")
    if v_max <= v_min or p_max <= p_min:
        raise FigureError("data_axis requires increasing value and pixel ranges.")
    if not v_min <= value <= v_max:
        raise FigureError(f"{element['id']}: {field} value {value:g} lies outside the declared data_axis range.")
    return round(p_min + (value - v_min) * (p_max - p_min) / (v_max - v_min), 4)


def binding_map(spec: dict) -> dict:
    """Map each value key to the title/panel/element locations it drives."""
    bindings: dict[str, list[str]] = {}

    def record(text, location):
        if not isinstance(text, str):
            return
        for key in VALUE_PATTERN.findall(text):
            bindings.setdefault(key, []).append(location)

    record(spec.get("title"), "main-title")
    record(spec.get("title"), "figure-title")
    record(spec.get("summary"), "figure-description")
    record(spec.get("subtitle"), "main-subtitle")
    record(spec.get("toc_text"), "toc_text")
    for panel in spec.get("panels", []):
        record(panel.get("title"), f"panel-title-{panel.get('id')}")
    for element in spec.get("elements", []):
        eid = element.get("id")
        record(element.get("text"), eid)
        for field in ("value", "max_value", "cx_data", "x1_data", "x2_data"):
            record(element.get(field), eid)
    return bindings


def export_geometry(spec: dict) -> dict:
    """Translate canvas and optional physical journal size into exact raster targets."""
    export = spec.get("export", {})
    dpi = int(number(export.get("dpi", 144), "export.dpi", 72))
    if dpi > 600:
        raise FigureError("export.dpi must be between 72 and 600.")
    canvas_w = number(spec["canvas"]["width"], "canvas.width", 1)
    canvas_h = number(spec["canvas"]["height"], "canvas.height", 1)
    shrink = float(number(export.get("shrink_scale", 0.5), "export.shrink_scale", 0.1))
    geometry = {"canvas": [canvas_w, canvas_h], "shrink_scale": shrink, "dpi": dpi}
    physical = export.get("physical")
    if physical:
        width_cm = number(physical.get("width_cm"), "export.physical.width_cm", 0.5)
        height_cm = number(physical.get("height_cm"), "export.physical.height_cm", 0.5)
        production_dpi = int(number(physical.get("production_dpi", 600), "production_dpi", 72))
        display_dpi = int(number(physical.get("display_dpi", 96), "display_dpi", 36))
        main = [round(width_cm / 2.54 * production_dpi), round(height_cm / 2.54 * production_dpi)]
        display = [round(width_cm / 2.54 * display_dpi), round(height_cm / 2.54 * display_dpi)]
        if abs(main[0] / main[1] - canvas_w / canvas_h) > 0.01:
            raise FigureError("Canvas aspect ratio does not match export.physical dimensions.")
        geometry.update({
            "main": main, "png_dpi": production_dpi, "display": display, "display_dpi": display_dpi,
            "small": [round(main[0] * shrink), round(main[1] * shrink)],
            "physical": {"width_cm": width_cm, "height_cm": height_cm, "production_dpi": production_dpi,
                         "display_dpi": display_dpi,
                         "min_display_font_px": float(number(physical.get("min_display_font_px", 9), "min_display_font_px", 1))},
        })
    else:
        main = [round(canvas_w * dpi / 96), round(canvas_h * dpi / 96)]
        geometry.update({"main": main, "png_dpi": dpi, "display": None,
                         "small": [round(main[0] * shrink), round(main[1] * shrink)], "physical": None})
    if export.get("target_width_px"):
        target = int(number(export["target_width_px"], "export.target_width_px", 50))
        geometry["target"] = [target, round(geometry["main"][1] * target / geometry["main"][0])]
    else:
        geometry["target"] = None
    return geometry


def auto_elements(spec: dict) -> list[dict]:
    elements = copy.deepcopy(spec.get("elements", []))
    if not isinstance(elements, list):
        raise FigureError("elements must be a list.")
    resolved_values = resolve_values(spec)
    for element in elements:
        if element.get("type") == "text" and isinstance(element.get("text"), str):
            element["text"] = substitute_values(element["text"], resolved_values, element.get("id"))
        for field, target in (("cx_data", "cx"), ("x1_data", "x1"), ("x2_data", "x2")):
            if field in element:
                element[target] = data_to_pixel(spec, element, field, resolved_values)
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
                "id": f"panel-title-{pid}", "type": "text", "text": substitute_values(panel["title"], resolved_values, f"panel-title-{pid}"),
                "x": x + panel.get("title_pad", 22), "y": y + panel.get("title_y", 18),
                "width": width - 2 * panel.get("title_pad", 22),
                "size": panel.get("title_size", 25), "weight": "bold",
                "fill": panel.get("accent", "#12304A"), "role": panel.get("title_role", "decorative"),
                "evidence": panel.get("title_evidence", []), "layer": "text"
            })
    return generated + elements


def choose_covering_font(style, texts):
    name, path = choose_font(style)
    try:
        check_glyphs(path,texts)
    except FigureError:
        from figure_tool import FONT_CANDIDATES
        for family in style.get("font_families") or FONT_CANDIDATES:
            try:
                candidate, filename = choose_font({"font_families":[family]})
                check_glyphs(filename,texts)
                return candidate,filename
            except FigureError:
                continue
        raise
    return name,path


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
    if not isinstance(spec.get("panels", []), list):
        raise FigureError("panels must be a list if supplied.")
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
    resolved_values = resolve_values(spec)
    templates = {}
    for field in ("title", "subtitle", "summary", "toc_text"):
        if isinstance(spec.get(field), str) and VALUE_PATTERN.search(spec[field]):
            templates[field] = spec[field]
            spec[field] = substitute_values(spec[field], resolved_values, field)
    if templates:
        spec["_templates"] = templates
    toc_limit = spec.get("toc_text_max_chars")
    if toc_limit is not None and isinstance(spec.get("toc_text"), str):
        if len(spec["toc_text"]) > int(toc_limit):
            raise FigureError(f"toc_text has {len(spec['toc_text'])} characters, exceeding the journal limit of {toc_limit}.")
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
            family,path = choose_covering_font(style,[str(element["text"])])
            element["font_family"] = family
            layouts[element["id"]] = text_layout(element, path, family)
            check_glyphs(layouts[element["id"]]["font_path"],layouts[element["id"]]["lines"])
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
    geometry = export_geometry(spec)
    if geometry["target"]:
        floor = number(export.get("min_target_font_px", 9), "min_target_font_px", 1)
        scale = geometry["target"][0] / width
        tiny = {key: round(layout["size"]*scale,2) for key,layout in layouts.items() if layout["size"]*scale < floor-1e-6}
        if tiny:
            raise FigureError(f"Text below {floor:g}px at actual target width: {tiny}. Shorten labels before enlarging.")
    if geometry["physical"]:
        display_scale = geometry["display"][0] / geometry["canvas"][0]
        floor = geometry["physical"]["min_display_font_px"]
        too_small = [{"element": element["id"], "display_px": round(layouts[element["id"]]["size"] * display_scale, 2)}
                     for element in elements if element.get("type") == "text"
                     and layouts[element["id"]]["size"] * display_scale < floor]
        if too_small:
            raise FigureError(f"Text below the {floor:g}px display floor at {geometry['display'][0]}px width: {too_small[:6]}")
    if spec.get("contrast_managed"):
        import observations as obs
        binding = spec["observations"]
        for k in ("focus", "reference"):
            if obs.num(resolved_values[k]["value"]) != obs.num(binding[k]["value"]):
                raise FigureError("Value contradicts selected cell. Rebuild from authoring.json.")
        with tempfile.TemporaryDirectory() as tmp:
            job = dict(binding, source=binding["document"])
            for k in ("focus", "reference"):
                item=binding[k]
                job[k]={a:item[a] for a in ("label","value","quote","locator") if not binding["table"] or a in ("label","value")}
                if not binding["table"]:
                    job[k]["locator"]="L"+str(item["line"])
            check=obs.resolve(job,Path("."),Path(tmp))
            if any(check[k]!=binding[k] for k in ("focus","reference","sha256","difference","difference_unit")):
                raise FigureError("Observation ledger differs from source. Rebuild the comparison.")
        expected = {"focus-name":binding["focus"]["label"],"reference-name":binding["reference"]["label"],
                    "difference":binding["difference"]+" "+binding["difference_unit"]}
        a,b = [obs.num(binding[k]["value"]) for k in ("focus","reference")]
        expected["finding"] = expected["focus-name"]+(" > " if a>b else " < " if a<b else " = ")+expected["reference-name"]
        for k in ("focus","reference"):
            expected[k+"-value"] = format(obs.num(binding[k]["value"]),"f")
        if any(" ".join(layouts[k]["lines"])!=v for k,v in expected.items()):
            raise FigureError("Displayed comparison disagrees with source.")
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
    if not spec.get("contrast_managed"):
        # Detect inverted name-value pairs even in free scenes with an inline record.
        import observations as obs
        for key,entry in spec.get("values",{}).items():
            if not isinstance(entry,dict) or "derive" in entry:
                continue
            proof = evidence_by_id.get(entry.get("evidence"),{})
            quoted = obs.norm(proof.get("quote",""))
            if not quoted:
                continue
            label=entry.get("source_label",key)
            pair=r"(?<!\w)"+re.escape(label)+r"(?:\s*[:=]\s*|\s+)("+obs.NUM+r")(?=$|[\s%;,])"
            hits=re.findall(pair,quoted)
            if entry.get("source_label") or re.fullmatch(r"(?:[A-Za-z][\w-]*\s+"+obs.NUM+r"%?\s*){2,}",quoted):
                if hits or entry.get("source_label"):
                    if len(hits)!=1 or obs.num(hits[0])!=obs.num(entry["value"]):
                        raise FigureError(key+": verify named observation in the quoted record.")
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
    length = max(14, min(54, float(element.get("stroke_width", 3))*4))
    marker = ET.SubElement(defs, f"{{{SVG_NS}}}marker", {
        "id": f"arrowhead-{element['id']}", "markerWidth": str(length), "markerHeight": str(length), "viewBox":"0 0 14 14",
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
                resolved_values = resolve_values(spec)
                value = numeric_field(element, "value", resolved_values, 0)
                maximum = numeric_field(element, "max_value", resolved_values, 0.000001)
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


def export_svg(svg_path: Path, png_path: Path, pdf_path: Path, width: int, height: int, dpi: int, renderer: str,
               pixel_size: list | None = None, png_dpi: int | None = None, physical=None) -> str:
    pixel_width = max(1, round(width * dpi / 96)) if pixel_size is None else int(pixel_size[0])
    pixel_height = max(1, round(height * dpi / 96)) if pixel_size is None else int(pixel_size[1])
    if physical:
        width, height = [physical[k] * 96/2.54 for k in ("width_cm","height_cm")]
    selected = renderer
    if selected == "auto":
        selected = "cairosvg" if importlib.util.find_spec("cairosvg") else "browser"
    if selected == "cairosvg" and renderer == "auto":
        try:
            import cairosvg
        except (ImportError, OSError):
            selected = "browser"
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
        image.save(png_path, dpi=(png_dpi or dpi, png_dpi or dpi))
    return engine


def make_thumbnail(png_path: Path, small_path: Path, scale: float, dpi: int) -> None:
    from PIL import Image
    with Image.open(png_path) as image:
        size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        resized = image.resize(size, Image.Resampling.LANCZOS)
        resized.save(small_path, dpi=(dpi, dpi))


def make_exact(png_path: Path, out_path: Path, size: list, dpi: int) -> None:
    from PIL import Image
    with Image.open(png_path) as image:
        resized = image.resize((int(size[0]), int(size[1])), Image.Resampling.LANCZOS)
        resized.save(out_path, dpi=(dpi, dpi))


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
        # Keep probe copies within the existing text slot. Never publish probe values.
        old = target.text or ""
        if not old:
            raise FigureError(f"Empty probe line on {target_id}. Select a visible text line.")
        digit = re.search(r"[0-9](?!.*[0-9])", old)
        if digit and probe_name=="value_only":
            i = digit.start()
            target.text = old[:i] + ("8" if old[i]!="8" else "0") + old[i+1:]
        else:
            target.text = ("X" if len(old)>1 else ".") + old[2:]
            if target.text==old:
                target.text = "-"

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
    for key in ("svg", "png", "small_png", "pdf", "target_png", "display_png"):
        if key not in artifacts:
            continue
        path = out_dir / artifacts[key]
        if path.is_file():
            artifact_hashes[key] = sha256_file(path)
    geometry = export_geometry(spec)
    main_dimensions = geometry["main"]
    small_dimensions = geometry["small"]
    target_dimensions = geometry["target"]
    display_dimensions = geometry["display"]
    raster_keys = ["png", "small_png", "pdf"] + [key for key in ("target_png", "display_png") if key in artifacts]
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
                expected = {"png": main_dimensions, "small_png": small_dimensions,
                            "target_png": target_dimensions, "display_png": display_dimensions}[key]
                dimensions_passed = [details["width_px"], details["height_px"]] == expected
                nonblank = details["nonwhite_fraction"] > 0.0001 and details["pixel_std"] > 0.001
                checks.append({"name": f"{key}_dimensions_and_nonblank", "passed": dimensions_passed and nonblank, "expected_dimensions": expected, "dimensions_passed": dimensions_passed, **details})
            except (ValueError, OSError, struct.error) as exc:
                checks.append({"name": f"{key}_readable", "passed": False, "error": str(exc)})
    if target_dimensions:
        floor = float(spec["export"].get("min_target_font_px", 9))
        sizes = {key: round(item["size"] * target_dimensions[0] / geometry["canvas"][0], 2)
                 for key, item in expected_layouts.items()}
        checks.append({"name":"target_font_floor", "passed": min(sizes.values()) >= floor,
                       "floor":floor, "sizes":sizes})
    if geometry["physical"]:
        floor = geometry["physical"]["min_display_font_px"]
        scale = display_dimensions[0] / geometry["canvas"][0]
        sizes = [{"element": eid, "display_px": round(layout["size"] * scale, 2)}
                 for eid, layout in expected_layouts.items()]
        checks.append({"name": "display_width_font_floor", "passed": all(item["display_px"] >= floor for item in sizes),
                       "display_width_px": display_dimensions[0], "floor_px": floor, "text_sizes": sizes})
        checks.append({"name": "physical_export_recorded", "passed": True, **geometry["physical"]})
    return {
        "schema_version": "editable-abstract-validation/v1",
        "status": "passed" if all(check["passed"] for check in checks) else "failed",
        "checks": checks,
        "artifact_sha256": artifact_hashes,
        "export_geometry": {key: geometry[key] for key in ("main", "small", "target", "display", "png_dpi")},
        "minimum_font_check": "Validated against export.min_font_px, export.min_shrink_font_px and the physical display-width floor before rendering.",
        "mechanical_limit": "Source quotation, XML, exact pixel dimensions and nonblank-export checks do not replace scientific and visual review."
    }


def standard_result(spec: dict, artifacts: dict, status: str, validation_name: str, editability_name: str | None) -> dict:
    sources = []
    for item in spec["evidence"]:
        sources.append({"evidence_id": item["id"], "source": item["source"], "locator": item["locator"], "quote": item.get("quote"), "element_ids": item["element_ids"], "claim_type": item.get("claim_type", "reported")})
    export_keys = ["svg", "png", "pdf", "small_png"] + [key for key in ("target_png", "display_png") if key in artifacts]
    return {
        "case_id": spec["case_id"], "input_id": spec["case_id"], "status": status,
        "main_result": {"title": spec.get("title"), "summary": spec.get("summary")},
        "title": spec.get("title"), "summary": spec.get("summary"),
        "figure_svg": artifacts["svg"], "editable_source": artifacts["svg"],
        "figure_png": artifacts["png"], "figure_pdf": artifacts["pdf"], "small_png": artifacts["small_png"],
        "target_png": artifacts.get("target_png"),
        "display_png": artifacts.get("display_png"),
        "values": {key: {"value": item["value"], "text": item["text"], "evidence": item["evidence"]}
                   for key, item in resolve_values(spec).items()},
        "toc_text": spec.get("toc_text"),
        "toc_text_characters": len(spec["toc_text"]) if isinstance(spec.get("toc_text"), str) else None,
        "physical_export": export_geometry(spec)["physical"],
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
        "editablesvg": "figure_svg", "figuresvg": "figure_svg", "editablesource": "editable_source", "sourcesvg": "figure_svg", "svg": "figure_svg",
        "figurepng": "figure_png", "exportpng": "figure_png", "png": "figure_png", "smallpng": "small_png", "thumbnail": "target_png" if standard.get("target_png") else "small_png",
        "targetpng": "target_png", "targetsizepng": "target_png", "readabilitypng": "target_png",
        "displaypng": "display_png", "displaywidthpng": "display_png", "thumbnaildisplay": "display_png",
        "toctext": "toc_text", "graphicalabstracttext": "toc_text", "values": "values", "physicalexport": "physical_export",
        "figurepdf": "figure_pdf", "exportpdf": "figure_pdf", "pdf": "figure_pdf", "exports": "exports", "artifacts": "exports",
        "sourcemapping": "source_mapping", "provenance": "provenance", "sources": "sources", "evidence": "sources",
        "exportchecks": "export_checks", "renderreport": "validation", "validation": "validation", "editabilitychecks": "editability_checks",
        "uncertainty": "uncertainty", "limitations": "uncertainty", "changerecords": "change_records", "changes": "changes",
        "sourceversion": "source_version", "outputcontract": "output_contract"
    }
    candidate = standard.get(aliases[normalized]) if normalized in aliases else None
    if isinstance(original,str) and normalized in aliases:
        if original.lower() in ("object","array","string","path","integer","number","boolean"):
            types={"object":(dict,), "array":(list,), "string":(str,), "path":(str,), "boolean":(bool,),
                   "integer":(int,), "number":(float,int)}
            if type(candidate) not in types[original.lower()]:
                issues.append({"path":path,"issue":"descriptor_type_mismatch","expected":original})
            return copy.deepcopy(candidate)
        if re.fullmatch(r"[^\n]+\.(?:svg|png|pdf|json|csv|pptx|md|txt)",original,re.I) and candidate!=original:
            issues.append({"path":path,"issue":"requested_filename_differs","requested":original,"actual":candidate})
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
    contract = copy.deepcopy(spec.get("output_contract", {}))
    issues: list[dict] = []
    if isinstance(contract, list) and all(isinstance(k,str) for k in contract):
        contract = dict.fromkeys(contract)
    def apply_fields(original, proposed, path):
        if isinstance(original,dict) and isinstance(proposed,dict):
            merged = copy.deepcopy(original)
            for k,v in proposed.items():
                merged[k] = apply_fields(original.get(k), v, f"{path}/{k}")
            return merged
        if isinstance(original,str) and original.lower() in ("object","array","string","path","integer","number","boolean"):
            types={"object":(dict,), "array":(list,), "string":(str,), "path":(str,), "boolean":(bool,),
                   "integer":(int,), "number":(float,int)}
            if type(proposed) in types[original.lower()]:
                return proposed
        if original is not None and type(original) is not type(proposed):
            issues.append({"path":path,"issue":"incompatible_override_ignored"})
            return original
        return proposed
    if overrides:
        contract = apply_fields(contract, overrides, "")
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
    if issues and result.get("status") in ("passed", "awaiting_visual_review"):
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
    render_pipeline(spec, spec_path, out_dir, probe_dir, renderer, overwrite, case_file_resolved)


def render_pipeline(spec: dict, spec_path: Path, out_dir: Path, probe_dir: Path, renderer: str,
                    overwrite: bool, case_file_resolved: Path | None = None, revision: dict | None = None) -> None:
    elements, font, computed = validate_spec(spec, spec_path)
    spec.setdefault("style", {})["selected_font"] = font["name"]
    geometry = export_geometry(spec)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = spec.get("output_stem", "graphical_abstract")
    safe_id(stem, "output_stem")
    artifacts = {key: f"{stem}{suffix}" for key, suffix in (("svg", ".svg"), ("png", ".png"), ("pdf", ".pdf"), ("small_png", ".small.png"), ("provenance", ".provenance.json"), ("validation", ".validation.json"), ("editability", ".editability.json"), ("reproduce", ".reproduce.json"))}
    if geometry["target"]:
        artifacts["target_png"] = f"{stem}.target.png"
    if geometry["display"]:
        artifacts["display_png"] = f"{stem}.display.png"
    targets = [out_dir / name for name in artifacts.values()] + [out_dir / "result.json"]
    if not overwrite:
        existing = [str(path) for path in targets if path.exists()]
        if existing:
            raise FigureError("Refusing to overwrite existing outputs: " + ", ".join(existing))
    tree = build_svg(spec, elements, computed["layouts"])
    svg_path = out_dir / artifacts["svg"]
    tree.write(svg_path, encoding="utf-8", xml_declaration=True, short_empty_elements=True)
    reproduce = copy.deepcopy(spec)
    templates = reproduce.pop("_templates", None)
    if templates:
        for key, value in templates.items():
            reproduce[key] = value
    write_json(out_dir / artifacts["reproduce"], reproduce)
    dpi = geometry["dpi"] if "dpi" in geometry else int(spec.get("export", {}).get("dpi", 144))
    provenance = {
        "schema_version": "editable-graphical-abstract-provenance/v1",
        "tool": {"name": "abstract_tool.py", "version": TOOL_VERSION},
        "runtime": {"python": platform.python_version()}, "case_id": spec["case_id"],
        "case_file": str(case_file_resolved) if case_file_resolved else None,
        "source_version": spec.get("source_version"), "artifacts": artifacts,
        "font": font,
        "export": {"dpi": dpi, "png_dpi": geometry["png_dpi"], "color_space": "RGB; no CMYK conversion claimed",
                   "shrink_scale": geometry["shrink_scale"], "expected_main_px": geometry["main"],
                   "expected_small_px": geometry["small"], "expected_display_px": geometry["display"],
                   "expected_target_px": geometry["target"], "physical": geometry["physical"]},
        "values": resolve_values(spec), "value_bindings": binding_map(reproduce),
        "toc_text": spec.get("toc_text"),
        "evidence": spec["evidence"], "text_layouts": computed["layouts"], "element_boxes": computed["boxes"],
        "data_mappings": [
            {"element_id": e["id"], "type": e["type"], "role": e.get("role"), "evidence": e.get("evidence", []),
             "value": e.get("value"), "max_value": e.get("max_value"), "text": e.get("text"),
             "cx_data": e.get("cx_data"), "x1_data": e.get("x1_data"), "x2_data": e.get("x2_data")}
            for e in elements if e.get("role") == "data" or e.get("type") == "bar"
        ],
        "changes": spec.get("changes", []), "uncertainty": spec.get("uncertainty", []),
        "reproduce_spec": artifacts["reproduce"], "visual_review": "not yet supplied"
    }
    if revision:
        provenance["revision"] = revision
    write_json(out_dir / artifacts["provenance"], provenance)
    export_error = None
    try:
        engine = export_svg(svg_path, out_dir / artifacts["png"], out_dir / artifacts["pdf"],
                            int(spec["canvas"]["width"]), int(spec["canvas"]["height"]), dpi, renderer,
                            pixel_size=geometry["main"], png_dpi=geometry["png_dpi"], physical=geometry["physical"])
        make_thumbnail(out_dir / artifacts["png"], out_dir / artifacts["small_png"], geometry["shrink_scale"], geometry["png_dpi"])
        if "target_png" in artifacts:
            make_exact(out_dir / artifacts["png"], out_dir / artifacts["target_png"], geometry["target"], geometry["png_dpi"])
        if "display_png" in artifacts:
            make_exact(out_dir / artifacts["png"], out_dir / artifacts["display_png"], geometry["display"], geometry["display_dpi"])
            provenance["export"]["display_dpi"] = geometry["display_dpi"]
        provenance["export"]["engine"] = engine
        editability = run_editability_probes(svg_path, probe_dir, spec, "browser" if engine.startswith("headless") else renderer, dpi)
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
    provenance["rendered_sha256"]=report["artifact_sha256"]
    write_json(out_dir / artifacts["provenance"], provenance)
    write_json(out_dir / artifacts["validation"], report)
    status = "awaiting_visual_review" if report["status"] == "passed" else "partial"
    result, contract_issues = result_for_spec(spec, artifacts, status, artifacts["validation"], artifacts["editability"] if (out_dir / artifacts["editability"]).exists() else None)
    result["contract_issues"] = contract_issues
    result["reader_review"] = "not yet supplied"
    write_json(out_dir / "result.json", result)
    print(json.dumps({"status": status, "svg": str(svg_path), "validation": str(out_dir / artifacts['validation'])}, ensure_ascii=False))
    if export_error:
        raise FigureError(export_error)


def node_snapshots(root: ET.Element) -> dict:
    """Per-element text/geometry snapshots keyed by the owning element ID."""
    snapshots = {}
    for element in root.iter():
        eid = element.attrib.get("id")
        if not eid:
            continue
        owner = eid
        if local_name(element) == "tspan" and "-line-" in eid:
            owner = eid.rsplit("-line-", 1)[0]
        entry = snapshots.setdefault(owner, [])
        entry.append((element.tag, eid, tuple(sorted(element.attrib.items())), element.text or ""))
    return snapshots


def revise(provenance_path: Path, corrections_path: Path, out_dir: Path, probe_dir: Path, renderer: str) -> None:
    """Apply an evidence-bound value correction and re-render every dependent location."""
    provenance = read_json(provenance_path)
    source_dir = provenance_path.parent
    spec = read_json(source_dir / provenance["reproduce_spec"])
    corrections = read_json(corrections_path)
    if corrections.get("case_id") and corrections["case_id"] != spec["case_id"]:
        raise FigureError("Correction case_id does not match the figure.")
    if spec.get("contrast_managed"):
        raise FigureError("Rebuild the contrast job. Its reference, evidence, vector positions and delta must change together.")
    if not str(corrections.get("reason", "")).strip():
        raise FigureError("Corrections require a reason (author request or source corrigendum).")
    if out_dir.resolve() == source_dir.resolve():
        raise FigureError("Use a separate version directory for corrections.")
    if not corrections.get("text_file") or not corrections.get("quote"):
        raise FigureError("Value corrections require text_file and a supporting quote.")
    if corrections.get("text_file"):
        text_path = resolve_file(corrections_path, corrections["text_file"])
        if not text_path.is_file():
            raise FigureError(f"Correction text_file is missing: {text_path}")
        haystack = normalize_text(text_path.read_text(encoding="utf-8-sig", errors="replace"))
        needle = normalize_text(str(corrections.get("quote", "")))
        if not needle or needle not in haystack:
            raise FigureError("Correction quote was not found verbatim in the cited source text.")
    changes = corrections.get("changes")
    if not isinstance(changes, list) or not changes:
        raise FigureError("Corrections require a non-empty changes list.")
    values = spec.get("values", {})
    resolved_before = resolve_values(spec)
    bindings = binding_map(spec)
    updates = {}
    applied = []
    affected = set()
    for change in changes:
        key = change.get("key")
        if key not in values:
            raise FigureError(f"Cannot correct unknown value key {key!r}; only declared source values may change.")
        if not bindings.get(key):
            raise FigureError(f"Value {key!r} is not bound to any title, label, marker or legend.")
        entry = values[key] if isinstance(values[key], dict) else {"value": values[key]}
        previous = resolved_before[key]["text"]
        entry.setdefault("format", "{:g}")
        if "derive" in entry:
            if "value" in change or not change.get("format"):
                raise FigureError(f"{key}: change operands, or only the display format of a derived key.")
        else:
            entry["value"] = number(change.get("value",entry.get("value")), f"correction {key}")
            if entry["value"] != resolved_before[key]["value"]:
                # A legacy request to change precision does not change the measured input.
                if change.get("format") and float(change["format"].format(resolved_before[key]["value"])) == entry["value"]:
                    entry["value"] = resolved_before[key]["value"]
                else:
                    if not entry.get("evidence"):
                        raise FigureError("Correct a measured value only with an identified source record.")
                    updates.setdefault(entry["evidence"], []).append(key)
                nums = re.findall(r"(?<![\d.])[-+]?\d+(?:\.\d+)?", str(corrections["quote"]).replace("−","-"))
                if entry["value"] != resolved_before[key]["value"] and entry["value"] not in [float(v) for v in nums]:
                    raise FigureError(f"Correction {key} missing numeric support in correction quote.")
        if change.get("format"):
            entry["format"] = change["format"]
        values[key] = entry
        locations = sorted(set(bindings[key]))
        affected.update(locations)
        applied.append({"key": key, "old_text": previous, "new_value": entry.get("value"),
                        "new_format": entry["format"], "bound_locations": locations})
    prior_sources = []
    for eid,keys in updates.items():
        item = next((e for e in spec["evidence"] if e["id"]==eid),None)
        if item is None:
            raise FigureError("Cannot identify original measurement evidence.")
        prior_sources.append(copy.deepcopy(item))
        src = dict(corrections["source"])
        src["document"] = str(resolve_file(corrections_path,src["document"]))
        locator = src.pop("locator")
        for key in keys:
            # Multiple numbers require a uniquely identifying, contiguous group-value phrase.
            bit = next(c for c in changes if c["key"]==key)
            phrase = normalize_text(bit.get("measurement",needle)).replace("−","-")
            if phrase not in needle.replace("−","-") or not re.fullmatch(r".*?[^\d\s]\s*[:=]?\s*[-+]?\d+(?:\.\d+)?(?:\s*[%％])?",phrase):
                raise FigureError("Give measurement as an exact group and value phrase ending at the number.")
            if not bit.get("measurement") and len(nums)!=1:
                raise FigureError("Ambiguous correction. Supply measurement with the exact group and value.")
            if float(re.search(r"[-+]?\d+(?:\.\d+)?(?=\s*[%％]?$)",phrase)[0])!=values[key]["value"]:
                raise FigureError("Correction contradicts its measurement.")
        siblings=[k for k,v in values.items() if isinstance(v,dict) and v.get("evidence")==eid and "derive" not in v and k not in keys]
        if any(values[k]["value"] not in [float(v) for v in nums] for k in siblings):
            raise FigureError("A shared citation requires a complete corrected record including unchanged operands.")
        item.update(source=src,locator=locator,text_file=str(text_path),quote=needle,
                    claim="Corrected record for "+", ".join(keys+siblings)+". Calculations use the declared operands.")
    resolved_after = resolve_values(spec)
    for key, row in values.items():
        if isinstance(row,dict) and "derive" in row and resolved_before[key]["value"]!=resolved_after[key]["value"]:
            if not any(c["key"]==key for c in applied):
                locs=sorted(set(bindings.get(key,[])))
                affected.update(locs)
                applied.append(dict(key=key,old_text=resolved_before[key]["text"],bound_locations=locs,
                                    new_format=resolved_after[key]["format"],derived=True))
    for item in applied:
        item["new_value"]=resolved_after[item["key"]]["value"]
        item["new_text"] = resolved_after[item["key"]]["text"]
    spec.setdefault("changes", []).append(
        "Value correction: " + "; ".join(f"{c['key']} {c['old_text']} -> {c['new_text']}" for c in applied)
        + f". Reason: {corrections['reason']}"
    )
    old_svg = ET.parse(source_dir / provenance["artifacts"]["svg"]).getroot()
    before = node_snapshots(old_svg)
    render_pipeline(spec, source_dir / provenance["reproduce_spec"], out_dir, probe_dir, renderer, True,
                    revision={"reason": corrections["reason"], "source": corrections.get("source"), "superseded":prior_sources,
                              "changes": applied})
    new_svg = ET.parse(out_dir / provenance["artifacts"]["svg"]).getroot()
    after = node_snapshots(new_svg)
    failures = []
    unchanged_checked = 0
    for eid, nodes in before.items():
        if eid in affected:
            continue
        if after.get(eid) != nodes:
            failures.append(f"Unrelated element {eid} changed during the correction.")
        else:
            unchanged_checked += 1
    new_texts = {eid: " ".join(node[3] for node in nodes if local_name(ET.Element(node[0])) in {"text", "tspan"})
                 for eid, nodes in after.items()}
    for item in applied:
        if item["old_text"] == item["new_text"] and not item.get("derived"):
            failures.append(f"Correction for {item['key']} did not change the rendered text.")
        for location in item["bound_locations"]:
            if location == "toc_text":
                continue
            if location not in after:
                failures.append(f"Bound location {location} is missing after the correction.")
        for eid, text in new_texts.items():
            if eid in item["bound_locations"] and re.search(r"(?<![\d.])"+re.escape(item["old_text"])+r"(?![\d.])", text) and item["old_text"] != item["new_text"]:
                failures.append(f"Stale value {item['old_text']} remains in {eid}.")
    revised_result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    for item in applied:
        if "toc_text" in item["bound_locations"]:
            toc = revised_result.get("toc_text") or ""
            if item["new_text"] not in toc:
                failures.append("Journal TOC text was not updated with the corrected value.")
            if item["old_text"] != item["new_text"] and re.search(r"(?<![\d.])"+re.escape(item["old_text"])+r"(?![\d.])", toc):
                failures.append("Journal TOC text still carries the stale value.")
    report = {
        "schema_version": "editable-abstract-revision/v1",
        "case_id": spec["case_id"], "reason": corrections["reason"], "source": corrections.get("source"),
        "changes": applied, "affected_locations": sorted(affected),
        "unrelated_elements_verified_unchanged": unchanged_checked,
        "status": "passed" if not failures else "failed", "failures": failures,
        "original_svg_sha256": sha256_file(source_dir / provenance["artifacts"]["svg"]),
        "revised_svg_sha256": sha256_file(out_dir / provenance["artifacts"]["svg"]),
        "note": "Synchronous update is limited to locations bound to the corrected value keys; unrelated elements are compared node by node."
    }
    write_json(out_dir / f"{spec.get('output_stem', 'graphical_abstract')}.revision.json", report)
    print(json.dumps({"status": report["status"], "revision": report["changes"],
                      "unrelated_elements_verified_unchanged": unchanged_checked, "failures": failures}, ensure_ascii=False))
    if failures:
        raise FigureError("Revision synchronisation checks failed.")


def review_reader_comprehension(review: dict, report: dict) -> list[str]:
    """Validate the record of an independent reader who saw only the reduced image.

    The program cannot read the figure for a human. It therefore checks that the
    submitted record is complete and bound to the exact reduced artifact, and the
    agent remains responsible for the reader actually having answered the questions.
    """
    failures = []
    if review.get("passed") is not True:
        failures.append("passed is not true")
    for key in ("independent_reader", "only_reduced_image"):
        if review.get(key) is not True:
            failures.append(f"{key} is not true")
    if review.get("reduced_image_inspected") is not True and review.get("target_png_inspected") is not True:
        failures.append("reduced_image_inspected is not true")
    for key in ("reviewer", "research_object", "main_findings", "applicability_conditions",
                "source_comparison", "observed_misread", "revision_made",
                "post_revision_recheck", "terminology_check", "claim_calibration_check",
                "comparison_baseline", "difference_and_units", "stated_limitation"):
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
    if reduced not in {"target_png", "small_png", "display_png"}:
        failures.append("reduced_artifact must be target_png, display_png or small_png")
    else:
        expected = report["artifact_sha256"].get(reduced)
        hashes = review.get("artifact_sha256")
        if not expected:
            failures.append(f"{reduced} was not exported; set export.target_width_px or export.physical and re-render")
        elif not isinstance(hashes, dict) or hashes.get(reduced) != expected:
            failures.append(f"artifact_sha256.{reduced} does not match the image shown to the reader")
    return failures


def verify(provenance_path: Path, review_path: Path, out_path: Path, probe_dir: Path, renderer: str, reader_path: Path | None) -> None:
    provenance = read_json(provenance_path)
    out_dir = provenance_path.parent
    spec = read_json(out_dir / provenance["reproduce_spec"])
    elements, _, computed = validate_spec(spec, out_dir / provenance["reproduce_spec"])
    report = mechanical_report(spec, elements, provenance["artifacts"], out_dir, computed["layouts"])
    canonical = build_svg(spec, elements, computed["layouts"])
    current = ET.parse(out_dir / provenance["artifacts"]["svg"]).getroot()
    canonical_match = full_svg_snapshot(canonical.getroot()) == full_svg_snapshot(current)
    retained = read_json(out_dir / provenance["artifacts"]["validation"])
    unchanged = report["artifact_sha256"] == provenance.get("rendered_sha256",retained.get("artifact_sha256"))
    report["checks"].append({"name":"same_exports_as_rendered", "passed":unchanged})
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
    if review.get("passed") is not True:
        failures.append("passed is not true")
    for key in required_flags:
        if review.get(key) is not True:
            failures.append(f"{key} is not true")
    if "display_png" in report["artifact_sha256"] and review.get("display_png_inspected") is not True:
        failures.append("display_png_inspected is not true for the physical-size export")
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
    if "target_png" in report["artifact_sha256"] and review.get("target_png_inspected") is not True:
        failures.append("target_png_inspected is required for exact target exports")
    review_hashes = review.get("artifact_sha256")
    if not isinstance(review_hashes, dict):
        failures.append("artifact_sha256 is missing")
    else:
        for key in report["artifact_sha256"].keys() - {"svg"}:
            expected = report["artifact_sha256"].get(key)
            if not expected or review_hashes.get(key) != expected:
                failures.append(f"artifact_sha256.{key} does not match the inspected artifact")
    visual_passed = not failures
    report["visual_review"] = {"passed": visual_passed, "failures": failures, "review": review}
    if not visual_passed:
        report["status"] = "failed"
    if any(not check["passed"] for check in report["checks"]):
        report["status"] = "failed"

    reader_review = read_json(reader_path) if reader_path else {"status":"untested","reason":"Independent reader not supplied."}
    reader_failures = review_reader_comprehension(reader_review, report) if reader_path else []
    report["reader_review"] = {"passed": not reader_failures if reader_path else None, "failures": reader_failures, "review": reader_review}
    if reader_failures:
        report["status"] = "failed"

    preliminary_status = ("passed" if reader_path else "reviewed") if report["status"] == "passed" else "partial"
    result, contract_issues = result_for_spec(spec, provenance["artifacts"], preliminary_status, out_path.name, editability_name)
    if (out_dir/"contrast.json").is_file() and spec.get("contrast_managed"):
        result["comparison_record"]="contrast.json"
        result["observations"]=spec["observations"]
        if (out_dir/"revised/result.json").is_file():
            result["revision_result"]="revised/result.json"
    result["reader_review"] = reader_review
    result["comprehension_status"] = ("passed" if not reader_failures else "failed") if reader_path else "untested"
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
    if status not in ("passed","reviewed"):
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
    verify_parser.add_argument("--reader-review", type=Path, required=False,
                               help="Record of an independent reader who answered object/finding/conditions from the reduced image only.")
    revise_parser = subparsers.add_parser("revise", help="Apply an evidence-bound value correction and re-render all bound titles, labels, markers and legends.")
    revise_parser.add_argument("--provenance", type=Path, required=True)
    revise_parser.add_argument("--corrections", type=Path, required=True)
    revise_parser.add_argument("--out", type=Path, required=True)
    revise_parser.add_argument("--probe-dir", type=Path, required=True)
    revise_parser.add_argument("--renderer", choices=("auto", "browser", "cairosvg"), default="auto")
    args = parser.parse_args()
    try:
        if args.command == "render":
            render(args.spec.resolve(), args.out.resolve(), args.probe_dir.resolve(), args.renderer, args.overwrite)
        elif args.command == "revise":
            revise(args.provenance.resolve(), args.corrections.resolve(), args.out.resolve(), args.probe_dir.resolve(), args.renderer)
        else:
            verify(args.provenance.resolve(), args.visual_review.resolve(), args.out.resolve(), args.probe_dir.resolve(), args.renderer, args.reader_review.resolve() if args.reader_review else None)
    except (ValueError, OSError, KeyError, TypeError, ET.ParseError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
