#!/usr/bin/env python3
"""Render source-bound scientific charts with editable vectors and audit records."""

from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
import math
import platform
import struct
import sys
import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import colors as mcolors
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle

TOOL_VERSION = "1.1.0"
JOB_SCHEMA = "sourcebound-scientific-figure-job/v1"
PALETTE = [
    "#0072B2",
    "#D55E00",
    "#009E73",
    "#CC79A7",
    "#E69F00",
    "#56B4E9",
    "#F0E442",
    "#666666",
]
FONT_CANDIDATES = [
    "Noto Sans CJK SC",
    "Source Han Sans SC",
    "Microsoft YaHei",
    "SimHei",
    "Noto Sans CJK JP",
    "Arial",
    "DejaVu Sans",
]


class FigureError(ValueError):
    """An input, mapping, or export validation error."""


def read_json(path: Path):
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_json(path: Path, value) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def finite_number(record: dict, field: str, locator: str) -> tuple[float, object]:
    if field not in record:
        raise FigureError(f"Missing required field {field!r} at {locator}.")
    raw = record[field]
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raise FigureError(f"Missing numeric value in field {field!r} at {locator}.")
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise FigureError(
            f"Non-numeric value {raw!r} in field {field!r} at {locator}."
        ) from exc
    if not math.isfinite(value):
        raise FigureError(f"Non-finite value in field {field!r} at {locator}.")
    return value, raw


def load_records(data_spec: dict, job_path: Path) -> tuple[list[dict], list[str], dict]:
    if not isinstance(data_spec, dict):
        raise FigureError("The job field 'data' must be an object.")
    if "records" in data_spec:
        records = data_spec["records"]
        if not isinstance(records, list) or not records:
            raise FigureError("data.records must be a non-empty list of objects.")
        if not all(isinstance(record, dict) for record in records):
            raise FigureError("Every inline record must be a JSON object.")
        locators = [f"record:{index + 1}" for index in range(len(records))]
        source = {
            "kind": "inline_records",
            "record_count": len(records),
            "locator_convention": "record is 1-based in data.records",
        }
        return copy.deepcopy(records), locators, source

    relative_path = data_spec.get("path")
    if not relative_path:
        raise FigureError("Provide either data.path or data.records.")
    source_path = (job_path.parent / relative_path).resolve()
    if not source_path.is_file():
        raise FigureError(f"Source data file does not exist: {source_path}")
    suffix = source_path.suffix.lower()
    records: list[dict]
    locators: list[str]
    if suffix in {".csv", ".tsv"}:
        delimiter = "\t" if suffix == ".tsv" else ","
        with source_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, delimiter=delimiter)
            if not reader.fieldnames:
                raise FigureError(f"Source table has no header: {source_path}")
            duplicates = {name for name in reader.fieldnames if reader.fieldnames.count(name) > 1}
            if duplicates:
                raise FigureError(f"Duplicate source columns: {sorted(duplicates)}")
            records = [dict(row) for row in reader]
            locators = [f"line:{index + 2}" for index in range(len(records))]
        convention = "line is the 1-based physical CSV/TSV line; header is line 1"
    elif suffix == ".json":
        value = read_json(source_path)
        if isinstance(value, dict) and isinstance(value.get("records"), list):
            value = value["records"]
        if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
            raise FigureError("JSON source must be an array of objects or contain records[].")
        records = [dict(row) for row in value]
        locators = [f"/{index}" for index in range(len(records))]
        convention = "JSON Pointer array index is 0-based"
    else:
        raise FigureError("Supported source formats are CSV, TSV, and JSON records.")
    if not records:
        raise FigureError(f"Source data contains no records: {source_path}")
    source = {
        "kind": "file",
        "path": str(source_path),
        "format": suffix[1:],
        "sha256": sha256_file(source_path),
        "record_count": len(records),
        "locator_convention": convention,
    }
    return records, locators, source


def choose_font(style: dict) -> tuple[str, str]:
    candidates = style.get("font_families") or FONT_CANDIDATES
    if not isinstance(candidates, list) or not candidates:
        raise FigureError("style.font_families must be a non-empty list.")
    installed = {item.name: item.fname for item in fm.fontManager.ttflist}
    for name in candidates:
        if name in installed:
            return name, installed[name]
    raise FigureError(
        "None of the requested fonts is installed: " + ", ".join(candidates)
    )


def collect_required_text(chart: dict, categories: list[str] | None = None) -> list[str]:
    values: list[str] = []
    for key in ("title", "x_label", "y_label", "colorbar_label"):
        value = chart.get(key)
        if value:
            values.append(str(value))
    for series in chart.get("series", []):
        if series.get("label"):
            values.append(str(series["label"]))
    if categories:
        values.extend(categories)
    return list(dict.fromkeys(value for value in values if value))


