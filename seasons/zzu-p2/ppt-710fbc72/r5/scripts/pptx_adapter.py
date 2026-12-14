#!/usr/bin/env python3
"""Inspect, build, and audit editable academic PPTX files against a real template."""

from __future__ import annotations

import argparse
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
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
    from pptx.enum.dml import MSO_THEME_COLOR
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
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

TOOL_VERSION = "1.1.0"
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
                        theme["colors"][role] = color_node.attrib.get("lastClr") or color_node.attrib.get("val")
            themes.append(theme)
    return themes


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
                }
            )
        masters.append({"master_index": master_index, "part": str(master.part.partname), "layouts": layouts})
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


def estimate_text_height(items: list[dict[str, Any]], width_inches: float, size: float) -> float:
    capacity_units = max(1.0, (width_inches * 72 - 12) / size)
    height = 10.0
    for item in items:
        text = str(item.get("text", ""))
        lines = estimated_line_count(text, capacity_units)
        height += lines * size * 1.17 + (size * 0.28 if len(items) > 1 else 2.0)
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
        if estimate_text_height(items, float(box[2]), size) <= usable_height:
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


def placeholder(slide: Any, kinds: Iterable[Any]) -> Any | None:
    accepted = set(kinds)
    for shape in slide.placeholders:
        if shape.placeholder_format.type in accepted:
            return shape
    return None


