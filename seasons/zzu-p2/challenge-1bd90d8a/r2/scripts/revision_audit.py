#!/usr/bin/env python3
"""Audit a two-series line/scatter revision against an independent source/value key."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SCHEMA = "sourcebound-revision-audit/v1"
TOLERANCE = 1e-9


class AuditError(ValueError):
    pass


def read_json(path: Path):
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def close(actual, expected) -> bool:
    try:
        return math.isclose(float(actual), float(expected), rel_tol=0, abs_tol=TOLERANCE)
    except (TypeError, ValueError):
        return False


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_job_records(job: dict, job_path: Path) -> list[dict]:
    data = job["data"]
    if "records" in data:
        return [dict(record) for record in data["records"]]
    source = (job_path.parent / data["path"]).resolve()
    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def records_by_year(records: list[dict], year_field: str) -> dict[str, dict]:
    result = {}
    for record in records:
        year = str(record[year_field])
        if year in result:
            raise AuditError(f"Duplicate year {year} in revision data.")
        result[year] = record
    return result


def expected_records(key: dict, after: bool) -> dict[str, dict]:
    records = {year: dict(values) for year, values in key["before_records"].items()}
    if after:
        for change in key["value_overrides"]:
            series = key["series"][change["series"]]
            records[str(change["year"])][series["value_field"]] = change["after"]
    return records


def svg_context(provenance: dict, provenance_path: Path):
    svg_path = provenance_path.parent / provenance["artifacts"]["svg"]
    root = ET.parse(svg_path).getroot()
    by_id = {element.attrib["id"]: element for element in root.iter() if "id" in element.attrib}
    parents = {child: parent for parent in root.iter() for child in parent}
    return root, by_id, parents


def node_text(element: ET.Element) -> str:
    return "".join(element.itertext()).strip()


def style_colors(element: ET.Element | None) -> set[str]:
    if element is None:
        return set()
    colors = set()
    for node in element.iter():
        for key, value in node.attrib.items():
            if key not in {"fill", "stroke"}:
                continue
            if value and value.lower() != "none":
                colors.add(value.lower())
        declarations = [part.strip() for part in node.attrib.get("style", "").split(";") if part.strip()]
        for declaration in declarations:
            name, separator, value = declaration.partition(":")
            if separator and name.strip() in {"fill", "stroke"} and value.strip().lower() != "none":
                colors.add(value.strip().lower())
    return colors


def legend_order(root: ET.Element, by_id: dict, parents: dict, labels: list[str]) -> list[str]:
    found = []
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] != "text":
            continue
        text = node_text(element)
        if text not in labels:
            continue
        is_legend = element.attrib.get("id", "").startswith("legend-label-")
        ancestor = parents.get(element)
        while ancestor is not None and not is_legend:
            is_legend = ancestor.attrib.get("id", "").startswith("legend")
            ancestor = parents.get(ancestor)
        if is_legend:
            found.append((float(element.attrib.get("x", "nan")), float(element.attrib.get("y", "nan")), text))
    found.sort(key=lambda item: (item[1], item[0]))
    return [item[2] for item in found]


def check_phase(job_path: Path, provenance_path: Path, key: dict, after: bool):
    job = read_json(job_path)
    provenance = read_json(provenance_path)
    chart = job["chart"]
    if chart.get("kind") not in {"line", "scatter"}:
        raise AuditError("revision_audit currently audits line/scatter plots with two series.")
    series = chart["series"]
    if len(series) != 2:
        raise AuditError("revision_audit requires exactly two series.")
    expected = expected_records(key, after)
    readback_format = key.get("readback_format", ".1f")
    expected_order = key["after_series_order"] if after else key["before_series_order"]
    actual_order = [item["field"] for item in series]
    year_field = chart["x_field"]
    job_records = records_by_year(load_job_records(job, job_path), year_field)
    mappings = provenance["mappings"]
    root, by_id, parents = svg_context(provenance, provenance_path)
    value_mismatches = []
    endpoint_mismatches = []
    readback_mismatches = []
    color_mismatches = []
    legend_link_mismatches = []
    per_series = {}
    for series_index, item in enumerate(series):
        field = item["field"]
        definition = key["series"][field]
        expected_color = definition["color"].lower()
        series_color_errors = []
        for year, expected_values in expected.items():
            prefix = f"{field}/{year}"
            expected_center = expected_values[field]
            expected_low = expected_values[definition["low_field"]]
            expected_high = expected_values[definition["high_field"]]
            record = job_records.get(year)
            if record is None or not close(record.get(field), expected_center):
                value_mismatches.append({"target": prefix, "expected": expected_center, "record": record})
            if not record or not close(record.get(definition["low_field"]), expected_low):
                endpoint_mismatches.append({"target": prefix + "/input_low", "expected": expected_low})
            if not record or not close(record.get(definition["high_field"]), expected_high):
                endpoint_mismatches.append({"target": prefix + "/input_high", "expected": expected_high})
            matches = [
                mapping for mapping in mappings
                if mapping.get("role") == "xy_point"
                and mapping.get("field_names", {}).get("y") == field
                and close(mapping.get("geometry", {}).get("x"), year)
            ]
            if len(matches) != 1 or not close(matches[0].get("geometry", {}).get("y"), expected_center):
                value_mismatches.append({"target": prefix + "/artist", "expected": expected_center, "matches": len(matches)})
            else:
                element_id = matches[0]["element_id"]
                if expected_color not in style_colors(by_id.get(element_id)):
                    series_color_errors.append(element_id)
            error_matches = [
                mapping for mapping in mappings
                if mapping.get("role") in {"symmetric_error", "interval_error"}
                and mapping.get("field_names", {}).get("center") == field
                and close(mapping.get("geometry", {}).get("x"), year)
            ]
            if len(error_matches) != 1:
                endpoint_mismatches.extend([
                    {"target": prefix + "/missing_error_low", "expected": expected_low},
                    {"target": prefix + "/missing_error_high", "expected": expected_high},
                ])
            else:
                error = error_matches[0]
                geometry = error["geometry"]
                if not close(geometry.get("minus"), expected_low):
                    endpoint_mismatches.append({"target": prefix + "/low", "expected": expected_low, "actual": geometry.get("minus"), "role": error["role"]})
                if not close(geometry.get("plus"), expected_high):
                    endpoint_mismatches.append({"target": prefix + "/high", "expected": expected_high, "actual": geometry.get("plus"), "role": error["role"]})
                if expected_color not in style_colors(by_id.get(error["element_id"])):
                    series_color_errors.append(error["element_id"])
            expected_text = f"{float(expected_center):{readback_format}} [{float(expected_low):{readback_format}}–{float(expected_high):{readback_format}}]"
            labels = [
                mapping for mapping in mappings
                if mapping.get("role") == "interval_readback"
                and mapping.get("field_names", {}).get("center") == field
                and close(mapping.get("geometry", {}).get("x"), year)
            ]
            actual_text = labels[0].get("display_text") if len(labels) == 1 else None
            element_id = labels[0]["element_id"] if len(labels) == 1 else None
            svg_text = node_text(by_id[element_id]) if element_id in by_id else None
            if actual_text != expected_text or svg_text != expected_text:
                readback_mismatches.append({"target": prefix, "expected": expected_text, "mapping_text": actual_text, "svg_text": svg_text})
        for role in ("legend_swatch", "legend_label"):
            links = [mapping for mapping in mappings if mapping.get("role") == role and mapping.get("source_fields", {}).get("series_field") == field]
            if len(links) != 1 or links[0]["element_id"] not in by_id:
                legend_link_mismatches.append({"series": field, "role": role, "reason": "missing_stable_legend_id"})
            elif role == "legend_swatch" and expected_color not in style_colors(by_id[links[0]["element_id"]]):
                color_mismatches.append({"series": field, "role": role, "expected": expected_color})
        if series_color_errors:
            color_mismatches.append({"series": field, "expected": expected_color, "elements": series_color_errors})
        per_series[field] = {"color_mismatch_count": len(series_color_errors)}
    expected_labels = [key["series"][field]["label"] for field in actual_order]
    actual_legend_order = legend_order(root, by_id, parents, list(expected_labels))
    legend_passed = actual_legend_order == expected_labels
    return {
        "job": {"path": str(job_path), "sha256": sha256(job_path)},
        "provenance": {"path": str(provenance_path), "sha256": sha256(provenance_path)},
        "tool_version": provenance.get("tool", {}).get("version"),
        "series_order": {"expected": expected_order, "actual": actual_order, "passed": actual_order == expected_order},
        "center_value_mismatches": value_mismatches,
        "interval_endpoint_mismatches": endpoint_mismatches,
        "readback_mismatches": readback_mismatches,
        "series_color_mismatches": color_mismatches,
        "legend": {
            "expected_order": expected_labels,
            "actual_order": actual_legend_order,
            "passed": legend_passed,
            "stable_link_mismatches": legend_link_mismatches,
        },
        "metrics": {
            "record_count": len(expected),
            "center_values_checked": len(expected) * len(series),
            "center_value_mismatch_count": len(value_mismatches),
            "interval_endpoints_checked": len(expected) * len(series) * 2,
            "interval_endpoint_mismatch_count": len(endpoint_mismatches),
            "readback_labels_checked": len(expected) * len(series),
            "readback_mismatch_count": len(readback_mismatches),
            "series_with_color_mismatch_count": len(color_mismatches),
            "legend_stable_link_mismatch_count": len(legend_link_mismatches),
            "per_series": per_series,
        },
        "passed": (
            actual_order == expected_order
            and not value_mismatches
            and not endpoint_mismatches
            and not readback_mismatches
            and not color_mismatches
            and not legend_link_mismatches
            and legend_passed
        ),
    }


def check_who_source(path: Path, key: dict):
    source = read_json(path)
    by_key = {(str(record["TimeDim"]), record["Dim1"]): record for record in source}
    mismatches = []
    for year, values in key["before_records"].items():
        for field, definition in key["series"].items():
            record = by_key.get((year, definition["source_dimension"]))
            if not record:
                mismatches.append({"year": year, "series": field, "reason": "missing WHO record"})
                continue
            expected_triplet = (values[field], values[definition["low_field"]], values[definition["high_field"]])
            actual_triplet = (record["NumericValue"], record["Low"], record["High"])
            if not all(close(actual, expected) for actual, expected in zip(actual_triplet, expected_triplet)):
                mismatches.append({"year": year, "series": field, "expected": expected_triplet, "actual": actual_triplet})
    return {"path": str(path), "sha256": sha256(path), "record_count": len(source), "mismatches": mismatches, "passed": not mismatches}


def check_change_scope(before_job: Path, after_job: Path, key: dict):
    before_document = read_json(before_job)
    after_document = read_json(after_job)
    before_chart = before_document["chart"]
    after_chart = after_document["chart"]
    year_field = before_chart["x_field"]
    before = records_by_year(load_job_records(before_document, before_job), year_field)
    after = records_by_year(load_job_records(after_document, after_job), year_field)
    intended = {(str(change["year"]), key["series"][change["series"]]["value_field"]): change for change in key["value_overrides"]}
    observed = {}
    unexpected_interval_changes = []
    for year, record in before.items():
        for field, definition in key["series"].items():
            value_field = definition["value_field"]
            if not close(record[value_field], after[year][value_field]):
                observed[(year, value_field)] = {"before": record[value_field], "after": after[year][value_field]}
            for bound in ("low_field", "high_field"):
                source_field = definition[bound]
                if not close(record[source_field], after[year][source_field]):
                    unexpected_interval_changes.append({"year": year, "field": source_field, "before": record[source_field], "after": after[year][source_field]})
    unintended = []
    for change_key, values in observed.items():
        if change_key not in intended or not close(values["after"], intended[change_key]["after"]):
            unintended.append({"year": change_key[0], "field": change_key[1], **values})
    missing = [change for change in intended if change not in observed]
    return {
        "intended_center_changes": len(intended),
        "observed_center_changes": len(observed),
        "missing_intended_changes": [{"year": year, "field": field} for year, field in missing],
        "unintended_center_changes": unintended,
        "absolute_interval_bound_changes": unexpected_interval_changes,
        "passed": not missing and not unintended and not unexpected_interval_changes and len(observed) == len(intended),
    }


def audit(arguments):
    key = read_json(arguments.answer_key)
    report = {
        "schema_version": SCHEMA,
        "answer_key": {"path": str(arguments.answer_key), "sha256": sha256(arguments.answer_key)},
        "primary_source": check_who_source(arguments.who_source, key) if arguments.who_source else None,
        "before": check_phase(arguments.before_job, arguments.before_provenance, key, after=False),
        "after": check_phase(arguments.after_job, arguments.after_provenance, key, after=True),
        "change_scope": check_change_scope(arguments.before_job, arguments.after_job, key),
    }
    passed = report["before"]["passed"] and report["after"]["passed"] and report["change_scope"]["passed"]
    if report["primary_source"] is not None:
        passed = passed and report["primary_source"]["passed"]
    report["status"] = "passed" if passed else "failed"
    report["interpretation"] = "Mechanical comparison against an independent key. Visual inspection of the real exports remains required."
    arguments.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {
        "status": report["status"],
        "before_metrics": report["before"]["metrics"],
        "after_metrics": report["after"]["metrics"],
        "change_scope": report["change_scope"],
        "report": str(arguments.out),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if passed else 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before-job", type=Path, required=True)
    parser.add_argument("--after-job", type=Path, required=True)
    parser.add_argument("--before-provenance", type=Path, required=True)
    parser.add_argument("--after-provenance", type=Path, required=True)
    parser.add_argument("--answer-key", type=Path, required=True)
    parser.add_argument("--who-source", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    try:
        return audit(arguments)
    except (AuditError, OSError, ValueError, KeyError, json.JSONDecodeError, ET.ParseError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