def check_glyphs(font_path: str, texts: list[str]) -> None:
    from matplotlib.ft2font import FT2Font

    face = FT2Font(font_path)
    missing = sorted(
        {
            character
            for text in texts
            for character in text
            if ord(character) >= 0x2E80 and face.get_char_index(ord(character)) == 0
        }
    )
    if missing:
        raise FigureError(
            f"Selected font {font_path} lacks required glyphs: {''.join(missing)}. "
            "Install a source-appropriate font or set style.font_families to an installed font."
        )


def mapping_entry(
    element_id: str,
    role: str,
    locator: str,
    record: dict,
    fields: dict,
    geometry: dict,
) -> dict:
    return {
        "element_id": element_id,
        "role": role,
        "source_locator": locator,
        "source_fields": {name: record.get(field) for name, field in fields.items()},
        "field_names": fields,
        "geometry": geometry,
    }


def prepare_axes(chart: dict, style: dict):
    width_mm = float(style.get("width_mm", 180))
    height_mm = float(style.get("height_mm", 110))
    if not (20 <= width_mm <= 1000 and 20 <= height_mm <= 1000):
        raise FigureError("Figure dimensions must be between 20 and 1000 mm.")
    dpi = int(style.get("dpi", 300))
    if not (72 <= dpi <= 1200):
        raise FigureError("Export DPI must be between 72 and 1200.")
    font_size = float(style.get("font_size_pt", 8))
    font_name, font_path = choose_font(style)
    plt.rcParams.update(
        {
            "font.family": font_name,
            "font.size": font_size,
            "axes.titlesize": float(style.get("title_size_pt", font_size + 1)),
            "axes.labelsize": float(style.get("axis_label_size_pt", font_size)),
            "axes.linewidth": float(style.get("axis_linewidth_pt", 0.8)),
            "xtick.labelsize": float(style.get("tick_size_pt", font_size)),
            "ytick.labelsize": float(style.get("tick_size_pt", font_size)),
            "legend.fontsize": float(style.get("legend_size_pt", font_size)),
            "svg.fonttype": "none",
            "svg.hashsalt": "sourcebound-scientific-figures-v1",
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "axes.unicode_minus": False,
        }
    )
    fig, ax = plt.subplots(
        figsize=(width_mm / 25.4, height_mm / 25.4),
        constrained_layout=bool(style.get("constrained_layout", True)),
    )
    return fig, ax, dpi, font_name, font_path


def apply_common_axes(ax, chart: dict, style: dict) -> None:
    if chart.get("title"):
        ax.set_title(str(chart["title"]))
    if chart.get("x_label"):
        ax.set_xlabel(str(chart["x_label"]))
    if chart.get("y_label"):
        ax.set_ylabel(str(chart["y_label"]))
    if chart.get("y_scale"):
        ax.set_yscale(chart["y_scale"])
    if chart.get("x_scale"):
        ax.set_xscale(chart["x_scale"])
    if chart.get("x_ticks") is not None:
        ticks = chart["x_ticks"]
        labels = chart.get("x_tick_labels")
        if labels is not None and len(labels) != len(ticks):
            raise FigureError("chart.x_tick_labels must have the same length as chart.x_ticks.")
        ax.set_xticks(ticks, labels=labels)
    if chart.get("show_values", False) and chart.get("kind") in {"grouped_bar", "line", "scatter"}:
        ax.margins(y=float(chart.get("value_label_margin", 0.15)))
    limits = chart.get("y_limits")
    if limits is not None:
        if not isinstance(limits, list) or len(limits) != 2:
            raise FigureError("chart.y_limits must be [lower, upper], with null allowed.")
        ax.set_ylim(bottom=limits[0], top=limits[1])
    if chart.get("grid", False):
        ax.grid(axis=chart.get("grid_axis", "y"), alpha=0.25, linewidth=0.5)
    if style.get("hide_top_right", True):
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)


def has_declared_error(series: dict) -> bool:
    return any(series.get(key) for key in ("error_field", "low_field", "high_field"))


def series_color(style: dict, item: dict, series_index: int) -> str:
    field = item["field"]
    if item.get("color") is not None:
        return item["color"]
    assigned = style.get("series_colors", {})
    if not isinstance(assigned, dict):
        raise FigureError("style.series_colors must be an object keyed by series field.")
    if field in assigned:
        return assigned[field]
    if assigned:
        raise FigureError(f"style.series_colors has no color for series field {field!r}.")
    palette = style.get("palette") or PALETTE
    return palette[series_index % len(palette)]