def add_semantic_text(
    slide: Any,
    slide_id: str,
    role: str,
    text_or_items: Any,
    box_override: list[float] | None,
    requested_size: float,
    defaults: dict[str, Any],
    changes: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if text_or_items is None or text_or_items == [] or text_or_items == "":
        return None
    if isinstance(text_or_items, str):
        items = [{"text": text_or_items, "bullet": False}]
    else:
        items = [{"text": str(item), "bullet": True} if isinstance(item, str) else dict(item) for item in text_or_items]
    if role == "title":
        shape = placeholder(slide, [PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE])
    elif role == "subtitle":
        shape = placeholder(slide, [PP_PLACEHOLDER.SUBTITLE])
    else:
        shape = placeholder(slide, [PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT])
    fallback = shape is None
    if fallback:
        if box_override is None:
            width = slide.part.package.presentation_part.presentation.slide_width / 914400
            height = slide.part.package.presentation_part.presentation.slide_height / 914400
            if role == "title":
                box_override = [0.55, 0.35, width - 1.1, 1.0]
            elif role == "subtitle":
                box_override = [0.70, 2.75, width - 1.4, 0.8]
            else:
                box_override = [0.65, 1.55, width - 1.3, height - 2.35]
        shape = slide.shapes.add_textbox(*[Inches(value) for value in box_override])
    elif box_override is not None:
        set_box(shape, box_override)
    shape.name = f"{slide_id}_{role.capitalize()}"
    if fallback:
        changes.append({"slide_id": slide_id, "role": role, "change": "placeholder_fallback", "box_inches": box_override})
    box = [float(value) for value in shape_box(shape)]
    fitted_size, reduced = fit_font_size(items, box, requested_size, role, slide_id)
    style = {"align": "center" if role == "subtitle" else "left", "bold": role == "title"}
    populate_text_frame(shape, items, fitted_size, role, style, defaults)
    if reduced:
        changes.append({"slide_id": slide_id, "role": role, "change": "font_fitted", "requested_pt": requested_size, "selected_pt": fitted_size})
    return {"shape": shape.name, "box_inches": box, "font_size_pt": fitted_size, "placeholder_fallback": fallback}


def add_text_element(slide: Any, slide_id: str, element: dict[str, Any], defaults: dict[str, Any], changes: list[dict[str, Any]]) -> dict[str, Any]:
    role = element.get("role", "body")
    if role not in HARD_FLOORS:
        raise AdapterError(f"Unsupported text role {role} in {slide_id}")
    box = element.get("box")
    if not isinstance(box, list) or len(box) != 4:
        raise AdapterError(f"Text element {element.get('id')} on {slide_id} requires a four-value box")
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
    caption = element.get("caption")
    caption_size = float(element.get("caption_font_size", 12))
    caption_height = max(0.42, caption_size * 1.8 / 72) if caption else 0.0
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
        chart.legend.position = positions.get(element.get("legend_position", "bottom"), XL_LEGEND_POSITION.BOTTOM)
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
    return {"id": element.get("id"), "type": "chart", "chart_type": kind, "native_editable": True, "series_count": len(series), "font_size_pt": size}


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


def theme_blob(layout: Any) -> bytes:
    try:
        return layout.slide_master.part.part_related_by(RT.THEME).blob
    except (KeyError, ValueError):
        return b""


def contrast(a: str, b: str) -> float:
    def lum(rgb):
        channels = [v / 255 for v in bytes.fromhex(rgb)]
        return sum(w * (c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4)
                   for w, c in zip((.2126, .7152, .0722), channels))
    low, high = sorted((lum(a), lum(b)))
    return (high + .05) / (low + .05)


def adapt_ink(slide, slide_id, changes):
    """Repair weak contrast on solid backgrounds. Leave ambiguous fills for visual review."""
    layout = slide.slide_layout
    master = layout.slide_master
    design = theme_blob(layout)
    if not design:
        return
    theme = ET.fromstring(design)
    scheme = theme.find(".//" + qn("a:clrScheme"))
    if scheme is None:
        return
    colors = {}
    for key in scheme:
        if len(key):
            rgb = key[0].get("lastClr") or key[0].get("val", "")
            if len(rgb) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in rgb):
                colors[key.tag.split("}")[-1]] = rgb
    slots = {"dk1": MSO_THEME_COLOR.DARK_1, "lt1": MSO_THEME_COLOR.LIGHT_1,
             "dk2": MSO_THEME_COLOR.DARK_2, "lt2": MSO_THEME_COLOR.LIGHT_2}
    available = [key for key in slots if key in colors]
    if not available:
        return
    aliases = {"tx1": "dk1", "bg1": "lt1"}
    for root in (master._element, layout._element):
        for tag in ("p:clrMap", "a:overrideClrMapping"):
            node = root.find(".//" + qn(tag))
            if node is not None:
                aliases.update(node.attrib)

    def read_fill(fill):
        if fill is None or not len(fill) or len(fill[0]):
            return None
        color = fill[0]
        v = color.get("val", "")
        if color.tag == qn("a:schemeClr"):
            return colors.get(aliases.get(v, v))
        if color.tag == qn("a:srgbClr") and len(v) == 6:
            return v

    def backdrop(shape):
        box = shape_box(shape)
        if None in box:
            return None
        layers = [layout] if layout._element.get("showMasterSp") in ("false", "0") else [layout, master]
        for layer in layers:
            for obj in reversed(list(layer.shapes)):
                if obj.is_placeholder or obj._element.get("hidden") == "1":
                    continue
                rect = shape_box(obj)
                if None in rect or overlap_area(box, rect) < .97 * box[2] * box[3]:
                    continue
                geom = obj._element.find("./" + qn("p:spPr") + "/" + qn("a:prstGeom"))
                if geom is None or geom.get("prst") not in ("rect", "roundRect"):
                    return None
                return read_fill(obj._element.find("./" + qn("p:spPr") + "/" + qn("a:solidFill")))
        for layer in (layout, master):
            bg = layer._element.find("./" + qn("p:cSld") + "/" + qn("p:bg"))
            if bg is None:
                continue
            ref = bg.find(qn("p:bgRef"))
            if ref is not None and ref.get("idx") == "1001":
                return read_fill(ref)
            return read_fill(bg.find("./" + qn("p:bgPr") + "/" + qn("a:solidFill")))
        return None

    for shape in slide.shapes:
        if not (shape.has_chart or (shape.has_text_frame and shape.text.strip())):
            continue
        bg = backdrop(shape)
        change = {"slide_id": slide_id, "shape": shape.name, "background": bg}
        if not bg:
            changes.append(dict(change, change="background_requires_render_review"))
            continue
        ink = max(available, key=lambda key: contrast(colors[key], bg))
        inherited = colors.get(aliases["tx1"])
        if shape.has_chart:
            chart = shape.chart
            fonts = [chart.font]
            if chart.has_legend:
                fonts.append(chart.legend.font)
            titles = [chart.chart_title] if chart.has_title else []
            for axis in (chart.category_axis, chart.value_axis):
                fonts.append(axis.tick_labels.font)
                if axis.has_title:
                    titles.append(axis.axis_title)
            for title in titles:
                fonts.extend(r.font for p in title.text_frame.paragraphs for r in p.runs)
        else:
            fonts = [r.font for p in shape.text_frame.paragraphs for r in p.runs]
        repaired = 0
        for font in fonts:
            color = font._rPr.find("./" + qn("a:solidFill") + "/" + qn("a:srgbClr"))
            rgb = color.get("val") if color is not None else inherited
            if rgb and contrast(rgb, bg) < 4.5 and contrast(rgb, bg) < contrast(colors[ink], bg):
                font.color.theme_color = slots[ink]
                repaired += 1
        if repaired:
            changes.append(dict(change, change="contrast_repair", theme=ink, runs=repaired,
                                ratio=round(contrast(colors[ink], bg), 2)))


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
    removed = remove_example_slides(presentation)
    defaults = spec.get("defaults", {})
    build_slides = []
    changes: list[dict[str, Any]] = []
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
        if defaults.get("auto_contrast", True):
            adapt_ink(slide, slide_id, changes)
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
        "template_example_slides_removed": removed,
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


