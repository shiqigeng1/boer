#!/usr/bin/env python3
"""Inspect, build, and audit editable academic PPTX files against a real template."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import platform
import sys
import zipfile
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree as ET

try:
    import pptx
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_MARKER_STYLE
    from pptx.enum.dml import MSO_COLOR_TYPE, MSO_FILL, MSO_LINE_DASH_STYLE, MSO_THEME_COLOR
    from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE, PP_PLACEHOLDER
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.parts.image import Image as PptxImage
    from pptx.util import Inches, Pt
except ImportError as exc:  # Explicit failure instead of a false artifact.
    print(
        "Missing dependency: python-pptx>=1.0,<2 (including its runtime dependencies). "
        "Install into an authorized work-local environment and rerun.",
        file=sys.stderr,
    )
    raise SystemExit(3) from exc

TOOL_VERSION = "3.0.1"
HARD_FLOORS = {
    "title": 24.0,
    "body": 16.0,
    "subtitle": 16.0,
    "caption": 12.0,
    "footnote": 10.0,
    "page_number": 10.0,
    "figure_label": 12.0,
}
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


class AdapterError(RuntimeError):
    """Input, layout, or integrity error suitable for an actionable report."""


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AdapterError(f"Cannot read JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise AdapterError(f"Expected a JSON object in {path}")
    return value


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def emu_to_inches(value: Any) -> float | None:
    return round(int(value) / 914400, 4) if value is not None else None


def shape_box(shape: Any) -> list[float | None]:
    return [
        emu_to_inches(shape.left),
        emu_to_inches(shape.top),
        emu_to_inches(shape.width),
        emu_to_inches(shape.height),
    ]


def set_box(shape: Any, box: Iterable[float]) -> None:
    left, top, width, height = box
    if width <= 0 or height <= 0 or min(left, top, width, height) < 0 and min(left, top) < 0:
        raise AdapterError(f"Invalid box {[left, top, width, height]}")
    shape.left = Inches(left)
    shape.top = Inches(top)
    shape.width = Inches(width)
    shape.height = Inches(height)


def presentation_dimensions(presentation: Any) -> tuple[float, float]:
    return presentation.slide_width / 914400, presentation.slide_height / 914400


def slide_dimensions(slide: Any) -> tuple[float, float]:
    presentation = slide.part.package.presentation_part.presentation
    return presentation.slide_width / 914400, presentation.slide_height / 914400


def validated_box(box: Any, width: float, height: float, context: str) -> list[float]:
    if not isinstance(box, list) or len(box) != 4:
        raise AdapterError(f"{context}: expected [left, top, width, height] in inches")
    try:
        values = [float(value) for value in box]
    except (TypeError, ValueError) as exc:
        raise AdapterError(f"{context}: box values must be numeric: {box}") from exc
    if not all(math.isfinite(value) for value in values):
        raise AdapterError(f"{context}: box values must be finite: {box}")
    left, top, box_width, box_height = values
    if min(values) < 0 or box_width <= 0 or box_height <= 0:
        raise AdapterError(f"{context}: position must be nonnegative and width/height positive: {values}")
    if left + box_width > width + 0.005 or top + box_height > height + 0.005:
        raise AdapterError(
            f"{context}: box {values} exceeds target canvas {width:.4f} x {height:.4f} in; "
            f"right={left + box_width:.4f}, bottom={top + box_height:.4f}. "
            "Use target inches or declare source_canvas for explicit migration."
        )
    return values


def resolve_source_canvas(spec: dict[str, Any], presentation: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Map explicit source-deck boxes into target inches without rescaling text/fonts."""
    source = spec.get("source_canvas")
    if source is None:
        return spec, []
    if not isinstance(source, dict):
        raise AdapterError("source_canvas must be an object with slide_width_inches and slide_height_inches")
    try:
        source_width = float(source["slide_width_inches"])
        source_height = float(source["slide_height_inches"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AdapterError("source_canvas requires numeric slide_width_inches and slide_height_inches") from exc
    if not math.isfinite(source_width) or not math.isfinite(source_height) or source_width <= 0 or source_height <= 0:
        raise AdapterError("source_canvas dimensions must be finite and positive")
    target_width, target_height = presentation_dimensions(presentation)
    scale_x = target_width / source_width
    scale_y = target_height / source_height
    # A decimal-inch declaration can differ from its EMU round-trip by <0.001 pixel.
    # Treat that sub-microscopic ratio difference as the same canvas; retain the
    # separate x/y transforms for every material aspect-ratio change.
    if math.isclose(scale_x, 1.0, rel_tol=0.0, abs_tol=1e-6) and math.isclose(scale_y, 1.0, rel_tol=0.0, abs_tol=1e-6):
        return spec, []
    resolved = copy.deepcopy(spec)
    mappings: list[dict[str, Any]] = []

    def transform(slide_id: str, field: str, box: Any) -> list[float]:
        if not isinstance(box, list) or len(box) != 4:
            raise AdapterError(f"Slide {slide_id}: {field} requires four source-canvas coordinates")
        try:
            left, top, width, height = [float(value) for value in box]
        except (TypeError, ValueError) as exc:
            raise AdapterError(f"Slide {slide_id}: {field} coordinates must be numeric") from exc
        original = [left, top, width, height]
        if not all(math.isfinite(value) for value in original):
            raise AdapterError(f"Slide {slide_id}: {field} coordinates must be finite")
        mapped = [left * scale_x, top * scale_y, width * scale_x, height * scale_y]
        validated_box(mapped, target_width, target_height, f"Slide {slide_id}/{field} after source_canvas mapping")
        mappings.append({
            "slide_id": slide_id,
            "field": field,
            "change": "source_canvas_box_mapped",
            "source_box_inches": original,
            "target_box_inches": mapped,
            "scale_x": scale_x,
            "scale_y": scale_y,
            "font_scale": 1.0,
        })
        return mapped

    for slide_spec in resolved.get("slides", []):
        slide_id = str(slide_spec.get("id", "unknown"))
        for field in ("title_box", "subtitle_box", "body_box", "footnote_box"):
            if slide_spec.get(field) is not None:
                slide_spec[field] = transform(slide_id, field, slide_spec[field])
        for element_index, element in enumerate(slide_spec.get("elements", []), start=1):
            if element.get("box") is not None:
                field = f"elements[{element_index - 1}].box ({element.get('id', 'unnamed')})"
                element["box"] = transform(slide_id, field, element["box"])
    return resolved, mappings


def normalized_text(value: Any) -> str:
    return " ".join(str(value or "").replace("•", " ").split())


def theme_details(deck: Path) -> list[dict[str, Any]]:
    themes: list[dict[str, Any]] = []
    with zipfile.ZipFile(deck) as archive:
        for member in sorted(name for name in archive.namelist() if name.startswith("ppt/theme/") and name.endswith(".xml")):
            root = ET.fromstring(archive.read(member))
            theme: dict[str, Any] = {"part": member, "name": root.attrib.get("name"), "fonts": {}, "colors": {}}
            for scheme in ("majorFont", "minorFont"):
                node = root.find(f".//{{{A_NS}}}{scheme}")
                if node is not None:
                    latin = node.find(f"{{{A_NS}}}latin")
                    east_asian = node.find(f"{{{A_NS}}}ea")
                    theme["fonts"][scheme] = {
                        "latin": latin.attrib.get("typeface") if latin is not None else None,
                        "east_asian": east_asian.attrib.get("typeface") if east_asian is not None else None,
                    }
            color_scheme = root.find(f".//{{{A_NS}}}clrScheme")
            if color_scheme is not None:
                for child in list(color_scheme):
                    role = child.tag.rsplit("}", 1)[-1]
                    color_node = next(iter(child), None)
                    if color_node is not None:
                        theme["colors"][role] = color_node.attrib.get("val") or color_node.attrib.get("lastClr")
            themes.append(theme)
    return themes


def color_details(color: Any) -> dict[str, Any]:
    """Read supported RGB or theme-bound color semantics without guessing the target palette."""
    try:
        kind = color.type
    except (AttributeError, ValueError):
        return {"type": None, "rgb": None, "theme_color": None, "brightness": None}
    result = {
        "type": str(kind),
        "rgb": str(color.rgb) if kind == MSO_COLOR_TYPE.RGB else None,
        "theme_color": str(color.theme_color) if kind == MSO_COLOR_TYPE.SCHEME else None,
        "brightness": None,
    }
    if kind in (MSO_COLOR_TYPE.RGB, MSO_COLOR_TYPE.SCHEME):
        result["brightness"] = float(color.brightness)
    return result


def fill_color_details(fill: Any) -> dict[str, Any]:
    """Inspect a fill without manufacturing an unsupported no-fill foreground."""
    try:
        if fill.type is None:
            return {"type": None, "rgb": None, "theme_color": None, "brightness": None}
        return color_details(fill.fore_color)
    except (AttributeError, ValueError):
        return {"type": str(fill.type), "rgb": None, "theme_color": None, "brightness": None, "unsupported_fill": True}


def apply_color_details(color: Any, details: dict[str, Any]) -> None:
    if details["type"] == str(MSO_COLOR_TYPE.RGB):
        color.rgb = RGBColor.from_string(details["rgb"])
    elif details["type"] == str(MSO_COLOR_TYPE.SCHEME):
        text = details["theme_color"]
        try:
            theme = MSO_THEME_COLOR[str(text).split()[0]]
        except KeyError as exc:
            raise AdapterError(f"Cannot reproduce theme background color {text}") from exc
        color.theme_color = theme
    else:
        raise AdapterError(f"Page background normalization supports RGB or theme-bound solids, not {details['type']}")
    if details.get("brightness") is not None:
        color.brightness = float(details["brightness"])


def full_page_background_candidate(master: Any, presentation: Any) -> dict[str, Any] | None:
    """Identify only an unambiguous bottommost plain full-page solid rectangle.

    Gradients, pictures, text, borders, links, multiple candidates and any other
    master artwork stay untouched. The native XML relation is removed only in
    the newly built deck after the actual RGB/theme appearance has been read.
    """
    width, height = presentation_dimensions(presentation)
    children = list(master.shapes._spTree)
    if len(children) <= 2:
        return None
    candidates = []
    for shape in master.shapes:
        if shape._element is not children[2] or shape.shape_type != MSO_SHAPE_TYPE.AUTO_SHAPE:
            continue
        if shape.auto_shape_type != MSO_SHAPE.RECTANGLE or float(shape.rotation or 0.0) != 0.0:
            continue
        box = shape_box(shape)
        expected = [0.0, 0.0, width, height]
        if any(value is None or abs(value - target) > 0.002 for value, target in zip(box, expected)):
            continue
        # Only opaque/plain solid backgrounds can be represented by these native color fields.
        # Do not equate a lowercase RGB/theme value with preservation of transparency or effects.
        for node in shape._element.spPr.iter():
            tag = node.tag.rsplit("}", 1)[-1]
            if tag.startswith("alpha") or tag in ("scene3d", "sp3d") or (tag == "effectLst" and len(node)):
                break
        else:
            tag = None
        if tag is not None or normalized_text(shape.text) or shape.fill.type != MSO_FILL.SOLID or shape.line.fill.type not in (None, MSO_FILL.BACKGROUND):
            continue
        if shape._element.nvSpPr.cNvPr.find(qn("a:hlinkClick")) is not None or shape._element.nvSpPr.cNvPr.find(qn("a:hlinkHover")) is not None:
            continue
        details = color_details(shape.fill.fore_color)
        if details["type"] not in (str(MSO_COLOR_TYPE.RGB), str(MSO_COLOR_TYPE.SCHEME)):
            continue
        candidates.append({
            "shape": shape,
            "shape_id": str(shape.shape_id),
            "shape_name": shape.name,
            "master_part": str(master.part.partname),
            "source_box_inches": box,
            "source_color": details,
        })
    if len(candidates) != 1:
        return None
    return candidates[0]


def normalize_page_backgrounds(presentation: Any) -> dict[str, dict[str, Any]]:
    """Promote qualified master rectangles to per-slide native backgrounds.

    This changes no template on disk. It preserves the source solid color and
    allows the Office printer to apply native background/text conversion.
    """
    promotions = {}
    for master in presentation.slide_masters:
        candidate = full_page_background_candidate(master, presentation)
        if candidate is not None:
            promotions[str(master.part.partname)] = candidate
            candidate["shape"]._element.getparent().remove(candidate["shape"]._element)
    return promotions


def apply_native_page_background(slide: Any, promotions: dict[str, dict[str, Any]], slide_id: str, changes: list[dict[str, Any]]) -> None:
    candidate = promotions.get(str(slide.slide_layout.slide_master.part.partname))
    if candidate is None:
        return
    color = apply_native_page_background_color(slide, candidate["source_color"])
    changes.append({
        "slide_id": slide_id,
        "change": "master_full_page_solid_promoted_to_native_background",
        "master_part": candidate["master_part"],
        "source_shape_id": candidate["shape_id"],
        "source_shape_name": candidate["shape_name"],
        "source_box_inches": candidate["source_box_inches"],
        "source_color": candidate["source_color"],
        "native_background_color": color,
        "preserved_appearance_contract": "RGB or theme color is retained; actual color and grayscale renders remain mandatory",
    })


def apply_native_page_background_color(slide: Any, details: dict[str, Any]) -> dict[str, Any]:
    slide.background.fill.solid()
    apply_color_details(slide.background.fill.fore_color, details)
    return color_details(slide.background.fill.fore_color)


def placeholder_details(shape: Any) -> dict[str, Any] | None:
    if not shape.is_placeholder:
        return None
    return {
        "index": shape.placeholder_format.idx,
        "type": str(shape.placeholder_format.type),
        "box_inches": shape_box(shape),
    }


def text_run_details(shape: Any) -> tuple[list[float], int]:
    sizes: list[float] = []
    inherited_runs = 0
    if not getattr(shape, "has_text_frame", False):
        return sizes, inherited_runs
    for paragraph in shape.text_frame.paragraphs:
        for run in paragraph.runs:
            if run.font.size is None:
                inherited_runs += 1
            else:
                sizes.append(round(run.font.size.pt, 2))
    return sizes, inherited_runs


def notes_text(slide: Any) -> str:
    if not slide.has_notes_slide:
        return ""
    frame = slide.notes_slide.notes_text_frame
    return frame.text if frame is not None else ""


def series_style_details(series: Any) -> dict[str, Any]:
    line_details = color_details(series.format.line.color)
    marker_details = None
    try:
        marker_details = {
            "style": str(series.marker.style) if series.marker.style is not None else None,
            "size_pt": series.marker.size,
            "fill_color": color_details(series.marker.format.fill.fore_color),
        }
    except (AttributeError, ValueError):
        marker_details = {"style": None, "size_pt": None, "fill_color": None}
    return {
        "name": series.name,
        "values": list(series.values),
        "line_color": line_details,
        "fill_color": fill_color_details(series.format.fill),
        "line_dash": str(series.format.line.dash_style) if series.format.line.dash_style is not None else None,
        "marker": marker_details,
        "style_source": "saved native series, not an inferred legend color",
    }


def chart_details(chart: Any) -> dict[str, Any]:
    details: dict[str, Any] = {
        "chart_type": str(chart.chart_type),
        "font_size_pt": round(chart.font.size.pt, 2) if chart.font.size is not None else None,
        "font_color": color_details(chart.font.color),
        "has_legend": bool(chart.has_legend),
        "legend_position": str(chart.legend.position) if chart.has_legend else None,
        "series": [{"name": series.name, "values": list(series.values)} for series in chart.series],
        "series_styles": [series_style_details(series) for series in chart.series],
        "categories": [str(category.label) for category in chart.plots[0].categories] if chart.plots else [],
    }
    try:
        details["title"] = chart.chart_title.text_frame.text if chart.has_title else None
    except (ValueError, AttributeError):
        details["title"] = None
    details["axis_titles"] = {}
    for name in ("category_axis", "value_axis"):
        try:
            axis = getattr(chart, name)
            details["axis_titles"][name] = axis.axis_title.text_frame.text if axis.has_title else None
        except (ValueError, AttributeError):
            details["axis_titles"][name] = None
    return details
    details: dict[str, Any] = {
        "chart_type": str(chart.chart_type),
        "font_size_pt": round(chart.font.size.pt, 2) if chart.font.size is not None else None,
        "has_legend": bool(chart.has_legend),
        "legend_position": str(chart.legend.position) if chart.has_legend else None,
        "series": [{"name": series.name, "values": list(series.values)} for series in chart.series],
        "categories": [str(category.label) for category in chart.plots[0].categories] if chart.plots else [],
    }
    try:
        details["title"] = chart.chart_title.text_frame.text if chart.has_title else None
    except (ValueError, AttributeError):
        details["title"] = None
    details["axis_titles"] = {}
    for name in ("category_axis", "value_axis"):
        try:
            axis = getattr(chart, name)
            details["axis_titles"][name] = axis.axis_title.text_frame.text if axis.has_title else None
        except (ValueError, AttributeError):
            details["axis_titles"][name] = None
    return details


def shape_details(shape: Any) -> dict[str, Any]:
    details: dict[str, Any] = {
        "name": shape.name,
        "shape_type": str(shape.shape_type),
        "box_inches": shape_box(shape),
        "placeholder": placeholder_details(shape),
        "has_text_frame": bool(getattr(shape, "has_text_frame", False)),
        "has_table": bool(getattr(shape, "has_table", False)),
        "has_chart": bool(getattr(shape, "has_chart", False)),
    }
    if getattr(shape, "has_text_frame", False):
        details["text"] = shape.text
        sizes, inherited = text_run_details(shape)
        details["font_sizes_pt"] = sizes
        details["runs_with_inherited_size"] = inherited
    if getattr(shape, "has_chart", False):
        try:
            details["chart"] = chart_details(shape.chart)
        except Exception as exc:
            details["chart_readback_error"] = str(exc)
    if getattr(shape, "has_table", False):
        table = shape.table
        details["table"] = [[table.cell(row, column).text for column in range(len(table.columns))] for row in range(len(table.rows))]
    if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
        try:
            pixels = shape.image.size
            details["image_pixels"] = list(pixels)
            details["display_aspect_ratio"] = round(shape.width / shape.height, 6)
            details["intrinsic_aspect_ratio"] = round(pixels[0] / pixels[1], 6)
            details["crop"] = [shape.crop_left, shape.crop_top, shape.crop_right, shape.crop_bottom]
        except Exception as exc:
            details["image_error"] = str(exc)
    return details


def inspect_deck(deck: Path, report: Path) -> dict[str, Any]:
    if not deck.is_file():
        raise AdapterError(f"Deck not found: {deck}")
    presentation = Presentation(str(deck))
    masters = []
    for master_index, master in enumerate(presentation.slide_masters):
        layouts = []
        for layout_index, layout in enumerate(master.slide_layouts):
            layouts.append(
                {
                    "master_index": master_index,
                    "layout_index_in_master": layout_index,
                    "name": layout.name,
                    "part": str(layout.part.partname),
                    "placeholders": [placeholder_details(shape) for shape in layout.placeholders],
                    "shape_count": len(layout.shapes),
                    "shapes": [shape_details(shape) for shape in layout.shapes],
                    "show_master_shapes_xml": layout._element.get("showMasterSp"),
                }
            )
        masters.append({
            "master_index": master_index,
            "part": str(master.part.partname),
            "shape_count": len(master.shapes),
            "shapes": [shape_details(shape) for shape in master.shapes],
            "layouts": layouts,
        })
    slides = []
    for index, slide in enumerate(presentation.slides, start=1):
        slides.append(
            {
                "slide_number": index,
                "layout_name": slide.slide_layout.name,
                "layout_part": str(slide.slide_layout.part.partname),
                "shapes": [shape_details(shape) for shape in slide.shapes],
                "notes": notes_text(slide),
            }
        )
    result = {
        "schema_version": "pptx-adapter-inspection/v1",
        "tool_version": TOOL_VERSION,
        "deck": str(deck.resolve()),
        "bytes": deck.stat().st_size,
        "sha256": sha256_file(deck),
        "slide_width_inches": emu_to_inches(presentation.slide_width),
        "slide_height_inches": emu_to_inches(presentation.slide_height),
        "slide_count": len(presentation.slides),
        "masters": masters,
        "themes": theme_details(deck),
        "slides": slides,
        "runtime": {"python": platform.python_version(), "python_pptx": pptx.__version__, "platform": platform.platform()},
    }
    write_json(report, result)
    return result


def all_layouts(presentation: Any) -> list[Any]:
    return [layout for master in presentation.slide_masters for layout in master.slide_layouts]


def select_layout(presentation: Any, slide_spec: dict[str, Any]) -> Any:
    layouts = all_layouts(presentation)
    if not layouts:
        raise AdapterError("Template contains no slide layouts")
    name = slide_spec.get("layout")
    index = slide_spec.get("layout_index")
    if name is not None:
        matches = [layout for layout in layouts if layout.name == name]
        if not matches:
            raise AdapterError(f"Target layout not found: {name!r}; available={[layout.name for layout in layouts]}")
        if len(matches) > 1:
            raise AdapterError(f"Layout name {name!r} is ambiguous across masters; inspect and disambiguate the template")
        return matches[0]
    if index is not None:
        if not isinstance(index, int) or not 0 <= index < len(layouts):
            raise AdapterError(f"layout_index out of range: {index}; template has {len(layouts)} layouts")
        return layouts[index]
    raise AdapterError(f"Slide {slide_spec.get('id')} must name a layout or layout_index")


def remove_example_slides(presentation: Any) -> int:
    slide_ids = list(presentation.slides._sldIdLst)
    for slide_id in slide_ids:
        relationship_id = slide_id.rId
        presentation.part.drop_rel(relationship_id)
        presentation.slides._sldIdLst.remove(slide_id)
    return len(slide_ids)


def text_units(text: str) -> float:
    units = 0.0
    for char in text:
        if char == "\n":
            continue
        if char.isspace():
            units += 0.30
        elif ord(char) > 255:
            units += 1.0
        elif char in "MW@#%&":
            units += 0.82
        elif char.isupper() or char.isdigit():
            units += 0.61
        else:
            units += 0.50
    return units


def estimated_line_count(text: str, capacity_units: float) -> int:
    if not text:
        return 1
    lines = 0
    for explicit_line in text.splitlines() or [""]:
        remaining = explicit_line
        if not remaining:
            lines += 1
            continue
        current = 0.0
        lines += 1
        for char in remaining:
            weight = text_units(char)
            if current + weight > capacity_units and current > 0:
                lines += 1
                current = weight
            else:
                current += weight
    return lines


def estimate_text_height(items: list[dict[str, Any]], width_inches: float, size: float, role: str) -> float:
    capacity_units = max(1.0, (width_inches * 72 - 12) / size)
    height = 10.0
    for item in items:
        text = str(item.get("text", ""))
        if item.get("bullet", False):
            text = ("• " if int(item.get("level", 0)) == 0 else "– ") + text
        lines = estimated_line_count(text, capacity_units)
        # Match populate_text_frame's actual bullet prefixes and paragraph space_after.
        height += lines * size * 1.17 + (6.0 if role == "body" else 2.0)
    return height


def fit_font_size(
    items: list[dict[str, Any]],
    box: list[float],
    requested: float,
    role: str,
    slide_id: str,
) -> tuple[float, bool]:
    floor = HARD_FLOORS.get(role, HARD_FLOORS["body"])
    size = float(requested)
    usable_height = float(box[3]) * 72 * (0.94 if role == "title" else 0.98)
    while size >= floor - 1e-9:
        if estimate_text_height(items, float(box[2]), size, role) <= usable_height:
            return round(size, 2), size < float(requested)
        size -= 0.5
    raise AdapterError(
        f"Slide {slide_id}: {role} text cannot fit its box at the hard floor {floor} pt. "
        "Reflow, shorten without changing evidence, or revise the slide plan."
    )


def apply_run_style(run: Any, size: float, style: dict[str, Any], defaults: dict[str, Any], bold: bool = False) -> None:
    run.font.size = Pt(size)
    family = style.get("font_family", defaults.get("font_family"))
    if family:
        run.font.name = family
    color = style.get("color", style.get("text_color", defaults.get("text_color")))
    if color:
        try:
            run.font.color.rgb = RGBColor.from_string(str(color).lstrip("#").upper())
        except ValueError as exc:
            raise AdapterError(f"Invalid RGB color: {color}") from exc
    run.font.bold = bool(style.get("bold", False) or bold)


def disable_native_bullets(paragraph: Any) -> None:
    properties = paragraph._p.get_or_add_pPr()
    for tag in ("a:buChar", "a:buAutoNum", "a:buNone"):
        for child in list(properties.findall(qn(tag))):
            properties.remove(child)
    properties.append(OxmlElement("a:buNone"))


def populate_text_frame(
    shape: Any,
    items: list[dict[str, Any]],
    font_size: float,
    role: str,
    style: dict[str, Any],
    defaults: dict[str, Any],
) -> None:
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.vertical_anchor = MSO_ANCHOR.TOP
    frame.margin_left = Inches(0.04)
    frame.margin_right = Inches(0.04)
    frame.margin_top = Inches(0.03)
    frame.margin_bottom = Inches(0.03)
    for index, item in enumerate(items):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        text = str(item.get("text", ""))
        bullet = bool(item.get("bullet", False))
        level = int(item.get("level", 0))
        if bullet:
            text = ("• " if level == 0 else "– ") + text
        paragraph.text = text
        paragraph.level = max(0, level)
        paragraph.space_after = Pt(6 if role == "body" else 0)
        paragraph.line_spacing = 1.08
        alignment = style.get("align", item.get("align", "left"))
        paragraph.alignment = {
            "left": PP_ALIGN.LEFT,
            "center": PP_ALIGN.CENTER,
            "right": PP_ALIGN.RIGHT,
            "justify": PP_ALIGN.JUSTIFY,
        }.get(alignment, PP_ALIGN.LEFT)
        disable_native_bullets(paragraph)
        for run in paragraph.runs:
            apply_run_style(run, font_size, style, defaults, bold=bool(item.get("bold", False)))


def placeholder(slide: Any, kinds: Iterable[Any], requested_idx: Any, slide_id: str, role: str) -> Any | None:
    accepted = set(kinds)
    candidates = [shape for shape in slide.placeholders if shape.placeholder_format.type in accepted]
    if requested_idx is not None:
        if isinstance(requested_idx, bool) or not isinstance(requested_idx, int):
            raise AdapterError(f"Slide {slide_id}: {role}_placeholder_idx must be an integer from inspection")
        for shape in candidates:
            if shape.placeholder_format.idx == requested_idx:
                return shape
        raise AdapterError(
            f"Slide {slide_id}: requested {role} placeholder idx={requested_idx}, "
            f"compatible idx values={[(shape.placeholder_format.idx, str(shape.placeholder_format.type)) for shape in candidates]}"
        )
    if len(candidates) > 1:
        raise AdapterError(
            f"Slide {slide_id}: {role} has multiple compatible placeholders "
            f"{[(shape.placeholder_format.idx, str(shape.placeholder_format.type), shape_box(shape)) for shape in candidates]}; "
            f"set {role}_placeholder_idx explicitly instead of silently selecting the first"
        )
    return candidates[0] if candidates else None


def add_semantic_text(
    slide: Any,
    slide_id: str,
    role: str,
    text_or_items: Any,
    box_override: list[float] | None,
    requested_size: float,
    defaults: dict[str, Any],
    changes: list[dict[str, Any]],
    placeholder_index: int | None = None,
) -> dict[str, Any] | None:
    if text_or_items is None or text_or_items == [] or text_or_items == "":
        return None
    if isinstance(text_or_items, str):
        items = [{"text": text_or_items, "bullet": False}]
    else:
        items = [{"text": str(item), "bullet": True} if isinstance(item, str) else dict(item) for item in text_or_items]
    if role == "title":
        shape = placeholder(slide, [PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE], placeholder_index, slide_id, role)
    elif role == "subtitle":
        shape = placeholder(slide, [PP_PLACEHOLDER.SUBTITLE], placeholder_index, slide_id, role)
    else:
        shape = placeholder(slide, [PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT], placeholder_index, slide_id, role)
    if placeholder_index is not None and shape is None:
        raise AdapterError(f"Slide {slide_id}: requested {role} placeholder idx={placeholder_index} but the selected layout has none")
    fallback = shape is None
    if fallback:
        if box_override is None:
            width, height = slide_dimensions(slide)
            if role == "title":
                box_override = [0.55, 0.35, width - 1.1, 1.0]
            elif role == "subtitle":
                box_override = [0.70, 2.75, width - 1.4, 0.8]
            else:
                box_override = [0.65, 1.55, width - 1.3, height - 2.35]
        box_override = validated_box(box_override, *slide_dimensions(slide), f"Slide {slide_id}/{role} fallback")
        shape = slide.shapes.add_textbox(*[Inches(value) for value in box_override])
    elif box_override is not None:
        previous_box = shape_box(shape)
        box_override = validated_box(box_override, *slide_dimensions(slide), f"Slide {slide_id}/{role}_box")
        set_box(shape, box_override)
        changes.append({"slide_id": slide_id, "role": role, "change": "placeholder_box_overridden", "placeholder_idx": shape.placeholder_format.idx, "previous_box_inches": previous_box, "target_box_inches": box_override})
    shape.name = f"{slide_id}_{role.capitalize()}"
    if fallback:
        changes.append({"slide_id": slide_id, "role": role, "change": "placeholder_fallback", "box_inches": box_override})
    box = validated_box(shape_box(shape), *slide_dimensions(slide), f"Slide {slide_id}/{role} resolved placeholder/text box")
    fitted_size, reduced = fit_font_size(items, box, requested_size, role, slide_id)
    style = {"align": "center" if role == "subtitle" else "left", "bold": role == "title"}
    populate_text_frame(shape, items, fitted_size, role, style, defaults)
    if reduced:
        changes.append({"slide_id": slide_id, "role": role, "change": "font_fitted", "requested_pt": requested_size, "selected_pt": fitted_size})
    return {
        "shape": shape.name,
        "box_inches": box,
        "font_size_pt": fitted_size,
        "placeholder_fallback": fallback,
        "placeholder_idx": shape.placeholder_format.idx if shape.is_placeholder else None,
        "placeholder_type": str(shape.placeholder_format.type) if shape.is_placeholder else None,
    }


def add_text_element(slide: Any, slide_id: str, element: dict[str, Any], defaults: dict[str, Any], changes: list[dict[str, Any]]) -> dict[str, Any]:
    role = element.get("role", "body")
    if role not in HARD_FLOORS:
        raise AdapterError(f"Unsupported text role {role} in {slide_id}")
    box = element.get("box")
    if not isinstance(box, list) or len(box) != 4:
        raise AdapterError(f"Text element {element.get('id')} on {slide_id} requires a four-value box")
    box = validated_box(box, *slide_dimensions(slide), f"Slide {slide_id}/text element {element.get('id')}")
    shape = slide.shapes.add_textbox(*[Inches(value) for value in box])
    shape.name = f"{slide_id}_{element.get('id', role)}_{role}"
    requested = float(element.get("font_size", defaults.get("body_font_size", 20)))
    items = [{"text": str(element.get("text", "")), "bullet": False, "bold": bool(element.get("bold", False))}]
    fitted, reduced = fit_font_size(items, box, requested, role, slide_id)
    populate_text_frame(shape, items, fitted, role, element, defaults)
    if reduced:
        changes.append({"slide_id": slide_id, "element": element.get("id"), "change": "font_fitted", "requested_pt": requested, "selected_pt": fitted})
    return {"id": element.get("id"), "type": "text", "box_inches": box, "font_size_pt": fitted}


def add_image_element(slide: Any, slide_id: str, element: dict[str, Any], defaults: dict[str, Any], changes: list[dict[str, Any]]) -> dict[str, Any]:
    if element.get("fit", "contain") != "contain":
        raise AdapterError(f"Scientific image {element.get('id')} must use fit=contain; stretching/cropping is not silent")
    image_path = Path(element.get("path", "")).expanduser().resolve()
    if not image_path.is_file():
        raise AdapterError(f"Image not found for {slide_id}/{element.get('id')}: {image_path}")
    box = element.get("box")
    if not isinstance(box, list) or len(box) != 4:
        raise AdapterError(f"Image element {element.get('id')} requires a four-value box")
    box = validated_box(box, *slide_dimensions(slide), f"Slide {slide_id}/image element {element.get('id')}")
    caption = element.get("caption")
    caption_size = float(element.get("caption_font_size", 12))
    minimum_caption_height = max(0.42, caption_size * 1.8 / 72) if caption else 0.0
    caption_height = minimum_caption_height
    if caption:
        caption_items = [{"text": str(caption), "bullet": False, "bold": False}]
        needed_height = estimate_text_height(caption_items, float(box[2]), caption_size, "caption") / (72 * 0.98)
        caption_height = max(minimum_caption_height, math.ceil(needed_height * 20 - 1e-9) / 20)
        if caption_height > minimum_caption_height + 1e-9:
            changes.append({"slide_id": slide_id, "element": element.get("id"), "change": "caption_height_reflow", "previous_height_inches": minimum_caption_height, "target_height_inches": caption_height, "reason": "complete caption at the configured font size within the original combined image box"})
    image_box = [float(box[0]), float(box[1]), float(box[2]), float(box[3]) - caption_height]
    if image_box[3] <= 0:
        raise AdapterError(f"No image height remains after caption for {element.get('id')}")
    intrinsic_width, intrinsic_height = PptxImage.from_file(str(image_path)).size
    scale = min(image_box[2] / intrinsic_width, image_box[3] / intrinsic_height)
    width = intrinsic_width * scale
    height = intrinsic_height * scale
    left = image_box[0] + (image_box[2] - width) / 2
    top = image_box[1] + (image_box[3] - height) / 2
    picture = slide.shapes.add_picture(str(image_path), Inches(left), Inches(top), Inches(width), Inches(height))
    picture.name = f"{slide_id}_{element.get('id', 'figure')}_image"
    alternative = element.get("alt", caption or image_path.name)
    picture._element.nvPicPr.cNvPr.set("descr", str(alternative))
    if caption:
        caption_element = {
            "id": f"{element.get('id', 'figure')}_caption",
            "type": "text",
            "box": [box[0], float(box[1]) + float(box[3]) - caption_height, box[2], caption_height],
            "text": caption,
            "role": "caption",
            "font_size": caption_size,
            "align": "left",
        }
        add_text_element(slide, slide_id, caption_element, defaults, changes)
    changes.append({"slide_id": slide_id, "element": element.get("id"), "change": "proportional_contain", "source": str(image_path), "display_box_inches": [left, top, width, height]})
    return {"id": element.get("id"), "type": "image", "sha256": sha256_file(image_path), "intrinsic_pixels": [intrinsic_width, intrinsic_height], "display_box_inches": [left, top, width, height]}


def chart_font(chart: Any, size: float, family: str | None) -> None:
    chart.font.size = Pt(size)
    if family:
        chart.font.name = family
    for axis_name in ("category_axis", "value_axis"):
        try:
            axis = getattr(chart, axis_name)
            axis.tick_labels.font.size = Pt(size)
            if family:
                axis.tick_labels.font.name = family
        except (ValueError, AttributeError):
            continue


def set_axis_title(axis: Any, title: str | None, size: float, family: str | None) -> None:
    if not title:
        return
    axis.has_title = True
    frame = axis.axis_title.text_frame
    frame.text = title
    for paragraph in frame.paragraphs:
        for run in paragraph.runs:
            run.font.size = Pt(size)
            if family:
                run.font.name = family


def apply_chart_series_styles(chart: Any, kind: str, specs: list[dict[str, Any]], slide_id: str, element_id: str, grayscale_safe: bool) -> list[dict[str, Any]]:
    """Give native series theme-bound color and explicit redundant line identities."""
    theme_accents = [MSO_THEME_COLOR.ACCENT_1, MSO_THEME_COLOR.ACCENT_2, MSO_THEME_COLOR.ACCENT_3, MSO_THEME_COLOR.ACCENT_4, MSO_THEME_COLOR.ACCENT_5, MSO_THEME_COLOR.ACCENT_6]
    marker_names = ["CIRCLE", "DIAMOND", "SQUARE", "TRIANGLE", "X", "PLUS", "STAR", "DOT"]
    dash_styles = {
        "solid": MSO_LINE_DASH_STYLE.SOLID,
        "dash": MSO_LINE_DASH_STYLE.DASH,
        "dot": MSO_LINE_DASH_STYLE.ROUND_DOT,
        "dash_dot": MSO_LINE_DASH_STYLE.DASH_DOT,
    }
    dash_names = ["solid", "dash", "dot", "dash_dot"]
    records = []
    if kind == "line" and grayscale_safe and len(specs) > len(marker_names):
        raise AdapterError(f"Chart {element_id} on {slide_id}: {len(specs)} line series exceeds {len(marker_names)} distinct marker styles; use fewer series or explicitly document a different validated encoding")
    for index, (native_series, item) in enumerate(zip(chart.series, specs)):
        if kind != "line" and any(item.get(field) is not None for field in ("marker", "dash")):
            raise AdapterError(f"Chart {element_id} on {slide_id}: marker/dash are line-chart properties, not supported on {kind}")
        rgb_value = item.get("color")
        accent_value = item.get("theme_accent")
        if rgb_value is not None and (accent_value is not None or item.get("theme_tint") is not None):
            raise AdapterError(f"Chart {element_id} on {slide_id}: use either series color or theme_accent/theme_tint, not both")
        if rgb_value is not None:
            try:
                rgb = RGBColor.from_string(str(rgb_value).lstrip("#"))
            except ValueError as exc:
                raise AdapterError(f"Invalid series RRGGBB color {rgb_value} in {slide_id}/{element_id}") from exc
            rgb = str(rgb)
            details = {"type": str(MSO_COLOR_TYPE.RGB), "rgb": rgb, "theme_color": None, "brightness": None}
        else:
            accent_name = "accent" + str(index % 6 + 1) if accent_value is None else str(accent_value).lower().replace("_", "")
            if accent_name not in {f"accent{number}" for number in range(1, 7)}:
                raise AdapterError(f"Chart {element_id} on {slide_id}: theme_accent must be accent1 through accent6")
            theme = theme_accents[int(accent_name[-1]) - 1]
            brightness = float(item.get("theme_tint", 0.0))
            if not math.isfinite(brightness) or brightness < -1.0 or brightness > 1.0:
                raise AdapterError(f"Chart {element_id} on {slide_id}: theme_tint must be finite and between -1 and 1")
            details = {"type": str(MSO_COLOR_TYPE.SCHEME), "rgb": None, "theme_color": str(theme), "brightness": brightness}
        native_series.format.line.fill.solid()
        apply_color_details(native_series.format.line.color, details)
        record: dict[str, Any] = {"name": native_series.name, "index": index, "color": color_details(native_series.format.line.color)}
        if kind == "line":
            width = float(item.get("line_width_pt", 2.0))
            if not math.isfinite(width) or width < 0.5 or width > 6.0:
                raise AdapterError(f"Chart {element_id} on {slide_id}: line_width_pt must be finite and between 0.5 and 6")
            native_series.format.line.width = Pt(width)
            dash_name = item.get("dash", dash_names[index % len(dash_names)])
            if not isinstance(dash_name, str) or dash_name.lower() not in dash_styles:
                raise AdapterError(f"Chart {element_id} on {slide_id}: unsupported dash {dash_name}; choose {sorted(dash_styles)}")
            native_series.format.line.dash_style = dash_styles[dash_name.lower()]
            if grayscale_safe:
                marker_name = item.get("marker", marker_names[index])
            else:
                marker_name = item.get("marker")
            marker_key = None
            if marker_name is None or (isinstance(marker_name, str) and marker_name.lower() == "none"):
                native_series.marker.style = XL_MARKER_STYLE.NONE
                if grayscale_safe and len(specs) > 1:
                    raise AdapterError(f"Chart {element_id} on {slide_id}: each line series must have a distinct marker for grayscale identity; use marker circle/diamond/square/triangle or opts out explicitly")
            else:
                marker_key = str(marker_name).upper()
                if marker_key not in marker_names:
                    raise AdapterError(f"Chart {element_id} on {slide_id}: unsupported marker {marker_name}; choose {marker_names}")
                marker = getattr(XL_MARKER_STYLE, marker_key)
                if grayscale_safe and len(specs) > 1:
                    earlier = []
                    for prior_item in specs[:index]:
                        prior_name = prior_item.get("marker")
                        if prior_name is not None and str(prior_name).upper() == marker_key:
                            earlier.append(prior_name)
                    if earlier or marker_key in {record.get("marker_name") for record in records}:
                        raise AdapterError(f"Chart {element_id} on {slide_id}: duplicate line marker {marker_key}")
                native_series.marker.style = marker
                size_value = item.get("marker_size_pt", 7)
                if isinstance(size_value, bool) or not isinstance(size_value, (int, float)) or int(size_value) != size_value:
                    raise AdapterError(f"Chart {element_id} on {slide_id}: marker_size_pt must be an integer from 4 through 24")
                native_series.marker.size = int(size_value)
                if native_series.marker.size < 4 or native_series.marker.size > 24:
                    raise AdapterError(f"Chart {element_id} on {slide_id}: marker_size_pt must be between 4 and 24")
                native_series.marker.format.fill.solid()
                apply_color_details(native_series.marker.format.fill.fore_color, details)
                native_series.marker.format.line.fill.solid()
                apply_color_details(native_series.marker.format.line.color, details)
                native_series.marker.format.line.width = Pt(0.75)
            native_series.smooth = False
            record.update({"marker_name": marker_key or "NONE", "marker": str(native_series.marker.style), "marker_size_pt": native_series.marker.size, "line_dash": str(native_series.format.line.dash_style)})
        else:
            native_series.format.fill.solid()
            apply_color_details(native_series.format.fill.fore_color, details)
        record["color_binding"] = "explicit_rgb" if rgb_value is not None else "target_theme_accent"
        records.append(record)
    return records


def add_chart_element(slide: Any, slide_id: str, element: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    kinds = {"line": XL_CHART_TYPE.LINE, "column": XL_CHART_TYPE.COLUMN_CLUSTERED, "bar": XL_CHART_TYPE.BAR_CLUSTERED}
    kind = element.get("chart_type", "column")
    if kind not in kinds:
        raise AdapterError(f"Unsupported native chart type {kind!r}; supported={sorted(kinds)}")
    categories = element.get("categories")
    series = element.get("series")
    box = element.get("box")
    if not isinstance(categories, list) or not categories or not isinstance(series, list) or not series:
        raise AdapterError(f"Chart {element.get('id')} requires nonempty categories and series")
    if not isinstance(box, list) or len(box) != 4:
        raise AdapterError(f"Chart {element.get('id')} requires a four-value box")
    box = validated_box(box, *slide_dimensions(slide), f"Slide {slide_id}/chart element {element.get('id')}")
    data = CategoryChartData()
    data.categories = [str(value) for value in categories]
    for item in series:
        values = item.get("values")
        if not isinstance(values, list) or len(values) != len(categories):
            raise AdapterError(f"Chart {element.get('id')} series {item.get('name')} has wrong value count")
        data.add_series(str(item.get("name", "")), values)
    shape = slide.shapes.add_chart(kinds[kind], *[Inches(value) for value in box], data)
    shape.name = f"{slide_id}_{element.get('id', 'chart')}_chart"
    chart = shape.chart
    size = float(element.get("font_size", defaults.get("figure_label_font_size", 14)))
    if size < HARD_FLOORS["figure_label"]:
        raise AdapterError(f"Chart font {size} pt is below the hard floor on {slide_id}")
    family = element.get("font_family", defaults.get("font_family"))
    chart_font(chart, size, family)
    chart.has_legend = bool(element.get("legend", True))
    if chart.has_legend:
        chart.legend.include_in_layout = False
        positions = {"bottom": XL_LEGEND_POSITION.BOTTOM, "top": XL_LEGEND_POSITION.TOP, "left": XL_LEGEND_POSITION.LEFT, "right": XL_LEGEND_POSITION.RIGHT}
        position_name = element.get("legend_position", "bottom")
        if position_name not in positions:
            raise AdapterError(f"Chart {element.get('id')} has unsupported legend_position {position_name!r}; supported={sorted(positions)}")
        chart.legend.position = positions[position_name]
        chart.legend.font.size = Pt(size)
        if family:
            chart.legend.font.name = family
    if element.get("title"):
        chart.has_title = True
        chart.chart_title.text_frame.text = str(element["title"])
        for paragraph in chart.chart_title.text_frame.paragraphs:
            for run in paragraph.runs:
                run.font.size = Pt(size)
                run.font.bold = True
                if family:
                    run.font.name = family
    try:
        set_axis_title(chart.category_axis, element.get("category_axis_title"), size, family)
        set_axis_title(chart.value_axis, element.get("value_axis_title"), size, family)
    except (ValueError, AttributeError):
        pass
    grayscale_safe = element.get("grayscale_safe", True)
    if not isinstance(grayscale_safe, bool):
        raise AdapterError(f"Chart {element.get('id')} on {slide_id}: grayscale_safe must be a boolean")
    series_styles = apply_chart_series_styles(chart, kind, series, slide_id, str(element.get("id")), grayscale_safe)
    return {"id": element.get("id"), "type": "chart", "chart_type": kind, "native_editable": True, "series_count": len(series), "font_size_pt": size, "grayscale_safe": grayscale_safe, "series_styles": series_styles}


def add_table_element(slide: Any, slide_id: str, element: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    columns = element.get("columns")
    rows = element.get("rows")
    box = element.get("box")
    if not isinstance(columns, list) or not columns or not isinstance(rows, list):
        raise AdapterError(f"Table {element.get('id')} requires columns and rows")
    if any(not isinstance(row, list) or len(row) != len(columns) for row in rows):
        raise AdapterError(f"Table {element.get('id')} has inconsistent row widths")
    if not isinstance(box, list) or len(box) != 4:
        raise AdapterError(f"Table {element.get('id')} requires a four-value box")
    box = validated_box(box, *slide_dimensions(slide), f"Slide {slide_id}/table element {element.get('id')}")
    shape = slide.shapes.add_table(len(rows) + 1, len(columns), *[Inches(value) for value in box])
    shape.name = f"{slide_id}_{element.get('id', 'table')}_table"
    table = shape.table
    widths = element.get("column_widths") or [1 / len(columns)] * len(columns)
    if len(widths) != len(columns) or sum(widths) <= 0:
        raise AdapterError(f"Table {element.get('id')} has invalid column_widths")
    for index, proportion in enumerate(widths):
        table.columns[index].width = int(Inches(float(box[2])) * proportion / sum(widths))
    size = float(element.get("font_size", defaults.get("body_font_size", 20)))
    if size < HARD_FLOORS["body"]:
        raise AdapterError(f"Table font {size} pt is below the hard floor on {slide_id}")
    matrix = [columns] + rows
    for row_index, row in enumerate(matrix):
        for column_index, value in enumerate(row):
            cell = table.cell(row_index, column_index)
            cell.text = str(value)
            for paragraph in cell.text_frame.paragraphs:
                for run in paragraph.runs:
                    apply_run_style(run, size, element, defaults, bold=row_index == 0)
    return {"id": element.get("id"), "type": "table", "native_editable": True, "rows": len(rows), "columns": len(columns), "font_size_pt": size}


def build_deck(spec_path: Path, output: Path, report: Path, evidence_output: Path | None, notes_output: Path | None) -> dict[str, Any]:
    spec = read_json(spec_path)
    template = Path(spec.get("template", "")).expanduser().resolve()
    if not template.is_file():
        raise AdapterError(f"Target template not found: {template}")
    slides_spec = spec.get("slides")
    if not isinstance(slides_spec, list) or not slides_spec:
        raise AdapterError("slide plan must contain at least one slide")
    if spec.get("slide_count") is not None and int(spec["slide_count"]) != len(slides_spec):
        raise AdapterError("slide_count does not match the slide array")
    identifiers = [str(item.get("id", "")) for item in slides_spec]
    if any(not value for value in identifiers) or len(set(identifiers)) != len(identifiers):
        raise AdapterError("Every slide requires a unique nonempty id")
    presentation = Presentation(str(template))
    spec, coordinate_changes = resolve_source_canvas(spec, presentation)
    slides_spec = spec["slides"]
    identifiers = [str(item.get("id", "")) for item in slides_spec]
    removed = remove_example_slides(presentation)
    page_backgrounds = normalize_page_backgrounds(presentation)
    defaults = spec.get("defaults", {})
    build_slides = []
    changes: list[dict[str, Any]] = list(coordinate_changes)
    evidence_map = []
    notes_document = [f"# Speaker notes: {spec.get('case_id', spec_path.stem)}", ""]
    for index, slide_spec in enumerate(slides_spec, start=1):
        slide_id = identifiers[index - 1]
        if not str(slide_spec.get("notes", "")).strip():
            raise AdapterError(f"Slide {slide_id} has no speaker notes; save an explicit plan before building")
        evidence = slide_spec.get("evidence", [])
        if not evidence and not slide_spec.get("logistical", False):
            raise AdapterError(f"Slide {slide_id} has no evidence; mark logistical slides explicitly and explain in notes")
        layout = select_layout(presentation, slide_spec)
        slide = presentation.slides.add_slide(layout)
        slide_changes_before = len(changes)
        apply_native_page_background(slide, page_backgrounds, slide_id, changes)
        text_records = []
        for role, field, box_field, default_size in (
            ("title", "title", "title_box", float(defaults.get("title_font_size", 32))),
            ("subtitle", "subtitle", "subtitle_box", float(defaults.get("subtitle_font_size", 20))),
            ("body", "body", "body_box", float(defaults.get("body_font_size", 20))),
        ):
            record = add_semantic_text(
                slide,
                slide_id,
                role,
                slide_spec.get(field),
                slide_spec.get(box_field),
                float(slide_spec.get(f"{role}_font_size", default_size)),
                defaults,
                changes,
                placeholder_index=slide_spec.get(f"{role}_placeholder_idx"),
            )
            if record:
                text_records.append({"role": role, **record})
        element_records = []
        for element_index, element in enumerate(slide_spec.get("elements", []), start=1):
            element = dict(element)
            element.setdefault("id", f"element-{element_index}")
            kind = element.get("type")
            if kind == "text":
                element_records.append(add_text_element(slide, slide_id, element, defaults, changes))
            elif kind == "image":
                element_records.append(add_image_element(slide, slide_id, element, defaults, changes))
            elif kind == "chart":
                element_records.append(add_chart_element(slide, slide_id, element, defaults))
            elif kind == "table":
                element_records.append(add_table_element(slide, slide_id, element, defaults))
            else:
                raise AdapterError(f"Unsupported element type {kind!r} on {slide_id}")
        footnote = slide_spec.get("footnote")
        if footnote:
            width = presentation.slide_width / 914400
            height = presentation.slide_height / 914400
            default_box = [0.55, height - 0.58, width - 1.55, 0.38]
            element_records.append(
                add_text_element(
                    slide,
                    slide_id,
                    {
                        "id": "Footnote",
                        "type": "text",
                        "box": slide_spec.get("footnote_box") or default_box,
                        "text": str(footnote),
                        "role": "footnote",
                        "font_size": float(slide_spec.get("footnote_font_size", defaults.get("footnote_font_size", 11))),
                    },
                    defaults,
                    changes,
                )
            )
        if slide_spec.get("page_number", True):
            width = presentation.slide_width / 914400
            height = presentation.slide_height / 914400
            add_text_element(
                slide,
                slide_id,
                {
                    "id": "PageNumber",
                    "type": "text",
                    "box": [width - 0.85, height - 0.58, 0.35, 0.38],
                    "text": str(index),
                    "role": "page_number",
                    "font_size": float(defaults.get("footnote_font_size", 11)),
                    "align": "right",
                },
                defaults,
                changes,
            )
        slide.notes_slide.notes_text_frame.text = str(slide_spec["notes"])
        build_slides.append(
            {
                "slide_number": index,
                "slide_id": slide_id,
                "layout_name": layout.name,
                "layout_part": str(layout.part.partname),
                "text": text_records,
                "elements": element_records,
                "notes_characters": len(str(slide_spec["notes"])),
                "change_count": len(changes) - slide_changes_before,
            }
        )
        evidence_map.append({"slide_number": index, "slide_id": slide_id, "title": slide_spec.get("title"), "evidence": evidence, "logistical_reason": str(slide_spec["notes"]) if slide_spec.get("logistical", False) else None})
        notes_document.extend([f"## Slide {index}: {slide_spec.get('title', slide_id)}", "", str(slide_spec["notes"]), ""])
    output.parent.mkdir(parents=True, exist_ok=True)
    presentation.save(str(output))
    reopened = Presentation(str(output))
    if len(reopened.slides) != len(slides_spec):
        raise AdapterError(f"Saved deck has {len(reopened.slides)} slides; expected {len(slides_spec)}")
    for index, slide in enumerate(reopened.slides, start=1):
        if normalized_text(notes_text(slide)) != normalized_text(slides_spec[index - 1]["notes"]):
            raise AdapterError(f"Notes readback mismatch on slide {index}")
    with zipfile.ZipFile(output) as archive:
        corrupt_member = archive.testzip()
    if corrupt_member:
        raise AdapterError(f"PPTX ZIP CRC failure: {corrupt_member}")
    result = {
        "schema_version": "pptx-adapter-build/v1",
        "tool_version": TOOL_VERSION,
        "status": "pass",
        "case_id": spec.get("case_id"),
        "template": str(template),
        "template_sha256": sha256_file(template),
        "source_canvas": spec.get("source_canvas"),
        "target_canvas": dict(zip(("slide_width_inches", "slide_height_inches"), presentation_dimensions(presentation))),
        "coordinate_mapping_count": len(coordinate_changes),
        "template_example_slides_removed": removed,
        "native_background_masters_promoted": list(page_backgrounds),
        "native_background_slide_count": sum(change.get("change") == "master_full_page_solid_promoted_to_native_background" for change in changes),
        "output": str(output.resolve()),
        "output_sha256": sha256_file(output),
        "slide_count": len(build_slides),
        "slides": build_slides,
        "changes": changes,
        "runtime": {"python": platform.python_version(), "python_pptx": pptx.__version__, "platform": platform.platform()},
    }
    write_json(report, result)
    if evidence_output:
        write_json(evidence_output, {"case_id": spec.get("case_id"), "slides": evidence_map})
    if notes_output:
        notes_output.parent.mkdir(parents=True, exist_ok=True)
        notes_output.write_text("\n".join(notes_document), encoding="utf-8")
    return result


def collect_expected_text(slide_spec: dict[str, Any]) -> list[str]:
    expected: list[str] = []
    for field in ("title", "subtitle", "footnote"):
        if slide_spec.get(field):
            expected.append(str(slide_spec[field]))
    for item in slide_spec.get("body", []):
        expected.append(str(item if isinstance(item, str) else item.get("text", "")))
    for element in slide_spec.get("elements", []):
        if element.get("type") == "text":
            expected.append(str(element.get("text", "")))
        elif element.get("type") == "image" and element.get("caption"):
            expected.append(str(element["caption"]))
    return [value for value in expected if normalized_text(value)]


def role_for_shape(shape: Any) -> str:
    name = shape.name.lower()
    if "pagenumber" in name or "page_number" in name:
        return "page_number"
    for role in ("footnote", "caption", "subtitle", "title"):
        if role in name:
            return role
    return "body"


def overlap_area(first: list[float], second: list[float]) -> float:
    left = max(first[0], second[0])
    top = max(first[1], second[1])
    right = min(first[0] + first[2], second[0] + second[2])
    bottom = min(first[1] + first[3], second[1] + second[3])
    return max(0.0, right - left) * max(0.0, bottom - top)


def audit_chart_series_styles(chart: Any, chart_spec: dict[str, Any], slide_id: str, errors: list[dict[str, Any]]) -> None:
    kind = chart_spec.get("chart_type", "column")
    specs = chart_spec["series"]
    details = chart_details(chart)
    theme_accents = [MSO_THEME_COLOR.ACCENT_1, MSO_THEME_COLOR.ACCENT_2, MSO_THEME_COLOR.ACCENT_3, MSO_THEME_COLOR.ACCENT_4, MSO_THEME_COLOR.ACCENT_5, MSO_THEME_COLOR.ACCENT_6]
    for index, (item, saved) in enumerate(zip(specs, details["series_styles"])):
        color = saved["line_color"] if kind == "line" else saved["fill_color"]
        if item.get("color") is not None:
            expected_color = str(RGBColor.from_string(str(item["color"]).lstrip("#")))
            if color.get("type") != str(MSO_COLOR_TYPE.RGB) or color.get("rgb") != expected_color:
                errors.append({"slide_id": slide_id, "series": item.get("name"), "code": "chart_explicit_series_color_changed", "actual": color, "expected_rgb": expected_color})
        else:
            accent_value = item.get("theme_accent")
            accent_index = index % 6 if accent_value is None else int(str(accent_value).replace("_", "")[-1]) - 1
            expected_theme = str(theme_accents[accent_index])
            if color.get("type") != str(MSO_COLOR_TYPE.SCHEME) or color.get("theme_color") != expected_theme:
                errors.append({"slide_id": slide_id, "series": item.get("name"), "code": "chart_series_lost_theme_color", "actual": color, "expected_theme_color": expected_theme})
            elif not math.isclose(float(color.get("brightness") or 0.0), float(item.get("theme_tint", 0.0)), abs_tol=1e-9):
                errors.append({"slide_id": slide_id, "series": item.get("name"), "code": "chart_series_theme_tint_changed", "actual": color.get("brightness"), "expected": item.get("theme_tint", 0.0)})
        if kind != "line":
            continue
        dash_name = item.get("dash", ["solid", "dash", "dot", "dash_dot"][index % 4])
        dash_values = {"solid": MSO_LINE_DASH_STYLE.SOLID, "dash": MSO_LINE_DASH_STYLE.DASH, "dot": MSO_LINE_DASH_STYLE.ROUND_DOT, "dash_dot": MSO_LINE_DASH_STYLE.DASH_DOT}
        if saved["line_dash"] != str(dash_values[str(dash_name).lower()]):
            errors.append({"slide_id": slide_id, "series": item.get("name"), "code": "chart_line_dash_changed", "actual": saved["line_dash"], "expected": str(dash_values[str(dash_name).lower()])})
    if kind == "line" and chart_spec.get("grayscale_safe", True) and len(specs) > 1:
        markers = [str(item["marker"]["style"]) if item["marker"] else None for item in details["series_styles"]]
        if any(marker in (None, str(XL_MARKER_STYLE.NONE)) for marker in markers) or len(set(markers)) != len(markers):
            errors.append({"slide_id": slide_id, "code": "grayscale_line_markers_not_distinct", "actual_markers": markers, "requirement": "one distinct native marker per series; a legend line segment alone is insufficient for the tested grayscale matching task"})
    for index, (item, saved) in enumerate(zip(specs, details["series_styles"])):
        if kind != "line":
            continue
        marker_name = item.get("marker")
        if marker_name is None and not chart_spec.get("grayscale_safe", True):
            continue
        expected_marker = ["CIRCLE", "DIAMOND", "SQUARE", "TRIANGLE", "X", "PLUS", "STAR", "DOT"][index] if marker_name is None else str(marker_name)
        if isinstance(marker_name, str) and marker_name.lower() == "none" and not chart_spec.get("grayscale_safe", True):
            expected_marker = "NONE"
        if saved["marker"] and saved["marker"]["style"] != str(getattr(XL_MARKER_STYLE, expected_marker.upper())):
            errors.append({"slide_id": slide_id, "series": item.get("name"), "code": "chart_marker_changed", "actual": saved["marker"], "expected": expected_marker})
        if saved["marker"] and saved["marker"]["style"] not in (None, str(XL_MARKER_STYLE.NONE)) and saved["marker"]["fill_color"] != saved["line_color"]:
            errors.append({"slide_id": slide_id, "series": item.get("name"), "code": "chart_marker_color_binding_mismatch", "marker_color": saved["marker"]["fill_color"], "line_color": saved["line_color"]})


def audit_deck(deck: Path, spec_path: Path, report: Path) -> dict[str, Any]:
    spec = read_json(spec_path)
    presentation = Presentation(str(deck))
    template_path = Path(spec.get("template", "")).expanduser().resolve()
    template = Presentation(str(template_path))
    spec, coordinate_changes = resolve_source_canvas(spec, presentation)
    specs = spec.get("slides", [])
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    slide_results = []
    if len(presentation.slides) != len(specs):
        errors.append({"code": "slide_count", "actual": len(presentation.slides), "expected": len(specs)})
    for index, (slide, slide_spec) in enumerate(zip(presentation.slides, specs), start=1):
        slide_id = slide_spec.get("id", str(index))
        slide_errors_before = len(errors)
        expected_layout = select_layout(template, slide_spec)
        actual_layout_part = str(slide.slide_layout.part.partname)
        if actual_layout_part != str(expected_layout.part.partname):
            errors.append({"slide_id": slide_id, "code": "wrong_target_layout", "actual": actual_layout_part, "expected": str(expected_layout.part.partname)})
        expected_background = full_page_background_candidate(expected_layout.slide_master, template)
        native_background_details = None
        if expected_background is not None:
            if full_page_background_candidate(slide.slide_layout.slide_master, presentation) is not None:
                errors.append({"slide_id": slide_id, "code": "master_full_page_background_still_present", "source_shape_name": expected_background["shape_name"]})
            if slide.background.fill.type != MSO_FILL.SOLID:
                errors.append({"slide_id": slide_id, "code": "native_page_background_missing", "actual_fill_type": str(slide.background.fill.type), "expected": str(MSO_FILL.SOLID)})
            else:
                native_background_details = color_details(slide.background.fill.fore_color)
                expected_color = expected_background["source_color"]
                if native_background_details != expected_color:
                    errors.append({"slide_id": slide_id, "code": "native_page_background_color_mismatch", "actual": native_background_details, "expected": expected_color})
        for role, accepted_types in (
            ("title", {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE}),
            ("subtitle", {PP_PLACEHOLDER.SUBTITLE}),
            ("body", {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT}),
        ):
            expected_idx = slide_spec.get(f"{role}_placeholder_idx")
            if expected_idx is None or slide_spec.get(role) in (None, "", []):
                continue
            expected_name = f"{slide_id}_{role.capitalize()}"
            semantic_shape = next((shape for shape in slide.shapes if shape.name == expected_name), None)
            actual_idx = semantic_shape.placeholder_format.idx if semantic_shape is not None and semantic_shape.is_placeholder else None
            actual_type = semantic_shape.placeholder_format.type if semantic_shape is not None and semantic_shape.is_placeholder else None
            if actual_idx != expected_idx or actual_type not in accepted_types:
                errors.append({
                    "slide_id": slide_id,
                    "code": "placeholder_idx_or_type_mismatch",
                    "role": role,
                    "expected_idx": expected_idx,
                    "expected_types": sorted(str(value) for value in accepted_types),
                    "actual_idx": actual_idx,
                    "actual_type": str(actual_type) if actual_type is not None else None,
                })
        if normalized_text(notes_text(slide)) != normalized_text(slide_spec.get("notes")):
            errors.append({"slide_id": slide_id, "code": "notes_mismatch"})
        if not slide_spec.get("evidence") and not slide_spec.get("logistical", False):
            errors.append({"slide_id": slide_id, "code": "missing_evidence"})
        actual_text = normalized_text(" ".join(shape.text for shape in slide.shapes if getattr(shape, "has_text_frame", False)))
        for text in collect_expected_text(slide_spec):
            if normalized_text(text) not in actual_text:
                errors.append({"slide_id": slide_id, "code": "missing_or_changed_text", "text": text})
        boxes = []
        editable = {"text_shapes": 0, "pictures": 0, "native_tables": 0, "native_charts": 0}
        for shape in slide.shapes:
            raw_box = shape_box(shape)
            if any(value is None for value in raw_box):
                warnings.append({"slide_id": slide_id, "shape": shape.name, "code": "inherited_box_unresolved"})
                continue
            box = [float(value) for value in raw_box]
            boxes.append((shape, box))
            left, top, width, height = box
            if left < -0.02 or top < -0.02 or left + width > presentation.slide_width / 914400 + 0.02 or top + height > presentation.slide_height / 914400 + 0.02:
                errors.append({"slide_id": slide_id, "shape": shape.name, "code": "out_of_slide_bounds", "box_inches": box})
            if getattr(shape, "has_text_frame", False):
                if normalized_text(shape.text):
                    editable["text_shapes"] += 1
                role = role_for_shape(shape)
                floor = HARD_FLOORS.get(role, HARD_FLOORS["body"])
                for paragraph in shape.text_frame.paragraphs:
                    for run in paragraph.runs:
                        if not normalized_text(run.text):
                            continue
                        if run.font.size is None:
                            errors.append({"slide_id": slide_id, "shape": shape.name, "code": "unresolved_font_size", "text": run.text})
                        elif run.font.size.pt < floor - 0.01:
                            errors.append({"slide_id": slide_id, "shape": shape.name, "code": "font_below_hard_floor", "role": role, "actual_pt": run.font.size.pt, "floor_pt": floor})
            if getattr(shape, "has_table", False):
                editable["native_tables"] += 1
            if getattr(shape, "has_chart", False):
                editable["native_charts"] += 1
                if shape.chart.font.size is not None and shape.chart.font.size.pt < HARD_FLOORS["figure_label"]:
                    errors.append({"slide_id": slide_id, "shape": shape.name, "code": "chart_font_below_hard_floor", "actual_pt": shape.chart.font.size.pt})
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                editable["pictures"] += 1
                try:
                    pixels = shape.image.size
                    intrinsic_ratio = pixels[0] / pixels[1]
                    display_ratio = shape.width / shape.height
                    has_crop = any(abs(value) > 1e-6 for value in (shape.crop_left, shape.crop_top, shape.crop_right, shape.crop_bottom))
                    if not has_crop and abs(display_ratio / intrinsic_ratio - 1) > 0.02:
                        errors.append({"slide_id": slide_id, "shape": shape.name, "code": "picture_aspect_distortion", "intrinsic": intrinsic_ratio, "display": display_ratio})
                    if has_crop:
                        warnings.append({"slide_id": slide_id, "shape": shape.name, "code": "picture_crop_requires_visual_review"})
                except Exception as exc:
                    errors.append({"slide_id": slide_id, "shape": shape.name, "code": "picture_readback_failed", "detail": str(exc)})
        for first_index, (first_shape, first_box) in enumerate(boxes):
            for second_shape, second_box in boxes[first_index + 1 :]:
                area = overlap_area(first_box, second_box)
                if area > 0.02:
                    warnings.append({"slide_id": slide_id, "code": "possible_overlap", "shapes": [first_shape.name, second_shape.name], "overlap_square_inches": round(area, 4), "requires": "rendered-image review"})
        substantive_pictures = [shape for shape, box in boxes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE and box[2] * box[3] > 0.8 * (presentation.slide_width / 914400) * (presentation.slide_height / 914400)]
        if substantive_pictures and editable["text_shapes"] == 0 and editable["native_tables"] == 0 and editable["native_charts"] == 0:
            errors.append({"slide_id": slide_id, "code": "full_slide_rasterization"})
        expected_charts = [element for element in slide_spec.get("elements", []) if element.get("type") == "chart"]
        actual_charts = [shape.chart for shape in slide.shapes if getattr(shape, "has_chart", False)]
        if len(expected_charts) != len(actual_charts):
            errors.append({"slide_id": slide_id, "code": "native_chart_count", "actual": len(actual_charts), "expected": len(expected_charts)})
        for chart_spec, chart in zip(expected_charts, actual_charts):
            try:
                expected_types = {"line": {XL_CHART_TYPE.LINE, XL_CHART_TYPE.LINE_MARKERS}, "column": {XL_CHART_TYPE.COLUMN_CLUSTERED}, "bar": {XL_CHART_TYPE.BAR_CLUSTERED}}
                if chart.chart_type not in expected_types[chart_spec.get("chart_type", "column")]:
                    errors.append({"slide_id": slide_id, "code": "chart_type_changed", "actual": str(chart.chart_type), "expected": chart_spec.get("chart_type", "column")})
                expected_legend = bool(chart_spec.get("legend", True))
                if bool(chart.has_legend) != expected_legend:
                    errors.append({"slide_id": slide_id, "code": "chart_legend_changed", "actual": bool(chart.has_legend), "expected": expected_legend})
                if expected_legend:
                    expected_positions = {"bottom": XL_LEGEND_POSITION.BOTTOM, "top": XL_LEGEND_POSITION.TOP, "left": XL_LEGEND_POSITION.LEFT, "right": XL_LEGEND_POSITION.RIGHT}
                    expected_position = expected_positions[chart_spec.get("legend_position", "bottom")]
                    if chart.legend.position != expected_position:
                        errors.append({"slide_id": slide_id, "code": "chart_legend_position_changed", "actual": str(chart.legend.position), "expected": chart_spec.get("legend_position", "bottom")})
                expected_chart_title = str(chart_spec.get("title", ""))
                actual_chart_title = chart.chart_title.text_frame.text if chart.has_title else ""
                if normalized_text(actual_chart_title) != normalized_text(expected_chart_title):
                    errors.append({"slide_id": slide_id, "code": "chart_title_changed", "actual": actual_chart_title, "expected": expected_chart_title})
                for axis_name, spec_field in (("category_axis", "category_axis_title"), ("value_axis", "value_axis_title")):
                    try:
                        axis = getattr(chart, axis_name)
                        actual_axis_title = axis.axis_title.text_frame.text if axis.has_title else ""
                    except (ValueError, AttributeError):
                        actual_axis_title = ""
                    if normalized_text(actual_axis_title) != normalized_text(chart_spec.get(spec_field, "")):
                        errors.append({"slide_id": slide_id, "code": "chart_axis_title_changed", "axis": axis_name, "actual": actual_axis_title, "expected": chart_spec.get(spec_field, "")})
                names = [series.name for series in chart.series]
                expected_names = [str(item.get("name", "")) for item in chart_spec["series"]]
                if names != expected_names:
                    errors.append({"slide_id": slide_id, "code": "chart_series_names", "actual": names, "expected": expected_names})
                for actual_series, expected_series in zip(chart.series, chart_spec["series"]):
                    actual_values = list(actual_series.values)
                    if len(actual_values) != len(expected_series["values"]) or any(
                        (a is None) != (b is None) or (a is not None and b is not None and not math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-9))
                        for a, b in zip(actual_values, expected_series["values"])
                    ):
                        errors.append({"slide_id": slide_id, "code": "chart_values_changed", "series": expected_series.get("name"), "actual": actual_values, "expected": expected_series["values"]})
                categories = [str(category.label) for category in chart.plots[0].categories]
                if categories != [str(value) for value in chart_spec["categories"]]:
                    errors.append({"slide_id": slide_id, "code": "chart_categories_changed", "actual": categories, "expected": chart_spec["categories"]})
                audit_chart_series_styles(chart, chart_spec, slide_id, errors)
            except Exception as exc:
                errors.append({"slide_id": slide_id, "code": "chart_readback_failed", "detail": str(exc)})
        expected_tables = [element for element in slide_spec.get("elements", []) if element.get("type") == "table"]
        actual_tables = [shape.table for shape in slide.shapes if getattr(shape, "has_table", False)]
        if len(expected_tables) != len(actual_tables):
            errors.append({"slide_id": slide_id, "code": "native_table_count", "actual": len(actual_tables), "expected": len(expected_tables)})
        for table_spec, table in zip(expected_tables, actual_tables):
            expected_matrix = [table_spec["columns"]] + table_spec["rows"]
            actual_matrix = [[table.cell(row, column).text for column in range(len(table.columns))] for row in range(len(table.rows))]
            if [[str(value) for value in row] for row in expected_matrix] != actual_matrix:
                errors.append({"slide_id": slide_id, "code": "table_values_changed", "actual": actual_matrix, "expected": expected_matrix})
        if slide_spec.get("page_number", True):
            page_shapes = [shape for shape in slide.shapes if getattr(shape, "has_text_frame", False) and "pagenumber" in shape.name.lower()]
            if not page_shapes or page_shapes[0].text.strip() != str(index):
                errors.append({"slide_id": slide_id, "code": "page_number_mismatch", "expected": str(index)})
        slide_results.append({"slide_number": index, "slide_id": slide_id, "layout_part": actual_layout_part, "native_background_color": native_background_details, "editable_objects": editable, "status": "pass" if len(errors) == slide_errors_before else "fail"})
    with zipfile.ZipFile(deck) as archive:
        corrupt_member = archive.testzip()
    if corrupt_member:
        errors.append({"code": "zip_crc_failure", "member": corrupt_member})
    if any("EDIT_TEST" in shape.text for slide in presentation.slides for shape in slide.shapes if getattr(shape, "has_text_frame", False)):
        errors.append({"code": "edit_test_token_left_in_final_deck"})
    result = {
        "schema_version": "pptx-adapter-audit/v1",
        "tool_version": TOOL_VERSION,
        "deck": str(deck.resolve()),
        "deck_sha256": sha256_file(deck),
        "template_sha256": sha256_file(template_path),
        "coordinate_mapping_count": len(coordinate_changes),
        "status": "pass" if not errors else "fail",
        "slide_count": len(presentation.slides),
        "slides": slide_results,
        "editable_totals": {key: sum(slide["editable_objects"][key] for slide in slide_results) for key in ("text_shapes", "pictures", "native_tables", "native_charts")},
        "errors": errors,
        "warnings": warnings,
        "visual_review_status": "not_performed_by_static_audit",
        "runtime": {"python": platform.python_version(), "python_pptx": pptx.__version__, "platform": platform.platform()},
    }
    write_json(report, result)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {TOOL_VERSION}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subparsers.add_parser("inspect", help="Inventory masters, layouts, placeholders, slides, and notes")
    inspect_parser.add_argument("--deck", type=Path, required=True)
    inspect_parser.add_argument("--report", type=Path, required=True)

    build_parser = subparsers.add_parser("build", help="Build an editable deck from a target template and structured slide plan")
    build_parser.add_argument("--spec", type=Path, required=True)
    build_parser.add_argument("--output", type=Path, required=True)
    build_parser.add_argument("--report", type=Path, required=True)
    build_parser.add_argument("--evidence-map", type=Path)
    build_parser.add_argument("--notes-output", type=Path)

    audit_parser = subparsers.add_parser("audit", help="Audit the saved deck against its slide plan and target template")
    audit_parser.add_argument("--deck", type=Path, required=True)
    audit_parser.add_argument("--spec", type=Path, required=True)
    audit_parser.add_argument("--report", type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "inspect":
            result = inspect_deck(args.deck.resolve(), args.report.resolve())
            print(json.dumps({"status": "pass", "report": str(args.report.resolve()), "slide_count": result["slide_count"]}, ensure_ascii=False))
            return 0
        if args.command == "build":
            result = build_deck(args.spec.resolve(), args.output.resolve(), args.report.resolve(), args.evidence_map.resolve() if args.evidence_map else None, args.notes_output.resolve() if args.notes_output else None)
            print(json.dumps({"status": result["status"], "output": result["output"], "slide_count": result["slide_count"]}, ensure_ascii=False))
            return 0
        if args.command == "audit":
            result = audit_deck(args.deck.resolve(), args.spec.resolve(), args.report.resolve())
            print(json.dumps({"status": result["status"], "report": str(args.report.resolve()), "errors": len(result["errors"]), "warnings": len(result["warnings"])}, ensure_ascii=False))
            return 0 if result["status"] == "pass" else 2
    except (AdapterError, OSError, ValueError, zipfile.BadZipFile) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