def extract_error(chart: dict, item: dict, record: dict, locator: str, center: float, x: float):
    interval_requested = item.get("low_field") is not None or item.get("high_field") is not None
    if interval_requested:
        if not item.get("low_field") or not item.get("high_field"):
            raise FigureError("Both low_field and high_field are required for an interval error.")
        if item.get("error_field"):
            raise FigureError("Use error_field or low_field/high_field, not both, in one series.")
        low, raw_low = finite_number(record, item["low_field"], locator)
        high, raw_high = finite_number(record, item["high_field"], locator)
        lower = center - low
        upper = high - center
        if lower < 0 or upper < 0:
            raise FigureError(
                f"Central value {center} lies outside its declared interval [{low}, {high}] at {locator}."
            )
        if chart.get("y_scale") == "log" and (low <= 0 or high <= 0):
            raise FigureError("Log-scale interval bounds must both be positive.")
        return {
            "role": "interval_error",
            "yerr": (lower, upper),
            "fields": {"center": item["field"], "lower_bound": item["low_field"], "upper_bound": item["high_field"]},
            "geometry": {
                "x": x,
                "center": center,
                "minus": low,
                "plus": high,
                "lower_distance": lower,
                "upper_distance": upper,
                "raw_low": raw_low,
                "raw_high": raw_high,
                "meaning": chart["error_meaning"],
            },
        }
    error_field = item.get("error_field")
    if not error_field:
        return None
    error, raw_error = finite_number(record, error_field, locator)
    if error < 0:
        raise FigureError(f"Negative error-bar magnitude at {locator}: {error}.")
    return {
        "role": "symmetric_error",
        "yerr": error,
        "fields": {"center": item["field"], "magnitude": error_field},
        "geometry": {
            "x": x,
            "center": center,
            "minus": center - error,
            "plus": center + error,
            "raw_magnitude": raw_error,
            "meaning": chart["error_meaning"],
        },
    }


def readback_number(value: float, raw, value_format) -> str:
    if value_format:
        return format(value, value_format)
    return str(raw).strip()


def add_value_label(ax, chart: dict, style: dict, item: dict, element_id: str, x: float, value: float, error_info, locator: str, record: dict, horizontal_alignment=None):
    if not chart.get("show_values", False):
        return None
    value_format = chart.get("value_format")
    value_text = readback_number(value, record[item["field"]], value_format)
    if error_info and error_info["role"] == "interval_error":
        geometry = error_info["geometry"]
        low_text = readback_number(geometry["minus"], geometry["raw_low"], value_format)
        high_text = readback_number(geometry["plus"], geometry["raw_high"], value_format)
        text = f"{value_text} [{low_text}–{high_text}]"
    elif error_info and chart.get("show_error_values", False):
        magnitude = error_info["geometry"]["center"] - error_info["geometry"]["minus"]
        text = f"{value_text} ± {readback_number(magnitude, error_info['geometry']['raw_magnitude'], value_format)}"
    else:
        text = value_text
    label_position = item.get("value_label_position", chart.get("value_label_position", "above"))
    if label_position not in {"above", "below"}:
        raise FigureError("value_label_position must be 'above' or 'below'.")
    if error_info:
        label_y = error_info["geometry"]["plus" if label_position == "above" else "minus"]
    else:
        label_y = value
    label_offset = float(chart.get("value_label_offset_pt", 4))
    if label_position == "below":
        label_offset = -abs(label_offset)
    annotation = ax.annotate(
        text,
        (x, label_y),
        xytext=(item.get("value_label_dx_pt", chart.get("value_label_dx_pt", 0)), label_offset),
        textcoords="offset points",
        ha=horizontal_alignment or item.get("value_label_ha", chart.get("value_label_ha", "center")),
        va="bottom" if label_position == "above" else "top",
        fontsize=float(style.get("value_label_size_pt", plt.rcParams["font.size"])),
        rotation=float(chart.get("value_label_rotation", 0)),
        zorder=6,
    )
    annotation.set_gid(element_id)
    mapping = mapping_entry(
        element_id,
        "interval_readback" if error_info and error_info["role"] == "interval_error" else "value_readback",
        locator,
        record,
        error_info["fields"] if error_info else {"y": item["field"]},
        {"x": x, "y": value, "label_anchor_y": label_y, "label_position": label_position, "text": text},
    )
    mapping["display_text"] = text
    return mapping