def audit_deck(deck: Path, spec_path: Path, report: Path) -> dict[str, Any]:
    spec = read_json(spec_path)
    presentation = Presentation(str(deck))
    template_path = Path(spec.get("template", "")).expanduser().resolve()
    template = Presentation(str(template_path))
    specs = spec.get("slides", [])
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    slide_results = []
    if (presentation.slide_width, presentation.slide_height) != (template.slide_width, template.slide_height):
        errors.append({"code": "target_slide_size_changed"})
    if len(presentation.slides) != len(specs):
        errors.append({"code": "slide_count", "actual": len(presentation.slides), "expected": len(specs)})
    for index, (slide, slide_spec) in enumerate(zip(presentation.slides, specs), start=1):
        slide_id = slide_spec.get("id", str(index))
        slide_errors_before = len(errors)
        expected_layout = select_layout(template, slide_spec)
        actual_layout_part = str(slide.slide_layout.part.partname)
        if actual_layout_part != str(expected_layout.part.partname):
            errors.append({"slide_id": slide_id, "code": "wrong_target_layout", "actual": actual_layout_part, "expected": str(expected_layout.part.partname)})
        for label, actual, expected in (
            ("layout", slide.slide_layout.part.blob, expected_layout.part.blob),
            ("master", slide.slide_layout.slide_master.part.blob, expected_layout.slide_master.part.blob),
            ("theme", theme_blob(slide.slide_layout), theme_blob(expected_layout)),
        ):
            if actual != expected:
                errors.append({"slide_id": slide_id, "code": f"target_{label}_changed"})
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
        expected_images = [element for element in slide_spec.get("elements", []) if element.get("type") == "image"]
        pictures = [shape for shape in slide.shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE]
        if len(expected_images) != len(pictures):
            errors.append({"slide_id": slide_id, "code": "picture_count", "actual": len(pictures), "expected": len(expected_images)})
        for expected, picture in zip(expected_images, pictures):
            try:
                if sha256_file(Path(expected["path"]).expanduser()) != hashlib.sha256(picture.image.blob).hexdigest():
                    errors.append({"slide_id": slide_id, "shape": picture.name, "code": "picture_content_changed"})
            except Exception as exc:
                errors.append({"slide_id": slide_id, "code": "picture_source_unverified", "detail": str(exc)})
        expected_charts = [element for element in slide_spec.get("elements", []) if element.get("type") == "chart"]
        actual_charts = [shape.chart for shape in slide.shapes if getattr(shape, "has_chart", False)]
        if len(expected_charts) != len(actual_charts):
            errors.append({"slide_id": slide_id, "code": "native_chart_count", "actual": len(actual_charts), "expected": len(expected_charts)})
        for chart_spec, chart in zip(expected_charts, actual_charts):
            try:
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
        slide_results.append({"slide_number": index, "slide_id": slide_id, "layout_part": actual_layout_part, "editable_objects": editable, "status": "pass" if len(errors) == slide_errors_before else "fail"})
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
