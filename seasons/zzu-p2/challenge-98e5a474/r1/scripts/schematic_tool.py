#!/usr/bin/env python3
"""Render, verify, and source-preservingly edit editable relationship schematics."""

from __future__ import annotations

import argparse
import copy
import hashlib
import html
import importlib.util
import json
import math
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

TOOL_VERSION = "1.0.0"
JOB_SCHEMA = "sourcebound-relationship-schematic/v1"
SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)

# marker, allowed direction class. Unknown signs must not be drawn as activation.
RELATIONS = {
    "activation": ("arrow", "directed"),
    "inhibition": ("bar", "directed"),
    "binding": ("none", "undirected"),
    "association": ("none", "undirected"),
    "regulation": ("arrow", "directed"),
    "translocation": ("arrow", "directed"),
    "conversion": ("arrow", "directed"),
    "production": ("arrow", "directed"),
    "degradation": ("arrow", "directed"),
    "modification": ("arrow", "directed"),
    "catalysis": ("arrow", "directed"),
}
DIRECTED_DIRECTIONS = {"source_to_target", "target_to_source", "bidirectional"}
RELATION_LABELS = {
    "activation": "activation / positive regulation",
    "inhibition": "inhibition",
    "binding": "binding (undirected)",
    "association": "association (undirected)",
    "regulation": "regulation (label the known sign)",
    "translocation": "translocation",
    "conversion": "conversion",
    "production": "production",
    "degradation": "degradation",
    "modification": "modification (see edge label)",
    "catalysis": "catalysis (see edge label)",
}
GEOMETRY_ATTRIBUTES = {
    "x", "y", "x1", "x2", "y1", "y2", "cx", "cy", "r", "rx", "ry",
    "d", "points", "width", "height", "viewBox", "transform",
}
RELATION_ATTRIBUTES = {
    "marker-start", "marker-end", "data-source-node", "data-target-node",
    "data-relation", "data-direction",
}
SAFE_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,79}$")
SAFE_STEM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


class SchematicError(ValueError):
    """An input, scientific mapping, edit, or export validation error."""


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


def fmt(value: float) -> str:
    text = f"{float(value):.3f}".rstrip("0").rstrip(".")
    return "0" if text in {"-0", ""} else text


def number(value, locator: str) -> float:
    if isinstance(value, bool):
        raise SchematicError(f"{locator} must be numeric.")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise SchematicError(f"{locator} must be numeric.") from exc
    if not math.isfinite(result):
        raise SchematicError(f"{locator} must be finite.")
    return result


def require_id(value, locator: str) -> str:
    text = str(value or "")
    if not SAFE_ID.fullmatch(text):
        raise SchematicError(f"{locator} must match {SAFE_ID.pattern}.")
    return text


def require_color(value, locator: str) -> str:
    text = str(value)
    if not COLOR.fullmatch(text):
        raise SchematicError(f"{locator} must be a six-digit #RRGGBB color.")
    return text.upper()