def add_mapped_legend(ax, chart: dict, style: dict, series: list[dict], handles: list, mappings: list[dict]):
    kwargs = {"handles": handles, "loc": style.get("legend_loc", "best"), "frameon": False}
    if "legend_ncol" in style:
        kwargs["ncol"] = int(style["legend_ncol"])
    legend = ax.legend(**kwargs)
    for index, (item, handle, text) in enumerate(zip(series, legend.legend_handles, legend.get_texts())):
        field = item["field"]
        handle_id = f"legend-swatch-{field}"
        text_id = f"legend-label-{field}"
        handle.set_gid(handle_id)
        text.set_gid(text_id)
        for element_id, role in ((handle_id, "legend_swatch"), (text_id, "legend_label")):
            mappings.append(
                {
                    "element_id": element_id,
                    "role": role,
                    "source_locator": f"chart.series[{index}]",
                    "source_fields": {"series_field": field, "label": text.get_text()},
                    "field_names": {"series_field": "field", "label": "label"},
                    "geometry": {"legend_index": index},
                    "style": {"color": series_color(style, item, index)},
                }
            )
    return legend


def add_errorbar(ax, x, y, error, color, element_id: str) -> None:
    if isinstance(error, (tuple, list)) and len(error) == 2:
        yerr = [[error[0]], [error[1]]]
    else:
        yerr = [error]
    container = ax.errorbar(
        [x],
        [y],
        yerr=yerr,
        fmt="none",
        ecolor=color,
        elinewidth=0.8,
        capsize=2.5,
        capthick=0.8,
        zorder=4,
    )
    if container.lines[0] is not None:
        container.lines[0].set_gid(element_id)
    for index, line in enumerate(container.lines[1]):
        line.set_gid(f"{element_id}-cap-{index + 1}")
    for index, collection in enumerate(container.lines[2]):
        collection.set_gid(element_id if index == 0 and container.lines[0] is None else f"{element_id}-segment-{index + 1}")


def render_grouped_bar(ax, chart: dict, style: dict, records: list[dict], locators: list[str]):
    x_field = chart.get("x_field")
    series = chart.get("series")
    if not x_field or not isinstance(series, list) or not series:
        raise FigureError("grouped_bar requires x_field and a non-empty series list.")
    categories = [str(record.get(x_field, "")) for record in records]
    if any(not value for value in categories):
        raise FigureError("Every grouped_bar record needs a non-empty x category.")
    if len(set(categories)) != len(categories) and not chart.get("allow_duplicate_x", False):
        raise FigureError("Duplicate x categories make bar mapping ambiguous; aggregate only when requested.")
    if not chart.get("error_meaning") and any(has_declared_error(item) for item in series):
        raise FigureError("Set chart.error_meaning (for example SD, SEM, 95% CI, or reported Low–High interval) before drawing error bars.")
    count = len(series)
    width = 0.8 / count
    mappings = []
    legend_handles = []
    for series_index, item in enumerate(series):
        field = item.get("field")
        if not field:
            raise FigureError("Every series needs a field.")
        label = str(item.get("label", field))
        color = series_color(style, item, series_index)
        legend_handles.append(Rectangle((0, 0), 1, 1, facecolor=color, edgecolor="none", label=label))
        for index, (record, locator) in enumerate(zip(records, locators)):
            value, raw = finite_number(record, field, locator)
            if chart.get("y_scale") == "log" and value <= 0:
                raise FigureError(f"Log-scale bars require positive values; {locator} has {value}.")
            center = index - 0.4 + width * (series_index + 0.5)
            element_id = f"bar-r{index + 1:06d}-{field}"
            patch = ax.bar(
                center,
                value,
                width=width * 0.94,
                bottom=0,
                color=color,
                edgecolor=style.get("bar_edgecolor", "none"),
                linewidth=0.5,
                zorder=3,
            ).patches[0]
            patch.set_gid(element_id)
            fields = {"x": x_field, "y": field}
            mappings.append(
                mapping_entry(
                    element_id,
                    "bar_height",
                    locator,
                    record,
                    fields,
                    {"x": center, "baseline": 0, "height": value, "raw_y": raw},
                )
            )
            error_info = extract_error(chart, item, record, locator, value, center)
            if error_info:
                error_id = f"error-r{index + 1:06d}-{field}"
                add_errorbar(ax, center, value, error_info["yerr"], color, error_id)
                mappings.append(
                    mapping_entry(
                        error_id,
                        error_info["role"],
                        locator,
                        record,
                        error_info["fields"],
                        error_info["geometry"],
                    )
                )
            label_mapping = add_value_label(
                ax,
                chart,
                style,
                item,
                f"value-label-r{index + 1:06d}-{field}",
                center,
                value,
                error_info,
                locator,
                record,
                ("left" if index == 0 else "right" if index == len(records) - 1 else "center")
                if chart.get("value_label_edge_alignment", True) and "value_label_ha" not in item and "value_label_ha" not in chart and len(records) > 1
                else None,
            )
            if label_mapping:
                mappings.append(label_mapping)
    ax.set_xticks(np.arange(len(records)), categories)
    if chart.get("show_legend", True):
        add_mapped_legend(ax, chart, style, series, legend_handles, mappings)
    return mappings, categories


