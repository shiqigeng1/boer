#!/usr/bin/env python3
"""Render and audit source-bound apparatus/workflow diagrams with rewiring edits."""

from __future__ import annotations

import argparse
import copy
import datetime
import hashlib
import importlib.util
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

SVG_NS = "http://www.w3.org/2000/svg"
TOOL_VERSION = "1.4.0"
JOB_SCHEMA = "sourcebound-setup-route-job/v1"
PROVENANCE_SCHEMA = "sourcebound-setup-route-provenance/v1"
ET.register_namespace("", SVG_NS)

DEFAULT_STYLE = {
    "font_family": "Noto Sans CJK SC,Source Han Sans SC,Microsoft YaHei,SimHei,Arial,DejaVu Sans,sans-serif",
    "font_size": 16,
    "small_font_size": 12,
    "title_font_size": 24,
    "node_fill": "#FFFFFF",
    "node_stroke": "#263238",
    "stage_fill": "#F5F7FA",
    "text": "#17202A",
    "muted_text": "#52616B",
    "background": "#FFFFFF",
    "stroke_width": 2,
    "edge_width": 2.2,
    "port_radius": 3.2,
    "stub": 26,
    "flows": {
        "material": {"color": "#0072B2", "dash": None, "arrow": True},
        "energy": {"color": "#D55E00", "dash": "8 5", "arrow": True},
        "information": {"color": "#6A51A3", "dash": "3 4", "arrow": True},
        "recycle": {"color": "#009E73", "dash": "9 4 2 4", "arrow": True},
        "waste": {"color": "#7A5195", "dash": "7 4", "arrow": True},
        "dependency": {"color": "#4D4D4D", "dash": None, "arrow": True},
        "association": {"color": "#4D4D4D", "dash": None, "arrow": False},
    },
}
SIDES = {"N", "E", "S", "W"}
SAFE_STYLE_PROPERTIES = {
    "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin",
    "stroke-dasharray", "opacity", "fill-opacity", "stroke-opacity",
    "font-size", "font-family", "font-weight", "font-style", "text-anchor",
}


class DiagramError(Exception):
    """A user-actionable input, edit, geometry, or export error."""


def read_json(path: Path):
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def fnum(value) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise DiagramError(f"Expected a finite number, got {value!r}.") from exc
    if not math.isfinite(result):
        raise DiagramError(f"Expected a finite number, got {value!r}.")
    return result


def fmt(value: float) -> str:
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text in {"-0", ""} else text


def safe_id(value: str) -> str:
    result = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(value)).strip("-")
    if not result:
        raise DiagramError(f"Empty or unsafe identifier: {value!r}.")
    return result


def safe_stem(value: str) -> str:
    if not value or value in {".", ".."} or any(c in value for c in "/\\"):
        raise DiagramError("The output stem must be one nonempty filename stem.")
    return value


def local_name(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1] if isinstance(element.tag,str) else "#comment"


def element_text(element: ET.Element) -> str:
    return "".join(element.itertext())


def svg_tag(name: str) -> str:
    return f"{{{SVG_NS}}}{name}"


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
        raise DiagramError(f"Not an SVG document: {path}")
    return tree, root


def source_ref(value, context: str) -> dict:
    if not isinstance(value, dict):
        raise DiagramError(f"{context}: source_ref.document and source_ref.locator are required.")
    document = value.get("document", value.get("source"))
    locator = value.get("locator")
    if not document or not locator:
        raise DiagramError(f"{context}: source_ref.document and source_ref.locator are required.")
    result = dict(value)
    result["document"] = str(document)
    result["locator"] = str(locator)
    result.pop("source", None)
    return result


def normalize_text_lines(text: str, max_width: float, font_size: float) -> list[str]:
    """Wrap Latin text at word boundaries and CJK text per character.

    A single token wider than the frame is still split rather than silently
    overflowing; the audit reports that condition through its width check.
    """
    limit = max(1.0, max_width / max(font_size, 1.0))

    def char_weight(char: str) -> float:
        if char == "\t":
            return 2.24
        return 1.0 if unicodedata.east_asian_width(char) in {"W", "F"} else 0.56

    def token_weight(token: str) -> float:
        return sum(char_weight(char) for char in token)

    output = []
    for paragraph in str(text).splitlines() or [""]:
        tokens = re.findall(r"[A-Za-z0-9_./:;()+'\-]+|\s+|.", paragraph, flags=re.UNICODE)
        line = ""
        width = 0.0

        def flush() -> None:
            nonlocal line, width
            if line or not output:
                output.append(line.rstrip())
            line = ""
            width = 0.0

        for token in tokens:
            weight = token_weight(token)
            if token.isspace():
                if not line:
                    continue
                token = " "
                weight = char_weight(" ")
            if line and width + weight > limit:
                flush()
                if token.isspace():
                    continue
            if weight > limit:
                for char in token:
                    current = char_weight(char)
                    if line and width + current > limit:
                        flush()
                    line += char
                    width += current
                continue
            line += token
            width += weight
        if line or not output:
            output.append(line.rstrip())
    return output or [""]


def text_width(text: str, font_size: float) -> float:
    units = sum(1.0 if unicodedata.east_asian_width(c) in {"W", "F"} else 0.56 for c in text)
    return units * font_size