def q(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def add(parent: ET.Element, tag: str, attributes: dict | None = None, text: str | None = None) -> ET.Element:
    element = ET.SubElement(parent, q(tag), {key: str(value) for key, value in (attributes or {}).items()})
    if text is not None:
        element.text = text
    return element


def local_name(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def element_text(element: ET.Element) -> str:
    return "".join(element.itertext())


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
    if local_name(root) != "svg":
        raise SchematicError(f"Not an SVG document: {path}")
    return tree, root


def source_ref(ref, source_ids: set[str], locator: str) -> None:
    if not isinstance(ref, dict):
        raise SchematicError(f"{locator}.source_ref is required.")
    if ref.get("source_id") not in source_ids or not str(ref.get("locator", "")).strip():
        raise SchematicError(f"{locator}.source_ref requires a declared source_id and precise locator.")
    if not str(ref.get("evidence", "")).strip():
        raise SchematicError(f"{locator}.source_ref.evidence is required; use a source excerpt or visual observation, not an invented quotation.")


def rectangle_contains(outer: dict, inner: dict) -> bool:
    return (
        outer["x"] <= inner["x"] and outer["y"] <= inner["y"]
        and outer["x"] + outer["width"] >= inner["x"] + inner["width"]
        and outer["y"] + outer["height"] >= inner["y"] + inner["height"]
    )


def bounds(item: dict) -> dict:
    return {key: number(item.get(key), f"item {item.get('id')}.{key}") for key in ("x", "y", "width", "height")}


def validate_job(original: dict, job_path: Path) -> tuple[dict, list[str]]:
    if not isinstance(original, dict) or original.get("schema_version") != JOB_SCHEMA:
        raise SchematicError(f"schema_version must be {JOB_SCHEMA}.")
    job = copy.deepcopy(original)
    if not str(job.get("case_id", "")).strip():
        raise SchematicError("case_id is required.")
    warnings: list[str] = []
    canvas = job.get("canvas", {})
    width = number(canvas.get("width", 1200), "canvas.width")
    height = number(canvas.get("height", 700), "canvas.height")
    if not (240 <= width <= 5000 and 180 <= height <= 5000):
        raise SchematicError("Canvas dimensions must be within 240..5000 by 180..5000 SVG units.")
    canvas.update({"width": int(width), "height": int(height)})
    canvas["font_family"] = str(canvas.get("font_family", "sans-serif"))
    canvas["background"] = require_color(canvas.get("background", "#FFFFFF"), "canvas.background")
    job["canvas"] = canvas

    sources = job.get("sources")
    if not isinstance(sources, list) or not sources:
        raise SchematicError("sources must be a non-empty list.")
    source_ids = set()
    for index, source in enumerate(sources):
        locator = f"sources[{index}]"
        source_id = require_id(source.get("id"), locator + ".id")
        if source_id in source_ids:
            raise SchematicError(f"Duplicate source id: {source_id}")
        source_ids.add(source_id)
        if not str(source.get("document", "")).strip() or not str(source.get("version", "")).strip():
            raise SchematicError(f"{locator} requires document and version.")
        if source.get("path"):
            path = Path(str(source["path"]))
            if not path.is_absolute():
                path = job_path.parent / path
            path = path.resolve()
            if not path.is_file():
                raise SchematicError(f"Declared source file is missing: {path}")
            actual = sha256_file(path)
            expected = str(source.get("sha256", "")).lower()
            if expected and expected != actual:
                raise SchematicError(f"Source hash mismatch for {source_id}: expected {expected}, got {actual}.")
            source["sha256"] = actual
            source["resolved_path"] = str(path)
        elif not source.get("sha256"):
            warnings.append(f"Source {source_id} has no path/hash in this reproduction job.")

    groups = job.get("groups", [])
    nodes = job.get("nodes")
    edges = job.get("edges", [])
    if not isinstance(groups, list) or not isinstance(nodes, list) or not nodes or not isinstance(edges, list):
        raise SchematicError("nodes must be non-empty; groups and edges must be lists.")
    all_ids: set[str] = set()
    group_map = {}
    for collection_name, collection in (("groups", groups), ("nodes", nodes)):
        for index, item in enumerate(collection):
            locator = f"{collection_name}[{index}]"
            item_id = require_id(item.get("id"), locator + ".id")
            if item_id in all_ids:
                raise SchematicError(f"Duplicate element id: {item_id}")
            all_ids.add(item_id)
            box = bounds(item)
            if box["width"] <= 20 or box["height"] <= 20:
                raise SchematicError(f"{locator} is too small.")
            if box["x"] < 0 or box["y"] < 0 or box["x"] + box["width"] > width or box["y"] + box["height"] > height:
                raise SchematicError(f"{locator} extends beyond the canvas.")
            item.update(box)
            source_ref(item.get("source_ref"), source_ids, locator)
            if collection_name == "groups":
                if not str(item.get("label", "")).strip():
                    raise SchematicError(f"{locator}.label is required.")
                item["fill"] = require_color(item.get("fill", "#F8F9F9"), locator + ".fill")
                item["stroke"] = require_color(item.get("stroke", "#95A5A6"), locator + ".stroke")
                group_map[item_id] = item
            else:
                label = str(item.get("label", ""))
                if not label.strip():
                    raise SchematicError(f"{locator}.label is required.")
                item["label"] = label
                item["shape"] = item.get("shape", "rounded_rect")
                if item["shape"] not in {"rect", "rounded_rect", "ellipse"}:
                    raise SchematicError(f"{locator}.shape is unsupported.")
                item["fill"] = require_color(item.get("fill", "#EAF2F8"), locator + ".fill")
                item["stroke"] = require_color(item.get("stroke", "#2C3E50"), locator + ".stroke")
                item["font_size"] = number(item.get("font_size", 20), locator + ".font_size")
                if not (6 <= item["font_size"] <= 100):
                    raise SchematicError(f"{locator}.font_size must be between 6 and 100 SVG units.")
                estimated = max(sum(1.0 if ord(char) > 0x2FFF else 0.58 for char in line) * item["font_size"] for line in label.split("\n"))
                if estimated > item["width"] - 14:
                    raise SchematicError(f"{locator}.label may overflow; insert a deliberate line break or enlarge the node.")
    node_map = {item["id"]: item for item in nodes}

    for index, group in enumerate(groups):
        parent = group.get("parent")
        if parent is not None:
            if parent not in group_map or parent == group["id"]:
                raise SchematicError(f"groups[{index}].parent is invalid.")
            if not rectangle_contains(group_map[parent], group):
                raise SchematicError(f"Group {group['id']} is not geometrically inside parent {parent}.")
    for group in groups:
        seen = set()
        current = group
        while current.get("parent"):
            parent = current["parent"]
            if parent in seen or parent == group["id"]:
                raise SchematicError(f"Group parent cycle at {group['id']}.")
            seen.add(parent)
            current = group_map[parent]
    for node in nodes:
        parent = node.get("parent")
        if parent is not None:
            if parent not in group_map:
                raise SchematicError(f"Node {node['id']} names missing parent {parent}.")
            if not rectangle_contains(group_map[parent], node):
                raise SchematicError(f"Node {node['id']} is not geometrically inside parent {parent}; containment is semantic and geometric.")

    edge_ids = set()
    for index, edge in enumerate(edges):
        locator = f"edges[{index}]"
        edge_id = require_id(edge.get("id"), locator + ".id")
        if edge_id in all_ids or edge_id in edge_ids:
            raise SchematicError(f"Duplicate edge id: {edge_id}")
        edge_ids.add(edge_id)
        if edge.get("source") not in node_map or edge.get("target") not in node_map:
            raise SchematicError(f"{locator} endpoints must be declared node IDs.")
        if edge["source"] == edge["target"]:
            raise SchematicError(f"{locator}: self-loops need explicit manual geometry and are not accepted by this renderer.")
        relation = str(edge.get("relation", ""))
        if relation in {"contains", "part_of", "includes"}:
            raise SchematicError(f"{locator}: encode containment with node.parent/group.parent, not an arrow or parallel association edge.")
        if relation not in RELATIONS:
            raise SchematicError(f"{locator}.relation {relation!r} is unsupported; do not relabel an unknown relation as activation.")
        direction = str(edge.get("direction", "source_to_target"))
        _, direction_class = RELATIONS[relation]
        allowed = DIRECTED_DIRECTIONS if direction_class == "directed" else {"undirected"}
        if direction not in allowed:
            raise SchematicError(f"{locator}: relation {relation} requires direction in {sorted(allowed)}.")
        edge["direction"] = direction
        edge["color"] = require_color(edge.get("color", "#34495E"), locator + ".color")
        if edge.get("line_style", "solid") not in {"solid", "dashed"}:
            raise SchematicError(f"{locator}.line_style must be solid or dashed.")
        edge["line_style"] = edge.get("line_style", "solid")
        if relation in {"regulation", "modification", "catalysis"} and not str(edge.get("label", "")).strip():
            raise SchematicError(f"{locator}: {relation} requires an explicit edge label so it is not read as proven activation or a specific modification.")
        via = edge.get("via", [])
        if not isinstance(via, list):
            raise SchematicError(f"{locator}.via must be a list of [x, y] points.")
        for point_index, point in enumerate(via):
            if not isinstance(point, list) or len(point) != 2:
                raise SchematicError(f"{locator}.via[{point_index}] must be [x, y].")
            via[point_index] = [number(point[0], locator + ".via.x"), number(point[1], locator + ".via.y")]
            if not (0 <= via[point_index][0] <= width and 0 <= via[point_index][1] <= height):
                raise SchematicError(f"{locator}.via[{point_index}] lies outside the canvas.")
        source_ref(edge.get("source_ref"), source_ids, locator)
    if not edges and not groups:
        warnings.append("This node-only drawing has neither relationship edges nor containment groups.")
    return job, warnings


def center(node: dict) -> tuple[float, float]:
    return node["x"] + node["width"] / 2, node["y"] + node["height"] / 2


def boundary(node: dict, toward: tuple[float, float]) -> tuple[float, float]:
    cx, cy = center(node)
    dx, dy = toward[0] - cx, toward[1] - cy
    if abs(dx) < 1e-12 and abs(dy) < 1e-12:
        raise SchematicError(f"Cannot route edge {node.get('edge_id', '')}: a via point is at a node center.")
    if node.get("shape") == "ellipse":
        rx, ry = node["width"] / 2, node["height"] / 2
        scale = 1 / math.sqrt((dx / rx) ** 2 + (dy / ry) ** 2)
    else:
        candidates = []
        if abs(dx) > 1e-12:
            candidates.append((node["width"] / 2) / abs(dx))
        if abs(dy) > 1e-12:
            candidates.append((node["height"] / 2) / abs(dy))
        scale = min(candidates)
    return cx + scale * dx, cy + scale * dy


def route_points(edge: dict, node_map: dict) -> list[tuple[float, float]]:
    source = node_map[edge["source"]]
    target = node_map[edge["target"]]
    via = [tuple(point) for point in edge.get("via", [])]
    first = via[0] if via else center(target)
    last = via[-1] if via else center(source)
    return [boundary(source, first), *via, boundary(target, last)]


def path_d(points: list[tuple[float, float]]) -> str:
    return "M " + " L ".join(f"{fmt(x)} {fmt(y)}" for x, y in points)


def marker_kinds(edge: dict) -> tuple[str, str]:
    kind = RELATIONS[edge["relation"]][0]
    direction = edge["direction"]
    if kind == "none" or direction == "undirected":
        return "none", "none"
    start = kind if direction in {"target_to_source", "bidirectional"} else "none"
    end = kind if direction in {"source_to_target", "bidirectional"} else "none"
    return start, end


def semantic_roles(edge: dict) -> dict:
    direction = edge["direction"]
    if direction == "source_to_target":
        return {"acting_entity": edge["source"], "affected_entity": edge["target"], "reciprocal": False}
    if direction == "target_to_source":
        return {"acting_entity": edge["target"], "affected_entity": edge["source"], "reciprocal": False}
    if direction == "bidirectional":
        return {"acting_entities": [edge["source"], edge["target"]], "affected_entities": [edge["source"], edge["target"]], "reciprocal": True}
    return {"participants": [edge["source"], edge["target"]], "directed": False}


def marker_reference(edge_id: str, kind: str) -> str | None:
    return None if kind == "none" else f"url(#marker-{edge_id}-{kind})"


def make_marker(defs: ET.Element, marker_id: str, kind: str, color: str) -> None:
    if kind == "none":
        return
    marker = add(defs, "marker", {
        "id": marker_id, "viewBox": "0 0 14 14", "refX": "13", "refY": "7",
        "markerWidth": "14", "markerHeight": "14", "markerUnits": "userSpaceOnUse",
        "orient": "auto-start-reverse",
    })
    if kind == "arrow":
        add(marker, "path", {"d": "M 1 1 L 13 7 L 1 13 Z", "fill": color, "stroke": "none"})
    elif kind == "bar":
        add(marker, "path", {"d": "M 13 1 L 13 13", "fill": "none", "stroke": color, "stroke-width": "3"})
    else:
        raise SchematicError(f"Unknown marker kind: {kind}")


def group_depth(group: dict, group_map: dict) -> int:
    depth = 0
    while group.get("parent"):
        depth += 1
        group = group_map[group["parent"]]
    return depth


def add_text(parent: ET.Element, element_id: str, label: str, x: float, y: float, font_size: float,
             font_family: str, color: str = "#17202A", weight: str = "normal") -> ET.Element:
    lines = label.split("\n")
    text = add(parent, "text", {
        "id": element_id, "x": fmt(x), "y": fmt(y), "text-anchor": "middle",
        "dominant-baseline": "middle", "font-family": font_family,
        "font-size": fmt(font_size), "font-weight": weight, "fill": color,
    })
    if len(lines) == 1:
        text.text = label
    else:
        line_height = font_size * 1.2
        for index, line in enumerate(lines):
            tspan = add(text, "tspan", {"x": fmt(x), "y": fmt(y + (index - (len(lines) - 1) / 2) * line_height)}, line)
    return text


def build_svg(job: dict) -> tuple[ET.ElementTree, dict]:
    canvas = job["canvas"]
    width, height = canvas["width"], canvas["height"]
    root = ET.Element(q("svg"), {
        "width": str(width), "height": str(height),
        "viewBox": f"0 0 {width} {height}", "role": "img",
        "aria-labelledby": "figure-title figure-description",
    })
    add(root, "title", {"id": "figure-title"}, str(job.get("title", job["case_id"])))
    add(root, "desc", {"id": "figure-description"}, "Editable source-bound scientific relationship schematic. Arrowheads and inhibition bars are placed by explicit source/target direction fields.")
    metadata = add(root, "metadata", {"id": "sourcebound-job"})
    metadata_job = copy.deepcopy(job)
    for source in metadata_job["sources"]:
        source.pop("path", None)
        source.pop("resolved_path", None)
    metadata.text = json.dumps(metadata_job, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    defs = add(root, "defs")
    add(root, "rect", {"id": "canvas-background", "x": "0", "y": "0", "width": width, "height": height, "fill": canvas["background"]})
    group_layer = add(root, "g", {"id": "layer-groups"})
    edge_layer = add(root, "g", {"id": "layer-edges"})
    node_layer = add(root, "g", {"id": "layer-nodes"})
    legend_layer = add(root, "g", {"id": "layer-legend"})
    if job.get("title"):
        add_text(root, "title-text", str(job["title"]), width / 2, 34, 26, canvas["font_family"], weight="bold")

    groups = job.get("groups", [])
    group_map = {group["id"]: group for group in groups}
    for group in sorted(groups, key=lambda item: group_depth(item, group_map)):
        layer = add(group_layer, "g", {
            "id": f"group-{group['id']}", "data-parent": group.get("parent", ""),
            "data-source-id": group["source_ref"]["source_id"],
            "data-source-locator": group["source_ref"]["locator"],
        })
        add(layer, "rect", {
            "id": f"group-{group['id']}-box", "x": fmt(group["x"]), "y": fmt(group["y"]),
            "width": fmt(group["width"]), "height": fmt(group["height"]), "rx": "16",
            "fill": group.get("fill", "#F8F9F9"), "fill-opacity": "0.55",
            "stroke": group.get("stroke", "#95A5A6"), "stroke-width": "1.5", "stroke-dasharray": "6 4",
        })
        add_text(layer, f"group-{group['id']}-label", str(group.get("label", group["id"])),
                 group["x"] + group["width"] / 2, group["y"] + 22, 17, canvas["font_family"], "#566573", "bold")

    nodes = job["nodes"]
    node_map = {node["id"]: node for node in nodes}
    for edge in job.get("edges", []):
        start_kind, end_kind = marker_kinds(edge)
        for kind in {start_kind, end_kind} - {"none"}:
            make_marker(defs, f"marker-{edge['id']}-{kind}", kind, edge["color"])
        ref = edge["source_ref"]
        layer = add(edge_layer, "g", {
            "id": f"edge-{edge['id']}", "data-source-node": edge["source"], "data-target-node": edge["target"],
            "data-relation": edge["relation"], "data-direction": edge["direction"],
            "data-source-id": ref["source_id"], "data-source-locator": ref["locator"],
        })
        attributes = {
            "id": f"edge-{edge['id']}-path", "d": path_d(route_points(edge, node_map)),
            "fill": "none", "stroke": edge["color"], "stroke-width": "2.5", "stroke-linecap": "round",
        }
        if edge["line_style"] == "dashed":
            attributes["stroke-dasharray"] = "8 5"
        start_ref = marker_reference(edge["id"], start_kind)
        end_ref = marker_reference(edge["id"], end_kind)
        if start_ref:
            attributes["marker-start"] = start_ref
        if end_ref:
            attributes["marker-end"] = end_ref
        add(layer, "path", attributes)
        if edge.get("label"):
            points = route_points(edge, node_map)
            first, second = points[len(points) // 2 - 1], points[len(points) // 2]
            lx, ly = (first[0] + second[0]) / 2, (first[1] + second[1]) / 2 - 13
            add_text(layer, f"edge-{edge['id']}-label", str(edge["label"]), lx, ly, 15, canvas["font_family"], edge["color"])

    for node in nodes:
        layer = add(node_layer, "g", {
            "id": f"node-{node['id']}", "data-parent": node.get("parent", ""),
            "data-source-id": node["source_ref"]["source_id"], "data-source-locator": node["source_ref"]["locator"],
        })
        attributes = {
            "id": f"node-{node['id']}-shape", "x": fmt(node["x"]), "y": fmt(node["y"]),
            "width": fmt(node["width"]), "height": fmt(node["height"]), "fill": node["fill"],
            "stroke": node["stroke"], "stroke-width": "2",
        }
        if node["shape"] == "ellipse":
            add(layer, "ellipse", {
                "id": attributes["id"], "cx": fmt(node["x"] + node["width"] / 2), "cy": fmt(node["y"] + node["height"] / 2),
                "rx": fmt(node["width"] / 2), "ry": fmt(node["height"] / 2), "fill": node["fill"],
                "stroke": node["stroke"], "stroke-width": "2",
            })
        else:
            if node["shape"] == "rounded_rect":
                attributes["rx"] = "14"
            add(layer, "rect", attributes)
        add_text(layer, f"node-{node['id']}-label", node["label"], node["x"] + node["width"] / 2,
                 node["y"] + node["height"] / 2, node["font_size"], canvas["font_family"])

    legend = job.get("legend", {})
    if legend.get("show", True) and job.get("edges"):
        entries = []
        seen = set()
        for edge in job["edges"]:
            key = (edge["relation"], edge["direction"])
            if key not in seen:
                seen.add(key)
                entries.append(key)
        columns = max(1, min(3, int(legend.get("columns", 2))))
        rows = math.ceil(len(entries) / columns)
        legend_height = 34 + rows * 30
        lx = number(legend.get("x", 30), "legend.x")
        ly = number(legend.get("y", height - legend_height - 12), "legend.y")
        lw = number(legend.get("width", width - 60), "legend.width")
        if ly < 60 or lx < 0 or lx + lw > width or ly + legend_height > height:
            raise SchematicError("Legend lies outside the usable canvas; reserve explicit bottom space.")
        for node in nodes:
            if not (node["y"] + node["height"] <= ly or node["y"] >= ly + legend_height or node["x"] + node["width"] <= lx or node["x"] >= lx + lw):
                raise SchematicError(f"Node {node['id']} overlaps the legend; adjust the canvas/layout rather than hiding the collision.")
        add(legend_layer, "rect", {"id": "legend-background", "x": fmt(lx), "y": fmt(ly), "width": fmt(lw), "height": fmt(legend_height), "fill": "#FFFFFF", "stroke": "#D5DBDB"})
        add_text(legend_layer, "legend-title", "Relationship key", lx + lw / 2, ly + 17, 15, canvas["font_family"], "#566573", "bold")
        column_width = lw / columns
        for index, (relation, direction) in enumerate(entries):
            row, column = divmod(index, columns)
            x0 = lx + column * column_width + 18
            y0 = ly + 42 + row * 30
            sample_edge = next(edge for edge in job["edges"] if edge["relation"] == relation and edge["direction"] == direction)
            start_kind, end_kind = marker_kinds(sample_edge)
            marker_id = f"legend-{index}-{relation}"
            for kind in {start_kind, end_kind} - {"none"}:
                make_marker(defs, marker_id + "-" + kind, kind, sample_edge["color"])
            attributes = {"id": f"legend-{index}-line", "x1": fmt(x0), "y1": fmt(y0), "x2": fmt(x0 + 52), "y2": fmt(y0), "stroke": sample_edge["color"], "stroke-width": "2.5"}
            if sample_edge["line_style"] == "dashed":
                attributes["stroke-dasharray"] = "8 5"
            if start_kind != "none":
                attributes["marker-start"] = f"url(#{marker_id}-{start_kind})"
            if end_kind != "none":
                attributes["marker-end"] = f"url(#{marker_id}-{end_kind})"
            add(legend_layer, "line", attributes)
            direction_label = {"source_to_target": "left to right", "target_to_source": "right to left", "bidirectional": "bidirectional", "undirected": "undirected"}[direction]
            text = add(legend_layer, "text", {"id": f"legend-{index}-label", "x": fmt(x0 + 64), "y": fmt(y0), "dominant-baseline": "middle", "font-family": canvas["font_family"], "font-size": "13", "fill": "#2C3E50"})
            text.text = f"{RELATION_LABELS[relation]}; {direction_label}"
    return ET.ElementTree(root), node_map


def set_png_dpi(path: Path, dpi: int) -> None:
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise SchematicError("Renderer did not produce a PNG signature.")
    chunks = []
    offset = 8
    inserted = False
    ppm = round(dpi / 0.0254)
    payload = struct.pack(">IIB", ppm, ppm, 1)
    while offset < len(data):
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        kind = data[offset + 4:offset + 8]
        body = data[offset + 8:offset + 8 + length]
        if kind == b"pHYs":
            offset += 12 + length
            continue
        chunks.append((kind, body))
        if kind == b"IHDR" and not inserted:
            chunks.append((b"pHYs", payload))
            inserted = True
        offset += 12 + length
    output = bytearray(b"\x89PNG\r\n\x1a\n")
    for kind, body in chunks:
        output.extend(struct.pack(">I", len(body)))
        output.extend(kind)
        output.extend(body)
        output.extend(struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))
    path.write_bytes(output)


def png_details(path: Path) -> dict:
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or data[12:16] != b"IHDR":
        raise SchematicError("Invalid PNG output.")
    width, height = struct.unpack(">II", data[16:24])
    result = {"width": width, "height": height, "bytes": len(data)}
    offset = 8
    while offset + 12 <= len(data):
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        kind = data[offset + 4:offset + 8]
        if kind == b"pHYs" and length == 9:
            xppm, yppm, unit = struct.unpack(">IIB", data[offset + 8:offset + 17])
            if unit == 1:
                result["dpi_x"] = xppm * 0.0254
                result["dpi_y"] = yppm * 0.0254
            break
        offset += length + 12
    if importlib.util.find_spec("PIL"):
        from PIL import Image, ImageStat
        with Image.open(path) as image:
            gray = image.convert("L")
            histogram = gray.histogram()
            result["nonwhite_fraction"] = sum(histogram[:250]) / (width * height)
            result["pixel_std"] = sum(ImageStat.Stat(image.convert("RGB")).stddev) / 3
    else:
        result["pixel_check"] = "Pillow unavailable; inspect the actual preview visually."
    return result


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


def browser_version(browser: str) -> str:
    try:
        completed = subprocess.run([browser, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        return (completed.stdout or completed.stderr).strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def run_command(command: list[str], timeout: int = 90) -> None:
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if completed.returncode != 0:
        raise SchematicError(f"Render command failed ({completed.returncode}): {(completed.stderr or completed.stdout).strip()[-1200:]}")


def render_with_cairosvg(svg_path: Path, png_path: Path, pdf_path: Path, width: int, height: int, dpi: int) -> str:
    if importlib.util.find_spec("cairosvg") is None:
        raise SchematicError("CairoSVG is not installed.")
    import cairosvg
    pixel_width = max(1, round(width * dpi / 96))
    pixel_height = max(1, round(height * dpi / 96))
    cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), output_width=pixel_width, output_height=pixel_height)
    cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path))
    return f"cairosvg:{cairosvg.__version__}"


def render_with_browser(browser: str, svg_path: Path, png_path: Path, pdf_path: Path, width: int, height: int, dpi: int) -> str:
    pixel_width = max(1, round(width * dpi / 96))
    pixel_height = max(1, round(height * dpi / 96))
    with tempfile.TemporaryDirectory(prefix="sourcebound-schematic-browser-") as profile_name:
        profile = Path(profile_name)
        png_wrapper = profile / "png.html"
        pdf_wrapper = profile / "pdf.html"
        svg_uri = html.escape(svg_path.resolve().as_uri(), quote=True)
        png_wrapper.write_text(
            "<!doctype html><html><head><meta charset='utf-8'><style>"
            f"html,body{{margin:0;padding:0;width:{pixel_width}px;height:{pixel_height}px;overflow:hidden;background:white}}"
            f"img{{display:block;width:{pixel_width}px;height:{pixel_height}px}}</style></head><body>"
            f"<img src='{svg_uri}' alt='rendered schematic'></body></html>", encoding="utf-8")
        pdf_wrapper.write_text(
            "<!doctype html><html><head><meta charset='utf-8'><style>"
            f"@page{{size:{width}px {height}px;margin:0}}"
            f"html,body{{margin:0;padding:0;width:{width}px;height:{height}px;overflow:hidden;background:white}}"
            f"img{{display:block;width:{width}px;height:{height}px}}</style></head><body>"
            f"<img src='{svg_uri}' alt='rendered schematic'></body></html>", encoding="utf-8")
        common = [browser, "--headless", "--disable-gpu", "--no-first-run", "--hide-scrollbars", "--allow-file-access-from-files", "--force-device-scale-factor=1", f"--user-data-dir={profile}"]
        if platform.system() != "Windows" and hasattr(os, "geteuid") and os.geteuid() == 0:
            common.append("--no-sandbox")
        run_command(common + [f"--window-size={pixel_width},{pixel_height}", f"--screenshot={png_path}", png_wrapper.resolve().as_uri()])
        run_command(common + ["--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", pdf_wrapper.resolve().as_uri()])
    if not png_path.is_file() or not pdf_path.is_file():
        raise SchematicError("Browser returned success but did not create both exports.")
    return f"headless-browser:{Path(browser).name};{browser_version(browser)}"


def render_exports(svg_path: Path, png_path: Path, pdf_path: Path, width: int, height: int, dpi: int, renderer: str) -> str:
    selected = renderer
    if selected == "auto":
        selected = "cairosvg" if importlib.util.find_spec("cairosvg") else "browser"
    if selected == "cairosvg":
        engine = render_with_cairosvg(svg_path, png_path, pdf_path, width, height, dpi)
    elif selected == "browser":
        browser = find_browser()
        if not browser:
            raise SchematicError("No CairoSVG or supported Chromium/Chrome/Edge renderer is available.")
        engine = render_with_browser(browser, svg_path, png_path, pdf_path, width, height, dpi)
    else:
        raise SchematicError("renderer must be auto, cairosvg, or browser for a complete delivery.")
    set_png_dpi(png_path, dpi)
    return engine


def pdf_text(path: Path) -> tuple[str | None, str | None]:
    executable = shutil.which("pdftotext")
    if not executable:
        return None, "pdftotext unavailable; PDF text synchronization was not mechanically checked."
    completed = subprocess.run([executable, str(path), "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    if completed.returncode != 0:
        return None, completed.stderr.strip()[-500:]
    return completed.stdout, None


def pdf_font_report(path: Path) -> tuple[list[dict], str | None]:
    executable = shutil.which("pdffonts")
    if not executable:
        return [], "pdffonts unavailable; font embedding requires external inspection."
    completed = subprocess.run([executable, str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    if completed.returncode != 0:
        return [], completed.stderr.strip()[-500:]
    fonts = []
    for line in completed.stdout.splitlines()[2:]:
        if not line.strip():
            continue
        match = re.search(r"\s+(yes|no)\s+(yes|no)\s+(yes|no)\s+\d+\s+\d+\s*$", line)
        fonts.append({"description": line.strip(), "embedded": match.group(1) == "yes" if match else None})
    return fonts, None


def check(name: str, passed: bool, **details) -> dict:
    return {"name": name, "passed": bool(passed), **details}


def audit_svg(svg_path: Path, job: dict) -> tuple[list[dict], list[str]]:
    _, root = parse_svg(svg_path)
    checks = []
    warnings = []
    ids = [element.attrib["id"] for element in root.iter() if element.attrib.get("id")]
    checks.append(check("svg_unique_element_ids", len(ids) == len(set(ids)), count=len(ids)))
    images = [element for element in root.iter() if local_name(element) == "image"]
    checks.append(check("no_raster_substitute", not images, image_count=len(images)))
    node_map = {node["id"]: node for node in job["nodes"]}
    element_map = {element.attrib.get("id"): element for element in root.iter() if element.attrib.get("id")}
    for node in job["nodes"]:
        label = element_map.get(f"node-{node['id']}-label")
        checks.append(check(f"live_text:{node['id']}", label is not None and local_name(label) == "text" and element_text(label) == node["label"], expected=node["label"]))
    for edge in job.get("edges", []):
        group = element_map.get(f"edge-{edge['id']}")
        path = element_map.get(f"edge-{edge['id']}-path")
        if group is None or path is None:
            checks.append(check(f"edge_present:{edge['id']}", False))
            continue
        expected_start, expected_end = marker_kinds(edge)
        actual_start = group.attrib.get("data-source-node"), group.attrib.get("data-target-node"), group.attrib.get("data-relation"), group.attrib.get("data-direction")
        expected = edge["source"], edge["target"], edge["relation"], edge["direction"]
        checks.append(check(f"edge_endpoints_and_relation:{edge['id']}", actual_start == expected, actual=actual_start, expected=expected))
        checks.append(check(f"edge_route:{edge['id']}", path.attrib.get("d") == path_d(route_points(edge, node_map)), actual=path.attrib.get("d"), expected=path_d(route_points(edge, node_map))))
        checks.append(check(f"edge_direction_markers:{edge['id']}",
                            path.attrib.get("marker-start") == marker_reference(edge["id"], expected_start)
                            and path.attrib.get("marker-end") == marker_reference(edge["id"], expected_end),
                            actual={"start": path.attrib.get("marker-start"), "end": path.attrib.get("marker-end")},
                            expected={"start": marker_reference(edge["id"], expected_start), "end": marker_reference(edge["id"], expected_end)}))
    for node in job["nodes"]:
        if node.get("parent"):
            group = element_map.get(f"node-{node['id']}")
            checks.append(check(f"containment_mapping:{node['id']}", group is not None and group.attrib.get("data-parent") == node["parent"], expected_parent=node["parent"]))
    return checks, warnings


def audit_exports(svg_path: Path, png_path: Path, pdf_path: Path, job: dict, dpi: int) -> tuple[list[dict], list[str]]:
    checks, warnings = audit_svg(svg_path, job)
    width, height = job["canvas"]["width"], job["canvas"]["height"]
    expected_width, expected_height = round(width * dpi / 96), round(height * dpi / 96)
    try:
        details = png_details(png_path)
        checks.append(check("png_dimensions_and_dpi", details["width"] == expected_width and details["height"] == expected_height and abs(details.get("dpi_x", 0) - dpi) < 0.1, expected={"width": expected_width, "height": expected_height, "dpi": dpi}, actual=details))
        if "nonwhite_fraction" in details:
            checks.append(check("png_nonblank", details["nonwhite_fraction"] > 0.0001 and details["pixel_std"] > 0.001, nonwhite_fraction=details["nonwhite_fraction"], pixel_std=details["pixel_std"]))
        else:
            warnings.append(details["pixel_check"])
    except (OSError, SchematicError) as exc:
        checks.append(check("png_readable", False, error=str(exc)))
    checks.append(check("pdf_signature", pdf_path.is_file() and pdf_path.read_bytes()[:8].startswith(b"%PDF-")))
    fonts, font_warning = pdf_font_report(pdf_path)
    if font_warning:
        warnings.append(font_warning)
    elif fonts:
        checks.append(check("pdf_fonts_embedded", all(font["embedded"] is True for font in fonts), fonts=fonts))
    return checks, warnings


def assert_safe_output(out_dir: Path, stem: str, suffixes: list[str], overwrite: bool) -> None:
    if not SAFE_STEM.fullmatch(stem):
        raise SchematicError("The output stem is unsafe.")
    if not overwrite:
        existing = [str(out_dir / f"{stem}{suffix}") for suffix in suffixes if (out_dir / f"{stem}{suffix}").exists()]
        if existing:
            raise SchematicError("Refusing to overwrite existing outputs: " + ", ".join(existing))


def render_command(job_path: Path, out_dir: Path, stem: str | None, renderer: str, dpi: int, overwrite: bool) -> int:
    if not (72 <= dpi <= 1200):
        raise SchematicError("DPI must be between 72 and 1200.")
    original = read_json(job_path)
    job, warnings = validate_job(original, job_path)
    stem = stem or str(job.get("output_stem", "figure"))
    suffixes = [".svg", ".png", ".pdf", ".provenance.json", ".render_report.json", ".reproduce.job.json"]
    assert_safe_output(out_dir, stem, suffixes, overwrite)
    out_dir.mkdir(parents=True, exist_ok=True)
    svg_path, png_path, pdf_path = (out_dir / f"{stem}{suffix}" for suffix in (".svg", ".png", ".pdf"))
    provenance_path = out_dir / f"{stem}.provenance.json"
    report_path = out_dir / f"{stem}.render_report.json"
    tree, _ = build_svg(job)
    tree.write(svg_path, encoding="utf-8", xml_declaration=True, short_empty_elements=True)
    reproduce = copy.deepcopy(job)
    for source in reproduce["sources"]:
        source.pop("path", None)
        source.pop("resolved_path", None)
    write_json(out_dir / f"{stem}.reproduce.job.json", reproduce)
    provenance = {
        "schema_version": "sourcebound-relationship-provenance/v1",
        "case_id": job["case_id"], "tool": {"name": "schematic_tool.py", "version": TOOL_VERSION, "python": platform.python_version()},
        "sources": job["sources"],
        "nodes": [{"id": node["id"], "label": node["label"], "text_element_id": f"node-{node['id']}-label", "parent": node.get("parent"), "source_ref": node["source_ref"]} for node in job["nodes"]],
        "groups": [{"id": group["id"], "parent": group.get("parent"), "source_ref": group["source_ref"]} for group in job.get("groups", [])],
        "edges": [{"id": edge["id"], "source": edge["source"], "target": edge["target"], "relation": edge["relation"], "direction": edge["direction"], "semantic_roles": semantic_roles(edge), "path_element_id": f"edge-{edge['id']}-path", "source_ref": edge["source_ref"]} for edge in job.get("edges", [])],
        "source_job": str(job_path), "source_job_sha256": sha256_file(job_path),
        "editable_svg": str(svg_path), "editable_svg_sha256": sha256_file(svg_path),
        "requested_dpi": dpi, "uncertainty": job.get("uncertainty", []), "warnings": warnings,
    }
    write_json(provenance_path, provenance)
    engine = None
    try:
        engine = render_exports(svg_path, png_path, pdf_path, job["canvas"]["width"], job["canvas"]["height"], dpi, renderer)
        checks, export_warnings = audit_exports(svg_path, png_path, pdf_path, job, dpi)
        warnings.extend(export_warnings)
    except (OSError, SchematicError, subprocess.SubprocessError) as exc:
        checks = [check("real_svg_png_pdf_export", False, error=str(exc))]
    provenance.update({"render_engine": engine, "png": str(png_path) if png_path.exists() else None, "pdf": str(pdf_path) if pdf_path.exists() else None, "warnings": warnings})
    write_json(provenance_path, provenance)
    report = {
        "schema_version": "sourcebound-relationship-render-report/v1", "case_id": job["case_id"],
        "status": "passed" if all(item["passed"] for item in checks) else "partial", "checks": checks,
        "warnings": warnings, "scientific_review": "REQUIRED: independently compare every edge's source, target, relation and direction with the original material; mechanical marker checks do not establish scientific correctness.",
        "visual_review": "REQUIRED: open the PNG and rasterized PDF at delivery size for clipping, overlap, glyph and legend checks.",
    }
    write_json(report_path, report)
    print(json.dumps({"status": report["status"], "svg": str(svg_path), "png": str(png_path), "pdf": str(pdf_path), "report": str(report_path)}, ensure_ascii=False))
    return 0 if report["status"] == "passed" else 2


def verify_command(job_path: Path, svg_path: Path, png_path: Path, pdf_path: Path, report_path: Path, dpi: int) -> int:
    if not (72 <= dpi <= 1200):
        raise SchematicError("DPI must be between 72 and 1200.")
    job, warnings = validate_job(read_json(job_path), job_path)
    checks, export_warnings = audit_exports(svg_path, png_path, pdf_path, job, dpi)
    warnings.extend(export_warnings)
    report = {"schema_version": "sourcebound-relationship-independent-report/v1", "case_id": job["case_id"], "status": "passed" if all(item["passed"] for item in checks) else "partial", "checks": checks, "warnings": warnings, "scientific_review": "not performed by this mechanical verifier"}
    write_json(report_path, report)
    print(json.dumps({"status": report["status"], "report": str(report_path)}, ensure_ascii=False))
    return 0 if report["status"] == "passed" else 2


def geometry_snapshot(root: ET.Element) -> list:
    return [(element.tag, element.attrib.get("id"), tuple(sorted((key, value) for key, value in element.attrib.items() if key in GEOMETRY_ATTRIBUTES))) for element in root.iter()]


def relation_snapshot(root: ET.Element) -> list:
    return [(element.attrib.get("id"), tuple(sorted((key, value) for key, value in element.attrib.items() if key in RELATION_ATTRIBUTES))) for element in root.iter()]


def find_edit_targets(root: ET.Element, operation: dict, index: int) -> list[ET.Element]:
    match = operation.get("match")
    if not isinstance(match, dict) or len(match) != 1:
        raise SchematicError(f"Operation {index + 1}: match must contain exactly one selector: id or text_exact.")
    if "id" in match:
        targets = [element for element in root.iter() if element.attrib.get("id") == str(match["id"])]
    elif "text_exact" in match:
        targets = [element for element in root.iter() if local_name(element) == "text" and element_text(element) == str(match["text_exact"])]
    else:
        raise SchematicError(f"Operation {index + 1}: unsupported selector.")
    expected = int(operation.get("expected_count", 1))
    if len(targets) != expected:
        raise SchematicError(f"Operation {index + 1}: matched {len(targets)} elements; expected {expected}.")
    return targets


def update_embedded_job_labels(root: ET.Element, changes: list[dict]) -> None:
    metadata = next((element for element in root.iter() if element.attrib.get("id") == "sourcebound-job"), None)
    if metadata is None or not (metadata.text or "").strip():
        return
    try:
        job = json.loads(metadata.text)
    except json.JSONDecodeError as exc:
        raise SchematicError("The sourcebound-job metadata is not valid JSON; refusing to leave stale embedded labels.") from exc
    if not isinstance(job, dict) or job.get("schema_version") != JOB_SCHEMA:
        return
    nodes = {f"node-{node.get('id')}-label": node for node in job.get("nodes", []) if isinstance(node, dict)}
    changed = False
    for change in changes:
        node = nodes.get(change["target_id"])
        if node is not None:
            if node.get("label") != change["old"]:
                raise SchematicError(f"Embedded label mismatch at {change['target_id']}; refusing an inconsistent edit.")
            node["label"] = change["new"]
            change["embedded_job_label_updated"] = True
            changed = True
    if changed:
        for source in job.get("sources", []):
            source.pop("path", None)
            source.pop("resolved_path", None)
        metadata.text = json.dumps(job, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def edit_command(source_path: Path, operations_path: Path, out_dir: Path, stem: str, renderer: str, dpi: int, overwrite: bool) -> int:
    specification = read_json(operations_path)
    operations = specification.get("operations")
    if not isinstance(operations, list) or not operations:
        raise SchematicError("operations must be a non-empty list.")
    if not str(specification.get("case_id", "")).strip():
        raise SchematicError("Edit specification requires case_id.")
    if not (72 <= dpi <= 1200):
        raise SchematicError("DPI must be between 72 and 1200.")
    suffixes = [".svg", ".png", ".pdf", ".edit_provenance.json", ".edit_report.json"]
    assert_safe_output(out_dir, stem, suffixes, overwrite)
    out_dir.mkdir(parents=True, exist_ok=True)
    tree, root = parse_svg(source_path)
    original_geometry = geometry_snapshot(root)
    original_relations = relation_snapshot(root)
    original_ids = [element.attrib["id"] for element in root.iter() if element.attrib.get("id")]
    if len(original_ids) != len(set(original_ids)):
        raise SchematicError("Source SVG has duplicate IDs; safe selector-based editing is blocked.")
    original_images = sum(local_name(element) == "image" for element in root.iter())
    changes = []
    targets_all = []
    for index, operation in enumerate(operations):
        if operation.get("op") != "set_text":
            raise SchematicError(f"Operation {index + 1}: only set_text is allowed; geometry and relationship semantics are immutable in this editor.")
        ref = operation.get("source_ref")
        if not isinstance(ref, dict) or not str(ref.get("document", "")).strip() or not str(ref.get("locator", "")).strip() or not str(operation.get("reason", "")).strip():
            raise SchematicError(f"Operation {index + 1}: source_ref.document, source_ref.locator and reason are required.")
        if "value" not in operation or not str(operation["value"]):
            raise SchematicError(f"Operation {index + 1}: a non-empty replacement value is required.")
        targets = find_edit_targets(root, operation, index)
        for target in targets:
            if local_name(target) != "text":
                raise SchematicError(f"Operation {index + 1}: set_text targets must be existing SVG text elements, not paths or raster images.")
            if not target.attrib.get("id"):
                raise SchematicError(f"Operation {index + 1}: every edited text element must have a stable ID.")
            if any(descendant is not target and descendant.attrib.get("id") for descendant in target.iter()):
                raise SchematicError(f"Operation {index + 1}: nested identified tspans require a dedicated XML edit; refusing to delete identifiers.")
            old = element_text(target)
            new = str(operation["value"])
            if old == new:
                raise SchematicError(f"Operation {index + 1}: replacement is identical to the old label; no actual edit would occur.")
            for child in list(target):
                target.remove(child)
            target.text = new
            targets_all.append(target)
            changes.append({"operation_index": index + 1, "op": "set_text", "target_id": target.attrib.get("id"), "old": old, "new": new, "source_ref": ref, "reason": operation["reason"]})
    update_embedded_job_labels(root, changes)
    before_other = [(element.tag, element.attrib.get("id"), element_text(element)) for element in parse_svg(source_path)[1].iter() if local_name(element) in {"text", "tspan"} and element.attrib.get("id") not in {target.attrib.get("id") for target in targets_all}]
    after_other = [(element.tag, element.attrib.get("id"), element_text(element)) for element in root.iter() if local_name(element) in {"text", "tspan"} and element.attrib.get("id") not in {target.attrib.get("id") for target in targets_all}]
    preservation = {
        "geometry_unchanged": geometry_snapshot(root) == original_geometry,
        "relationship_markers_unchanged": relation_snapshot(root) == original_relations,
        "element_ids_unchanged": [element.attrib["id"] for element in root.iter() if element.attrib.get("id")] == original_ids,
        "other_text_unchanged": before_other == after_other,
        "raster_image_count_unchanged": sum(local_name(element) == "image" for element in root.iter()) == original_images,
    }
    if not all(preservation.values()):
        raise SchematicError(f"Source-preservation check failed before export: {preservation}")
    svg_path, png_path, pdf_path = (out_dir / f"{stem}{suffix}" for suffix in (".svg", ".png", ".pdf"))
    tree.write(svg_path, encoding="utf-8", xml_declaration=True, short_empty_elements=True)
    reparsed = parse_svg(svg_path)[1]
    preservation["serialized_geometry_unchanged"] = geometry_snapshot(reparsed) == original_geometry
    preservation["serialized_relationship_markers_unchanged"] = relation_snapshot(reparsed) == original_relations
    provenance_path = out_dir / f"{stem}.edit_provenance.json"
    report_path = out_dir / f"{stem}.edit_report.json"
    provenance = {
        "schema_version": "sourcebound-relationship-edit-provenance/v1", "case_id": specification["case_id"],
        "tool": {"name": "schematic_tool.py", "version": TOOL_VERSION, "python": platform.python_version()},
        "source_version": specification.get("source_version"), "source": {"path": str(source_path), "sha256": sha256_file(source_path)},
        "edited": {"path": str(svg_path), "sha256": sha256_file(svg_path)}, "changes": changes,
        "source_preservation": preservation, "uncertainty": specification.get("uncertainty", []),
    }
    write_json(provenance_path, provenance)
    checks = [check(f"source_preservation:{key}", value) for key, value in preservation.items()]
    for change in changes:
        target = next(element for element in reparsed.iter() if element.attrib.get("id") == change["target_id"])
        checks.append(check(f"label_updated:{change['target_id']}", local_name(target) == "text" and element_text(target) == change["new"], old=change["old"], new=change["new"]))
        if change.get("embedded_job_label_updated"):
            metadata = next(element for element in reparsed.iter() if element.attrib.get("id") == "sourcebound-job")
            embedded_job = json.loads(metadata.text)
            node_id = change["target_id"][len("node-"):-len("-label")]
            embedded_node = next(node for node in embedded_job["nodes"] if node["id"] == node_id)
            checks.append(check(f"embedded_job_label_updated:{change['target_id']}", embedded_node["label"] == change["new"], expected=change["new"]))
    engine = None
    try:
        view_box = root.attrib.get("viewBox", "0 0 1200 700").split()
        width, height = round(float(view_box[2])), round(float(view_box[3]))
        with tempfile.TemporaryDirectory(prefix="sourcebound-schematic-baseline-") as baseline_name:
            baseline = Path(baseline_name)
            render_exports(source_path, baseline / "baseline.png", baseline / "baseline.pdf", width, height, dpi, renderer)
            engine = render_exports(svg_path, png_path, pdf_path, width, height, dpi, renderer)
            old_details, new_details = png_details(baseline / "baseline.png"), png_details(png_path)
            if importlib.util.find_spec("PIL"):
                from PIL import Image, ImageChops
                with Image.open(baseline / "baseline.png") as before_image, Image.open(png_path) as after_image:
                    difference = ImageChops.difference(before_image.convert("RGB"), after_image.convert("RGB"))
                    changed_box = difference.getbbox()
                pixel_changed = changed_box is not None
            else:
                changed_box = None
                pixel_changed = sha256_file(baseline / "baseline.png") != sha256_file(png_path)
            checks.append(check("png_resynchronized_after_label_edit", pixel_changed, changed_bbox=changed_box, before_sha256=sha256_file(baseline / "baseline.png"), after_sha256=sha256_file(png_path), before=old_details, after=new_details))
            checks.append(check("pdf_changed_after_label_edit", sha256_file(baseline / "baseline.pdf") != sha256_file(pdf_path), before_sha256=sha256_file(baseline / "baseline.pdf"), after_sha256=sha256_file(pdf_path)))
        extracted, text_warning = pdf_text(pdf_path)
        if text_warning:
            checks.append(check("pdf_text_extraction_available", False, error=text_warning))
        else:
            normalized = re.sub(r"\s+", " ", extracted or "").strip()
            for change in changes:
                new_label = re.sub(r"\s+", " ", change["new"]).strip()
                checks.append(check(f"pdf_contains_new_label:{change['target_id']}", new_label in normalized, expected=new_label))
        fonts, font_warning = pdf_font_report(pdf_path)
        if font_warning:
            checks.append(check("pdf_font_embedding_check_available", False, error=font_warning))
        elif fonts:
            checks.append(check("pdf_fonts_embedded", all(font["embedded"] is True for font in fonts), fonts=fonts))
    except (OSError, SchematicError, subprocess.SubprocessError) as exc:
        checks.append(check("real_synchronized_png_pdf_export", False, error=str(exc)))
    provenance["render_engine"] = engine
    write_json(provenance_path, provenance)
    report = {
        "schema_version": "sourcebound-relationship-edit-report/v1", "case_id": specification["case_id"],
        "status": "passed" if all(item["passed"] for item in checks) else "partial", "checks": checks,
        "scientific_review": "Confirm each replacement against the cited source; this editor does not infer biological meaning.",
        "visual_review": "REQUIRED: open original and edited PNGs and confirm that the new label, not merely a changed file hash, is visible and unclipped.",
    }
    write_json(report_path, report)
    print(json.dumps({"status": report["status"], "svg": str(svg_path), "png": str(png_path), "pdf": str(pdf_path), "report": str(report_path)}, ensure_ascii=False))
    return 0 if report["status"] == "passed" else 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    render = subparsers.add_parser("render", help="Render a source-bound job to editable SVG, PNG, PDF and audit records.")
    render.add_argument("--job", type=Path, required=True)
    render.add_argument("--out", type=Path, required=True)
    render.add_argument("--stem")
    render.add_argument("--renderer", choices=("auto", "cairosvg", "browser"), default="auto")
    render.add_argument("--dpi", type=int, default=300)
    render.add_argument("--overwrite", action="store_true")
    verify = subparsers.add_parser("verify", help="Independently audit retained artifacts against a job.")
    verify.add_argument("--job", type=Path, required=True)
    verify.add_argument("--svg", type=Path, required=True)
    verify.add_argument("--png", type=Path, required=True)
    verify.add_argument("--pdf", type=Path, required=True)
    verify.add_argument("--report", type=Path, required=True)
    verify.add_argument("--dpi", type=int, default=300)
    edit = subparsers.add_parser("edit", help="Edit existing SVG text and really re-export synchronized PNG/PDF.")
    edit.add_argument("--source", type=Path, required=True)
    edit.add_argument("--operations", type=Path, required=True)
    edit.add_argument("--out", type=Path, required=True)
    edit.add_argument("--stem", default="edited")
    edit.add_argument("--renderer", choices=("auto", "cairosvg", "browser"), default="auto")
    edit.add_argument("--dpi", type=int, default=300)
    edit.add_argument("--overwrite", action="store_true")
    arguments = parser.parse_args()
    try:
        if arguments.command == "render":
            return render_command(arguments.job.resolve(), arguments.out.resolve(), arguments.stem, arguments.renderer, arguments.dpi, arguments.overwrite)
        if arguments.command == "verify":
            return verify_command(arguments.job.resolve(), arguments.svg.resolve(), arguments.png.resolve(), arguments.pdf.resolve(), arguments.report.resolve(), arguments.dpi)
        return edit_command(arguments.source.resolve(), arguments.operations.resolve(), arguments.out.resolve(), arguments.stem, arguments.renderer, arguments.dpi, arguments.overwrite)
    except (SchematicError, OSError, ET.ParseError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