def xy_points(chart: dict, records: list[dict], locators: list[str]):
    x_field = chart.get("x_field")
    series = chart.get("series")
    if not x_field or not isinstance(series, list) or not series:
        raise FigureError("line/scatter requires x_field and a non-empty series list.")
    xs = []
    x_raw = []
    for record, locator in zip(records, locators):
        value, raw = finite_number(record, x_field, locator)
        xs.append(value)
        x_raw.append(raw)
    if chart.get("x_scale") == "log" and any(value <= 0 for value in xs):
        raise FigureError("Log-scale x values must be positive.")
    if any(has_declared_error(item) for item in series) and not chart.get("error_meaning"):
        raise FigureError("Set chart.error_meaning before drawing error bars.")
    return x_field, series, xs, x_raw


def render_line_or_scatter(ax, chart: dict, style: dict, records: list[dict], locators: list[str]):
    x_field, series, xs, x_raw = xy_points(chart, records, locators)
    mappings = []
    legend_handles = []
    kind = chart["kind"]
    for series_index, item in enumerate(series):
        field = item.get("field")
        if not field:
            raise FigureError("Every series needs a field.")
        label = str(item.get("label", field))
        color = series_color(style, item, series_index)
        ys = []
        for record, locator in zip(records, locators):
            value, _ = finite_number(record, field, locator)
            if chart.get("y_scale") == "log" and value <= 0:
                raise FigureError(f"Log-scale y values must be positive; {locator} has {value}.")
            ys.append(value)
        if kind == "line":
            connector = ax.plot(xs, ys, color=color, linewidth=1.2, marker="none", zorder=2)[0]
            connector_id = f"line-series-{field}"
            connector.set_gid(connector_id)
            mappings.append(
                {
                    "element_id": connector_id,
                    "role": "series_connector_preserving_input_order",
                    "source_locator": [f"{loc}:{x_field},{field}" for loc in locators],
                    "source_fields": {"x": x_field, "y": field},
                    "geometry": {"x": xs, "y": ys},
                }
            )
        legend_handles.append(
            Line2D([0], [0], color=color, marker="o", linewidth=1.2 if kind == "line" else 0, label=label)
        )
        for index, (record, locator) in enumerate(zip(records, locators)):
            value, raw_y = finite_number(record, field, locator)
            point_id = f"point-r{index + 1:06d}-{field}"
            point = ax.scatter([xs[index]], [value], s=22, color=color, zorder=3)
            point.set_gid(point_id)
            mappings.append(
                mapping_entry(
                    point_id,
                    "xy_point",
                    locator,
                    record,
                    {"x": x_field, "y": field},
                    {"x": xs[index], "y": value, "raw_x": x_raw[index], "raw_y": raw_y},
                )
            )
            error_info = extract_error(chart, item, record, locator, value, xs[index])
            if error_info:
                error_id = f"error-r{index + 1:06d}-{field}"
                add_errorbar(ax, xs[index], value, error_info["yerr"], color, error_id)
                mappings.append(
                    mapping_entry(
                        error_id,
                        error_info["role"],
                        locator,
                        record,
                        error_info["fields"],
                        error_info["geometry"],
                    )
                )
            label_mapping = add_value_label(
                ax,
                chart,
                style,
                item,
                f"value-label-r{index + 1:06d}-{field}",
                xs[index],
                value,
                error_info,
                locator,
                record,
                ("left" if index == 0 else "right" if index == len(records) - 1 else "center")
                if chart.get("value_label_edge_alignment", True) and "value_label_ha" not in item and "value_label_ha" not in chart and len(records) > 1
                else None,
            )
            if label_mapping:
                mappings.append(label_mapping)
    if chart.get("show_legend", True):
        add_mapped_legend(ax, chart, style, series, legend_handles, mappings)
    return mappings, collect_required_text(chart)


