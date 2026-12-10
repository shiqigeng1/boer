#!/usr/bin/env python3
"""Independently audit fixed-calendar figures and one source-bound data edit.

The primary source and audit specification are independent of the figure job.
No expected value is read from the renderer's provenance if it can instead be
recovered from the primary records and the declared source-index chain.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


class AuditError(ValueError):
    pass


def read_json(path: Path):
    with path.open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def job_records(path: Path) -> tuple[dict, list[dict]]:
    job = read_json(path)
    data = job.get("data", {})
    if "records" in data:
        records = copy.deepcopy(data["records"])
    elif data.get("path"):
        records = read_json((path.parent / data["path"]).resolve())
    else:
        raise AuditError("The figure job must have data.path or data.records.")
    if not isinstance(records, list) or not all(isinstance(record, dict) for record in records):
        raise AuditError("Only a nonempty JSON record list is accepted by this audit.")
    return job, records


def start_check(checks: list, name: str, passed: bool, **details) -> None:
    checks.append({"name": name, "passed": bool(passed), **details})


def svg_context(path: Path):
    root = ET.parse(path).getroot()
    by_id = {}
    for node in root.iter():
        element_id = node.attrib.get("id")
        if element_id:
            if element_id in by_id:
                raise AuditError(f"Duplicate SVG id {element_id}")
            by_id[element_id] = node
    text = "\n".join("".join(node.itertext()) for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "text")
    paint = {}
    for element_id, node in by_id.items():
        declarations = " ".join(child.attrib.get("style", "") for child in node.iter()).lower()
        paint[element_id] = re.findall(r"(?:fill|stroke)\s*:\s*(#[0-9a-f]{6})", declarations)
    return root, by_id, text, paint


def svg_point_coordinates(by_id: dict) -> dict:
    """Read actual point locations from SVG <use>, not from provenance geometry."""
    coordinates = {}
    for element_id, node in by_id.items():
        if not element_id.startswith("point-"):
            continue
        candidates = []
        for child in node.iter():
            if child.tag.rsplit("}", 1)[-1] != "use":
                continue
            if "x" in child.attrib and "y" in child.attrib:
                candidates.append((float(child.attrib["x"]), float(child.attrib["y"])))
        if candidates:
            if len(candidates) != 1:
                raise AuditError(f"Point {element_id} has ambiguous SVG coordinate anchors: {len(candidates)}")
            coordinates[element_id] = candidates[0]
    return coordinates


def check_actual_svg_geometry(states: list[dict], by_id: dict, point_states: dict):
    pixels = svg_point_coordinates(by_id)
    errors = []
    fit_metrics = {}
    for field in dict.fromkeys(state["field"] for state in states):
        observed = sorted((state for state in states if state["field"] == field and state["kind"] == "observed_numeric"), key=lambda state: state["date"])
        points = []
        for state in observed:
            point_id = f"point-{state['date']}-{field}"
            if point_id not in pixels:
                errors.append({"id": point_id, "reason": "Cannot read an actual SVG x/y point coordinate."})
                continue
            points.append((state, *pixels[point_id]))
        if len(points) < 2:
            continue
        scales = []
        for first, second in zip(points, points[1:]):
            date_delta = (second[0]["date"] - first[0]["date"]).days
            pixel_delta = second[1] - first[1]
            if date_delta <= 0 or pixel_delta <= 0:
                errors.append({"field": field, "dates": [first[0]["date"].isoformat(), second[0]["date"].isoformat()], "reason": "Date order and SVG x displacement disagree."})
            else:
                scales.append(pixel_delta / date_delta)
        if scales:
            nominal = sum(scales) / len(scales)
            if nominal <= 0 or any(abs(scale - nominal) > 1e-4 for scale in scales):
                errors.append({"field": field, "reason": "SVG x distances do not preserve true calendar intervals.", "pixels_per_day": scales})
            fit_metrics[f"{field}_pixels_per_day"] = nominal
        if has_falsifiable_linear_y_check(points):
            values = [point[0]["value"] for point in points]
            ys = [point[2] for point in points]
            mean_value = sum(values) / len(values)
            mean_y = sum(ys) / len(ys)
            denominator = sum((value - mean_value) ** 2 for value in values)
            if denominator > 0:
                slope = sum((value - mean_value) * (y - mean_y) for value, y in zip(values, ys)) / denominator
                intercept = mean_y - slope * mean_value
                residual = max(abs(y - (intercept + slope * value)) for value, y in zip(values, ys))
                if slope >= 0 or residual > 1e-4:
                    errors.append({"field": field, "reason": "Actual SVG y positions are not a linear mapping of the independently read numeric values.", "slope": slope, "max_residual_px": residual})
                fit_metrics[field] = {"pixel_per_unit": slope, "max_affine_residual_px": residual, "unique_values": len(set(values))}
    return pixels, errors, fit_metrics


def has_falsifiable_linear_y_check(points) -> bool:
    """At least three distinct values give an independently falsifiable y check."""
    return len({point[0]["value"] for point in points}) >= 3


def expected_states(spec: dict, job: dict, records: list[dict], original: list[dict], after: bool, checks: list):
    chart = job["chart"]
    fields = spec["fields"]
    date_field = fields["date"]
    entity_field = fields["entity"]
    value_field = fields["value"]
    quality_field = fields.get("quality")
    lower_field, upper_field = fields.get("low"), fields.get("high")
    if bool(lower_field) != bool(upper_field):
        raise AuditError("Audit source fields.low and high must be declared together or both null.")
    calendar = chart["calendar"]
    start, end = dt.date.fromisoformat(calendar["start"]), dt.date.fromisoformat(calendar["end"])
    step = calendar["step_days"]
    if not isinstance(step, int) or isinstance(step, bool) or step < 1 or (end - start).days % step:
        raise AuditError("The audit calendar must be exact integral-day periods with an endpoint on the grid.")
    dates = [start + dt.timedelta(days=n * step) for n in range((end - start).days // step + 1)]
    by_date = {record[chart["x_field"]]: record for record in records}
    if len(by_date) != len(records):
        raise AuditError("Duplicate dates in the mapped wide input cannot be distinguished by this audit.")
    original_keys = {(record[entity_field], record[date_field]) for record in original}
    if len(original_keys) != len(original):
        raise AuditError("Duplicate entity/date rows in the primary source make this audit ambiguous.")
    raw_by_date = {}
    for record in original:
        raw_by_date.setdefault(record[entity_field], {})[record[date_field]] = record
    states = []
    index_errors = []
    metadata_errors = []
    series_fields = [item["field"] for item in chart["series"]]
    if set(series_fields) != set(spec["series"]):
        raise AuditError("The independent audit specification must describe every and only the plotted series.")
    for item in chart["series"]:
        field = item["field"]
        definition = spec["series"][field]
        entity = definition["entity"]
        index_field = definition["source_index_field"]
        for date in dates:
            iso = date.isoformat()
            record = by_date.get(iso)
            raw_record = raw_by_date.get(entity, {}).get(iso)
            index = record.get(index_field) if record is not None else None
            if index is None:
                if raw_record is not None:
                    index_errors.append({"date": iso, "field": field, "reason": "Primary source row exists but source index is absent."})
            else:
                if not isinstance(index, int) or isinstance(index, bool) or not (0 <= index < len(original)):
                    index_errors.append({"date": iso, "field": field, "index": index})
                else:
                    linked = original[index]
                    if linked is not raw_record or linked.get(entity_field) != entity or linked.get(date_field) != iso:
                        index_errors.append({"date": iso, "field": field, "index": index, "linked_date": linked.get(date_field), "linked_entity": linked.get(entity_field)})
            source_value = raw_record.get(value_field) if raw_record is not None else None
            source_quality = raw_record.get(quality_field) if raw_record is not None and quality_field else None
            presence_name = item.get("presence_field")
            presence = record.get(presence_name) if record is not None and presence_name else raw_record is not None
            if item.get("label", field) != definition["expected_label"]:
                metadata_errors.append({"field": field, "reason": "Series label does not match the independent source-entity key.", "expected": definition["expected_label"], "actual": item.get("label", field)})
            if presence != (raw_record is not None):
                metadata_errors.append({"date": iso, "field": field, "declared_presence": presence, "primary_record_exists": raw_record is not None})
            if record is not None and item.get("quality_field") and record[item["quality_field"]] != source_quality:
                metadata_errors.append({"date": iso, "field": field, "reason": "quality_attribute_mismatch"})
            if source_value is None or (isinstance(source_value, str) and not source_value.strip()):
                state = "unreported_period" if raw_record is None else "explicit_null"
                value = None
            else:
                try:
                    value = float(source_value)
                except (TypeError, ValueError):
                    raise AuditError(f"Non-numeric source value at {entity}/{iso}: {source_value!r}")
                if not math.isfinite(value):
                    raise AuditError(f"Non-finite source value at {entity}/{iso}")
                flag = str(source_quality).split(",", 1)[0].strip() if source_quality is not None else ""
                state = "flagged_trace" if flag in item.get("trace_flags", []) else "observed_numeric"
            change = spec.get("one_value_edit")
            modified_here = after and change and change["field"] == field and change["date"] == iso
            if modified_here:
                if state != "observed_numeric":
                    raise AuditError("The selected nonempty center edit must retain a numeric source-state classification.")
                raw_override = change["after"]
                if record is None:
                    metadata_errors.append({"date": iso, "field": field, "reason": "The edited source record is missing from the figure job."})
                else:
                    value = float(raw_override)
                    if str(record[field]) != str(raw_override):
                        metadata_errors.append({"date": iso, "field": field, "reason": "Edited center does not match the independent change request.", "actual": record[field], "expected": raw_override})
            elif record is not None and raw_record is not None and not after and record.get(field) != source_value:
                metadata_errors.append({"date": iso, "field": field, "reason": "Unchanged original center differs from its primary source.", "source": source_value, "job": record.get(field)})
            states.append({"date": date, "field": field, "label": item.get("label", field), "kind": state, "value": value, "source": source_value, "quality": source_quality, "index": index, "original": raw_record})
    start_check(checks, "primary_source_row_indices", not index_errors, errors=index_errors)
    start_check(checks, "source_presence_quality_and_unchanged_values", not metadata_errors, errors=metadata_errors)
    return states


def expected_segments(states: list[dict]):
    result = {}
    for field in dict.fromkeys(state["field"] for state in states):
        segments = []
        current = []
        for state in sorted((row for row in states if row["field"] == field), key=lambda row: row["date"]):
            if state["kind"] == "observed_numeric":
                current.append(state)
            elif current:
                segments.append(current)
                current = []
        if current:
            segments.append(current)
        result[field] = [[state["date"].isoformat() for state in segment] for segment in segments]
    return result


def inspect_phase(name: str, job_path: Path, provenance_path: Path, spec: dict, original: list[dict], checks: list):
    job, records = job_records(job_path)
    provenance = read_json(provenance_path)
    chart = job["chart"]
    if chart.get("x_type") != "date" or chart.get("missing_data_policy") != "gap":
        start_check(checks, f"{name}_date_and_gap_policy", False)
    if chart.get("y_scale") not in {None, "linear"}:
        raise AuditError("This audit's actual SVG y-coordinate check requires a linear numeric axis.")
    svg_path = provenance_path.parent / provenance["artifacts"]["svg"]
    root, by_id, svg_text, paint = svg_context(svg_path)
    mappings = [mapping for mapping in provenance["mappings"] if mapping.get("element_id")]
    by_map = {}
    for mapping in mappings:
        if mapping["element_id"] in by_map:
            raise AuditError(f"Duplicate mapped element {mapping['element_id']}")
        by_map[mapping["element_id"]] = mapping
    states = expected_states(spec, job, records, original, after=name != "before", checks=checks)
    point_failures = []
    numeric_value_errors = []
    missing_svg_ids = []
    color_errors = []
    interval_errors = []
    zero_ids = []
    point_states = {}
    style_colors = job.get("style", {}).get("series_colors", {})
    for state in states:
        field = state["field"]
        date = state["date"]
        iso = date.isoformat()
        point_id = f"point-{date}-{field}"
        expected_color = style_colors.get(field)
        if not isinstance(expected_color, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", expected_color):
            color_errors.append({"field": field, "reason": "The audit requires an explicit semantic style.series_colors entry."})
        if state["kind"] == "observed_numeric":
            point_states[(field, iso)] = state
            mapping = by_map.get(point_id)
            if mapping is None or mapping.get("role") != "xy_point":
                point_failures.append({"id": point_id, "expected": state["value"], "actual": None})
                numeric_value_errors.append({"id": point_id, "expected": state["value"], "actual": None})
                continue
            geometry = mapping.get("geometry", {})
            incorrect = []
            if not isinstance(geometry.get("y"), (int, float)) or not math.isclose(geometry["y"], state["value"], abs_tol=1e-9):
                incorrect.append({"expected": state["value"], "actual": geometry.get("y")})
            if geometry.get("x_iso") != iso or geometry.get("raw_x") != iso:
                incorrect.append({"date": iso, "geometry": geometry})
            if mapping.get("source_fields", {}).get("quality_flags") != state["quality"]:
                incorrect.append({"quality": state["quality"], "mapped": mapping.get("source_fields")})
            if bool(state["value"] == 0) != bool(geometry.get("observed_zero")):
                incorrect.append("observed_zero flag disagreement")
            if incorrect:
                point_failures.append({"id": point_id, "errors": incorrect})
                if not isinstance(geometry.get("y"), (int, float)) or not math.isclose(geometry["y"], state["value"], abs_tol=1e-9):
                    numeric_value_errors.append({"id": point_id, "expected": state["value"], "actual": geometry.get("y")})
            if state["value"] == 0:
                zero_ids.append(point_id)
            if point_id not in by_id:
                missing_svg_ids.append(point_id)
            elif expected_color and expected_color.lower() not in paint[point_id]:
                color_errors.append({"id": point_id, "expected": expected_color, "actual_paints": paint[point_id]})
            # Compare coordinate differences between dates; the epoch is irrelevant.
            if fields_bounds := spec["fields"].get("low"):
                high_field = spec["fields"]["high"]
                error = by_map.get(f"error-{date}-{field}")
                if error is None:
                    interval_errors.append({"id": point_id, "missing": True})
                else:
                    geometry = error.get("geometry", {})
                    expected_low = float(state["original"][fields_bounds])
                    expected_high = float(state["original"][high_field])
                    if not math.isclose(geometry.get("minus", float("nan")), expected_low, abs_tol=1e-9) or not math.isclose(geometry.get("plus", float("nan")), expected_high, abs_tol=1e-9):
                        interval_errors.append({"id": point_id, "expected": [expected_low, expected_high], "actual": [geometry.get("minus"), geometry.get("plus")]})
            elif any(mapping.get("role") in {"interval_error", "symmetric_error"} and mapping.get("element_id") == f"error-{date}-{field}" for mapping in mappings):
                interval_errors.append({"id": point_id, "reason": "No uncertainty bounds are declared in the primary-source specification, yet an error bar is mapped."})
        else:
            if point_id in by_map or point_id in by_id:
                point_failures.append({"id": point_id, "reason": "A nonnumeric state must not have a numeric SVG point.", "kind": state["kind"]})
            if by_map.get(f"error-{date}-{field}"):
                interval_errors.append({"id": point_id, "reason": "An error bar cannot be retained without its numeric center."})
        if chart.get("show_source_status"):
            status_id = f"status-{date}-{field}"
            status_mapping = by_map.get(status_id)
            expected_row = [item["field"] for item in chart["series"]].index(field)
            if not status_mapping or status_mapping.get("status") != state["kind"] or status_mapping.get("geometry", {}).get("band_row") != expected_row or status_mapping.get("geometry", {}).get("y_numeric") is not None:
                point_failures.append({"id": status_id, "reason": "Incorrect source-status category, row, or nonnumeric-axis encoding.", "expected": state["kind"]})
            if status_id not in by_id:
                missing_svg_ids.append(status_id)
    spacing_errors = []
    for field in dict.fromkeys(state["field"] for state in states):
        ordered = sorted((state for key, state in point_states.items() if key[0] == field), key=lambda state: state["date"])
        for one, two in zip(ordered, ordered[1:]):
            first = by_map[f"point-{one['date']}-{field}"]["geometry"]["x"]
            second = by_map[f"point-{two['date']}-{field}"]["geometry"]["x"]
            expected = (two["date"] - one["date"]).days
            if not math.isclose(second - first, expected, abs_tol=1e-9):
                spacing_errors.append({"field": field, "dates": [one["date"].isoformat(), two["date"].isoformat()], "expected_days": expected, "actual_x_delta": second - first})
    actual_pixels, pixel_errors, pixel_metrics = check_actual_svg_geometry(states, by_id, point_states)
    segment_errors = []
    for field, expected in expected_segments(states).items():
        if chart["kind"] != "line":
            continue
        mapping = by_map.get(f"line-series-{field}")
        if not mapping or mapping.get("role") != "temporal_numeric_segments":
            segment_errors.append({"field": field, "missing_segment_map": True})
            continue
        actual = []
        for segment in mapping["geometry"]["segments"]:
            dates = [point["date"] for point in segment]
            actual.append(dates)
            for point in segment:
                state = point_states[(field, point["date"])]
                if point.get("y") != state["value"] or point.get("element_id") not in by_id:
                    segment_errors.append({"field": field, "date": point["date"], "reason": "Segment point does not match the actual source-backed numeric point."})
        if actual != expected:
            segment_errors.append({"field": field, "expected": expected, "actual": actual})
    for index, item in enumerate(chart["series"]):
        field = item["field"]
        legend = by_map.get(f"legend-label-{field}")
        if not legend or legend.get("source_fields", {}).get("label") != item.get("label", field) or legend.get("source_fields", {}).get("series_field") != field:
            color_errors.append({"field": field, "reason": "Legend label/entity mapping mismatch."})
        if f"legend-label-{field}" not in by_id or f"legend-swatch-{field}" not in by_id:
            missing_svg_ids.extend([f"legend-label-{field}", f"legend-swatch-{field}"])
        if legend and legend.get("geometry", {}).get("legend_index") != index:
            color_errors.append({"field": field, "reason": "Legend index does not follow requested series order."})
        if legend and legend.get("style", {}).get("color", "").lower() != style_colors[field].lower():
            color_errors.append({"field": field, "reason": "Semantic legend color mismatch."})
        for color_element_id in ([f"legend-swatch-{field}"] + ([f"line-series-{field}"] if chart["kind"] == "line" else [])):
            if color_element_id in by_id and style_colors[field].lower() not in paint[color_element_id]:
                color_errors.append({"id": color_element_id, "reason": "Actual vector paint does not match the semantic series color.", "expected": style_colors[field], "actual_paints": paint[color_element_id]})
    if chart.get("title") and chart["title"] not in svg_text:
        point_failures.append("The declared chart title is not visible editable SVG text.")
    for mapping in mappings:
        if mapping["element_id"] not in by_id:
            missing_svg_ids.append(mapping["element_id"])
    expected_zero = sum(state["kind"] == "observed_numeric" and state["value"] == 0 for state in states)
    if spec.get("require_observed_zero") and not expected_zero:
        point_failures.append("The required genuine non-Trace zero scenario was not present.")
    required = set(spec.get("require_event_kinds", []))
    observed_kinds = {state["kind"] for state in states if state["kind"] != "observed_numeric"}
    if not required.issubset(observed_kinds):
        point_failures.append({"required_non_numeric_states": sorted(required), "found": sorted(observed_kinds)})
    metrics = {
        "calendar_periods": len({state["date"] for state in states}),
        "numeric_points_checked": len(point_states),
        "point_and_status_failures": len(point_failures),
        "numeric_value_mismatches": len(numeric_value_errors),
        "genuine_zero_points": expected_zero,
        "trace_events": sum(state["kind"] == "flagged_trace" for state in states),
        "explicit_null_events": sum(state["kind"] == "explicit_null" for state in states),
        "unreported_period_events": sum(state["kind"] == "unreported_period" for state in states),
        "interval_endpoints_checked": 2 * len(point_states) if spec["fields"].get("low") else 0,
        "interval_endpoint_failures": len(interval_errors),
        "missing_svg_ids": sorted(set(missing_svg_ids)),
        "color_identity_errors": color_errors,
        "date_spacing_errors": spacing_errors,
        "line_connectivity_errors": segment_errors,
        "actual_svg_point_coordinates_checked": len(actual_pixels),
        "actual_svg_geometry_errors": pixel_errors,
        "svg_coordinate_scales": pixel_metrics,
    }
    prefix = f"{name}_"
    start_check(checks, prefix + "source_points_and_zero_states", not point_failures, errors=point_failures[:30], zero_ids=zero_ids, status_counts={kind: sum(state["kind"] == kind for state in states) for kind in ("observed_numeric", "explicit_null", "unreported_period", "flagged_trace")})
    start_check(checks, prefix + "editable_svg_ids_present", not missing_svg_ids, missing=sorted(set(missing_svg_ids)))
    start_check(checks, prefix + "semantic_series_and_legend_colors", not color_errors, errors=color_errors)
    start_check(checks, prefix + "real_calendar_spacing", not spacing_errors, errors=spacing_errors)
    start_check(checks, prefix + "actual_svg_geometry", not pixel_errors, errors=pixel_errors)
    start_check(checks, prefix + "axis_quantity_and_unit", spec["fields"]["unit"] in chart.get("y_label", ""), specified_unit=spec["fields"]["unit"], y_label=chart.get("y_label"))
    start_check(checks, prefix + "numeric_line_breaks", not segment_errors, errors=segment_errors)
    start_check(checks, prefix + "uncertainty_bounds", not interval_errors, errors=interval_errors, interpretation="No interval is acceptable only when no numeric bounds are declared in the audit source specification.")
    return job, records, provenance, metrics, states, by_map, svg_path, actual_pixels


def geometry_ids(path: Path, excluded: set[str]):
    root, by_id, _, _ = svg_context(path)
    geometry_keys = {"x", "y", "x1", "x2", "y1", "y2", "cx", "cy", "r", "rx", "ry", "d", "points", "width", "height", "viewBox", "transform"}
    selected = []
    for node in root.iter():
        element_id = node.attrib.get("id")
        if element_id and element_id in excluded:
            continue
        selected.append((node.tag, element_id, tuple(sorted((key, value) for key, value in node.attrib.items() if key in geometry_keys))))
    return selected


def compare_edit(before_job, before_records, after_job, after_records, reordered_job, reordered_records, before_map, after_map, reordered_map, spec: dict, checks: list, pixel_phases: dict):
    differences = []
    if len(before_records) != len(after_records):
        differences.append("Different record counts")
    for index, (before, after) in enumerate(zip(before_records, after_records)):
        if before.keys() != after.keys():
            differences.append({"record": index, "reason": "Different field names"})
        for field in before:
            if before[field] != after.get(field):
                differences.append({"record": index, "field": field, "before": before[field], "after": after.get(field)})
    expected = spec.get("one_value_edit")
    expected_date = expected["date"] if expected else None
    expected_difference = {"record": next(index for index, record in enumerate(before_records) if record[before_job["chart"]["x_field"]] == expected_date), "field": expected["field"], "before": before_records[next(index for index, record in enumerate(before_records) if record[before_job["chart"]["x_field"]] == expected_date)][expected["field"]], "after": expected["after"]} if expected_date else []
    start_check(checks, "exactly_one_requested_data_change", differences == [expected_difference], expected=[expected_difference], actual=differences)
    before_points = {mapping["element_id"]: mapping for mapping in before_map.values() if mapping["role"] == "xy_point"}
    after_points = {mapping["element_id"]: mapping for mapping in after_map.values() if mapping["role"] == "xy_point"}
    changed_points = [element_id for element_id in before_points if before_points[element_id]["geometry"].get("y") != after_points[element_id]["geometry"].get("y")]
    expected_point = f"point-{expected['date']}-{expected['field']}"
    start_check(checks, "one_point_changes_with_the_source_value", changed_points == [expected_point], changed_points=changed_points, affected_segments=[])
    if before_points.keys() != after_points.keys():
        start_check(checks, "unchanged_numeric_point_identity_set", False)
    else:
        unchanged_geometries = [element_id for element_id in before_points if element_id != expected_point and before_points[element_id]["geometry"] == after_points[element_id]["geometry"]]
        start_check(checks, "unrelated_point_geometry_unchanged", len(unchanged_geometries) == len(before_points) - 1, unchanged_points=len(unchanged_geometries), expected_unaffected=len(before_points) - 1)
    segment_errors = []
    affected_edges = []
    expected_affected_dates = set()
    for field in {item["field"] for item in before_job["chart"]["series"]}:
        key = f"line-series-{field}"
        if key not in before_map:
            continue
        old = before_map[key]["geometry"]["segments"]
        new = after_map[key]["geometry"]["segments"]
        for old_segment, new_segment in zip(old, new):
            old_dates = [point["date"] for point in old_segment]
            new_dates = [point["date"] for point in new_segment]
            if old_dates != new_dates:
                segment_errors.append({"field": field, "reason": "One numeric value change altered segment membership or source dates.", "before_dates": old_dates, "after_dates": new_dates})
            for index, (before_point, after_point) in enumerate(zip(old_segment, new_segment)):
                if before_point["date"] != after_point["date"]:
                    segment_errors.append({"field": field, "reason": "Point order changed during a value-only edit."})
                if before_point.get("y") != after_point.get("y"):
                    expected_affected_dates.add(before_point["date"])
                    if field == expected["field"] and before_point["date"] == expected["date"]:
                        if index:
                            affected_edges.append([old_dates[index - 1], expected["date"]])
                        if index + 1 < len(old_dates):
                            affected_edges.append([expected["date"], old_dates[index + 1]])
                    else:
                        segment_errors.append({"field": field, "date": before_point["date"], "reason": "An unintended connected value changed."})
        if len(old) != len(new):
            segment_errors.append({"field": field, "reason": "A one-value edit changed the number of numeric segments.", "before": len(old), "after": len(new)})
        if field != expected["field"] and old != new:
            segment_errors.append({"field": field, "reason": "An unrelated connector changed."})
        if expected_affected_dates - {expected["date"]}:
            segment_errors.append({"field": field, "reason": "A connector endpoint changed beyond the requested value."})
    status_changing = [element_id for element_id, mapping in before_map.items() if mapping.get("role") == "source_status" and mapping.get("status") != after_map.get(element_id, {}).get("status")]
    if status_changing:
        segment_errors.append({"reason": "A legitimate center change altered a source-status classification.", "status_ids": status_changing})
    for field in {item["field"] for item in before_job["chart"]["series"]}:
        stable_values = [key for key in before_points if key.startswith("point-") and key.endswith("-" + field)]
        if any(after_map[key]["geometry"] != reordered_map[key]["geometry"] for key in stable_values):
            segment_errors.append({"field": field, "reason": "Reordering numeric series changed point geometry."})
        if reordered_map[f"legend-label-{field}"]["style"]["color"] != before_map[f"legend-label-{field}"]["style"]["color"]:
            segment_errors.append({"field": field, "reason": "Reordering changed semantic series color."})
    start_check(checks, "change_scope_and_reorder_color_stability", not segment_errors, changes=segment_errors)
    one_point_check = next(check for check in checks if check["name"] == "one_point_changes_with_the_source_value")
    one_point_check["affected_observation_edges"] = affected_edges
    one_point_check["unchanged_source_status_classes"] = not status_changing
    order_before = [item["field"] for item in before_job["chart"]["series"]]
    order_after = [item["field"] for item in reordered_job["chart"]["series"]]
    same_data = after_records == reordered_records
    start_check(checks, "series_reversed_without_data_change", order_after == list(reversed(order_before)) and after_job["chart"] != reordered_job["chart"] and same_data, before=order_before, after=order_after, unchanged_records=same_data)
    numeric_ids = set(before_map) & set(after_map) & set(reordered_map)
    numeric_ids = {element_id for element_id in numeric_ids if before_map[element_id].get("role") == "xy_point"}
    changed_pixels = [element_id for element_id in sorted(numeric_ids) if pixel_phases["before"].get(element_id) != pixel_phases["after"].get(element_id)]
    reorder_pixels_stable = all(pixel_phases["after"].get(element_id) == pixel_phases["reordered"].get(element_id) for element_id in numeric_ids)
    start_check(checks, "actual_svg_one_point_and_stable_reordered_pixels", changed_pixels == [expected_point] and reorder_pixels_stable, changed_pixel_points=changed_pixels, reorder_pixels_stable=reorder_pixels_stable)
    if checks[-1]["passed"]:
        checks[-1]["specified_point_svg_xy_before"] = pixel_phases["before"][expected_point]
        checks[-1]["specified_point_svg_xy_after"] = pixel_phases["after"][expected_point]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-spec", required=True, type=Path)
    parser.add_argument("--before-job", required=True, type=Path)
    parser.add_argument("--after-job", required=True, type=Path)
    parser.add_argument("--reordered-job", required=True, type=Path)
    for phase in ("before", "after", "reordered"):
        parser.add_argument(f"--{phase}-provenance", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--edited-svg", type=Path)
    parser.add_argument("--edit-provenance", type=Path)
    args = parser.parse_args()
    try:
        spec_path = args.source_spec.resolve()
        spec = read_json(spec_path)
        source_spec = spec["source"]
        original_path = (spec_path.parent / source_spec["path"]).resolve()
        original = read_json(original_path)
        if sha256(original_path) != source_spec["sha256"]:
            raise AuditError("The original source hash changed; this is not the independently reviewed input.")
        checks = []
        report = {"schema_version": "sourcebound-temporal-revision-audit/v1", "source_spec": {"path": str(spec_path), "sha256": sha256(spec_path)}, "primary_source": {"path": str(original_path), "sha256": sha256(original_path)}, "phases": {}, "checks": checks}
        completed = {}
        for phase, job_path, provenance_path in (("before", args.before_job, args.before_provenance), ("after", args.after_job, args.after_provenance), ("reordered", args.reordered_job, args.reordered_provenance)):
            result = inspect_phase(phase, job_path.resolve(), provenance_path.resolve(), spec, original, checks)
            completed[phase] = result
            report["phases"][phase] = {"metrics": result[3]}
        compare_edit(completed["before"][0], completed["before"][1], completed["after"][0], completed["after"][1], completed["reordered"][0], completed["reordered"][1], completed["before"][5], completed["after"][5], completed["reordered"][5], spec, checks, {phase: completed[phase][7] for phase in completed})
        mismatch_check = next(item for item in checks if item["name"] == "before_source_points_and_zero_states")
        report["correction_accounting"] = {"source_value_mismatches_before": report["phases"]["before"]["metrics"]["numeric_value_mismatches"], "requested_control_value_edits": 1, "requested_series_reorders": 1, "manual_value_corrections_applied_outside_the_requested_test": 0, "source_preserving_svg_edits": 0, "note": "Zero manual source-value corrections is conditional on all original-value checks passing. The controlled data change is not a correction to the public dataset."}
        if mismatch_check["errors"]:
            report["correction_accounting"]["manual_value_corrections_applied_outside_the_requested_test"] = None
            report["correction_accounting"]["note"] = "Original-value mismatches require investigation; no manual correction count is claimed to have fixed them."
        if args.edited_svg or args.edit_provenance:
            if not (args.edited_svg and args.edit_provenance):
                raise AuditError("Supply both --edited-svg and --edit-provenance for post-export editing.")
            source_svg = completed["reordered"][6]
            edited = args.edited_svg.resolve()
            edit_document = read_json(args.edit_provenance.resolve())
            changes = edit_document.get("changes", [])
            edited_root, edited_by_id, edited_text, _ = svg_context(edited)
            source_root, source_by_id, _, _ = svg_context(source_svg)
            ids_unchanged = set(source_by_id) == set(edited_by_id)
            changed_targets = {change["target_id"] for change in changes}
            geometry_unchanged = geometry_ids(source_svg, changed_targets) == geometry_ids(edited, changed_targets)
            target_text_ok = all(str(change["new"]) in "".join(edited_by_id[change["target_id"]].itertext()) for change in changes if change["target_id"] in edited_by_id)
            source_hash_ok = edit_document.get("source", {}).get("sha256") == sha256(source_svg)
            preservation_ok = all(edit_document.get("source_preservation", {}).values())
            start_check(checks, "final_svg_source_preserving_edit", ids_unchanged and geometry_unchanged and target_text_ok and source_hash_ok and preservation_ok and single_title_edit(changes), ids_unchanged=ids_unchanged, geometry_unchanged=geometry_unchanged, text_applied=target_text_ok, source_hash_ok=source_hash_ok, edits=len(changes), targets=sorted(changed_targets))
            report["correction_accounting"]["source_preserving_svg_edits"] = len(changes)
            report["export_edit"] = {"edited_svg": str(edited), "edit_provenance": str(args.edit_provenance.resolve())}
            rendered_pdf = edited.parent / f"{edited.stem}.pdf"
            rendered_png = edited.parent / f"{edited.stem}.png"
            start_check(checks, "final_edited_exports_present", rendered_pdf.read_bytes().startswith(b"%PDF-") and rendered_png.read_bytes().startswith(b"\x89PNG"))
        report["status"] = "passed" if all(check["passed"] for check in checks) else "failed"
        report["checks"] = checks
        report["interpretation"] = "Primary-source and retained-artifact audit; layout and scientific meaning still require review of actual exports."
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        summary = {"status": report["status"], "phases": report["phases"], "correction_accounting": report["correction_accounting"], "failed_checks": [check["name"] for check in checks if not check["passed"]], "report": str(args.out)}
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if report["status"] == "passed" else 2
    except (AuditError, OSError, ValueError, TypeError, KeyError, StopIteration, ET.ParseError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 3


def single_title_edit(changes) -> bool:
    return len(changes) == 1 and changes[0].get("target_id") == "chart-title"


if __name__ == "__main__":
    raise SystemExit(main())