def deep_style(base: dict, update: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in update.items():
        if key == "flows" and isinstance(value, dict):
            for flow, style in value.items():
                result["flows"].setdefault(flow, {})
                result["flows"][flow].update(style)
        else:
            result[key] = value
    return result


def normalize_job(raw: dict, job_path: Path) -> dict:
    if not isinstance(raw, dict) or raw.get("schema_version") != JOB_SCHEMA:
        raise DiagramError(f"Job schema_version must be {JOB_SCHEMA}.")
    case_id = raw.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        raise DiagramError("A nonempty case_id is required.")
    job = copy.deepcopy(raw)
    canvas = job.setdefault("canvas", {})
    canvas.setdefault("width", 1200)
    canvas.setdefault("height", 800)
    canvas["width"] = fnum(canvas["width"])
    canvas["height"] = fnum(canvas["height"])
    if not (240 <= canvas["width"] <= 6000 and 240 <= canvas["height"] <= 6000):
        raise DiagramError("Canvas width and height must be between 240 and 6000 SVG units.")
    canvas.setdefault("background", DEFAULT_STYLE["background"])
    canvas.setdefault("margin", 36)
    canvas["margin"] = fnum(canvas["margin"])
    inline_style = job.get("style", {})
    if job.get("style_path"):
        style_path = (job_path.parent / job["style_path"]).resolve()
        if not style_path.is_file():
            raise DiagramError(f"Style file not found: {style_path}")
        inline_style = deep_style(read_json(style_path), inline_style)
    job["style"] = deep_style(DEFAULT_STYLE, inline_style)
    job.pop("style_path", None)
    job["output_stem"] = safe_stem(job.get("output_stem", "diagram"))
    export = job.setdefault("export", {})
    export.setdefault("dpi", 300)
    export["dpi"] = int(fnum(export["dpi"]))
    if not 72 <= export["dpi"] <= 1200:
        raise DiagramError("Export DPI must be between 72 and 1200.")
    export.setdefault("renderer", "auto")
    if export["renderer"] not in {"auto", "cairosvg", "browser", "none"}:
        raise DiagramError("export.renderer must be auto, cairosvg, browser, or none.")

    nodes = job.get("nodes")
    edges = job.get("edges")
    if not isinstance(nodes, list) or not nodes:
        raise DiagramError("Job nodes must be a nonempty list.")
    if not isinstance(edges, list):
        raise DiagramError("Job edges must be a list.")
    identifiers = set()
    normalized_nodes = []
    for index, original in enumerate(nodes):
        if not isinstance(original, dict):
            raise DiagramError(f"Node {index + 1} must be an object.")
        node = copy.deepcopy(original)
        node["id"] = str(node.get("id", ""))
        if not node["id"] or node["id"] in identifiers:
            raise DiagramError(f"Node {index + 1}: missing or duplicate id {node['id']!r}.")
        identifiers.add(node["id"])
        node["label"] = str(node.get("label", "")).strip()
        if not node["label"]:
            raise DiagramError(f"Node {node['id']}: label is required.")
        node["kind"] = str(node.get("kind", "process"))
        default_shape = {"split": "junction", "join": "junction", "decision": "diamond"}.get(node["kind"], "rounded")
        node["shape"] = str(node.get("shape", default_shape))
        if node["shape"] not in {"rect", "rounded", "diamond", "ellipse", "cylinder", "junction", "terminator", "beamsplitter"}:
            raise DiagramError(f"Node {node['id']}: unsupported shape {node['shape']}.")
        default_w, default_h = (22, 22) if node["shape"] == "junction" else (150, 70)
        node["w"] = fnum(node.get("w", default_w))
        node["h"] = fnum(node.get("h", default_h))
        if node["w"] < 12 or node["h"] < 12:
            raise DiagramError(f"Node {node['id']}: width and height must be at least 12.")
        node["source_ref"] = source_ref(node.get("source_ref"), f"Node {node['id']}")
        ports = node.setdefault("ports", {})
        if not isinstance(ports, dict):
            raise DiagramError(f"Node {node['id']}: ports must be an object.")
        for name, port in list(ports.items()):
            if not isinstance(port, dict) or port.get("side") not in SIDES:
                raise DiagramError(f"Node {node['id']} port {name}: side must be N, E, S, or W.")
            port["offset"] = fnum(port.get("offset", 0.5))
            if not 0 <= port["offset"] <= 1:
                raise DiagramError(f"Node {node['id']} port {name}: offset must be in [0,1].")
            if "flow_kinds" in port:
                kinds = port["flow_kinds"]
                if not isinstance(kinds, list) or not kinds or any(kind not in job["style"]["flows"] for kind in kinds):
                    raise DiagramError(f"Node {node['id']} port {name}: flow_kinds must be a nonempty list of defined flow kinds.")
                port["flow_kinds"] = list(dict.fromkeys(kinds))
            if "io" in port and port["io"] not in {"in", "out", "both"}:
                raise DiagramError(f"Node {node['id']} port {name}: io must be in, out, or both.")
        normalized_nodes.append(node)
    job["nodes"] = normalized_nodes
    node_map = {node["id"]: node for node in normalized_nodes}

    positioned = [("x" in n and "y" in n) for n in normalized_nodes]
    if any(positioned) and not all(positioned):
        raise DiagramError("Either every node must have x/y, or none may; mixed positioning is unsupported.")
    if not all(positioned):
        auto_layout(job)
    else:
        for node in normalized_nodes:
            node["x"] = fnum(node["x"])
            node["y"] = fnum(node["y"])

    normalized_edges = []
    for index, original in enumerate(edges):
        if not isinstance(original, dict):
            raise DiagramError(f"Edge {index + 1} must be an object.")
        edge = copy.deepcopy(original)
        edge["id"] = str(edge.get("id", ""))
        if not edge["id"] or edge["id"] in identifiers:
            raise DiagramError(f"Edge {index + 1}: missing or duplicate id {edge['id']!r}.")
        identifiers.add(edge["id"])
        edge["source"] = str(edge.get("source", ""))
        edge["target"] = str(edge.get("target", ""))
        if edge["source"] not in node_map or edge["target"] not in node_map:
            raise DiagramError(f"Edge {edge['id']}: source and target must name existing nodes.")
        if edge["source"] == edge["target"] and not edge.get("waypoints"):
            raise DiagramError(f"Edge {edge['id']}: a self-loop requires explicit waypoints.")
        edge["kind"] = str(edge.get("kind", "material"))
        if edge["kind"] not in job["style"]["flows"]:
            raise DiagramError(f"Edge {edge['id']}: no flow style is defined for {edge['kind']!r}.")
        edge["direction"] = str(edge.get("direction", "forward"))
        if edge["direction"] not in {"forward", "both", "none"}:
            raise DiagramError(f"Edge {edge['id']}: direction must be forward, both, or none.")
        edge["route"] = str(edge.get("route", "orthogonal"))
        if edge["route"] not in {"orthogonal", "direct", "waypoints"}:
            raise DiagramError(f"Edge {edge['id']}: route must be orthogonal, direct, or waypoints.")
        edge["source_ref"] = source_ref(edge.get("source_ref"), f"Edge {edge['id']}")
        edge["label_offset"] = fnum(edge.get("label_offset", -15))
        edge["label_t"] = fnum(edge.get("label_t", 0.5))
        if not 0 <= edge["label_t"] <= 1:
            raise DiagramError(f"Edge {edge['id']}: label_t must be in [0,1].")
        if edge.get("waypoints"):
            edge["waypoints"] = [[fnum(p[0]), fnum(p[1])] for p in edge["waypoints"]]
            edge["route"] = "waypoints"
        normalized_edges.append(edge)
    job["edges"] = normalized_edges

    annotations = job.setdefault("annotations", [])
    for index, annotation in enumerate(annotations):
        annotation["id"] = str(annotation.get("id", ""))
        if not annotation["id"] or annotation["id"] in identifiers:
            raise DiagramError(f"Annotation {index + 1}: missing or duplicate id.")
        identifiers.add(annotation["id"])
        annotation["text"] = str(annotation.get("text", "")).strip()
        if not annotation["text"]:
            raise DiagramError(f"Annotation {annotation['id']}: text is required.")
        annotation["x"] = fnum(annotation.get("x"))
        annotation["y"] = fnum(annotation.get("y"))
        annotation["w"] = fnum(annotation.get("w", 210))
        annotation["h"] = fnum(annotation.get("h", 54))
        if annotation.get("anchor_node") and annotation["anchor_node"] not in node_map:
            raise DiagramError(f"Annotation {annotation['id']}: unknown anchor_node.")
        annotation["follow_node"] = bool(annotation.get("follow_node", False))
        annotation["source_ref"] = source_ref(annotation.get("source_ref"), f"Annotation {annotation['id']}")

    groups = job.setdefault("groups", [])
    for group in groups:
        for key in ("id", "label", "source_ref"):
            if key not in group:
                raise DiagramError(f"Group is missing {key}.")
        group["id"] = str(group["id"])
        if not group["id"] or group["id"] in identifiers:
            raise DiagramError(f"Group has a missing or duplicate id {group['id']!r}.")
        identifiers.add(group["id"])
        for key in ("x", "y", "w", "h"):
            group[key] = fnum(group.get(key))
        group["source_ref"] = source_ref(group["source_ref"], f"Group {group['id']}")

    sources = job.setdefault("sources", [])
    for source in sources:
        if not source.get("id"):
            raise DiagramError("Every source ledger entry needs an id.")
        if source.get("path"):
            candidate = Path(source["path"])
            if not candidate.is_absolute():
                candidate = job_path.parent / candidate
            if candidate.is_file():
                actual = sha256_file(candidate)
                if source.get("sha256") and source["sha256"] != actual:
                    raise DiagramError(f"Source hash mismatch for {source['id']}.")
                source["sha256"] = actual
            elif not source.get("sha256"):
                raise DiagramError(f"Source {source['id']} is unavailable and has no recorded sha256.")
    traces = job.setdefault("expected_terminal_traces", [])
    if not isinstance(traces, list):
        raise DiagramError("expected_terminal_traces must be a list.")
    edge_map = {edge["id"]: edge for edge in normalized_edges}
    trace_ids = set()
    for index, trace in enumerate(traces):
        if not isinstance(trace, dict):
            raise DiagramError(f"Terminal trace {index + 1} must be an object.")
        trace["id"] = str(trace.get("id", ""))
        if not trace["id"] or trace["id"] in trace_ids:
            raise DiagramError(f"Terminal trace {index + 1}: missing or duplicate id.")
        trace_ids.add(trace["id"])
        trace["from"] = str(trace.get("from", ""))
        trace["terminal"] = str(trace.get("terminal", ""))
        if trace["from"] not in node_map or trace["terminal"] not in node_map:
            raise DiagramError(f"Terminal trace {trace['id']}: from and terminal must name existing nodes.")
        if trace["from"] == trace["terminal"]:
            raise DiagramError(f"Terminal trace {trace['id']}: from and terminal must differ.")
        first_edge = trace.get("first_edge")
        if first_edge is not None:
            if first_edge not in edge_map:
                raise DiagramError(f"Terminal trace {trace['id']}: unknown first_edge {first_edge!r}.")
            if edge_map[first_edge]["source"] != trace["from"]:
                raise DiagramError(f"Terminal trace {trace['id']}: first_edge must leave the declared source.")
        last_edge = trace.get("last_edge")
        if last_edge is not None:
            if last_edge not in edge_map:
                raise DiagramError(f"Terminal trace {trace['id']}: unknown last_edge {last_edge!r}.")
            if edge_map[last_edge]["target"] != trace["terminal"]:
                raise DiagramError(f"Terminal trace {trace['id']}: last_edge must point to the declared terminal.")
        if "flow_kind" in trace and trace["flow_kind"] not in job["style"]["flows"]:
            raise DiagramError(f"Terminal trace {trace['id']}: unknown flow_kind {trace['flow_kind']!r}.")
        trace["require_unique_last_edge"] = bool(trace.get("require_unique_last_edge", True))
        trace["source_ref"] = source_ref(trace.get("source_ref"), f"Terminal trace {trace['id']}")
    job["uncertainty"] = list(job.get("uncertainty", []))
    job["change_records"] = list(job.get("change_records", []))
    validate_semantics(job)
    return job


def auto_layout(job: dict) -> None:
    nodes = job["nodes"]
    edges = job.get("edges", [])
    node_map = {n["id"]: n for n in nodes}
    outgoing = defaultdict(list)
    indegree = {n["id"]: 0 for n in nodes}
    for edge in edges:
        if edge.get("kind") == "recycle":
            continue
        outgoing[edge["source"]].append(edge["target"])
        indegree[edge["target"]] += 1
    queue = sorted([n for n, degree in indegree.items() if degree == 0])
    ranks = {n: 0 for n in queue}
    visited = 0
    while queue:
        current = queue.pop(0)
        visited += 1
        for target in outgoing[current]:
            ranks[target] = max(ranks.get(target, 0), ranks[current] + 1)
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    if visited != len(nodes):
        raise DiagramError("Automatic layout requires an acyclic main graph; mark return edges as recycle.")
    layout = job.get("layout", {})
    direction = layout.get("direction", "LR")
    gap = fnum(layout.get("rank_gap", 100))
    lane_gap = fnum(layout.get("lane_gap", 50))
    margin = job["canvas"]["margin"] + 50
    grouped = defaultdict(list)
    for node in nodes:
        rank = int(node.get("rank", ranks[node["id"]]))
        grouped[rank].append(node)
    cursor = margin
    for rank in sorted(grouped):
        lane = grouped[rank]
        if direction == "LR":
            rank_size = max(n["w"] for n in lane)
            total = sum(n["h"] for n in lane) + lane_gap * (len(lane) - 1)
            y = max(margin, (job["canvas"]["height"] - total) / 2)
            for node in lane:
                node["x"] = cursor
                node["y"] = y
                y += node["h"] + lane_gap
            cursor += rank_size + gap
        elif direction == "TB":
            rank_size = max(n["h"] for n in lane)
            total = sum(n["w"] for n in lane) + lane_gap * (len(lane) - 1)
            x = max(margin, (job["canvas"]["width"] - total) / 2)
            for node in lane:
                node["x"] = x
                node["y"] = cursor
                x += node["w"] + lane_gap
            cursor += rank_size + gap
        else:
            raise DiagramError("layout.direction must be LR or TB.")


def validate_semantics(job: dict) -> list[dict]:
    issues = []
    nodes = {n["id"]: n for n in job["nodes"]}
    incoming = defaultdict(list)
    outgoing = defaultdict(list)
    for edge in job["edges"]:
        incoming[edge["target"]].append(edge)
        outgoing[edge["source"]].append(edge)
        for endpoint, port_name in (("source", "source_port"), ("target", "target_port")):
            if edge.get(port_name):
                ports = nodes[edge[endpoint]].get("ports", {})
                if edge[port_name] not in ports:
                    raise DiagramError(f"Edge {edge['id']}: unknown {port_name} {edge[port_name]!r}.")
        if edge.get("sequence", True) and edge["kind"] != "recycle" and not edge.get("allow_step_decrease"):
            a, b = nodes[edge["source"]].get("step"), nodes[edge["target"]].get("step")
            try:
                ordered = float(b) > float(a)
            except (TypeError, ValueError):
                ordered = True
            if not ordered:
                raise DiagramError(f"Edge {edge['id']} contradicts numeric step order {a} -> {b}; use recycle or document an exception.")
    for node in job["nodes"]:
        count_in, count_out = len(incoming[node["id"]]), len(outgoing[node["id"]])
        if node["kind"] == "split" and not (count_in >= 1 and count_out >= 2):
            raise DiagramError(f"Split {node['id']} needs at least one incoming and two outgoing edges.")
        if node["kind"] == "join" and not (count_in >= 2 and count_out >= 1):
            raise DiagramError(f"Join {node['id']} needs at least two incoming and one outgoing edge.")
        if node["kind"] == "decision" and count_out < 2:
            raise DiagramError(f"Decision {node['id']} needs at least two outgoing edges.")
        if not count_in and not count_out and len(nodes) > 1:
            issues.append({"severity": "warning", "code": "isolated_node", "node": node["id"]})
    adjacency = defaultdict(list)
    for edge in job["edges"]:
        if edge.get("sequence", True) and edge["direction"] != "none" and edge["kind"] != "recycle":
            adjacency[edge["source"]].append(edge["target"])
    for sequence in job.get("sequences", []):
        ordered = sequence.get("nodes", [])
        if len(ordered) < 2:
            continue
        source_ref(sequence.get("source_ref"), f"Sequence {sequence.get('id', 'unnamed')}")
        for a, b in zip(ordered, ordered[1:]):
            if a not in nodes or b not in nodes:
                raise DiagramError("A sequence names an unknown node.")
            stack, seen = [a], set()
            reachable = False
            while stack and not reachable:
                current = stack.pop()
                if current in seen:
                    continue
                seen.add(current)
                for nxt in adjacency[current]:
                    if nxt == b:
                        reachable = True
                        break
                    stack.append(nxt)
            if not reachable:
                raise DiagramError(f"Sequence {sequence.get('id')} has no directed path from {a} to {b}.")
    width, height = job["canvas"]["width"], job["canvas"]["height"]
    for node in job["nodes"]:
        if node["x"] < 0 or node["y"] < 0 or node["x"] + node["w"] > width or node["y"] + node["h"] > height:
            raise DiagramError(f"Node {node['id']} extends beyond the canvas.")
    for i, a in enumerate(job["nodes"]):
        for b in job["nodes"][i + 1:]:
            overlap_w = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
            overlap_h = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
            if overlap_w > 1 and overlap_h > 1:
                issues.append({"severity": "warning", "code": "node_overlap", "nodes": [a["id"], b["id"]]})
    job["semantic_issues"] = issues
    return issues


def node_center(node: dict) -> tuple[float, float]:
    return node["x"] + node["w"] / 2, node["y"] + node["h"] / 2


def port_position(node: dict, side: str, offset: float = 0.5) -> tuple[float, float]:
    if side == "N":
        return node["x"] + node["w"] * offset, node["y"]
    if side == "S":
        return node["x"] + node["w"] * offset, node["y"] + node["h"]
    if side == "E":
        return node["x"] + node["w"], node["y"] + node["h"] * offset
    if side == "W":
        return node["x"], node["y"] + node["h"] * offset
    raise DiagramError(f"Unknown port side {side}.")


def resolve_ports(edge: dict, nodes: dict) -> tuple[tuple[float, float], tuple[float, float], str, str, float, float]:
    source, target = nodes[edge["source"]], nodes[edge["target"]]
    sx, sy = node_center(source)
    tx, ty = node_center(target)
    dx, dy = tx - sx, ty - sy
    if abs(dx) >= abs(dy):
        source_side, target_side = ("E", "W") if dx >= 0 else ("W", "E")
    else:
        source_side, target_side = ("S", "N") if dy >= 0 else ("N", "S")
    source_offset = target_offset = 0.5
    if edge.get("source_port"):
        port = source["ports"][edge["source_port"]]
        source_side, source_offset = port["side"], port["offset"]
    if edge.get("target_port"):
        port = target["ports"][edge["target_port"]]
        target_side, target_offset = port["side"], port["offset"]
    return (
        port_position(source, source_side, source_offset),
        port_position(target, target_side, target_offset),
        source_side,
        target_side,
        source_offset,
        target_offset,
    )


def side_vector(side: str) -> tuple[float, float]:
    return {"N": (0, -1), "S": (0, 1), "E": (1, 0), "W": (-1, 0)}[side]


def simplify_points(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    result = []
    for point in points:
        point = (float(point[0]), float(point[1]))
        if result and math.dist(result[-1], point) < 0.001:
            continue
        if len(result) >= 2:
            a, b = result[-2], result[-1]
            cross = (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0])
            if abs(cross) < 0.001 and (b[0] - a[0]) * (point[0] - b[0]) + (b[1] - a[1]) * (point[1] - b[1]) >= -0.001:
                result.pop()
        result.append(point)
    return result


def edge_geometry(edge: dict, nodes: dict, stub: float = 26) -> dict:
    start, end, source_side, target_side, source_offset, target_offset = resolve_ports(edge, nodes)
    if edge["route"] == "waypoints":
        points = [start] + [tuple(p) for p in edge.get("waypoints", [])] + [end]
    elif edge["route"] == "direct":
        points = [start, end]
    else:
        sv, tv = side_vector(source_side), side_vector(target_side)
        s1 = (start[0] + stub * sv[0], start[1] + stub * sv[1])
        t1 = (end[0] + stub * tv[0], end[1] + stub * tv[1])
        facing_horizontal = (source_side == "E" and target_side == "W" and end[0] >= start[0]) or (source_side == "W" and target_side == "E" and end[0] <= start[0])
        facing_vertical = (source_side == "S" and target_side == "N" and end[1] >= start[1]) or (source_side == "N" and target_side == "S" and end[1] <= start[1])
        if facing_horizontal:
            middle = (start[0] + end[0]) / 2
            points = [start, (middle, start[1]), (middle, end[1]), end]
        elif facing_vertical:
            middle = (start[1] + end[1]) / 2
            points = [start, (start[0], middle), (end[0], middle), end]
        elif source_side in {"E", "W"} and target_side in {"E", "W"}:
            middle = (s1[0] + t1[0]) / 2
            points = [start, s1, (middle, s1[1]), (middle, t1[1]), t1, end]
        elif source_side in {"N", "S"} and target_side in {"N", "S"}:
            middle = (s1[1] + t1[1]) / 2
            points = [start, s1, (s1[0], middle), (t1[0], middle), t1, end]
        elif source_side in {"E", "W"}:
            points = [start, s1, (t1[0], s1[1]), t1, end]
        else:
            points = [start, s1, (s1[0], t1[1]), t1, end]
    return {
        "points": simplify_points(points),
        "source_side": source_side,
        "target_side": target_side,
        "source_offset": source_offset,
        "target_offset": target_offset,
    }


def path_d(points: list[tuple[float, float]]) -> str:
    if len(points) < 2:
        raise DiagramError("A connector needs at least two distinct points.")
    return "M " + " L ".join(f"{fmt(x)} {fmt(y)}" for x, y in points)


def parse_path(value: str) -> list[tuple[float, float]]:
    # This generator writes exactly one absolute M and explicit absolute line segments.
    tokens = value.replace(",", " ").split()
    if (len(tokens)<6 or len(tokens)%3 or tokens[0]!="M" or
            any(t!="L" for t in tokens[3::3])):
        raise DiagramError("Expected one continuous absolute M / L polyline.")
    if any(not re.fullmatch(r"[+-]?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)(?:[eE][+-]?[0-9]+)?",t)
           for i,t in enumerate(tokens) if i%3):
        raise DiagramError("Invalid SVG number.")
    return [(fnum(tokens[i]),fnum(tokens[i+1])) for i in range(1,len(tokens),3)]


def point_along_details(points: list[tuple[float, float]], t: float, offset: float) -> tuple[float, float, float, float]:
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    total = sum(lengths)
    if total <= 0:
        raise DiagramError(f"Zero-length connector: {points}")
    distance = t * total
    for index, length in enumerate(lengths):
        if distance <= length or index == len(lengths) - 1:
            a, b = points[index], points[index + 1]
            ratio = min(1.0, distance / length) if length else 0
            x, y = a[0] + (b[0] - a[0]) * ratio, a[1] + (b[1] - a[1]) * ratio
            if length:
                tx, ty = (b[0] - a[0]) / length, (b[1] - a[1]) / length
                nx, ny = -ty, tx
                x += nx * offset
                y += ny * offset
                return x, y, tx, ty
            return x, y, 1.0, 0.0
        distance -= length
    return points[-1][0], points[-1][1], 1.0, 0.0


def point_along(points: list[tuple[float, float]], t: float, offset: float) -> tuple[float, float]:
    x, y, _, _ = point_along_details(points, t, offset)
    return x, y


def edge_label_position(edge: dict, points: list[tuple[float, float]], nodes: dict,
                        style: dict, canvas: dict) -> tuple[float, float]:
    font_size = fnum(edge.get("label_font_size", style["small_font_size"]))
    lines = normalize_text_lines(str(edge.get("label", "")), 220, font_size)
    box_w = max(22, max(text_width(line, font_size) for line in lines) + 6)
    box_h = len(lines) * font_size * 1.25 + 6
    base_x, base_y, tx, ty = point_along_details(points, edge["label_t"], edge["label_offset"])
    nx, ny = -ty, tx
    candidates = []
    for shift in (0, 40, -40, 80, -80, 120, -120, 160, -160):
        for factor in (1, -1, 2, -2):
            delta = edge["label_offset"] * (factor - 1)
            x, y = base_x + tx * shift + nx * delta, base_y + ty * shift + ny * delta
            box = {"x": x - box_w / 2, "y": y - box_h / 2, "w": box_w, "h": box_h}
            overlap = 0.0
            for node in nodes.values():
                overlap_w = max(0, min(box["x"] + box_w, node["x"] + node["w"]) - max(box["x"], node["x"]))
                overlap_h = max(0, min(box["y"] + box_h, node["y"] + node["h"]) - max(box["y"], node["y"]))
                overlap += overlap_w * overlap_h
            outside = max(0, -box["x"]) + max(0, -box["y"]) + max(0, box["x"] + box_w - canvas["width"]) + max(0, box["y"] + box_h - canvas["height"])
            score = overlap * 10000 + outside * 10000 + abs(shift) * 2 + abs(delta) * 0.2
            candidates.append((score, x, y))
    _, x, y = min(candidates, key=lambda item: item[0])
    return x, y


def segment_hits_node(a: tuple[float, float], b: tuple[float, float], node: dict, padding: float = 2) -> bool:
    left, right = node["x"] + padding, node["x"] + node["w"] - padding
    top, bottom = node["y"] + padding, node["y"] + node["h"] - padding
    if left >= right or top >= bottom:
        return False
    dx, dy = b[0] - a[0], b[1] - a[1]
    lower, upper = 0.0, 1.0
    for p, q in ((-dx, a[0] - left), (dx, right - a[0]), (-dy, a[1] - top), (dy, bottom - a[1])):
        if abs(p) < 1e-12:
            if q < 0:
                return False
            continue
        ratio = q / p
        if p < 0:
            lower = max(lower, ratio)
        else:
            upper = min(upper, ratio)
        if lower > upper:
            return False
    return upper >= 0 and lower <= 1


def add_text(parent: ET.Element, text: str, x: float, y: float, max_width: float, font_size: float,
             style: dict, element_id: str | None = None, anchor: str = "middle", color: str | None = None) -> ET.Element:
    lines = normalize_text_lines(text, max_width, font_size)
    attributes = {
        "x": fmt(x), "y": fmt(y), "text-anchor": anchor,
        "font-family": style["font_family"], "font-size": fmt(font_size),
        "font-weight": "500", "fill": color or style["text"],
    }
    if element_id:
        attributes["id"] = element_id
    element = ET.SubElement(parent, svg_tag("text"), attributes)
    line_height = font_size * 1.25
    start_y = y - (len(lines) - 1) * line_height / 2
    for index, line in enumerate(lines):
        tspan = ET.SubElement(element, svg_tag("tspan"), {"x": fmt(x), "y": fmt(start_y + index * line_height)})
        tspan.text = line
    return element


def node_label_layout(node: dict, style: dict, font_size: float | None = None) -> dict:
    """Return the canonical label frame used both at build time and after edits."""
    shape = node["shape"]
    if shape in {"junction", "beamsplitter"}:
        return {
            "x": node["w"] + 8,
            "y": node["h"] / 2 if shape == "junction" else node["h"] + 14,
            "max_width": 150.0,
            "font_size": fnum(font_size or style["small_font_size"]),
            "anchor": "start",
            "available_height": None,
        }
    return {
        "x": node["w"] / 2,
        "y": node["h"] / 2,
        "max_width": max(12.0, node["w"] - 18),
        "font_size": fnum(font_size or node.get("font_size", style["font_size"])),
        "anchor": "middle",
        "available_height": max(12.0, node["h"] - 14),
    }


def rewrite_text_element(element: ET.Element, text: str, x: float, y: float, max_width: float,
                         font_size: float, anchor: str = "middle") -> list[str]:
    """Replace text with wrapped tspans instead of one unbounded SVG line."""
    lines = normalize_text_lines(text, max_width, font_size)
    element.set("x", fmt(x))
    element.set("y", fmt(y))
    element.set("text-anchor", anchor)
    element.set("font-size", fmt(font_size))
    for child in list(element):
        element.remove(child)
    element.text = None
    line_height = font_size * 1.25
    start_y = y - (len(lines) - 1) * line_height / 2
    for index, line in enumerate(lines):
        tspan = ET.SubElement(element, svg_tag("tspan"), {"x": fmt(x), "y": fmt(start_y + index * line_height)})
        tspan.text = line
    return lines


def reflow_canonical_labels(root: ET.Element, job: dict) -> None:
    """Recompute wrapped labels, label boxes and collision-avoiding positions after edits."""
    style = job["style"]
    nodes = {node["id"]: node for node in job["nodes"]}
    for node in job["nodes"]:
        label = find_by_id(root, f"node-{safe_id(node['id'])}-label")
        font_size = fnum(label.attrib.get("font-size", node.get("font_size", style["font_size"])))
        frame = node_label_layout(node, style, font_size)
        rewrite_text_element(label, node["label"], frame["x"], frame["y"], frame["max_width"],
                             frame["font_size"], frame["anchor"])
    for edge in job["edges"]:
        if not edge.get("label"):
            continue
        eid = safe_id(edge["id"])
        label_group = find_by_id(root, f"edge-{eid}-label")
        text_element = find_by_id(root, f"edge-{eid}-label-text")
        font_size = fnum(text_element.attrib.get("font-size", style["small_font_size"]))
        edge["label_font_size"] = font_size
        lines = rewrite_text_element(text_element, str(edge["label"]), 0, 0, 220, font_size, "middle")
        box_w = max(22, max(text_width(line, font_size) for line in lines) + 6)
        box_h = len(lines) * font_size * 1.25 + 6
        rect = next((child for child in label_group if local_name(child) == "rect"), None)
        if rect is None:
            raise DiagramError(f"Edge {edge['id']}: canonical label group lacks its background rect.")
        rect.set("x", fmt(-box_w / 2))
        rect.set("y", fmt(-box_h / 2))
        rect.set("width", fmt(box_w))
        rect.set("height", fmt(box_h))
        line = find_by_id(root, f"edge-{eid}-line")
        points = parse_path(line.attrib["d"])
        x, y = edge_label_position(edge, points, nodes, style, job["canvas"])
        set_transform_xy(label_group, x, y)
    for annotation in job.get("annotations", []):
        aid = safe_id(annotation["id"])
        text_element = find_by_id(root, f"annotation-{aid}-text")
        font_size = fnum(text_element.attrib.get("font-size", style["small_font_size"]))
        rewrite_text_element(text_element, annotation["text"], annotation["w"] / 2, annotation["h"] / 2,
                             annotation["w"] - 16, font_size, "middle")


def nearest_rect_boundary(box: dict, target: tuple[float, float]) -> tuple[float, float]:
    cx, cy = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
    dx, dy = target[0] - cx, target[1] - cy
    if abs(dx) * box["h"] >= abs(dy) * box["w"]:
        return (box["x"] + box["w"] if dx >= 0 else box["x"], cy + dy * min(1.0, (box["w"] / 2) / max(abs(dx), 1e-9)))
    return (cx + dx * min(1.0, (box["h"] / 2) / max(abs(dy), 1e-9)), box["y"] + box["h"] if dy >= 0 else box["y"])


def annotation_geometry(annotation: dict, nodes: dict) -> dict:
    if not annotation.get("anchor_node"):
        return {"points": []}
    node = nodes[annotation["anchor_node"]]
    if annotation.get("anchor_port"):
        port = node["ports"][annotation["anchor_port"]]
        side, offset = port["side"], port["offset"]
    else:
        box_center = (annotation["x"] + annotation["w"] / 2, annotation["y"] + annotation["h"] / 2)
        node_center_value = node_center(node)
        dx, dy = box_center[0] - node_center_value[0], box_center[1] - node_center_value[1]
        side = ("E" if dx >= 0 else "W") if abs(dx) * node["h"] >= abs(dy) * node["w"] else ("S" if dy >= 0 else "N")
        offset = 0.5
    target = port_position(node, side, offset)
    start = nearest_rect_boundary(annotation, target)
    return {"points": [start, target], "target_side": side, "target_offset": offset}


def build_svg(job: dict) -> ET.ElementTree:
    style = job["style"]
    nodes = {node["id"]: node for node in job["nodes"]}
    root = ET.Element(svg_tag("svg"), {
        "width": fmt(job["canvas"]["width"]), "height": fmt(job["canvas"]["height"]),
        "viewBox": f"0 0 {fmt(job['canvas']['width'])} {fmt(job['canvas']['height'])}",
        "data-schema-version": JOB_SCHEMA, "role": "img",
        "aria-label": job.get("title", f"Scientific diagram {job['case_id']}"),
    })
    title = ET.SubElement(root, svg_tag("title"), {"id": "diagram-title"})
    title.text = job.get("title", job["case_id"])
    desc = ET.SubElement(root, svg_tag("desc"), {"id": "diagram-description"})
    desc.text = "Editable source-bound apparatus and technical-route diagram; stable IDs, live text, explicit ports and directed connectors."
    metadata = ET.SubElement(root, svg_tag("metadata"), {"id": "diagram-job"})
    metadata.text = json.dumps(job, ensure_ascii=False, separators=(",", ":"))
    defs = ET.SubElement(root, svg_tag("defs"), {"id": "diagram-defs"})
    for kind, flow in style["flows"].items():
        marker = ET.SubElement(defs, svg_tag("marker"), {
            "id": f"arrow-{safe_id(kind)}", "viewBox": "0 0 10 10", "refX": "9", "refY": "5",
            "markerWidth": "9", "markerHeight": "9", "markerUnits": "userSpaceOnUse", "orient": "auto-start-reverse",
        })
        ET.SubElement(marker, svg_tag("path"), {"d": "M 0 0 L 10 5 L 0 10 z", "fill": flow["color"]})
    ET.SubElement(root, svg_tag("rect"), {
        "id": "canvas-background", "x": "0", "y": "0", "width": fmt(job["canvas"]["width"]),
        "height": fmt(job["canvas"]["height"]), "fill": job["canvas"].get("background", style["background"]),
    })
    if job.get("title"):
        add_text(root, job["title"], job["canvas"]["margin"], 34, job["canvas"]["width"] - 2 * job["canvas"]["margin"],
                 style["title_font_size"], style, "heading", "start")
    group_layer = ET.SubElement(root, svg_tag("g"), {"id": "layer-groups"})
    for group in job.get("groups", []):
        gid = safe_id(group["id"])
        container = ET.SubElement(group_layer, svg_tag("g"), {"id": f"group-{gid}", "data-group-key": group["id"]})
        ET.SubElement(container, svg_tag("rect"), {
            "x": fmt(group["x"]), "y": fmt(group["y"]), "width": fmt(group["w"]), "height": fmt(group["h"]),
            "rx": "12", "fill": group.get("fill", style["stage_fill"]), "stroke": "#C8D0D8", "stroke-dasharray": "5 4",
        })
        add_text(container, group["label"], group["x"] + 12, group["y"] + 22, group["w"] - 24,
                 style["small_font_size"], style, f"group-{gid}-label", "start", style["muted_text"])
    edge_layer = ET.SubElement(root, svg_tag("g"), {"id": "layer-edges"})
    for edge in job["edges"]:
        eid = safe_id(edge["id"])
        geometry = edge_geometry(edge, nodes, style["stub"])
        flow = style["flows"][edge["kind"]]
        label_x, label_y = edge_label_position(edge, geometry["points"], nodes, style, job["canvas"])
        container = ET.SubElement(edge_layer, svg_tag("g"), {"id": f"edge-{eid}", "data-edge-key": edge["id"]})
        attributes = {
            "id": f"edge-{eid}-line", "d": path_d(geometry["points"]), "fill": "none",
            "stroke": flow["color"], "stroke-width": fmt(style["edge_width"]),
            "stroke-linecap": "round", "stroke-linejoin": "round",
            "data-source": edge["source"], "data-target": edge["target"],
            "data-source-port": edge.get("source_port", ""), "data-target-port": edge.get("target_port", ""),
            "data-source-side": geometry["source_side"], "data-target-side": geometry["target_side"],
            "data-route": edge["route"], "data-kind": edge["kind"], "data-direction": edge["direction"],
        }
        if flow.get("dash"):
            attributes["stroke-dasharray"] = flow["dash"]
        if edge["direction"] in {"forward", "both"} and flow.get("arrow", True):
            attributes["marker-end"] = f"url(#arrow-{safe_id(edge['kind'])})"
        if edge["direction"] == "both" and flow.get("arrow", True):
            attributes["marker-start"] = f"url(#arrow-{safe_id(edge['kind'])})"
        ET.SubElement(container, svg_tag("path"), attributes)
        if edge.get("label"):
            lines = normalize_text_lines(str(edge["label"]), 220, style["small_font_size"])
            box_w = max(22, max(text_width(line, style["small_font_size"]) for line in lines) + 6)
            box_h = len(lines) * style["small_font_size"] * 1.25 + 6
            label_group = ET.SubElement(container, svg_tag("g"), {
                "id": f"edge-{eid}-label", "data-edge-label-for": edge["id"],
                "data-label-t": fmt(edge["label_t"]), "data-label-offset": fmt(edge["label_offset"]),
                "transform": f"translate({fmt(label_x)} {fmt(label_y)})",
            })
            ET.SubElement(label_group, svg_tag("rect"), {
                "x": fmt(-box_w / 2), "y": fmt(-box_h / 2), "width": fmt(box_w), "height": fmt(box_h),
                "rx": "4", "fill": style["background"], "fill-opacity": "0.94",
            })
            add_text(label_group, str(edge["label"]), 0, 0, 220, style["small_font_size"], style,
                     f"edge-{eid}-label-text", color=flow["color"])
    node_layer = ET.SubElement(root, svg_tag("g"), {"id": "layer-nodes"})
    for node in job["nodes"]:
        nid = safe_id(node["id"])
        container = ET.SubElement(node_layer, svg_tag("g"), {
            "id": f"node-{nid}", "data-node-key": node["id"], "data-x": fmt(node["x"]), "data-y": fmt(node["y"]),
            "data-w": fmt(node["w"]), "data-h": fmt(node["h"]), "data-shape": node["shape"],
            "transform": f"translate({fmt(node['x'])} {fmt(node['y'])})",
        })
        common = {"id": f"node-{nid}-shape", "fill": node.get("fill", style["node_fill"]),
                  "stroke": node.get("stroke", style["node_stroke"]), "stroke-width": fmt(style["stroke_width"])}
        shape = node["shape"]
        if shape in {"rect", "rounded", "terminator"}:
            radius = node["h"] / 2 if shape == "terminator" else (10 if shape == "rounded" else 0)
            ET.SubElement(container, svg_tag("rect"), {**common, "x": "0", "y": "0", "width": fmt(node["w"]),
                          "height": fmt(node["h"]), "rx": fmt(radius)})
        elif shape == "diamond":
            ET.SubElement(container, svg_tag("polygon"), {**common, "points": f"{fmt(node['w']/2)} 0 {fmt(node['w'])} {fmt(node['h']/2)} {fmt(node['w']/2)} {fmt(node['h'])} 0 {fmt(node['h']/2)}"})
        elif shape == "ellipse":
            ET.SubElement(container, svg_tag("ellipse"), {**common, "cx": fmt(node["w"] / 2), "cy": fmt(node["h"] / 2),
                          "rx": fmt(node["w"] / 2), "ry": fmt(node["h"] / 2)})
        elif shape == "cylinder":
            ry = min(12, node["h"] * 0.16)
            ET.SubElement(container, svg_tag("path"), {**common, "d": f"M 0 {fmt(ry)} C 0 {fmt(-ry*0.3)} {fmt(node['w'])} {fmt(-ry*0.3)} {fmt(node['w'])} {fmt(ry)} L {fmt(node['w'])} {fmt(node['h']-ry)} C {fmt(node['w'])} {fmt(node['h']+ry*0.3)} 0 {fmt(node['h']+ry*0.3)} 0 {fmt(node['h']-ry)} Z"})
            ET.SubElement(container, svg_tag("ellipse"), {"cx": fmt(node["w"]/2), "cy": fmt(ry), "rx": fmt(node["w"]/2), "ry": fmt(ry), "fill": "none", "stroke": common["stroke"], "stroke-width": common["stroke-width"]})
        elif shape == "junction":
            ET.SubElement(container, svg_tag("circle"), {**common, "cx": fmt(node["w"] / 2), "cy": fmt(node["h"] / 2),
                          "r": fmt(min(node["w"], node["h"]) / 2), "fill": node.get("fill", style["node_stroke"])})
        elif shape == "beamsplitter":
            ET.SubElement(container, svg_tag("rect"), {**common, "x": "0", "y": "0", "width": fmt(node["w"]),
                          "height": fmt(node["h"]), "rx": "3"})
            ET.SubElement(container, svg_tag("line"), {
                "id": f"node-{nid}-split-plane", "x1": "0", "y1": fmt(node["h"]),
                "x2": fmt(node["w"]), "y2": "0", "stroke": common["stroke"],
                "stroke-width": fmt(style["stroke_width"]), "fill": "none",
            })
        if shape in {"junction", "beamsplitter"}:
            label_x, label_y = (node["w"] + 8, node["h"] / 2) if shape == "junction" else (node["w"] + 8, node["h"] + 14)
            add_text(container, node["label"], label_x, label_y, 150,
                     style["small_font_size"], style, f"node-{nid}-label", "start")
        else:
            add_text(container, node["label"], node["w"] / 2, node["h"] / 2, max(12, node["w"] - 18),
                     node.get("font_size", style["font_size"]), style, f"node-{nid}-label")
        if node.get("sublabel"):
            add_text(container, node["sublabel"], node["w"] / 2, node["h"] - 12, node["w"] - 14,
                     style["small_font_size"], style, f"node-{nid}-sublabel", color=style["muted_text"])
        if node.get("step") is not None:
            badge = ET.SubElement(container, svg_tag("g"), {"id": f"node-{nid}-step", "data-step-for": node["id"]})
            badge_x = badge_y = -9 if shape in {"junction", "beamsplitter"} else 2
            badge_r = 9 if shape in {"junction", "beamsplitter"} else 14
            badge_font = 9 if shape in {"junction", "beamsplitter"} else 12
            ET.SubElement(badge, svg_tag("circle"), {"cx": fmt(badge_x), "cy": fmt(badge_y), "r": fmt(badge_r), "fill": style["node_stroke"]})
            add_text(badge, str(node["step"]), badge_x, badge_y, badge_r * 1.7, badge_font, style, f"node-{nid}-step-text", color="#FFFFFF")
        for name, port in node.get("ports", {}).items():
            px, py = port_position({"x": 0, "y": 0, "w": node["w"], "h": node["h"]}, port["side"], port["offset"])
            ET.SubElement(container, svg_tag("circle"), {
                "id": f"node-{nid}-port-{safe_id(name)}", "data-port-name": name,
                "cx": fmt(px), "cy": fmt(py), "r": fmt(style["port_radius"]),
                "fill": style["background"], "stroke": style["node_stroke"], "stroke-width": "1.4",
            })
            if port.get("label"):
                inside = bool(port.get("label_inside", False))
                if port["side"] == "E":
                    anchor = "end" if inside else "start"
                    lx = px + (-7 if inside else 7)
                elif port["side"] == "W":
                    anchor = "start" if inside else "end"
                    lx = px + (7 if inside else -7)
                else:
                    anchor, lx = "middle", px
                ly = py + (17 if port["side"] == "N" else -8 if port["side"] == "S" else -7)
                add_text(container, port["label"], lx, ly, port.get("label_width", 110), 10, style,
                         f"node-{nid}-port-{safe_id(name)}-label", anchor, style["muted_text"])
    annotation_layer = ET.SubElement(root, svg_tag("g"), {"id": "layer-annotations"})
    for annotation in job.get("annotations", []):
        aid = safe_id(annotation["id"])
        geometry = annotation_geometry(annotation, nodes)
        if geometry["points"]:
            ET.SubElement(annotation_layer, svg_tag("path"), {
                "id": f"annotation-{aid}-leader", "data-leader-for": annotation["id"],
                "d": path_d(geometry["points"]), "fill": "none", "stroke": style["muted_text"],
                "stroke-width": "1.5", "marker-end": "url(#arrow-dependency)",
            })
        container = ET.SubElement(annotation_layer, svg_tag("g"), {
            "id": f"annotation-{aid}", "data-annotation-key": annotation["id"],
            "data-x": fmt(annotation["x"]), "data-y": fmt(annotation["y"]),
            "data-anchor-node": annotation.get("anchor_node", ""), "data-follow-node": str(annotation["follow_node"]).lower(),
            "transform": f"translate({fmt(annotation['x'])} {fmt(annotation['y'])})",
        })
        ET.SubElement(container, svg_tag("rect"), {"x": "0", "y": "0", "width": fmt(annotation["w"]), "height": fmt(annotation["h"]),
                      "rx": "7", "fill": annotation.get("fill", "#FFF8E1"), "stroke": "#C49A20"})
        add_text(container, annotation["text"], annotation["w"] / 2, annotation["h"] / 2,
                 annotation["w"] - 16, style["small_font_size"], style, f"annotation-{aid}-text")
    legend = job.get("legend")
    if legend:
        x, y = fnum(legend.get("x", job["canvas"]["width"] - 245)), fnum(legend.get("y", 58))
        items = legend.get("items", [])
        width, height = fnum(legend.get("w", 210)), 44 + 30 * len(items)
        container = ET.SubElement(root, svg_tag("g"), {"id": "diagram-legend", "transform": f"translate({fmt(x)} {fmt(y)})"})
        ET.SubElement(container, svg_tag("rect"), {"x": "0", "y": "0", "width": fmt(width), "height": fmt(height), "rx": "8", "fill": "#FFFFFF", "stroke": "#B8C2CC"})
        add_text(container, legend.get("title", "Legend"), 14, 20, width - 28, style["small_font_size"], style, "legend-title", "start")
        for index, item in enumerate(items):
            kind = item["kind"]
            if kind not in style["flows"]:
                raise DiagramError(f"Legend names unknown flow kind {kind}.")
            flow, iy = style["flows"][kind], 46 + index * 30
            attrs = {"x1": "14", "y1": fmt(iy), "x2": "62", "y2": fmt(iy), "stroke": flow["color"], "stroke-width": fmt(style["edge_width"])}
            if flow.get("dash"):
                attrs["stroke-dasharray"] = flow["dash"]
            if flow.get("arrow", True):
                attrs["marker-end"] = f"url(#arrow-{safe_id(kind)})"
            ET.SubElement(container, svg_tag("line"), attrs)
            add_text(container, item["label"], 76, iy, width - 86, style["small_font_size"], style, f"legend-item-{index}", "start")
    if job.get("caption"):
        add_text(root, job["caption"], job["canvas"]["margin"], job["canvas"]["height"] - 18,
                 job["canvas"]["width"] - 2 * job["canvas"]["margin"], style["small_font_size"], style,
                 "diagram-caption", "start", style["muted_text"])
    for key, props in job.get("style_edits", {}).items():
        if set(props) - SAFE_STYLE_PROPERTIES:
            raise DiagramError("Invalid replay style keys.")
        find_by_id(root, key).attrib.update(props)
    return ET.ElementTree(root)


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
    for candidate in ("/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
        if Path(candidate).is_file():
            return candidate
    for base in (Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH","/ms-playwright")), Path.home()/".cache/ms-playwright"):
        for pattern in ("chromium-*/chrome-linux*/chrome","chromium_headless_shell-*/chrome-*/headless_shell","chromium_headless_shell-*/chrome-*/chrome-headless-shell"):
            for candidate in base.glob(pattern):
                if candidate.is_file():
                    return str(candidate)
    return None


def browser_version(browser: str) -> str:
    if platform.system()=="Windows":
        return "not queried on Windows"
    try:
        completed = subprocess.run([browser, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        return (completed.stdout or completed.stderr).strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def export_browser(svg_path: Path, png_path: Path, pdf_path: Path, base_w: int, base_h: int,
                   target_w: int, target_h: int, browser: str) -> str:
    with tempfile.TemporaryDirectory(prefix="sourcebound-diagram-browser-") as temporary:
        temp = Path(temporary)
        profile = temp / "profile"
        profile.mkdir()
        svg_uri = svg_path.resolve().as_uri()
        png_html = temp / "png.html"
        pdf_html = temp / "pdf.html"
        png_html.write_text(
            "<!doctype html><html><head><meta charset='utf-8'><style>"
            f"html,body{{margin:0;padding:0;width:{target_w}px;height:{target_h}px;overflow:hidden;background:white}}"
            f"img{{display:block;width:{target_w}px;height:{target_h}px}}</style></head>"
            f"<body><img src='{svg_uri}' alt='diagram'></body></html>", encoding="utf-8")
        pdf_html.write_text(
            "<!doctype html><html><head><meta charset='utf-8'><style>"
            f"@page{{size:{base_w}px {base_h}px;margin:0}}html,body{{margin:0;padding:0;width:{base_w}px;height:{base_h}px;overflow:hidden;background:white}}"
            f"img{{display:block;width:{base_w}px;height:{base_h}px}}</style></head>"
            f"<body><img src='{svg_uri}' alt='diagram'></body></html>", encoding="utf-8")
        common = [browser, "--headless", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run",
                  "--hide-scrollbars", "--allow-file-access-from-files", f"--user-data-dir={profile}"]
        commands = [
            common + [f"--window-size={target_w},{target_h}", f"--screenshot={png_path}", png_html.resolve().as_uri()],
            common + ["--no-pdf-header-footer", "--print-to-pdf-no-header", f"--print-to-pdf={pdf_path}", pdf_html.resolve().as_uri()],
        ]
        for command in commands:
            completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            if completed.returncode != 0:
                raise DiagramError(f"Browser export failed: {(completed.stderr or completed.stdout).strip()[-1200:]}")
    return f"headless-browser:{Path(browser).name}"


def export_svg(svg_path: Path, png_path: Path, pdf_path: Path, width: float, height: float,
               dpi: int, renderer: str) -> dict:
    target_w, target_h = max(1, round(width * dpi / 96)), max(1, round(height * dpi / 96))
    selected = renderer
    if selected == "auto":
        engines = ["browser","cairosvg"] if find_browser() else ["cairosvg","browser"]
        errors = []
        for engine in engines:
            try:
                result = export_svg(svg_path,png_path,pdf_path,width,height,dpi,engine)
                result["fallback_after"] = errors
                return result
            except Exception as exc:
                errors.append(f"{engine}: {exc}")
        raise DiagramError(" / ".join(errors))
    if selected == "none":
        raise DiagramError("Rendering was disabled; only editable SVG and audit records were produced.")
    if selected == "cairosvg":
        if importlib.util.find_spec("cairosvg") is None:
            raise DiagramError("CairoSVG is not installed; use --renderer browser or an available official renderer.")
        try:
            import cairosvg
        except Exception as exc:
            raise DiagramError(str(exc)) from exc
        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), output_width=target_w, output_height=target_h)
        cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path))
        engine, version = "cairosvg", getattr(cairosvg, "__version__", "unknown")
    elif selected == "browser":
        browser = find_browser()
        if not browser:
            raise DiagramError("No supported Chromium/Chrome/Edge executable was found.")
        engine = export_browser(svg_path, png_path, pdf_path, round(width), round(height), target_w, target_h, browser)
        version = browser_version(browser)
    else:
        raise DiagramError(f"Unsupported renderer {selected}.")
    if not png_path.is_file() or not pdf_path.is_file():
        raise DiagramError("Renderer returned without creating both PNG and PDF.")
    if importlib.util.find_spec("PIL") is not None:
        from PIL import Image
        with Image.open(png_path) as image:
            if image.size != (target_w, target_h):
                raise DiagramError(f"PNG dimensions {image.size} do not match requested {(target_w, target_h)}.")
            image.save(png_path, dpi=(dpi, dpi))
    return {"engine": engine, "version": version, "dpi": dpi, "expected_png_pixels": [target_w, target_h],
            "pdf_page_points_expected": [width * 72 / 96, height * 72 / 96], "color_space": "RGB; no CMYK conversion claimed"}


def png_details(path: Path) -> dict:
    if importlib.util.find_spec("PIL") is None:
        return {"checked": False, "reason": "Pillow is unavailable; PNG pixels were not inspected."}
    from PIL import Image, ImageStat
    with Image.open(path) as image:
        size = list(image.size)
        dpi = image.info.get("dpi")
        thumbnail = image.convert("RGB")
        thumbnail.thumbnail((500, 500))
        stat = ImageStat.Stat(thumbnail)
        raw = thumbnail.tobytes()
        pixels = zip(raw[0::3], raw[1::3], raw[2::3])
        nonwhite = sum(1 for pixel in pixels if min(pixel) < 245) / max(1, thumbnail.width * thumbnail.height)
        return {"checked": True, "pixels": size, "dpi": list(dpi) if dpi else None,
                "pixel_std": max(stat.stddev), "nonwhite_fraction": nonwhite}


def pdf_details(path: Path) -> dict:
    result = {"signature_valid": path.read_bytes()[:8].startswith(b"%PDF-")}
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        completed = subprocess.run([pdfinfo, str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        if completed.returncode == 0:
            for line in completed.stdout.splitlines():
                if line.startswith("Page size:"):
                    result["page_size"] = line.partition(":")[2].strip()
                    match = re.search(r"([0-9.]+)\s+x\s+([0-9.]+)\s+pts", result["page_size"])
                    if match:
                        result["page_points"] = [float(match.group(1)), float(match.group(2))]
                elif line.startswith("Pages:"):
                    result["pages"] = int(line.partition(":")[2].strip())
    pdffonts = shutil.which("pdffonts")
    if pdffonts:
        completed = subprocess.run([pdffonts, str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        result["font_check_executed"] = completed.returncode == 0
        if completed.returncode == 0:
            lines = completed.stdout.splitlines()[2:]
            result["fonts"] = [line.strip() for line in lines if line.strip()]
            font_rows = [re.split(r"\s+", line.strip()) for line in lines if line.strip()]
            result["all_fonts_embedded"] = bool(font_rows) and all(len(row) >= 7 and row[-5] == "yes" for row in font_rows)
    else:
        result["font_check_executed"] = False
        result["font_note"] = "pdffonts unavailable; embedding was not claimed."
    return result


def build_port_contract_checks(job: dict) -> list[dict]:
    """Check declared port flow types and I/O roles independently of SVG geometry."""
    checks = []
    nodes = {node["id"]: node for node in job["nodes"]}
    for edge in job["edges"]:
        endpoints = []
        for endpoint, port_key in (("source", "source_port"), ("target", "target_port")):
            port_name = edge.get(port_key)
            port = nodes[edge[endpoint]].get("ports", {}).get(port_name, {}) if port_name else {}
            if "flow_kinds" in port or "io" in port:
                endpoints.append((endpoint, port_name, port))
        if not endpoints:
            continue
        flow_failures = []
        io_failures = []
        for endpoint, port_name, port in endpoints:
            allowed_kinds = port.get("flow_kinds")
            if allowed_kinds is not None and edge["kind"] not in allowed_kinds:
                flow_failures.append({"endpoint": endpoint, "port": port_name,
                                      "edge_kind": edge["kind"], "allowed": allowed_kinds})
            role = port.get("io")
            if role is None or edge["direction"] == "none":
                continue
            if edge["direction"] == "both":
                io_ok = role == "both"
            elif endpoint == "source":
                io_ok = role in {"out", "both"}
            else:
                io_ok = role in {"in", "both"}
            if not io_ok:
                io_failures.append({"endpoint": endpoint, "port": port_name,
                                    "edge_direction": edge["direction"], "declared_io": role})
        if any("flow_kinds" in port for _, _, port in endpoints):
            checks.append(check(f"port_flow_contract:{edge['id']}", not flow_failures,
                                edge_kind=edge["kind"], failures=flow_failures))
        if any("io" in port for _, _, port in endpoints):
            checks.append(check(f"port_io_contract:{edge['id']}", not io_failures,
                                edge_direction=edge["direction"], failures=io_failures))
    return checks


def directed_adjacency(job: dict, flow_kind: str | None = None) -> dict:
    adjacency = defaultdict(list)
    for edge in job["edges"]:
        if flow_kind is not None and edge["kind"] != flow_kind:
            continue
        if edge.get("direction", "forward") == "none":
            continue
        adjacency[edge["source"]].append((edge["id"], edge["target"], False))
        if edge.get("direction") == "both":
            adjacency[edge["target"]].append((edge["id"], edge["source"], True))
    for values in adjacency.values():
        values.sort(key=lambda item: (item[0], item[1]))
    return adjacency


def enumerate_simple_paths(job: dict, start: str, terminal: str, limit: int = 128,
                           flow_kind: str | None = None) -> tuple[list[dict], bool]:
    adjacency = directed_adjacency(job, flow_kind)
    paths, truncated = [], False

    def visit(current: str, nodes: list[str], edges: list[str]) -> None:
        nonlocal truncated
        if len(paths) >= limit:
            truncated = True
            return
        if current == terminal:
            paths.append({"nodes": list(nodes), "edges": list(edges), "terminal": terminal,
                          "last_edge": edges[-1] if edges else None})
            return
        for edge_id, following, _ in adjacency.get(current, []):
            if following in nodes:
                continue
            visit(following, nodes + [following], edges + [edge_id])

    visit(start, [start], [])
    return paths, truncated


def build_trace_report(job: dict) -> dict:
    """Give a reader auditable source-to-terminal routes, including the final arrow."""
    expectations = []
    checks = []
    for trace in job.get("expected_terminal_traces", []):
        flow_kind = trace.get("flow_kind")
        paths, truncated = enumerate_simple_paths(job, trace["from"], trace["terminal"], flow_kind=flow_kind)
        declared_first = trace.get("first_edge")
        declared_last = trace.get("last_edge")
        scoped = [path for path in paths if declared_first is None or
                  (path["edges"] and path["edges"][0] == declared_first)]
        matching = [path for path in scoped if declared_last is None or path["last_edge"] == declared_last]
        other_entries = [path for path in scoped if path not in matching]
        passed = bool(matching) and not truncated and (not trace["require_unique_last_edge"] or not other_entries)
        reader_paths = []
        for path in matching:
            route = " -> ".join(path["nodes"])
            reader_paths.append(route + f" [first edge: {path['edges'][0]}; final edge: {path['last_edge']}]")
        expectations.append({**trace, "passed": passed, "path_count": len(matching),
                             "other_entry_path_count": len(other_entries),
                             "other_first_edge_path_count": len(paths) - len(scoped),
                             "truncated": truncated, "paths": matching, "reader_paths": reader_paths})
        checks.append(check(f"terminal_trace:{trace['id']}", passed, **{
            "from": trace["from"], "terminal": trace["terminal"], "flow_kind": flow_kind,
            "declared_first_edge": declared_first, "declared_last_edge": declared_last,
            "path_count": len(matching), "other_entry_path_count": len(other_entries),
            "other_first_edge_path_count": len(paths) - len(scoped),
            "truncated": truncated, "reader_paths": reader_paths,
        }))
    return {"schema_version": "sourcebound-terminal-trace-report/v1", "case_id": job["case_id"],
            "expectations": expectations, "checks": checks,
            "meaning": "Each listed path follows directed connectors of the declared flow kind, when supplied, from source to terminal. Optional first/last edges identify the exact channel; an undeclared additional entry within that channel fails the check."}


def proper_segment_crossing(a: tuple, b: tuple, c: tuple, d: tuple) -> tuple[float, float] | None:
    rx, ry = b[0] - a[0], b[1] - a[1]
    sx, sy = d[0] - c[0], d[1] - c[1]
    denominator = rx * sy - ry * sx
    if abs(denominator) < 1e-9:
        return None
    qpx, qpy = c[0] - a[0], c[1] - a[1]
    t = (qpx * sy - qpy * sx) / denominator
    u = (qpx * ry - qpy * rx) / denominator
    epsilon = 1e-6
    if epsilon < t < 1 - epsilon and epsilon < u < 1 - epsilon:
        return (a[0] + t * rx, a[1] + t * ry)
    return None


def connector_crossing_warnings(job: dict) -> list[dict]:
    nodes = {node["id"]: node for node in job["nodes"]}
    geometries = {edge["id"]: edge_geometry(edge, nodes, job["style"]["stub"])["points"] for edge in job["edges"]}
    warnings = []
    edges = job["edges"]
    for index, first in enumerate(edges):
        for second in edges[index + 1:]:
            points1, points2 = geometries[first["id"]], geometries[second["id"]]
            for a, b in zip(points1, points1[1:]):
                for c, d in zip(points2, points2[1:]):
                    crossing = proper_segment_crossing(a, b, c, d)
                    if crossing is None:
                        continue
                    warnings.append({"type": "connector_crossing", "edges": [first["id"], second["id"]],
                                     "point": [round(crossing[0], 3), round(crossing[1], 3)],
                                     "message": "Connectors cross away from a shared endpoint; confirm that this is intended and add a junction/bridge or reroute if a reader could infer a false connection."})
    return warnings


def refresh_geometry_warnings(job: dict) -> None:
    retained = [issue for issue in job.get("semantic_issues", []) if issue.get("type") != "connector_crossing"]
    job["semantic_issues"] = retained + connector_crossing_warnings(job)


def mapping_records(job: dict) -> list[dict]:
    records = []
    for kind, items in (("node", job["nodes"]), ("edge", job["edges"]),
                        ("annotation", job.get("annotations", [])), ("group", job.get("groups", []))):
        for item in items:
            records.append({"kind": kind, "key": item["id"], "element_id": f"{kind}-{safe_id(item['id'])}",
                            "source_ref": item["source_ref"]})
    for sequence in job.get("sequences", []):
        if sequence.get("id"):
            records.append({"kind": "sequence", "key": sequence["id"], "nodes": sequence.get("nodes", []),
                            "source_ref": source_ref(sequence.get("source_ref"), "sequence")})
    for trace in job.get("expected_terminal_traces", []):
        records.append({"kind": "terminal_trace", "key": trace["id"], "from": trace["from"],
                        "terminal": trace["terminal"], "first_edge": trace.get("first_edge"),
                        "last_edge": trace.get("last_edge"), "flow_kind": trace.get("flow_kind"),
                        "source_ref": trace["source_ref"]})
    return records


def make_provenance(job: dict, input_path: Path | None, svg_path: Path, png_path: Path, pdf_path: Path,
                    reproduce_path: Path | None = None, trace_path: Path | None = None) -> dict:
    artifacts = {"svg": svg_path.name, "png": png_path.name, "pdf": pdf_path.name}
    if reproduce_path:
        artifacts["reproduce_job"] = reproduce_path.name
    if trace_path:
        artifacts["trace_report"] = trace_path.name
    return {
        "schema_version": PROVENANCE_SCHEMA,
        "tool": {"name": "diagram_tool.py", "version": TOOL_VERSION},
        "created_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "case_id": job["case_id"],
        "status": "partial",
        "input": {"path": str(input_path) if input_path else None, "sha256": sha256_file(input_path) if input_path else None},
        "source_ledger": job.get("sources", []),
        "source_version": job.get("source_version"),
        "job": job,
        "mappings": mapping_records(job),
        "artifacts": artifacts,
        "file_hashes": {},
        "export": {},
        "semantic_issues": job.get("semantic_issues", []),
        "uncertainty": job.get("uncertainty", []),
        "change_records": job.get("change_records", []),
        "scientific_review": "Required separately: compare every entity, port, direction, sequence, split/join and annotation with the cited original material and inspect the actual previews.",
    }


def transform_xy(element: ET.Element) -> tuple[float, float]:
    match = re.fullmatch(r"translate\(\s*([-+0-9.eE]+)[ ,]+([-+0-9.eE]+)\s*\)", element.attrib.get("transform", ""))
    if not match:
        raise DiagramError(f"Element {element.attrib.get('id')} lacks a canonical translate(x y) transform.")
    return float(match.group(1)), float(match.group(2))


def set_transform_xy(element: ET.Element, x: float, y: float) -> None:
    element.set("transform", f"translate({fmt(x)} {fmt(y)})")
    element.set("data-x", fmt(x))
    element.set("data-y", fmt(y))


def find_by_id(root: ET.Element, element_id: str) -> ET.Element:
    matches = [element for element in root.iter() if element.attrib.get("id") == element_id]
    if len(matches) != 1:
        raise DiagramError(f"Expected exactly one SVG element with id {element_id!r}; found {len(matches)}.")
    return matches[0]


def check(name: str, passed: bool, **details) -> dict:
    return {"name": name, "passed": bool(passed), **details}


def audit_svg(root: ET.Element, job: dict) -> list[dict]:
    checks = []
    ids = [e.get("id") for e in root.iter() if e.get("id")]
    checks.append(check("unique_ids",len(ids)==len(set(ids))))
    # Generated SVG only. Group overrides change all descendants in rendered space.
    forbidden={"display","visibility","opacity","clip-path","mask","filter","style","stroke-opacity"}
    def clean(e):
        return not forbidden.intersection(e.attrib) and "transform" not in e.attrib
    checks.append(check("unmasked_canvas",clean(root) and
                        all(local_name(e) not in ("style","use","image","foreignObject","script") for e in root.iter())
                        and all(not forbidden.intersection(e.attrib) and ("transform" not in e.attrib or e.get("id")=="diagram-legend") for e in root if local_name(e) in ("g","defs"))))
    # Catch added occluders or replaced node outlines while retaining explicit style edits.
    expected_svg=build_svg(job).getroot()
    def structure(x):
        return [(e.tag,e.get("id"),len(e)) for e in x.iter() if local_name(e)!="tspan"]
    checks.append(check("paint_layers",structure(root)==structure(expected_svg)))
    checks.append(check("page_extent",all(root.get(k)==expected_svg.get(k)
                                          for k in ("width","height","viewBox","preserveAspectRatio"))))
    def anonymous_shapes(tree):
        return [(e.tag,e.attrib) for e in tree.iter() if not e.get("id") and
                local_name(e) in ("rect","circle","ellipse","polygon","line","path","g","polyline")]
    checks.append(check("unlabelled_geometry",anonymous_shapes(root)==anonymous_shapes(expected_svg)))
    expected_objects={e.get("id"):e for e in expected_svg.iter() if e.get("id")}
    for e in root.iter():
        key=e.get("id")
        if key in expected_objects and local_name(e) in ("rect","ellipse","polygon","circle","path","g"):
            ref=expected_objects[key]
            if key.endswith("-shape") or key.startswith(("edge-","node-")):
                def paint(node):
                    return {k:v for k,v in node.attrib.items() if k not in ("data-x","data-y")}
                checks.append(check("paint:"+key,paint(e)==paint(ref)))
    docs = [src["id"] for src in job["sources"]]
    for label in root.iter(svg_tag("text")):
        key=label.get("id")
        if key in expected_objects:
            ref=expected_objects[key]
            painted=lambda e: [(n.attrib,(n.text or "").strip()) for n in e.iter()]
            checks.append(check("live_label:"+key,painted(label)==painted(ref)))
    checks.append(check("document_ledger", bool(docs) and len(set(docs))==len(docs)))
    for kind in ("nodes","edges","annotations","groups","sequences","expected_terminal_traces"):
        for unit in job.get(kind,[]):
            for name,ref in [(unit.get("id",kind),unit.get("source_ref",{}))]+[(unit["id"]+"."+k,p["source_ref"]) for k,p in unit.get("ports",{}).items() if "source_ref" in p]:
                checks.append(check("document:"+str(name),ref.get("document") in docs and bool(ref.get("locator")),source_ref=ref))
    for key, row in job.get("expected_connections",{}).items():
        wire = root.find(".//*[@id='edge-"+safe_id(key)+"-line']")
        got = [wire.get("data-"+k) for k in ("source","source-port","kind","target","target-port","direction")] if wire is not None else []
        checks.append(check("exact_connection:"+key,got==row,actual=got,expected=row))
    checks.append(check("editable_svg_root", local_name(root) == "svg"))
    images = [element for element in root.iter() if local_name(element) == "image"]
    checks.append(check("no_raster_substitute", not images, image_count=len(images)))
    text_count = sum(local_name(element) == "text" for element in root.iter())
    checks.append(check("live_text_present", text_count >= len(job["nodes"]), text_element_count=text_count))
    svg_nodes = {}
    for expected in job["nodes"]:
        try:
            group = find_by_id(root, f"node-{safe_id(expected['id'])}")
            x, y = transform_xy(group)
            svg_nodes[expected["id"]] = {**expected, "x": x, "y": y}
            label = find_by_id(root, f"node-{safe_id(expected['id'])}-label")
            actual_text = re.sub(r"\s+", "", element_text(label))
            wanted_text = re.sub(r"\s+", "", expected["label"])
            checks.append(check(f"node_label:{expected['id']}", actual_text == wanted_text, actual=element_text(label)))
            font_size = fnum(label.attrib.get("font-size", expected.get("font_size", job["style"]["font_size"])))
            frame = node_label_layout(expected, job["style"], font_size)
            tspans = [child for child in label if local_name(child) == "tspan"]
            actual_lines = [element_text(tspan) for tspan in tspans] or [element_text(label)]
            expected_lines = normalize_text_lines(expected["label"], frame["max_width"], font_size)
            label_height = len(actual_lines) * font_size * 1.25
            height_ok = frame["available_height"] is None or label_height <= frame["available_height"] + 0.75
            width_ok = all(text_width(line, font_size) <= frame["max_width"] + 0.75 for line in actual_lines)
            max_line = max((text_width(line, font_size) for line in actual_lines), default=0.0)
            if frame["anchor"] == "start":
                left = x + frame["x"]
            else:
                left = x + frame["x"] - max_line / 2
            right = left + max_line
            if tspans:
                ys = [float(tspan.attrib.get("y", frame["y"])) for tspan in tspans]
                top = y + min(ys) - font_size
                bottom = y + max(ys) + font_size * 0.3
            else:
                top, bottom = y + frame["y"] - font_size, y + frame["y"] + font_size * 0.3
            inside = left >= -0.5 and top >= -0.5 and right <= job["canvas"]["width"] + 0.5 and bottom <= job["canvas"]["height"] + 0.5
            checks.append(check(f"node_label_layout:{expected['id']}",
                                actual_lines == expected_lines and height_ok and width_ok and inside,
                                lines=actual_lines, expected_lines=expected_lines,
                                label_height=round(label_height, 3), available_height=frame["available_height"],
                                max_line_width=round(max_line, 3), max_width=frame["max_width"],
                                canvas_bounds=[round(left, 3), round(top, 3), round(right, 3), round(bottom, 3)], inside_canvas=inside))
            checks.append(check(f"node_position_record:{expected['id']}",
                                abs(x - expected["x"]) < 0.01 and abs(y - expected["y"]) < 0.01,
                                svg=[x, y], job=[expected["x"], expected["y"]]))
        except (DiagramError, ValueError) as exc:
            checks.append(check(f"node:{expected['id']}", False, error=str(exc)))
    for edge in job["edges"]:
        try:
            geometry = edge_geometry(edge, svg_nodes, job["style"]["stub"])
            line = find_by_id(root, f"edge-{safe_id(edge['id'])}-line")
            actual = parse_path(line.attrib["d"])
            expected = geometry["points"]
            same = len(actual) == len(expected) and all(math.dist(a, b) <= 0.05 for a, b in zip(actual, expected))
            checks.append(check(f"edge_geometry:{edge['id']}", same, actual=actual, expected=expected))
            if actual:
                source_anchor = port_position(svg_nodes[edge["source"]], geometry["source_side"], geometry["source_offset"])
                target_anchor = port_position(svg_nodes[edge["target"]], geometry["target_side"], geometry["target_offset"])
                checks.append(check(f"edge_endpoints:{edge['id']}", math.dist(actual[0], source_anchor) <= 0.05 and math.dist(actual[-1], target_anchor) <= 0.05,
                                    source=edge["source"], target=edge["target"]))
            collisions = []
            for other_id, other in svg_nodes.items():
                if other_id in {edge["source"], edge["target"]}:
                    continue
                if any(segment_hits_node(a, b, other) for a, b in zip(actual, actual[1:])):
                    collisions.append(other_id)
            checks.append(check(f"edge_avoids_unrelated_nodes:{edge['id']}", not collisions, collisions=collisions))
            marker_end = line.attrib.get("marker-end", "")
            flow_arrow = job["style"]["flows"][edge["kind"]].get("arrow", True)
            wants_end = edge["direction"] in {"forward", "both"} and flow_arrow
            marker_id="arrow-"+safe_id(edge["kind"])
            tip=find_by_id(root,marker_id)
            wanted=expected_objects[marker_id]
            correct_tip=(tip.attrib==wanted.attrib and len(tip)==1 and tip[0].tag==wanted[0].tag and
                         tip[0].attrib==wanted[0].attrib)
            marker_ref="url(#"+marker_id+")"
            start_marker=marker_ref if edge["direction"]=="both" and flow_arrow else ""
            checks.append(check(f"edge_direction:{edge['id']}", correct_tip and clean(line) and
                                marker_end==(marker_ref if wants_end else "") and line.get("marker-start","")==start_marker,
                                source=edge["source"], target=edge["target"], marker_end=marker_end))
            if len(actual) >= 2 and wants_end:
                first_dx, first_dy = actual[1][0] - actual[0][0], actual[1][1] - actual[0][1]
                last_dx, last_dy = actual[-1][0] - actual[-2][0], actual[-1][1] - actual[-2][1]
                first_length = math.hypot(first_dx, first_dy)
                last_length = math.hypot(last_dx, last_dy)
                source_normal = side_vector(geometry["source_side"])
                target_normal = side_vector(geometry["target_side"])
                out_dot = (first_dx * source_normal[0] + first_dy * source_normal[1]) / max(first_length, 1e-9)
                in_dot = -(last_dx * target_normal[0] + last_dy * target_normal[1]) / max(last_length, 1e-9)
                checks.append(check(f"edge_arrow_out_of_source:{edge['id']}", out_dot > 0.05,
                                    source_port=edge.get("source_port"), source_side=geometry["source_side"],
                                    direction_cosine=round(out_dot, 5)))
                checks.append(check(f"edge_arrow_into_target:{edge['id']}", in_dot > 0.05,
                                    target=edge["target"], target_port=edge.get("target_port"),
                                    target_side=geometry["target_side"], direction_cosine=round(in_dot, 5)))
            if edge.get("label"):
                label_group = find_by_id(root, f"edge-{safe_id(edge['id'])}-label")
                x, y = transform_xy(label_group)
                expected_label = edge_label_position(edge, actual, svg_nodes, job["style"], job["canvas"])
                checks.append(check(f"edge_label_position:{edge['id']}", math.dist((x, y), expected_label) <= 0.05,
                                    actual=[x, y], expected=list(expected_label)))
                text_element = find_by_id(root, f"edge-{safe_id(edge['id'])}-label-text")
                label_text = re.sub(r"\s+", "", element_text(text_element))
                wanted_label = re.sub(r"\s+", "", str(edge["label"]))
                font_size = fnum(text_element.attrib.get("font-size", job["style"]["small_font_size"]))
                tspans = [child for child in text_element if local_name(child) == "tspan"]
                actual_lines = [element_text(tspan) for tspan in tspans] or [element_text(text_element)]
                expected_lines = normalize_text_lines(str(edge["label"]), 220, font_size)
                box_w = max(22, max(text_width(line, font_size) for line in expected_lines) + 6)
                box_h = len(expected_lines) * font_size * 1.25 + 6
                rect = next((child for child in label_group if local_name(child) == "rect"), None)
                rect_ok = rect is not None and all(abs(fnum(rect.attrib.get(key)) - value) <= 0.05 for key, value in
                                                   (("width", box_w), ("height", box_h)))
                left, top = x - box_w / 2, y - box_h / 2
                inside = left >= -0.5 and top >= -0.5 and left + box_w <= job["canvas"]["width"] + 0.5 and top + box_h <= job["canvas"]["height"] + 0.5
                checks.append(check(f"edge_label_layout:{edge['id']}",
                                    label_text == wanted_label and actual_lines == expected_lines and rect_ok and inside,
                                    actual_lines=actual_lines, expected_lines=expected_lines,
                                    expected_box=[box_w, box_h], inside_canvas=inside))
        except (DiagramError, ValueError, KeyError) as exc:
            checks.append(check(f"edge:{edge['id']}", False, error=str(exc)))
    for annotation in job.get("annotations", []):
        if not annotation.get("anchor_node"):
            continue
        try:
            geometry = annotation_geometry(annotation, svg_nodes)
            leader = find_by_id(root, f"annotation-{safe_id(annotation['id'])}-leader")
            actual = parse_path(leader.attrib["d"])
            expected = geometry["points"]
            same = len(actual) == len(expected) and all(math.dist(a, b) <= 0.05 for a, b in zip(actual, expected))
            checks.append(check(f"annotation_leader:{annotation['id']}", same, actual=actual, expected=expected))
        except (DiagramError, ValueError) as exc:
            checks.append(check(f"annotation:{annotation['id']}", False, error=str(exc)))
    return checks


def verify_provenance(provenance_path: Path, out_path: Path) -> dict:
    provenance = read_json(provenance_path)
    if provenance.get("schema_version") != PROVENANCE_SCHEMA:
        raise DiagramError("Unsupported provenance schema.")
    base = provenance_path.parent
    job = provenance.get("job")
    svg_path = base / provenance["artifacts"]["svg"]
    tree, root = parse_svg(svg_path)
    trace_expectations = []
    if job is not None:
        checks = audit_svg(root, job)
        checks.extend(build_port_contract_checks(job))
        if job.get("expected_terminal_traces"):
            fresh_trace = build_trace_report(job)
            trace_expectations = fresh_trace["expectations"]
            checks.extend(fresh_trace["checks"])
            trace_name = provenance.get("artifacts", {}).get("trace_report")
            checks.append(check("terminal_trace_report_declared", bool(trace_name)))
            if trace_name:
                trace_path = base / trace_name
                checks.append(check("terminal_trace_report_exists", trace_path.is_file(), path=trace_name))
                if trace_path.is_file():
                    saved_trace = read_json(trace_path)
                    checks.append(check("terminal_trace_report_matches_graph",
                                        saved_trace.get("expectations") == fresh_trace["expectations"]))
                    recorded = provenance.get("file_hashes", {}).get("trace_report")
                    if recorded:
                        checks.append(check("artifact_hash:trace_report", sha256_file(trace_path) == recorded, sha256=recorded))
    else:
        checks = [check("editable_svg_root", local_name(root) == "svg")]
        image_count = sum(local_name(element) == "image" for element in root.iter())
        preservation = provenance.get("source_preservation", {})
        checks.append(check("raster_image_count_unchanged", image_count == preservation.get("original_image_count", 0),
                            original=preservation.get("original_image_count", 0), current=image_count))
        current_ids = {element.attrib["id"] for element in root.iter() if element.attrib.get("id")}
        original_ids = set(preservation.get("original_element_ids", []))
        checks.append(check("original_element_ids_preserved", original_ids.issubset(current_ids),
                            missing=sorted(original_ids - current_ids)))
        checks.append(check("live_text_present", any(local_name(element) == "text" for element in root.iter())))
        for element_id, expected_text in provenance.get("expected_texts", {}).items():
            try:
                actual = element_text(find_by_id(root, element_id))
                checks.append(check(f"edited_text:{element_id}", actual == expected_text, actual=actual, expected=expected_text))
            except DiagramError as exc:
                checks.append(check(f"edited_text:{element_id}", False, error=str(exc)))
    for name, path in (("svg", svg_path),
                       ("png", base / provenance["artifacts"]["png"]),
                       ("pdf", base / provenance["artifacts"]["pdf"])):
        checks.append(check(f"artifact_exists:{name}", path.is_file(), path=path.name))
        recorded = provenance.get("file_hashes", {}).get(name)
        if recorded and path.is_file():
            checks.append(check(f"artifact_hash:{name}", sha256_file(path) == recorded, sha256=recorded))
    png_path = base / provenance["artifacts"]["png"]
    if png_path.is_file():
        details = png_details(png_path)
        expected = provenance.get("export", {}).get("expected_png_pixels")
        dimensions_ok = not details.get("checked") or not expected or details.get("pixels") == expected
        nonblank = not details.get("checked") or (details.get("nonwhite_fraction", 0) > 0.0001 and details.get("pixel_std", 0) > 0.001)
        checks.append(check("real_nonblank_png", dimensions_ok and nonblank, **details))
    pdf_path = base / provenance["artifacts"]["pdf"]
    if pdf_path.is_file():
        details = pdf_details(pdf_path)
        expected_page = provenance.get("export", {}).get("pdf_page_points_expected")
        actual_page = details.get("page_points")
        page_size_ok = not expected_page or not actual_page or all(abs(a - b) <= 0.25 for a, b in zip(actual_page, expected_page))
        checks.append(check("real_pdf_with_page_size", details["signature_valid"] and page_size_ok,
                            expected_page_points=expected_page, page_size_within_tolerance=page_size_ok, **details))
    warnings = provenance.get("semantic_issues", [])
    failed = [item for item in checks if not item["passed"]]
    status = "partial" if failed else ("passed_with_warnings" if warnings or provenance.get("uncertainty") else "passed")
    provenance["status"] = status
    write_json(provenance_path, provenance)
    report = {
        "schema_version": "sourcebound-setup-route-render-report/v1",
        "case_id": provenance["case_id"],
        "status": status,
        "checked_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "provenance": provenance_path.name,
        "provenance_sha256": sha256_file(provenance_path),
        "checks": checks,
        "semantic_warnings": warnings,
        "terminal_traces": trace_expectations,
        "uncertainty": provenance.get("uncertainty", []),
        "mechanical_limit": "Checks cover editable structure, connector endpoints/direction, declared port flow/I/O contracts, wrapped-label geometry and channel-specific terminal paths. Text width uses built-in font metrics rather than a browser glyph bbox; scientific validity and final visual review still require source comparison and actual PNG/PDF inspection.",
    }
    write_json(out_path, report)
    return report


def render_job(job_path: Path, out_dir: Path, renderer: str | None, dpi: int | None, overwrite: bool) -> int:
    raw = read_json(job_path)
    job = normalize_job(raw, job_path)
    refresh_geometry_warnings(job)
    if renderer:
        job["export"]["renderer"] = renderer
    if dpi is not None:
        if not 72 <= dpi <= 1200:
            raise DiagramError("DPI must be between 72 and 1200.")
        job["export"]["dpi"] = dpi
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = job["output_stem"]
    svg_path, png_path, pdf_path = (out_dir / f"{stem}.{extension}" for extension in ("svg", "png", "pdf"))
    provenance_path = out_dir / f"{stem}.provenance.json"
    report_path = out_dir / f"{stem}.render_report.json"
    reproduce_path = out_dir / f"{stem}.reproduce.job.json"
    trace_path = out_dir / f"{stem}.trace_report.json" if job.get("expected_terminal_traces") else None
    targets = [svg_path, png_path, pdf_path, provenance_path, report_path, reproduce_path] + ([trace_path] if trace_path else [])
    if not overwrite and any(path.exists() for path in targets):
        raise DiagramError("Refusing to overwrite existing outputs; use a new directory or explicitly authorize --overwrite.")
    tree = build_svg(job)
    tree.write(svg_path, encoding="utf-8", xml_declaration=True, short_empty_elements=True)
    write_json(reproduce_path, job)
    if trace_path:
        write_json(trace_path, build_trace_report(job))
    provenance = make_provenance(job, job_path, svg_path, png_path, pdf_path, reproduce_path, trace_path)
    write_json(provenance_path, provenance)
    try:
        export = export_svg(svg_path, png_path, pdf_path, job["canvas"]["width"], job["canvas"]["height"],
                            job["export"]["dpi"], job["export"]["renderer"])
        provenance["export"] = export
        provenance["render_error"] = None
    except (DiagramError, OSError, subprocess.SubprocessError, ValueError) as exc:
        provenance["render_error"] = str(exc)
        provenance["uncertainty"] = provenance.get("uncertainty", []) + [f"PNG/PDF export failed: {exc}"]
    hash_targets = [("svg", svg_path), ("reproduce_job", reproduce_path), ("png", png_path), ("pdf", pdf_path)]
    if trace_path:
        hash_targets.append(("trace_report", trace_path))
    for key, path in hash_targets:
        if path.is_file():
            provenance["file_hashes"][key] = sha256_file(path)
    write_json(provenance_path, provenance)
    report = verify_provenance(provenance_path, report_path)
    print(json.dumps({"status": report["status"], "svg": str(svg_path), "report": str(report_path)}, ensure_ascii=False))
    return 0 if report["status"] in {"passed", "passed_with_warnings"} else 2


def replace_text(target: ET.Element, value: str) -> None:
    if local_name(target) not in {"text", "tspan"}:
        raise DiagramError("set_text targets must be text or tspan elements.")
    for child in list(target):
        target.remove(child)
    target.text = value


def update_metadata_job(root: ET.Element, job: dict) -> None:
    metadata = find_by_id(root, "diagram-job")
    metadata.text = json.dumps(job, ensure_ascii=False, separators=(",", ":"))


def edit_svg(source_path: Path, operations_path: Path, out_dir: Path, stem: str, renderer: str,
             dpi: int, overwrite: bool) -> int:
    specification = read_json(operations_path)
    operations = specification.get("operations")
    if not isinstance(operations, list) or not operations:
        raise DiagramError("Edit specification requires a nonempty operations list.")
    safe_stem(stem)
    tree, root = parse_svg(source_path)
    if root.get("data-plate-version"):
        raise DiagramError("Use plate.py with the original scene for linked edits.")
    metadata = next((e for e in root.iter() if e.attrib.get("id") == "diagram-job"), None)
    job = None
    if metadata is not None and metadata.text:
        candidate = json.loads(metadata.text)
        virtual_path = source_path.parent / "embedded.job.json"
        job = normalize_job(candidate, virtual_path)
        if specification.get("case_id") and specification["case_id"] != job["case_id"]:
            raise DiagramError("Edit specification case_id does not match the canonical SVG metadata.")
    if dpi is None:
        dpi = job["export"]["dpi"] if job else 300
    if not 72 <= dpi <= 1200:
        raise DiagramError("DPI must be between 72 and 1200.")
    original_ids = {e.attrib["id"] for e in root.iter() if e.attrib.get("id")}
    original_images = sum(local_name(e) == "image" for e in root.iter())
    original_edge_paths = {e.attrib.get("id"): e.attrib.get("d") for e in root.iter() if e.attrib.get("data-edge-key") is not None for e in e.iter() if local_name(e) == "path" and e.attrib.get("id", "").endswith("-line")}
    changes, moved = [], set()
    for index, operation in enumerate(operations):
        context = f"Operation {index + 1}"
        ref = source_ref(operation.get("source_ref"), context)
        if "match" in operation and isinstance(operation["match"],dict):
            key = operation["match"].get("id")
            if not key or sum(e.get("id")==key for e in root.iter())!=1:
                raise DiagramError("Ambiguous or missing target id: "+str(key))
        if not operation.get("reason"):
            raise DiagramError(f"{context}: reason is required.")
        kind = operation.get("op")
        if kind == "move_node":
            if job is None:
                raise DiagramError(f"{context}: move_node requires this tool's canonical SVG with embedded diagram-job metadata.")
            node_id = str(operation.get("node", ""))
            node = next((n for n in job["nodes"] if n["id"] == node_id), None)
            if node is None:
                raise DiagramError(f"{context}: unknown node {node_id!r}.")
            group = find_by_id(root, f"node-{safe_id(node_id)}")
            old_x, old_y = transform_xy(group)
            if "dx" in operation or "dy" in operation:
                new_x, new_y = old_x + fnum(operation.get("dx", 0)), old_y + fnum(operation.get("dy", 0))
            else:
                new_x, new_y = fnum(operation.get("x")), fnum(operation.get("y"))
            if new_x < 0 or new_y < 0 or new_x + node["w"] > job["canvas"]["width"] or new_y + node["h"] > job["canvas"]["height"]:
                raise DiagramError(f"{context}: moved node would extend beyond the canvas.")
            set_transform_xy(group, new_x, new_y)
            node["x"], node["y"] = new_x, new_y
            moved.add(node_id)
            record = {"operation_index": index + 1, "op": kind, "node": node_id, "old": [old_x, old_y],
                      "new": [new_x, new_y], "source_ref": ref, "reason": operation["reason"]}
            job.setdefault("change_records", []).append(f"Moved {node_id} from ({fmt(old_x)}, {fmt(old_y)}) to ({fmt(new_x)}, {fmt(new_y)}): {operation['reason']}")
            changes.append(record)
        elif kind in {"set_text", "set_style"}:
            match = operation.get("match")
            if not isinstance(match, dict) or set(match) != {"id"}:
                raise DiagramError(f"{context}: match must contain exactly one id selector.")
            target = find_by_id(root, str(match["id"]))
            if kind == "set_text":
                value = str(operation.get("value", ""))
                old = element_text(target)
                if job is None and list(target):
                    raise DiagramError("Target the individual tspan by ID to preserve sibling styling and positions.")
                if operation.get("old") is not None and old != operation["old"]:
                    raise DiagramError("Target text differs from the expected original.")
                replace_text(target, value)
                if job is not None:
                    bindings = {"heading":(job,"title"), "diagram-caption":(job,"caption")}
                    for group in job.get("groups",[]):
                        bindings["group-"+safe_id(group["id"])+"-label"] = (group,"label")
                    if job.get("legend"):
                        bindings["legend-title"] = (job["legend"],"title")
                        for i,item in enumerate(job["legend"].get("items",[])):
                            bindings["legend-item-"+str(i)] = (item,"label")
                    for n in job["nodes"]:
                        prefix = "node-"+safe_id(n["id"])
                        bindings[prefix+"-label"] = (n,"label")
                        for k,p in n.get("ports",{}).items():
                            bindings[prefix+"-port-"+safe_id(k)+"-label"] = (p,"label")
                    for e in job["edges"]:
                        bindings["edge-"+safe_id(e["id"])+"-label-text"] = (e,"label")
                    for a in job.get("annotations",[]):
                        bindings["annotation-"+safe_id(a["id"])+"-text"] = (a,"text")
                    if match["id"] not in bindings or not value.strip():
                        raise DiagramError("For other canonical labels edit the job and regenerate explicitly.")
                    obj, field = bindings[match["id"]]
                    obj[field] = value
                    for node in job["nodes"]:
                        if target.attrib.get("id") == f"node-{safe_id(node['id'])}-label":
                            node["label"] = value
                    for edge in job["edges"]:
                        if target.attrib.get("id") == f"edge-{safe_id(edge['id'])}-label-text":
                            edge["label"] = value
                    for annotation in job.get("annotations", []):
                        if target.attrib.get("id") == f"annotation-{safe_id(annotation['id'])}-text":
                            annotation["text"] = value
                changes.append({"operation_index": index + 1, "op": kind, "target_id": target.attrib.get("id"),
                                "old": old, "new": value, "source_ref": ref, "reason": operation["reason"]})
            else:
                properties = operation.get("properties")
                if not isinstance(properties, dict) or not properties or set(properties) - SAFE_STYLE_PROPERTIES:
                    raise DiagramError(f"{context}: unsupported or empty style properties.")
                if job is not None:
                    job.setdefault("style_edits",{}).setdefault(match["id"],{}).update({k:str(v) for k,v in properties.items()})
                    for node in job["nodes"]:
                        if match["id"]=="node-"+safe_id(node["id"])+"-shape":
                            node.update({k:str(v) for k,v in properties.items() if k in ("fill","stroke")})
                old = {key: target.attrib.get(key) for key in properties}
                for key, value in properties.items():
                    target.set(key, str(value))
                changes.append({"operation_index": index + 1, "op": kind, "target_id": target.attrib.get("id"),
                                "old": old, "new": properties, "source_ref": ref, "reason": operation["reason"]})
        else:
            raise DiagramError(f"{context}: op must be move_node, set_text, or set_style.")
    if job is not None and moved:
        nodes = {node["id"]: node for node in job["nodes"]}
        for edge in job["edges"]:
            if edge["source"] not in moved and edge["target"] not in moved:
                continue
            geometry = edge_geometry(edge, nodes, job["style"]["stub"])
            line = find_by_id(root, f"edge-{safe_id(edge['id'])}-line")
            line.set("d", path_d(geometry["points"]))
            line.set("data-source-side", geometry["source_side"])
            line.set("data-target-side", geometry["target_side"])
            if edge.get("label"):
                label_group = find_by_id(root, f"edge-{safe_id(edge['id'])}-label")
                x, y = edge_label_position(edge, geometry["points"], nodes, job["style"], job["canvas"])
                set_transform_xy(label_group, x, y)
        for annotation in job.get("annotations", []):
            if annotation.get("anchor_node") not in moved:
                continue
            if annotation["follow_node"]:
                group = find_by_id(root, f"annotation-{safe_id(annotation['id'])}")
                old_x, old_y = transform_xy(group)
                node = nodes[annotation["anchor_node"]]
                change = next(c for c in reversed(changes) if c["op"] == "move_node" and c["node"] == node["id"])
                dx, dy = change["new"][0] - change["old"][0], change["new"][1] - change["old"][1]
                annotation["x"], annotation["y"] = old_x + dx, old_y + dy
                set_transform_xy(group, annotation["x"], annotation["y"])
            geometry = annotation_geometry(annotation, nodes)
            find_by_id(root, f"annotation-{safe_id(annotation['id'])}-leader").set("d", path_d(geometry["points"]))
        reflow_canonical_labels(root, job)
        validate_semantics(job)
        refresh_geometry_warnings(job)
        update_metadata_job(root, job)
    elif job is not None:
        reflow_canonical_labels(root, job)
        refresh_geometry_warnings(job)
        update_metadata_job(root, job)
    if job is not None:
        job["export"].update(dpi=dpi,renderer=renderer)
        job["output_stem"]=stem
        regenerated = build_svg(job).getroot()
        # Reuse generated text spans for port labels (line wrapping and anchor).
        for change in changes:
            key = change.get("target_id","")
            if change["op"]=="set_text" and ("-port-" in key or key.startswith(("group-","legend-","heading","diagram-caption"))):
                a,b = find_by_id(root,key),find_by_id(regenerated,key)
                a[:] = copy.deepcopy(list(b))
                a.text = b.text
                a.attrib.update(b.attrib)
        # Re-read all displayed strings against the fresh replay, including group headings.
        def visible(tree):
            return {e.get("id"): "".join(e.itertext()).split() for e in tree.iter(svg_tag("text"))}
        if visible(root)!=visible(regenerated):
            raise DiagramError("Reproduction mismatch in visible labels. Review the source job and prior manual edits.")
        update_metadata_job(root,job)
    remaining_ids = {e.attrib["id"] for e in root.iter() if e.attrib.get("id")}
    if not original_ids.issubset(remaining_ids):
        raise DiagramError("Editing removed an original element ID; no output was written.")
    if sum(local_name(e) == "image" for e in root.iter()) != original_images:
        raise DiagramError("Editing changed raster image nodes; no output was written.")
    out_dir.mkdir(parents=True, exist_ok=True)
    svg_path, png_path, pdf_path = (out_dir / f"{stem}.{extension}" for extension in ("svg", "png", "pdf"))
    provenance_path = out_dir / f"{stem}.provenance.json"
    report_path = out_dir / f"{stem}.render_report.json"
    reproduce_path = out_dir / f"{stem}.reproduce.job.json"
    trace_path = out_dir / f"{stem}.trace_report.json" if job is not None and job.get("expected_terminal_traces") else None
    targets = [svg_path, png_path, pdf_path, provenance_path, report_path, reproduce_path] + ([trace_path] if trace_path else [])
    if not overwrite and any(path.exists() for path in targets):
        raise DiagramError("Refusing to overwrite existing edited outputs.")
    if svg_path.resolve()==source_path.resolve():
        raise DiagramError("Edit a copy, never the source.")
    tree.write(svg_path, encoding="utf-8", xml_declaration=True, short_empty_elements=True)
    if job is not None:
        write_json(reproduce_path, job)
        if trace_path:
            write_json(trace_path, build_trace_report(job))
        provenance = make_provenance(job, source_path, svg_path, png_path, pdf_path, reproduce_path, trace_path)
        canvas_width, canvas_height = job["canvas"]["width"], job["canvas"]["height"]
    else:
        case_id = specification.get("case_id")
        if not case_id:
            raise DiagramError("Generic SVG editing requires specification.case_id.")
        view_box = root.attrib.get("viewBox", "").replace(",", " ").split()
        if len(view_box) != 4:
            raise DiagramError("Generic SVG editing requires a four-value viewBox for correctly sized exports.")
        canvas_width, canvas_height = fnum(view_box[2]), fnum(view_box[3])
        # Validate every original element including unlabeled siblings after serialization.
        original=parse_svg(source_path)[1]
        edited=parse_svg(svg_path)[1]
        for c in changes:
            node=find_by_id(original,c["target_id"])
            if c["op"]=="set_text":
                node.text=c["new"]
            else:
                node.attrib.update({k:str(v) for k,v in c["new"].items()})
        def snapshot(tree):
            return [(e.tag,e.attrib,e.text,e.tail,len(e)) for e in tree.iter()]
        if snapshot(original)!=snapshot(edited):
            raise DiagramError("Unrequested XML change outside the specified operations.")
        provenance = {
            "schema_version": PROVENANCE_SCHEMA,
            "tool": {"name": "diagram_tool.py", "version": TOOL_VERSION},
            "created_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "case_id": case_id, "status": "partial",
            "input": {"path": str(source_path), "sha256": sha256_file(source_path)},
            "source_ledger": specification.get("sources", []),
            "source_version": specification.get("source_version"), "job": None,
            "mappings": [], "artifacts": {"svg": svg_path.name, "png": png_path.name, "pdf": pdf_path.name},
            "file_hashes": {}, "export": {}, "semantic_issues": [],
            "uncertainty": list(specification.get("uncertainty", [])),
            "change_records": [f"{c['op']}: {c['reason']}" for c in changes],
            "expected_texts": {c["target_id"]: c["new"] for c in changes if c["op"] == "set_text"},
            "source_preservation": {"original_element_ids": sorted(original_ids), "original_image_count": original_images,
                                      "xml_matches_allowed_operations": True, "elements_checked":len(snapshot(edited))},
            "scientific_review": "Required separately: compare edited text/style with cited sources and inspect actual PNG/PDF; generic editing does not infer connector semantics.",
        }
    provenance["edit_source"] = {"path": str(source_path), "sha256": sha256_file(source_path),
                                 "source_version": specification.get("source_version")}
    provenance["changes"] = changes
    if job is not None:
        provenance["change_records"] = provenance.get("change_records", []) + [f"{c['op']}: {c['reason']}" for c in changes]
        provenance["uncertainty"] = provenance.get("uncertainty", []) + list(specification.get("uncertainty", []))
    write_json(provenance_path, provenance)
    try:
        provenance["export"] = export_svg(svg_path, png_path, pdf_path, canvas_width, canvas_height, dpi, renderer)
        provenance["render_error"] = None
    except (DiagramError, OSError, subprocess.SubprocessError, ValueError) as exc:
        provenance["render_error"] = str(exc)
        provenance["uncertainty"] = provenance.get("uncertainty", []) + [f"PNG/PDF export failed: {exc}"]
    hash_targets = [("svg", svg_path), ("png", png_path), ("pdf", pdf_path)]
    if job is not None:
        hash_targets.append(("reproduce_job", reproduce_path))
    if trace_path:
        hash_targets.append(("trace_report", trace_path))
    for key, path in hash_targets:
        if path.is_file():
            provenance["file_hashes"][key] = sha256_file(path)
    write_json(provenance_path, provenance)
    report = verify_provenance(provenance_path, report_path)
    nonincident = []
    for edge in (job or {}).get("edges", []):
        if edge["source"] not in moved and edge["target"] not in moved:
            element_id = f"edge-{safe_id(edge['id'])}-line"
            after = find_by_id(root, element_id).attrib.get("d")
            nonincident.append(check(f"nonincident_edge_unchanged:{edge['id']}", original_edge_paths.get(element_id) == after))
    report["move_regression"] = {
        "moved_nodes": sorted(moved), "nonincident_edge_checks": nonincident,
        "all_nonincident_edges_unchanged": all(item["passed"] for item in nonincident),
        "requirement": "Incident connectors and labels were recomputed from current node ports; unrelated connectors must remain byte-equivalent as path data.",
    }
    if not all(item["passed"] for item in nonincident):
        report["status"] = "partial"
    write_json(report_path, report)
    print(json.dumps({"status": report["status"], "svg": str(svg_path), "report": str(report_path),
                      "moved_nodes": sorted(moved)}, ensure_ascii=False))
    return 0 if report["status"] in {"passed", "passed_with_warnings"} else 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    render = subparsers.add_parser("render", help="Render a source-bound job to editable SVG, PNG, PDF and audits.")
    render.add_argument("--job", type=Path, required=True)
    render.add_argument("--out", type=Path, required=True)
    render.add_argument("--renderer", choices=("auto", "cairosvg", "browser", "none"))
    render.add_argument("--dpi", type=int)
    render.add_argument("--overwrite", action="store_true")
    edit = subparsers.add_parser("edit", help="Move nodes and/or edit live text/style while rewiring canonical SVG.")
    edit.add_argument("--source", type=Path, required=True)
    edit.add_argument("--operations", type=Path, required=True)
    edit.add_argument("--out", type=Path, required=True)
    edit.add_argument("--stem", default="edited")
    edit.add_argument("--renderer", choices=("auto", "cairosvg", "browser", "none"), default="auto")
    edit.add_argument("--dpi", type=int)
    edit.add_argument("--overwrite", action="store_true")
    verify = subparsers.add_parser("verify", help="Independently recheck retained artifacts against provenance.")
    verify.add_argument("--provenance", type=Path, required=True)
    verify.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    try:
        if arguments.command == "render":
            return render_job(arguments.job.resolve(), arguments.out.resolve(), arguments.renderer, arguments.dpi, arguments.overwrite)
        if arguments.command == "edit":
            return edit_svg(arguments.source.resolve(), arguments.operations.resolve(), arguments.out.resolve(),
                            arguments.stem, arguments.renderer, arguments.dpi, arguments.overwrite)
        report = verify_provenance(arguments.provenance.resolve(), arguments.out.resolve())
        print(json.dumps({"status": report["status"], "report": str(arguments.out.resolve()),
                          "failed_checks": [c["name"] for c in report["checks"] if not c["passed"]]}, ensure_ascii=False))
        return 0 if report["status"] in {"passed", "passed_with_warnings"} else 2
    except (DiagramError, ValueError, OSError, ET.ParseError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