def render_heatmap(ax, chart: dict, style: dict, records: list[dict], locators: list[str]):
    row_field = chart.get("row_field")
    column_field = chart.get("column_field")
    value_field = chart.get("value_field")
    if not all((row_field, column_field, value_field)):
        raise FigureError("heatmap requires row_field, column_field, and value_field.")
    rows = list(dict.fromkeys(str(record.get(row_field, "")) for record in records))
    columns = list(dict.fromkeys(str(record.get(column_field, "")) for record in records))
    if not all(rows) or not all(columns):
        raise FigureError("Heatmap row and column labels must be non-empty.")
    pairs = set()
    values = []
    prepared = []
    for index, (record, locator) in enumerate(zip(records, locators)):
        row = str(record[row_field])
        column = str(record[column_field])
        pair = (row, column)
        if pair in pairs:
            raise FigureError(f"Duplicate heatmap cell {pair} at {locator}.")
        pairs.add(pair)
        value, raw = finite_number(record, value_field, locator)
        values.append(value)
        prepared.append((index, record, locator, rows.index(row), columns.index(column), value, raw))
    expected = len(rows) * len(columns)
    if len(records) != expected and not chart.get("allow_missing_cells", False):
        raise FigureError(f"Heatmap has {len(records)} cells but {expected} are required for a complete grid.")
    limits = chart.get("color_limits")
    if limits is None:
        lower, upper = min(values), max(values)
        if lower == upper:
            lower, upper = lower - 0.5, upper + 0.5
    else:
        if not isinstance(limits, list) or len(limits) != 2 or not limits[0] < limits[1]:
            raise FigureError("chart.color_limits must contain increasing [lower, upper] values.")
        lower, upper = map(float, limits)
    norm = mcolors.Normalize(vmin=lower, vmax=upper)
    cmap = plt.get_cmap(chart.get("colormap", "viridis"))
    mappings = []
    for index, record, locator, row_index, column_index, value, raw in prepared:
        element_id = f"cell-r{index + 1:06d}-{value_field}"
        patch = Rectangle(
            (column_index - 0.5, row_index - 0.5),
            1,
            1,
            facecolor=cmap(norm(value)),
            edgecolor="white",
            linewidth=0.5,
        )
        patch.set_gid(element_id)
        ax.add_patch(patch)
        mappings.append(
            mapping_entry(
                element_id,
                "heatmap_color",
                locator,
                record,
                {"row": row_field, "column": column_field, "color": value_field},
                {
                    "row_index": row_index,
                    "column_index": column_index,
                    "value": value,
                    "raw_value": raw,
                    "normalized_color": float(norm(value)),
                },
            )
        )
        if chart.get("show_values", True):
            text_color = "white" if norm(value) < 0.55 else "black"
            annotation = ax.text(
                column_index,
                row_index,
                format(value, chart.get("value_format", ".3g")),
                ha="center",
                va="center",
                color=text_color,
            )
            annotation.set_gid(f"label-r{index + 1:06d}-{value_field}")
    ax.set_xlim(-0.5, len(columns) - 0.5)
    ax.set_ylim(len(rows) - 0.5, -0.5)
    ax.set_xticks(np.arange(len(columns)), columns)
    ax.set_yticks(np.arange(len(rows)), rows)
    ax.set_aspect("equal")
    scalar = plt.cm.ScalarMappable(norm=norm, cmap=cmap)
    colorbar = ax.figure.colorbar(scalar, ax=ax, pad=0.02)
    if colorbar.solids is not None:
        colorbar.solids.set_rasterized(False)
    if chart.get("colorbar_label"):
        colorbar.set_label(str(chart["colorbar_label"]))
    return mappings, rows + columns


def png_details(path: Path) -> dict:
    with path.open("rb") as handle:
        signature = handle.read(8)
        if signature != b"\x89PNG\r\n\x1a\n":
            raise FigureError(f"Not a PNG file: {path}")
        length = struct.unpack(">I", handle.read(4))[0]
        chunk = handle.read(4)
        if chunk != b"IHDR":
            raise FigureError("PNG does not start with IHDR.")
        ihdr = handle.read(length)
        width, height = struct.unpack(">II", ihdr[:8])
    dpi = None
    with path.open("rb") as handle:
        payload = handle.read()
    marker = b"pHYs"
    position = payload.find(marker)
    if position >= 0 and position + 13 <= len(payload):
        x_ppm, y_ppm, unit = struct.unpack(">IIB", payload[position + 4 : position + 13])
        if unit == 1 and x_ppm and y_ppm:
            dpi = [x_ppm * 0.0254, y_ppm * 0.0254]
    image = plt.imread(path)
    nonwhite = float(np.mean(np.any(image[..., :3] < 0.98, axis=-1)))
    pixel_std = float(np.std(image[..., :3]))
    return {
        "width_px": width,
        "height_px": height,
        "dpi": dpi,
        "nonwhite_fraction": nonwhite,
        "pixel_std": pixel_std,
    }


def verify_exports(provenance: dict, base_dir: Path) -> dict:
    checks = []
    artifacts = provenance["artifacts"]
    svg_path = base_dir / artifacts["svg"]
    png_path = base_dir / artifacts["png"]
    pdf_path = base_dir / artifacts["pdf"]
    import xml.etree.ElementTree as ET

    root = ET.parse(svg_path).getroot()
    ids = {element.attrib["id"] for element in root.iter() if "id" in element.attrib}
    missing_ids = sorted(set(provenance["expected_element_ids"]) - ids)
    checks.append(
        {
            "name": "mapped_artists_exist_in_editable_svg",
            "passed": not missing_ids,
            "missing_ids": missing_ids,
        }
    )
    text_nodes = [element for element in root.iter() if element.tag.rsplit("}", 1)[-1] == "text"]
    visible_text = "\n".join("".join(element.itertext()) for element in text_nodes)
    missing_text = [text for text in provenance["expected_texts"] if text not in visible_text]
    checks.append(
        {
            "name": "required_labels_remain_svg_text",
            "passed": not missing_text,
            "text_node_count": len(text_nodes),
            "missing_text": missing_text,
        }
    )
    image_nodes = [element for element in root.iter() if element.tag.rsplit("}", 1)[-1] == "image"]
    checks.append(
        {
            "name": "chart_contains_no_raster_image_substitute",
            "passed": not image_nodes,
            "image_node_count": len(image_nodes),
        }
    )
    details = png_details(png_path)
    target_dpi = provenance["export"]["dpi"]
    dpi_passed = details["dpi"] is not None and all(
        abs(measured - target_dpi) <= 1.0 for measured in details["dpi"]
    )
    checks.append({"name": "png_has_requested_resolution", "passed": dpi_passed, **details})
    content_passed = details["nonwhite_fraction"] > 0.0001 and details["pixel_std"] > 0.001
    checks.append({"name": "png_is_not_blank", "passed": content_passed})
    pdf_header = pdf_path.read_bytes()[:8]
    checks.append(
        {
            "name": "pdf_file_signature",
            "passed": pdf_header.startswith(b"%PDF-"),
            "header": pdf_header.decode("ascii", errors="replace"),
        }
    )
    source = provenance["source"]
    if source.get("kind") == "file" and Path(source["path"]).is_file():
        checks.append(
            {
                "name": "source_hash_unchanged",
                "passed": sha256_file(Path(source["path"])) == source["sha256"],
            }
        )
    return {
        "schema_version": "sourcebound-render-report/v1",
        "status": "passed" if all(check["passed"] for check in checks) else "failed",
        "checks": checks,
        "mechanical_limit": "These checks do not replace visual inspection or source-based scientific review.",
    }


def render(job_path: Path, out_dir: Path, overwrite: bool) -> None:
    job = read_json(job_path)
    if job.get("schema_version") != JOB_SCHEMA:
        raise FigureError(f"schema_version must be {JOB_SCHEMA!r}.")
    chart = job.get("chart")
    if "style_path" in job and "style" in job:
        raise FigureError("Use only one of style_path or style.")
    if "style_path" in job:
        style_path = (job_path.parent / job["style_path"]).resolve()
        if not style_path.is_file():
            raise FigureError(f"Style file does not exist: {style_path}")
        style = read_json(style_path)
    else:
        style = job.get("style", {})
    if not isinstance(style, dict):
        raise FigureError("style must be a JSON object.")
    if not isinstance(chart, dict) or chart.get("kind") not in {"grouped_bar", "line", "scatter", "heatmap"}:
        raise FigureError("chart.kind must be grouped_bar, line, scatter, or heatmap.")
    if chart["kind"] in {"grouped_bar", "line", "scatter"}:
        series_fields = [item.get("field") for item in chart.get("series", []) if isinstance(item, dict)]
        if len(series_fields) != len(set(series_fields)):
            raise FigureError("Series fields must be unique so element IDs cannot collide.")
    records, locators, source = load_records(job.get("data"), job_path)
    stem = job.get("output_stem", "figure")
    if not isinstance(stem, str) or not stem or any(character in stem for character in "/\\"):
        raise FigureError("output_stem must be one safe filename stem.")
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "svg": out_dir / f"{stem}.svg",
        "png": out_dir / f"{stem}.png",
        "pdf": out_dir / f"{stem}.pdf",
    }
    auxiliary = [
        out_dir / f"{stem}.provenance.json",
        out_dir / f"{stem}.render_report.json",
        out_dir / f"{stem}.reproduce.job.json",
    ]
    if not overwrite:
        existing = [str(path) for path in list(paths.values()) + auxiliary if path.exists()]
        if existing:
            raise FigureError("Refusing to overwrite existing outputs: " + ", ".join(existing))
    fig, ax, dpi, font_name, font_path = prepare_axes(chart, style)
    if chart["kind"] == "grouped_bar":
        mappings, categories = render_grouped_bar(ax, chart, style, records, locators)
    elif chart["kind"] in {"line", "scatter"}:
        mappings, categories = render_line_or_scatter(ax, chart, style, records, locators)
    else:
        mappings, categories = render_heatmap(ax, chart, style, records, locators)
    apply_common_axes(ax, chart, style)
    required_text = collect_required_text(chart, categories)
    required_text = list(dict.fromkeys(required_text + [item["display_text"] for item in mappings if item.get("display_text")]))
    check_glyphs(font_path, required_text)
    save_warnings = []
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            fig.canvas.draw()
            fig.savefig(paths["svg"], format="svg", metadata={"Date": None, "Creator": "figure_tool.py"})
            fig.savefig(paths["png"], format="png", dpi=dpi, transparent=bool(style.get("transparent", False)))
            fig.savefig(paths["pdf"], format="pdf", metadata={"Creator": "figure_tool.py"})
        save_warnings = [str(item.message) for item in caught]
    finally:
        plt.close(fig)
    reproduced = copy.deepcopy(job)
    reproduced["data"] = {"records": records}
    reproduced.pop("style_path", None)
    reproduced["style"] = style
    reproduced["source_origin"] = source
    write_json(out_dir / f"{stem}.reproduce.job.json", reproduced)
    provenance = {
        "schema_version": "sourcebound-figure-provenance/v1",
        "tool": {"name": "figure_tool.py", "version": TOOL_VERSION},
        "runtime": {
            "python": platform.python_version(),
            "matplotlib": matplotlib.__version__,
            "numpy": np.__version__,
        },
        "source": source,
        "source_version": job.get("source_version"),
        "source_description": job.get("source_description"),
        "case_id": job.get("case_id"),
        "artifacts": {key: path.name for key, path in paths.items()},
        "reproduce_job": f"{stem}.reproduce.job.json",
        "export": {
            "dpi": dpi,
            "svg_fonttype": "none (editable text)",
            "pdf_fonttype": "TrueType (42)",
            "font_family": font_name,
            "font_path": font_path,
            "transparent_png": bool(style.get("transparent", False)),
            "color_space": "RGB; no CMYK conversion is claimed",
        },
        "mappings": mappings,
        "expected_element_ids": [item["element_id"] for item in mappings],
        "expected_texts": required_text,
        "error_meaning": chart.get("error_meaning"),
        "warnings": save_warnings,
        "manual_changes": job.get("manual_changes", []),
        "uncertainty": job.get("uncertainty", []),
    }
    write_json(out_dir / f"{stem}.provenance.json", provenance)
    report = verify_exports(provenance, out_dir)
    report["warnings"] = save_warnings
    write_json(out_dir / f"{stem}.render_report.json", report)
    if report["status"] != "passed":
        raise FigureError(f"Export verification failed; inspect {out_dir / f'{stem}.render_report.json'}")
    print(
        json.dumps(
            {
                "status": "passed",
                "svg": str(paths["svg"]),
                "png": str(paths["png"]),
                "pdf": str(paths["pdf"]),
                "mapped_elements": len(mappings),
                "render_report": str(out_dir / f"{stem}.render_report.json"),
            },
            ensure_ascii=False,
        )
    )


def verify(provenance_path: Path, out_path: Path) -> None:
    provenance = read_json(provenance_path)
    report = verify_exports(provenance, provenance_path.parent)
    write_json(out_path, report)
    print(json.dumps({"status": report["status"], "report": str(out_path)}, ensure_ascii=False))
    if report["status"] != "passed":
        raise FigureError("Independent export verification failed.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    render_parser = subparsers.add_parser("render", help="Render a source-bound chart job.")
    render_parser.add_argument("--job", type=Path, required=True)
    render_parser.add_argument("--out", type=Path, required=True)
    render_parser.add_argument("--overwrite", action="store_true")
    verify_parser = subparsers.add_parser("verify", help="Independently recheck retained artifacts.")
    verify_parser.add_argument("--provenance", type=Path, required=True)
    verify_parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    try:
        if arguments.command == "render":
            render(arguments.job.resolve(), arguments.out.resolve(), arguments.overwrite)
        else:
            verify(arguments.provenance.resolve(), arguments.out.resolve())
    except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
