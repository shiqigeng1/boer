#!/usr/bin/env python3
"""Source-preserving node moves, edge reconnection and live-text edits for generated SVG."""

from __future__ import annotations

import argparse
import copy
import hashlib
import heapq
import importlib.util
import json
import math
import platform
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import schematic_tool as core

GRAPH_EDITOR_VERSION = "1.0.0"
CROSSING_LAYER_ID = "layer-crossing-cues"
STRUCTURAL_OPERATIONS = {"set_text", "move_node", "reconnect_edge"}


def element_map(root: ET.Element) -> dict[str, ET.Element]:
    return {element.attrib["id"]: element for element in root.iter() if element.attrib.get("id")}


def parent_map(root: ET.Element) -> dict[ET.Element, ET.Element]:
    return {child: parent for parent in root.iter() for child in parent}


def embedded_job(root: ET.Element) -> dict:
    metadata = next((element for element in root.iter() if element.attrib.get("id") == "sourcebound-job"), None)
    if metadata is None or not (metadata.text or "").strip():
        raise core.SchematicError(
            "Structural editing requires a generated SVG with embedded sourcebound-job geometry; "
            "do not infer node bounds or edge endpoints from a flattened/generic drawing."
        )
    try:
        job = json.loads(metadata.text)
    except json.JSONDecodeError as exc:
        raise core.SchematicError("Embedded sourcebound-job metadata is invalid JSON.") from exc
    if not isinstance(job, dict) or job.get("schema_version") != core.JOB_SCHEMA:
        raise core.SchematicError("Embedded metadata is not a supported sourcebound relationship job.")
    return job


def source_geometry_errors(source_path: Path, root: ET.Element, job: dict) -> list[str]:
    """Refuse to structural-edit an SVG that has drifted from its embedded geometry."""
    identifiers = [element.attrib["id"] for element in root.iter() if element.attrib.get("id")]
    errors = ["duplicate SVG IDs"] if len(identifiers) != len(set(identifiers)) else []
    svg_checks, _ = core.audit_svg(source_path, job)
    errors.extend(item["name"] for item in svg_checks if not item["passed"])
    elements = element_map(root)
    for item in [*job.get("groups", []), *job["nodes"]]:
        prefix = "group" if item in job.get("groups", []) else "node"
        shape = elements.get(f"{prefix}-{item['id']}-box" if prefix == "group" else f"node-{item['id']}-shape")
        if shape is None:
            errors.append(f"missing shape: {item['id']}")
            continue
        expected = {
            "x": item["x"], "y": item["y"], "width": item["width"], "height": item["height"],
        }
        if prefix == "node" and item["shape"] == "ellipse":
            expected = {
                "cx": item["x"] + item["width"] / 2, "cy": item["y"] + item["height"] / 2,
                "rx": item["width"] / 2, "ry": item["height"] / 2,
            }
        for attribute, value in expected.items():
            try:
                actual = float(shape.attrib.get(attribute, "nan"))
            except ValueError:
                actual = math.nan
            if not math.isclose(actual, value, abs_tol=1e-6):
                errors.append(f"geometry drift: {item['id']}.{attribute}")
    return errors


def operation_evidence(operation: dict, index: int) -> dict:
    ref = operation.get("source_ref")
    if (
        not isinstance(ref, dict)
        or not str(ref.get("document", "")).strip()
        or not str(ref.get("locator", "")).strip()
        or not str(operation.get("reason", "")).strip()
    ):
        raise core.SchematicError(
            f"Operation {index + 1}: source_ref.document, source_ref.locator and reason are required."
        )
    return ref


def cross2(a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[0] * b[1] - a[1] * b[0]


def subtract(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    return a[0] - b[0], a[1] - b[1]


def segment_intersection(
    a: tuple[float, float], b: tuple[float, float],
    c: tuple[float, float], d: tuple[float, float],
) -> dict | None:
    """Return a proper interior crossing; fail closed on collinear overlap."""
    p, r = a, subtract(b, a)
    q, s = c, subtract(d, c)
    denominator = cross2(r, s)
    q_minus_p = subtract(q, p)
    if abs(denominator) < 1e-9:
        if abs(cross2(q_minus_p, r)) < 1e-7:
            r_length2 = r[0] ** 2 + r[1] ** 2
            s_length2 = s[0] ** 2 + s[1] ** 2
            if r_length2 > 1e-12 and s_length2 > 1e-12:
                t0 = (q_minus_p[0] * r[0] + q_minus_p[1] * r[1]) / r_length2
                t1 = t0 + (s[0] * r[0] + s[1] * r[1]) / r_length2
                overlap = min(1.0, max(t0, t1)) - max(0.0, min(t0, t1))
                if overlap * math.sqrt(r_length2) > 1e-6:
                    return {"kind": "overlap"}
        return None
    t = cross2(q_minus_p, s) / denominator
    u = cross2(q_minus_p, r) / denominator
    epsilon = 1e-7
    if epsilon < t < 1 - epsilon and epsilon < u < 1 - epsilon:
        return {
            "kind": "crossing",
            "point": (p[0] + t * r[0], p[1] + t * r[1]),
            "t": t,
            "u": u,
        }
    return None


def segment_enters_rectangle(
    start: tuple[float, float], end: tuple[float, float], rectangle: tuple[float, float, float, float],
) -> bool:
    """Liang–Barsky clipping followed by a strict interior test; border-only travel is allowed."""
    left, top, right, bottom = rectangle
    x0, y0 = start
    dx, dy = end[0] - x0, end[1] - y0
    lower, upper = 0.0, 1.0
    for p, q in (
        (-dx, x0 - left), (dx, right - x0),
        (-dy, y0 - top), (dy, bottom - y0),
    ):
        if abs(p) < 1e-12:
            if q < 0:
                return False
            continue
        ratio = q / p
        if p < 0:
            lower = max(lower, ratio)
        else:
            upper = min(upper, ratio)
        if lower > upper + 1e-12:
            return False
    middle = (lower + upper) / 2
    x, y = x0 + middle * dx, y0 + middle * dy
    epsilon = 1e-6
    return left + epsilon < x < right - epsilon and top + epsilon < y < bottom - epsilon


def expanded_node_rectangle(node: dict, margin: float) -> tuple[float, float, float, float]:
    return (
        node["x"] - margin, node["y"] - margin,
        node["x"] + node["width"] + margin, node["y"] + node["height"] + margin,
    )


def shortest_detour(
    start: tuple[float, float], goal: tuple[float, float], obstacles: list[dict],
    canvas_width: float, canvas_height: float,
) -> list[tuple[float, float]]:
    """Deterministic visibility-graph detour around non-endpoint node rectangles."""
    collision_rectangles = [expanded_node_rectangle(node, 6.0) for node in obstacles]
    if all(
        not segment_enters_rectangle(start, goal, rectangle)
        for rectangle in collision_rectangles
    ):
        return [start, goal]
    for point_name, point in (("segment start", start), ("segment goal", goal)):
        if any(
            left < point[0] < right and top < point[1] < bottom
            for left, top, right, bottom in collision_rectangles
        ):
            raise core.SchematicError(
                f"A {point_name} lies inside a non-endpoint node; move its explicit via point outside the node first."
            )
    vertices = [start, goal]
    for node in sorted(obstacles, key=lambda item: item["id"]):
        left, top, right, bottom = expanded_node_rectangle(node, 16.0)
        for point in ((left, top), (right, top), (right, bottom), (left, bottom)):
            if 0 <= point[0] <= canvas_width and 0 <= point[1] <= canvas_height:
                vertices.append(point)
    unique_vertices = []
    seen = set()
    for point in vertices:
        key = tuple(round(value, 7) for value in point)
        if key not in seen:
            seen.add(key)
            unique_vertices.append(point)
    vertices = unique_vertices
    adjacency = {index: [] for index in range(len(vertices))}
    for first in range(len(vertices)):
        for second in range(first + 1, len(vertices)):
            a, b = vertices[first], vertices[second]
            if all(
                not segment_enters_rectangle(a, b, rectangle)
                for rectangle in collision_rectangles
            ):
                distance = math.dist(a, b)
                adjacency[first].append((second, distance))
                adjacency[second].append((first, distance))
    # Distance, coordinate path, then index provide deterministic tie-breaking.
    heap = [(0.0, (start,), 0)]
    best = {0: (0.0, (start,))}
    while heap:
        distance, path, current = heapq.heappop(heap)
        if best.get(current) != (distance, path):
            continue
        if current == 1:
            return list(path)
        for neighbor, weight in sorted(adjacency[current], key=lambda item: vertices[item[0]]):
            candidate = (distance + weight, path + (vertices[neighbor],))
            if neighbor not in best or candidate < best[neighbor]:
                best[neighbor] = candidate
                heapq.heappush(heap, (candidate[0], candidate[1], neighbor))
    raise core.SchematicError("No in-canvas route around non-endpoint nodes was found; provide explicit via points.")


def route_obstacles(points: list[tuple[float, float]], nodes: list[dict]) -> set[str]:
    blocked = set()
    for index in range(len(points) - 1):
        for node in nodes:
            if segment_enters_rectangle(points[index], points[index + 1], expanded_node_rectangle(node, 6.0)):
                blocked.add(node["id"])
    return blocked


def avoid_nonendpoint_nodes(job: dict) -> list[dict]:
    """Insert only geometry via points; endpoints and scientific relations remain unchanged."""
    records = []
    width, height = job["canvas"]["width"], job["canvas"]["height"]
    node_map = {node["id"]: node for node in job["nodes"]}
    for edge in sorted(job.get("edges", []), key=lambda item: item["id"]):
        original_via = copy.deepcopy(edge.get("via", []))
        original_points = core.route_points(edge, node_map)
        obstacles = [node for node in job["nodes"] if node["id"] not in {edge["source"], edge["target"]}]
        blocked_nodes = set()
        stable = not bool(obstacles)
        for _ in range(5):
            points = core.route_points(edge, node_map)
            blocked_nodes |= route_obstacles(points, obstacles)
            new_points = [points[0]]
            changed = False
            for index in range(len(points) - 1):
                start, end = points[index], points[index + 1]
                blockers = [
                    node for node in obstacles
                    if segment_enters_rectangle(start, end, expanded_node_rectangle(node, 6.0))
                ]
                path = shortest_detour(start, end, obstacles, width, height) if blockers else [start, end]
                changed = changed or len(path) > 2
                for point in path[1:]:
                    if math.dist(new_points[-1], point) > 1e-7:
                        new_points.append(point)
            if not changed:
                stable = True
                break
            edge["via"] = [list(point) for point in new_points[1:-1]]
        if not stable or route_obstacles(core.route_points(edge, node_map), obstacles):
            raise core.SchematicError(
                f"Edge {edge['id']} still crosses a non-endpoint node after deterministic detours; provide explicit via points."
            )
        final_points = core.route_points(edge, node_map)
        if edge.get("via", []) != original_via:
            records.append({
                "edge_id": edge["id"],
                "blocked_nonendpoint_nodes": sorted(blocked_nodes),
                "before_via": original_via,
                "after_via": copy.deepcopy(edge.get("via", [])),
                "before_points": [list(point) for point in original_points],
                "after_points": [list(point) for point in final_points],
            })
    return records


def segment_enters_ellipse(start: tuple[float, float], end: tuple[float, float], node: dict) -> bool:
    cx, cy = node["x"] + node["width"] / 2, node["y"] + node["height"] / 2
    rx, ry = node["width"] / 2, node["height"] / 2
    dx, dy = end[0] - start[0], end[1] - start[1]
    a = (dx / rx) ** 2 + (dy / ry) ** 2
    b = 2 * ((start[0] - cx) * dx / (rx ** 2) + (start[1] - cy) * dy / (ry ** 2))
    c = ((start[0] - cx) / rx) ** 2 + ((start[1] - cy) / ry) ** 2 - 1
    if a < 1e-15:
        return c < -1e-7
    discriminant = b * b - 4 * a * c
    if discriminant <= 0:
        return False
    root = math.sqrt(discriminant)
    first, second = sorted(((-b - root) / (2 * a), (-b + root) / (2 * a)))
    lower, upper = max(0.0, first), min(1.0, second)
    if upper <= lower + 1e-9:
        return False
    middle = (lower + upper) / 2
    x, y = start[0] + middle * dx, start[1] + middle * dy
    return ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 < 1 - 1e-7


def segment_enters_node(start: tuple[float, float], end: tuple[float, float], node: dict) -> bool:
    if node["shape"] == "ellipse":
        return segment_enters_ellipse(start, end, node)
    return segment_enters_rectangle(start, end, expanded_node_rectangle(node, 0.0))


def endpoint_route_errors(job: dict) -> list[str]:
    """Reject inherited via geometry that turns back into either scientific endpoint."""
    node_map = {node["id"]: node for node in job["nodes"]}
    errors = []
    for edge in job.get("edges", []):
        points = core.route_points(edge, node_map)
        for endpoint, segment in (
            (edge["source"], (points[0], points[1])),
            (edge["target"], (points[-2], points[-1])),
        ):
            node = node_map[endpoint]
            if segment_enters_node(segment[0], segment[1], node):
                errors.append(
                    f"Edge {edge['id']} re-enters endpoint {endpoint}; move the incident via point outside that node."
                )
    return errors


def topology_crossings(job: dict) -> list[dict]:
    """Find crossings only between edges without a shared scientific node."""
    node_map = {node["id"]: node for node in job["nodes"]}
    edges = sorted(job.get("edges", []), key=lambda edge: edge["id"])
    routes = {edge["id"]: core.route_points(edge, node_map) for edge in edges}
    records = []
    for first_index, first in enumerate(edges):
        first_nodes = {first["source"], first["target"]}
        for second in edges[first_index + 1:]:
            if first_nodes & {second["source"], second["target"]}:
                continue  # A shared node is an actual branch/join, not a mere crossing.
            seen_points = set()
            for first_segment in range(len(routes[first["id"]]) - 1):
                a, b = routes[first["id"]][first_segment:first_segment + 2]
                for second_segment in range(len(routes[second["id"]]) - 1):
                    c, d = routes[second["id"]][second_segment:second_segment + 2]
                    hit = segment_intersection(a, b, c, d)
                    if hit is None:
                        continue
                    if hit["kind"] == "overlap":
                        raise core.SchematicError(
                            f"Edges {first['id']} and {second['id']} have a collinear overlap; "
                            "adjust explicit via points and review the source instead of declaring a crossing."
                        )
                    point_key = tuple(round(value, 6) for value in hit["point"])
                    if point_key in seen_points:
                        continue
                    seen_points.add(point_key)
                    hop, under = first, second
                    # Prefer a dashed hop, then exchange roles if clearance favors the other route.
                    if first["line_style"] == "solid" and second["line_style"] == "dashed":
                        hop, under = second, first
                        hop_segment, under_segment = second_segment, first_segment
                        hop_t = hit["u"]
                        under_t = hit["t"]
                    else:
                        hop_segment, under_segment = first_segment, second_segment
                        hop_t = hit["t"]
                        under_t = hit["u"]
                        if first["line_style"] == second["line_style"] and second["id"] < first["id"]:
                            hop, under = second, first
                            hop_segment, under_segment = second_segment, first_segment
                            hop_t = hit["u"]
                            under_t = hit["t"]
                    hop_points = routes[hop["id"]]
                    hop_start = hop_points[hop_segment]
                    hop_end = hop_points[hop_segment + 1]
                    hop_length = math.dist(hop_start, hop_end)
                    hop_vertex_distance = min(hop_t * hop_length, (1 - hop_t) * hop_length)
                    under_points = routes[under["id"]]
                    under_start = under_points[under_segment]
                    under_end = under_points[under_segment + 1]
                    under_length = math.dist(under_start, under_end)
                    under_vertex_distance = min(under_t * under_length, (1 - under_t) * under_length)
                    if hop_vertex_distance < 18.0 and under_vertex_distance >= 18.0:
                        hop, under = under, hop
                        hop_segment, under_segment = under_segment, hop_segment
                        hop_t, under_t = under_t, hop_t
                    elif hop_vertex_distance < 18.0 and under_vertex_distance < 18.0:
                        raise core.SchematicError(
                            f"Crossing between {first['id']} and {second['id']} is too close to vertices on both routes; "
                            "adjust explicit via points."
                        )
                    records.append({
                        "edges": [first["id"], second["id"]],
                        "point": list(hit["point"]),
                        "hop_edge": hop["id"],
                        "under_edge": under["id"],
                        "hop_segment": hop_segment,
                        "under_segment": under_segment,
                        "hop_t": hop_t,
                        "under_t": under_t,
                    })
    records.sort(key=lambda item: (item["edges"], item["point"]))
    for index, first in enumerate(records):
        for second in records[index + 1:]:
            if math.dist(first["point"], second["point"]) < 32.0:
                raise core.SchematicError(
                    f"Crossing cues for {first['edges']} and {second['edges']} are less than 32 SVG units apart; "
                    "reroute with explicit via points rather than overpainting nearby cues."
                )
    for record in records:
        identity = json.dumps(record, sort_keys=True, separators=(",", ":"))
        record["id"] = "crossing-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]
        record["connected"] = False
    return records


def centered_segment(
    points: list[tuple[float, float]], segment_index: int, fraction: float,
    point: list[float], half_length: float, strict_clearance: bool = True,
) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
    start, end = points[segment_index], points[segment_index + 1]
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    vertex_distance = min(fraction * length, (1 - fraction) * length)
    minimum_clearance = 18.0 if strict_clearance else 1.5
    if vertex_distance < minimum_clearance:
        raise core.SchematicError(
            "A crossing is too close to a route vertex or endpoint marker for an unambiguous hop; adjust via points."
        )
    usable_half = min(half_length, vertex_distance * 0.8)
    ux, uy = dx / length, dy / length
    return (
        (point[0] - usable_half * ux, point[1] - usable_half * uy),
        (point[0] + usable_half * ux, point[1] + usable_half * uy),
        (ux, uy),
    )


def replace_crossing_cues(root: ET.Element, job: dict) -> list[dict]:
    elements = element_map(root)
    existing = elements.get(CROSSING_LAYER_ID)
    if existing is not None:
        parent_map(root)[existing].remove(existing)
    records = topology_crossings(job)
    if not records:
        return []
    layer = ET.Element(core.q("g"), {
        "id": CROSSING_LAYER_ID,
        "data-purpose": "visual-only nonconnection crossings; never additional scientific edges",
    })
    elements = element_map(root)
    legend = elements.get("layer-legend")
    if legend is not None:
        root.insert(list(root).index(legend), layer)
    else:
        root.append(layer)
    node_map = {node["id"]: node for node in job["nodes"]}
    edge_map = {edge["id"]: edge for edge in job.get("edges", [])}
    routes = {edge["id"]: core.route_points(edge, node_map) for edge in job.get("edges", [])}
    background = job["canvas"]["background"]
    for record in records:
        group = core.add(layer, "g", {
            "id": record["id"],
            "data-crossing-edges": ",".join(record["edges"]),
            "data-hop-edge": record["hop_edge"],
            "data-connected": "false",
            "data-x": core.fmt(record["point"][0]),
            "data-y": core.fmt(record["point"][1]),
        })
        hop_edge = edge_map[record["hop_edge"]]
        under_edge = edge_map[record["under_edge"]]
        hop_start, hop_end, (ux, uy) = centered_segment(
            routes[record["hop_edge"]], record["hop_segment"], record["hop_t"], record["point"], 11.0,
        )
        under_start, under_end, _ = centered_segment(
            routes[record["under_edge"]], record["under_segment"], record["under_t"],
            record["point"], 14.0, strict_clearance=False,
        )
        core.add(group, "path", {
            "id": record["id"] + "-mask",
            "d": f"M {core.fmt(hop_start[0])} {core.fmt(hop_start[1])} L {core.fmt(hop_end[0])} {core.fmt(hop_end[1])}",
            "fill": "none", "stroke": background, "stroke-width": "8", "stroke-linecap": "round",
        })
        under_attributes = {
            "id": record["id"] + "-under",
            "d": f"M {core.fmt(under_start[0])} {core.fmt(under_start[1])} L {core.fmt(under_end[0])} {core.fmt(under_end[1])}",
            "fill": "none", "stroke": under_edge["color"], "stroke-width": "2.5", "stroke-linecap": "round",
        }
        if under_edge["line_style"] == "dashed":
            under_attributes["stroke-dasharray"] = "8 5"
        core.add(group, "path", under_attributes)
        control = (record["point"][0] - uy * 12, record["point"][1] + ux * 12)
        hop_d = (
            f"M {core.fmt(hop_start[0])} {core.fmt(hop_start[1])} "
            f"Q {core.fmt(control[0])} {core.fmt(control[1])} {core.fmt(hop_end[0])} {core.fmt(hop_end[1])}"
        )
        core.add(group, "path", {
            "id": record["id"] + "-hop-halo", "d": hop_d, "fill": "none",
            "stroke": background, "stroke-width": "8", "stroke-linecap": "round",
        })
        hop_attributes = {
            "id": record["id"] + "-hop", "d": hop_d,
            "fill": "none", "stroke": hop_edge["color"], "stroke-width": "2.5", "stroke-linecap": "round",
        }
        if hop_edge["line_style"] == "dashed":
            hop_attributes["stroke-dasharray"] = "5 3"
        core.add(group, "path", hop_attributes)
    return records


def crossing_snapshot(root: ET.Element) -> list[tuple]:
    elements = element_map(root)
    layer = elements.get(CROSSING_LAYER_ID)
    if layer is None:
        return []
    return sorted(
        (
            element.attrib.get("data-crossing-edges"),
            element.attrib.get("data-hop-edge"),
            element.attrib.get("data-connected"),
            element.attrib.get("data-x"),
            element.attrib.get("data-y"),
        )
        for element in layer.iter()
        if element.attrib.get("data-crossing-edges")
    )


def crossing_cue_geometry_matches(root: ET.Element, job: dict) -> bool:
    fresh_tree, _ = core.build_svg(job)
    fresh_root = fresh_tree.getroot()
    replace_crossing_cues(fresh_root, job)
    expected = element_map(fresh_root).get(CROSSING_LAYER_ID)
    actual = element_map(root).get(CROSSING_LAYER_ID)
    if expected is None or actual is None:
        return expected is None and actual is None
    return ET.tostring(expected) == ET.tostring(actual)


def ids_outside_generated_layers(root: ET.Element) -> list[str]:
    identifiers = []

    def visit(element: ET.Element, inside: bool = False) -> None:
        inside = inside or element.attrib.get("id") in {CROSSING_LAYER_ID, "layer-legend"}
        if not inside and element.attrib.get("id"):
            identifiers.append(element.attrib["id"])
        for child in element:
            visit(child, inside)

    visit(root)
    return identifiers


def update_node(root: ET.Element, node: dict) -> None:
    elements = element_map(root)
    shape = elements.get(f"node-{node['id']}-shape")
    label = elements.get(f"node-{node['id']}-label")
    if shape is None or label is None:
        raise core.SchematicError(f"Node {node['id']} lacks its generated shape or live text element.")
    if node["shape"] == "ellipse":
        shape.attrib["cx"] = core.fmt(node["x"] + node["width"] / 2)
        shape.attrib["cy"] = core.fmt(node["y"] + node["height"] / 2)
    else:
        shape.attrib["x"] = core.fmt(node["x"])
        shape.attrib["y"] = core.fmt(node["y"])
    fit_width, fit_height = core.node_text_box(node)
    core.populate_text(
        label, node["label"], node["x"] + node["width"] / 2, node["y"] + node["height"] / 2,
        node["font_size"], fit_width, fit_height,
    )


def update_edge(root: ET.Element, job: dict, edge: dict) -> None:
    elements = element_map(root)
    layer = elements.get(f"edge-{edge['id']}")
    path = elements.get(f"edge-{edge['id']}-path")
    if layer is None or path is None:
        raise core.SchematicError(f"Edge {edge['id']} lacks its generated group or path.")
    layer.attrib["data-source-node"] = edge["source"]
    layer.attrib["data-target-node"] = edge["target"]
    node_map = {node["id"]: node for node in job["nodes"]}
    points = core.route_points(edge, node_map)
    path.attrib["d"] = core.path_d(points)
    start_kind, end_kind = core.marker_kinds(edge)
    for attribute, reference in (
        ("marker-start", core.marker_reference(edge["id"], start_kind)),
        ("marker-end", core.marker_reference(edge["id"], end_kind)),
    ):
        if reference:
            path.attrib[attribute] = reference
        else:
            path.attrib.pop(attribute, None)
    if not edge.get("label"):
        return
    label = elements.get(f"edge-{edge['id']}-label")
    if label is None:
        raise core.SchematicError(f"Edge {edge['id']} has a job label but no existing live SVG label.")
    layout = core.edge_label_fit(points, str(edge["label"]))
    x, y = core.edge_label_position(
        points, layout, job["nodes"], job.get("groups", []), job["canvas"]["width"], job["canvas"]["height"],
    )
    core.populate_text(
        label, str(edge["label"]), x, y, 13, layout["max_width"], layout["max_height"], halo=True,
    )
    anchor_x, anchor_y = core.edge_label_anchor(points)
    distance = math.dist((x, y), (anchor_x, anchor_y))
    leader_id = f"edge-{edge['id']}-label-leader"
    leader = elements.get(leader_id)
    if distance > max(85.0, layout["estimated_width"] * 0.75):
        dx, dy = anchor_x - x, anchor_y - y
        x_scale = (layout["estimated_width"] / 2 + 4) / abs(dx) if abs(dx) > 1e-9 else math.inf
        y_scale = (layout["estimated_height"] / 2 + 3) / abs(dy) if abs(dy) > 1e-9 else math.inf
        scale = min(x_scale, y_scale)
        attributes = {
            "x1": core.fmt(x + scale * dx), "y1": core.fmt(y + scale * dy),
            "x2": core.fmt(anchor_x), "y2": core.fmt(anchor_y),
            "stroke": edge["color"], "stroke-width": "0.9", "stroke-dasharray": "2 3", "opacity": "0.65",
        }
        if leader is None:
            leader = core.add(layer, "line", {"id": leader_id, **attributes})
            layer.remove(leader)
            layer.insert(list(layer).index(label), leader)
        else:
            leader.attrib.update(attributes)
    elif leader is not None:
        parent_map(root)[leader].remove(leader)


def text_values_by_id(root: ET.Element) -> dict[str, str]:
    values = {}

    def visit(element: ET.Element, generated: bool = False) -> None:
        generated = generated or element.attrib.get("id") in {CROSSING_LAYER_ID, "layer-legend"}
        if not generated and core.local_name(element) == "text" and element.attrib.get("id"):
            values[element.attrib["id"]] = core.text_value(element)
        for child in element:
            visit(child, generated)

    visit(root)
    return values


def replace_legend(root: ET.Element, job: dict) -> None:
    fresh_tree, _ = core.build_svg(job)
    fresh_legend = element_map(fresh_tree.getroot()).get("layer-legend")
    current = element_map(root).get("layer-legend")
    if fresh_legend is None or current is None:
        raise core.SchematicError("Generated source or edited job lacks the expected legend layer.")
    index = list(root).index(current)
    root.remove(current)
    root.insert(index, copy.deepcopy(fresh_legend))


def legend_matches_job(root: ET.Element, job: dict) -> bool:
    fresh_tree, _ = core.build_svg(job)
    expected = element_map(fresh_tree.getroot()).get("layer-legend")
    actual = element_map(root).get("layer-legend")
    return expected is not None and actual is not None and ET.tostring(expected) == ET.tostring(actual)


def structural_preservation(
    original_root: ET.Element, edited_root: ET.Element, original_job: dict, edited_job: dict,
    moved_nodes: set[str], text_nodes: set[str], reconnected_edges: set[str], affected_edges: set[str],
) -> dict:
    original_elements = element_map(original_root)
    edited_elements = element_map(edited_root)
    unaffected_edges_unchanged = True
    for edge in original_job.get("edges", []):
        if edge["id"] not in affected_edges:
            before = original_elements.get(f"edge-{edge['id']}")
            after = edited_elements.get(f"edge-{edge['id']}")
            unaffected_edges_unchanged = unaffected_edges_unchanged and before is not None and after is not None and ET.tostring(before) == ET.tostring(after)
    unaffected_nodes_unchanged = True
    for node in original_job["nodes"]:
        if node["id"] not in moved_nodes | text_nodes:
            before = original_elements.get(f"node-{node['id']}")
            after = edited_elements.get(f"node-{node['id']}")
            unaffected_nodes_unchanged = unaffected_nodes_unchanged and before is not None and after is not None and ET.tostring(before) == ET.tostring(after)
    original_edges = {edge["id"]: edge for edge in original_job.get("edges", [])}
    edited_edges = {edge["id"]: edge for edge in edited_job.get("edges", [])}
    relation_types_directions = all(
        edge_id in edited_edges
        and edge["relation"] == edited_edges[edge_id]["relation"]
        and edge["direction"] == edited_edges[edge_id]["direction"]
        for edge_id, edge in original_edges.items()
    )
    endpoint_changes = {
        edge_id for edge_id, edge in original_edges.items()
        if edge_id in edited_edges and (
            edge["source"] != edited_edges[edge_id]["source"] or edge["target"] != edited_edges[edge_id]["target"]
        )
    }
    actual_svg_endpoints = (
        {f"edge-{edge_id}" for edge_id in edited_edges} <= set(edited_elements)
        and all(
            edited_elements[f"edge-{edge_id}"].attrib.get("data-source-node") == edge["source"]
            and edited_elements[f"edge-{edge_id}"].attrib.get("data-target-node") == edge["target"]
            for edge_id, edge in edited_edges.items()
        )
    )
    before_text = text_values_by_id(original_root)
    after_text = text_values_by_id(edited_root)
    allowed_text_changes = {f"node-{node_id}-label" for node_id in text_nodes}
    other_text_unchanged = set(before_text) == set(after_text) and all(
        before_text[text_id] == after_text[text_id]
        for text_id in before_text if text_id not in allowed_text_changes
    )
    before_ids = ids_outside_generated_layers(original_root)
    after_ids = ids_outside_generated_layers(edited_root)
    allowed_leader_ids = {f"edge-{edge_id}-label-leader" for edge_id in affected_edges}
    new_ids = set(after_ids) - set(before_ids)
    removed_ids = set(before_ids) - set(after_ids)
    id_policy = len(after_ids) == len(set(after_ids)) and new_ids <= allowed_leader_ids and removed_ids <= allowed_leader_ids
    expected_crossings = sorted(
        (
            ",".join(record["edges"]), record["hop_edge"], "false",
            core.fmt(record["point"][0]), core.fmt(record["point"][1]),
        )
        for record in topology_crossings(edited_job)
    )
    edited_node_map = {node["id"]: node for node in edited_job["nodes"]}
    remaining_node_intersections = {}
    for edge in edited_job.get("edges", []):
        obstacles = [node for node in edited_job["nodes"] if node["id"] not in {edge["source"], edge["target"]}]
        blocked = route_obstacles(core.route_points(edge, edited_node_map), obstacles)
        if blocked:
            remaining_node_intersections[edge["id"]] = sorted(blocked)
    return {
        "unaffected_edges_unchanged": unaffected_edges_unchanged,
        "unmoved_and_unedited_nodes_unchanged": unaffected_nodes_unchanged,
        "relation_types_and_directions_unchanged": relation_types_directions,
        "only_requested_edge_endpoints_changed": endpoint_changes == reconnected_edges,
        "svg_endpoints_match_embedded_job": actual_svg_endpoints,
        "other_live_text_unchanged": other_text_unchanged,
        "element_id_policy_preserved": id_policy,
        "raster_image_count_unchanged": (
            sum(core.local_name(element) == "image" for element in original_root.iter())
            == sum(core.local_name(element) == "image" for element in edited_root.iter())
        ),
        "crossing_cues_match_unshared_edge_intersections": crossing_snapshot(edited_root) == expected_crossings,
        "crossing_cue_geometry_matches_deterministic_topology": crossing_cue_geometry_matches(edited_root, edited_job),
        "nonendpoint_node_overlap_free": not remaining_node_intersections,
        "legend_matches_relation_direction_and_line_style": legend_matches_job(edited_root, edited_job),
    }


def pdf_png_raster_check(pdf_path: Path, png_path: Path, preview_path: Path, dpi: int) -> dict:
    executable = shutil.which("pdftoppm")
    if not executable:
        return core.check("pdf_raster_matches_png", False, error="pdftoppm is unavailable.")
    if not importlib.util.find_spec("PIL"):
        return core.check("pdf_raster_matches_png", False, error="Pillow is unavailable for PDF/PNG comparison.")
    completed = subprocess.run(
        [executable, "-png", "-r", str(dpi), "-singlefile", str(pdf_path), str(preview_path.with_suffix(""))],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
    )
    if completed.returncode != 0 or not preview_path.is_file():
        return core.check(
            "pdf_raster_matches_png", False,
            error=(completed.stderr or completed.stdout).strip()[-500:],
        )
    from PIL import Image, ImageChops, ImageStat
    with Image.open(png_path) as png_image, Image.open(preview_path) as pdf_image:
        png = png_image.convert("RGB")
        pdf = pdf_image.convert("RGB")
        pdf_size = pdf.size
        dimension_difference = max(abs(pdf.width - png.width), abs(pdf.height - png.height))
        if pdf.size != png.size:
            pdf = pdf.resize(png.size, Image.Resampling.LANCZOS)
        difference = ImageChops.difference(png, pdf)
        histogram = difference.convert("L").histogram()
        mean_difference = sum(ImageStat.Stat(difference).mean) / 3
        changed_fraction = sum(histogram[25:]) / (png.width * png.height)
    passed = dimension_difference <= 2 and mean_difference <= 4.0 and changed_fraction <= 0.04
    return core.check(
        "pdf_raster_matches_png", passed,
        png_size=[png.width, png.height], pdf_size=list(pdf_size),
        dimension_difference_pixels=dimension_difference,
        mean_absolute_rgb_difference=mean_difference,
        fraction_grayscale_difference_above_24=changed_fraction,
        thresholds={"dimension_difference_pixels": 2, "mean_absolute_rgb_difference": 4.0, "changed_fraction": 0.04},
        preview=str(preview_path),
    )


def edit_command(
    source_path: Path, operations_path: Path, out_dir: Path, stem: str,
    renderer: str, dpi: int, overwrite: bool,
) -> int:
    specification = core.read_json(operations_path)
    operations = specification.get("operations")
    if not isinstance(operations, list) or not operations:
        raise core.SchematicError("operations must be a non-empty list.")
    if not str(specification.get("case_id", "")).strip():
        raise core.SchematicError("Edit specification requires case_id.")
    if not (72 <= dpi <= 1200):
        raise core.SchematicError("DPI must be between 72 and 1200.")
    suffixes = [".svg", ".png", ".pdf", ".pdf_preview.png", ".reproduce.job.json", ".edit_provenance.json", ".edit_report.json"]
    core.assert_safe_output(out_dir, stem, suffixes, overwrite)
    out_dir.mkdir(parents=True, exist_ok=True)
    tree, root = core.parse_svg(source_path)
    original_root = core.parse_svg(source_path)[1]
    original_job, original_warnings = core.validate_job(embedded_job(original_root), source_path)
    source_errors = source_geometry_errors(source_path, original_root, original_job)
    if source_errors:
        raise core.SchematicError(
            "Source SVG does not match its embedded job; repair the source explicitly before structural editing: "
            + ", ".join(source_errors)
        )
    working_job = copy.deepcopy(original_job)
    original_node_map = {node["id"]: node for node in original_job["nodes"]}
    original_edge_map = {edge["id"]: edge for edge in original_job.get("edges", [])}
    moved_nodes: set[str] = set()
    text_nodes: set[str] = set()
    reconnected_edges: set[str] = set()
    changes = []
    for index, operation in enumerate(operations):
        op = operation.get("op")
        if op not in STRUCTURAL_OPERATIONS:
            raise core.SchematicError(
                f"Operation {index + 1}: supported operations are {sorted(STRUCTURAL_OPERATIONS)}; "
                "relation/direction changes require a separately reviewed workorder."
            )
        ref = operation_evidence(operation, index)
        targets = core.find_edit_targets(root, operation, index)
        if len(targets) != 1:
            raise core.SchematicError(f"Operation {index + 1}: structural editing requires exactly one stable target.")
        target = targets[0]
        target_id = target.attrib.get("id", "")
        if op == "move_node":
            node_id = target_id[len("node-"):] if target_id.startswith("node-") else ""
            node = next((item for item in working_job["nodes"] if item["id"] == node_id), None)
            if node is None or target_id != f"node-{node['id']}" or core.local_name(target) != "g":
                raise core.SchematicError(f"Operation {index + 1}: move_node must target a generated node group ID.")
            old_x, old_y = node["x"], node["y"]
            has_by = "by" in operation
            has_to = "to" in operation
            if has_by == has_to:
                raise core.SchematicError(f"Operation {index + 1}: move_node requires exactly one of by or to.")
            if has_by:
                delta = operation["by"]
                if not isinstance(delta, dict) or set(delta) != {"dx", "dy"}:
                    raise core.SchematicError(f"Operation {index + 1}: by must contain only dx and dy.")
                new_x = old_x + core.number(delta["dx"], f"operations[{index}].by.dx")
                new_y = old_y + core.number(delta["dy"], f"operations[{index}].by.dy")
            else:
                position = operation["to"]
                if not isinstance(position, dict) or set(position) != {"x", "y"}:
                    raise core.SchematicError(f"Operation {index + 1}: to must contain only x and y.")
                new_x = core.number(position["x"], f"operations[{index}].to.x")
                new_y = core.number(position["y"], f"operations[{index}].to.y")
            if math.isclose(old_x, new_x) and math.isclose(old_y, new_y):
                raise core.SchematicError(f"Operation {index + 1}: move_node would not change the node position.")
            node["x"], node["y"] = new_x, new_y
            moved_nodes.add(node_id)
            changes.append({
                "operation_index": index + 1, "op": op, "target_id": target_id,
                "old": {"x": old_x, "y": old_y}, "new": {"x": new_x, "y": new_y},
                "source_ref": ref, "reason": operation["reason"],
            })
        elif op == "reconnect_edge":
            edge_id = target_id[len("edge-"):] if target_id.startswith("edge-") else ""
            edge = next((item for item in working_job.get("edges", []) if item["id"] == edge_id), None)
            if edge is None or target_id != f"edge-{edge['id']}" or core.local_name(target) != "g":
                raise core.SchematicError(f"Operation {index + 1}: reconnect_edge must target a generated edge group ID.")
            if "source" not in operation and "target" not in operation:
                raise core.SchematicError(f"Operation {index + 1}: reconnect_edge requires a new source or target.")
            new_source = str(operation.get("source", edge["source"]))
            new_target = str(operation.get("target", edge["target"]))
            node_ids = {node["id"] for node in working_job["nodes"]}
            if new_source not in node_ids or new_target not in node_ids:
                raise core.SchematicError(f"Operation {index + 1}: new endpoints must be declared node IDs.")
            if new_source == new_target:
                raise core.SchematicError(f"Operation {index + 1}: reconnection would create an ambiguous self-loop.")
            old = {"source": edge["source"], "target": edge["target"]}
            new = {"source": new_source, "target": new_target}
            if old == new:
                raise core.SchematicError(f"Operation {index + 1}: reconnection would not change an endpoint.")
            edge["source"], edge["target"] = new_source, new_target
            reconnected_edges.add(edge_id)
            changes.append({
                "operation_index": index + 1, "op": op, "target_id": target_id,
                "old": old, "new": new, "source_ref": ref, "reason": operation["reason"],
            })
        else:
            if core.local_name(target) != "text" or not target_id.startswith("node-") or not target_id.endswith("-label"):
                raise core.SchematicError(f"Operation {index + 1}: mixed structural set_text requires a generated node label ID.")
            node_id = target_id[len("node-"):-len("-label")]
            node = next((item for item in working_job["nodes"] if item["id"] == node_id), None)
            if node is None:
                raise core.SchematicError(f"Operation {index + 1}: embedded node geometry is missing for {target_id}.")
            if node_id in text_nodes:
                raise core.SchematicError(
                    f"Operation {index + 1}: node {node_id} already has a set_text operation; combine them into one explicit replacement."
                )
            if any(descendant is not target and descendant.attrib.get("id") for descendant in target.iter()):
                raise core.SchematicError(f"Operation {index + 1}: nested identified tspans require a dedicated XML edit.")
            if "value" not in operation or not str(operation["value"]):
                raise core.SchematicError(f"Operation {index + 1}: a non-empty replacement value is required.")
            old = node["label"]
            old_display = core.text_value(target)
            if core.normalized_text(old_display) != core.normalized_text(old):
                raise core.SchematicError(
                    f"Operation {index + 1}: visible source text and embedded label differ for {target_id}; repair that drift first."
                )
            new = str(operation["value"])
            if old == new:
                raise core.SchematicError(f"Operation {index + 1}: replacement is identical to the old label.")
            node["label"] = new
            text_nodes.add(node_id)
            changes.append({
                "operation_index": index + 1, "op": op, "target_id": target_id,
                "old": old, "old_display": old_display, "new": new,
                "source_ref": ref, "reason": operation["reason"],
            })
    working_job, validation_warnings = core.validate_job(working_job, source_path)
    endpoint_errors = endpoint_route_errors(working_job)
    if endpoint_errors:
        raise core.SchematicError("Unsafe inherited endpoint geometry: " + " ".join(endpoint_errors))
    obstacle_reroutes = avoid_nonendpoint_nodes(working_job)
    if obstacle_reroutes:
        working_job, detour_warnings = core.validate_job(working_job, source_path)
        validation_warnings.extend(detour_warnings)
    endpoint_errors = endpoint_route_errors(working_job)
    if endpoint_errors:
        raise core.SchematicError("Unsafe endpoint geometry after obstacle avoidance: " + " ".join(endpoint_errors))
    warnings = sorted(set(original_warnings + validation_warnings))
    affected_edges = set(reconnected_edges) | {record["edge_id"] for record in obstacle_reroutes}
    for edge in working_job.get("edges", []):
        if edge["source"] in moved_nodes or edge["target"] in moved_nodes:
            affected_edges.add(edge["id"])
    for node in working_job["nodes"]:
        if node["id"] in moved_nodes | text_nodes:
            update_node(root, node)
    automatic_reroutes = []
    obstacle_by_edge = {record["edge_id"]: record for record in obstacle_reroutes}
    original_elements = element_map(original_root)
    for edge in working_job.get("edges", []):
        if edge["id"] in affected_edges:
            old_path = original_elements[f"edge-{edge['id']}-path"].attrib.get("d")
            update_edge(root, working_job, edge)
            new_path = element_map(root)[f"edge-{edge['id']}-path"].attrib.get("d")
            automatic_reroutes.append({
                "edge_id": edge["id"], "before_d": old_path, "after_d": new_path,
                "explicitly_reconnected": edge["id"] in reconnected_edges,
                "incident_to_moved_node": edge["source"] in moved_nodes or edge["target"] in moved_nodes,
                "obstacle_avoidance": edge["id"] in obstacle_by_edge,
                "blocked_nonendpoint_nodes": obstacle_by_edge.get(edge["id"], {}).get("blocked_nonendpoint_nodes", []),
            })
    metadata = element_map(root)["sourcebound-job"]
    for source in working_job.get("sources", []):
        source.pop("path", None)
        source.pop("resolved_path", None)
    metadata.text = json.dumps(working_job, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    replace_legend(root, working_job)
    try:
        topology_before = topology_crossings(original_job)
    except core.SchematicError as exc:
        topology_before = []
        warnings.append(f"Original topology was not certified: {exc}")
    topology_after = replace_crossing_cues(root, working_job)
    preservation = structural_preservation(
        original_root, root, original_job, working_job,
        moved_nodes, text_nodes, reconnected_edges, affected_edges,
    )
    if not all(preservation.values()):
        failed = [name for name, passed in preservation.items() if not passed]
        raise core.SchematicError("Structural source-preservation checks failed before export: " + ", ".join(failed))
    svg_path, png_path, pdf_path = (out_dir / f"{stem}{suffix}" for suffix in (".svg", ".png", ".pdf"))
    pdf_preview_path = out_dir / f"{stem}.pdf_preview.png"
    reproduce_path = out_dir / f"{stem}.reproduce.job.json"
    provenance_path = out_dir / f"{stem}.edit_provenance.json"
    report_path = out_dir / f"{stem}.edit_report.json"
    tree.write(svg_path, encoding="utf-8", xml_declaration=True, short_empty_elements=True)
    core.write_json(reproduce_path, working_job)
    reparsed = core.parse_svg(svg_path)[1]
    serialized_preservation = structural_preservation(
        original_root, reparsed, original_job, working_job,
        moved_nodes, text_nodes, reconnected_edges, affected_edges,
    )
    preservation.update({f"serialized_{key}": value for key, value in serialized_preservation.items()})
    provenance = {
        "schema_version": "sourcebound-structural-edit-provenance/v1",
        "case_id": specification["case_id"],
        "tool": {"name": "graph_editor.py", "version": GRAPH_EDITOR_VERSION, "python": platform.python_version()},
        "source_version": specification.get("source_version"),
        "source": {"path": str(source_path), "sha256": core.sha256_file(source_path)},
        "edited": {"path": str(svg_path), "sha256": core.sha256_file(svg_path)},
        "changes": changes,
        "moved_nodes": sorted(moved_nodes),
        "reconnected_edges": sorted(reconnected_edges),
        "affected_edges": sorted(affected_edges),
        "automatic_reroutes": automatic_reroutes,
        "obstacle_reroutes": obstacle_reroutes,
        "topology_before": topology_before,
        "topology_after": topology_after,
        "true_branch_rule": "Edges sharing a declared node are connected through that node; cues are generated only between edges without shared endpoints.",
        "source_preservation": preservation,
        "uncertainty": specification.get("uncertainty", []),
        "warnings": warnings,
    }
    core.write_json(provenance_path, provenance)
    checks = [core.check(f"source_preservation:{name}", passed) for name, passed in preservation.items()]
    for node_id in sorted(moved_nodes):
        original = original_node_map[node_id]
        edited = next(node for node in working_job["nodes"] if node["id"] == node_id)
        checks.append(core.check(
            f"node_position_updated:{node_id}",
            (edited["x"], edited["y"]) != (original["x"], original["y"]),
            before={"x": original["x"], "y": original["y"]},
            after={"x": edited["x"], "y": edited["y"]},
        ))
    for edge_id in sorted(reconnected_edges):
        before = original_edge_map[edge_id]
        after = next(edge for edge in working_job["edges"] if edge["id"] == edge_id)
        checks.append(core.check(
            f"edge_reconnected:{edge_id}",
            (before["source"], before["target"]) != (after["source"], after["target"]),
            before={"source": before["source"], "target": before["target"]},
            after={"source": after["source"], "target": after["target"]},
        ))
    for change in changes:
        if change["op"] == "set_text":
            label = element_map(reparsed).get(change["target_id"])
            actual = core.text_value(label) if label is not None else None
            checks.append(core.check(
                f"label_updated:{change['target_id']}",
                actual is not None and core.normalized_text(actual) == core.normalized_text(change["new"]),
                expected=change["new"], actual=actual,
            ))
    engine = None
    try:
        view_box = root.attrib.get("viewBox", "0 0 1200 700").split()
        width, height = round(float(view_box[2])), round(float(view_box[3]))
        with tempfile.TemporaryDirectory(prefix="sourcebound-structural-baseline-") as baseline_name:
            baseline = Path(baseline_name)
            core.render_exports(source_path, baseline / "baseline.png", baseline / "baseline.pdf", width, height, dpi, renderer)
            engine = core.render_exports(svg_path, png_path, pdf_path, width, height, dpi, renderer)
            old_details = core.png_details(baseline / "baseline.png")
            new_details = core.png_details(png_path)
            if importlib.util.find_spec("PIL"):
                from PIL import Image, ImageChops
                with Image.open(baseline / "baseline.png") as before_image, Image.open(png_path) as after_image:
                    changed_box = ImageChops.difference(before_image.convert("RGB"), after_image.convert("RGB")).getbbox()
                pixel_changed = changed_box is not None
            else:
                changed_box = None
                pixel_changed = core.sha256_file(baseline / "baseline.png") != core.sha256_file(png_path)
            checks.append(core.check(
                "png_resynchronized_after_structural_edit", pixel_changed,
                changed_bbox=changed_box, before_sha256=core.sha256_file(baseline / "baseline.png"),
                after_sha256=core.sha256_file(png_path), before=old_details, after=new_details,
            ))
            checks.append(core.check(
                "pdf_changed_after_structural_edit",
                core.sha256_file(baseline / "baseline.pdf") != core.sha256_file(pdf_path),
                before_sha256=core.sha256_file(baseline / "baseline.pdf"),
                after_sha256=core.sha256_file(pdf_path),
            ))
        export_checks, export_warnings = core.audit_exports(svg_path, png_path, pdf_path, working_job, dpi)
        checks.extend(export_checks)
        warnings.extend(export_warnings)
        checks.append(pdf_png_raster_check(pdf_path, png_path, pdf_preview_path, dpi))
        text_changes = [change for change in changes if change["op"] == "set_text"]
        if text_changes:
            extracted, text_warning = core.pdf_text(pdf_path)
            if text_warning:
                checks.append(core.check("pdf_text_extraction_available", False, error=text_warning))
            else:
                compact_extracted = core.compact_comparison_text(extracted or "")
                normalized = core.normalized_text(extracted or "")
                for change in text_changes:
                    expected = core.normalized_text(change["new"])
                    checks.append(core.check(
                        f"pdf_contains_new_label:{change['target_id']}",
                        expected in normalized or core.compact_comparison_text(change["new"]) in compact_extracted,
                        expected=expected,
                        comparison="whitespace-insensitive NFKC; observed Chromium Kangxi-radical fold ⻓→长",
                    ))
    except (OSError, core.SchematicError, subprocess.SubprocessError) as exc:
        checks.append(core.check("real_synchronized_structural_exports", False, error=str(exc)))
    provenance["render_engine"] = engine
    provenance["pdf_preview"] = str(pdf_preview_path) if pdf_preview_path.is_file() else None
    provenance["warnings"] = warnings
    core.write_json(provenance_path, provenance)
    report = {
        "schema_version": "sourcebound-structural-edit-report/v1",
        "case_id": specification["case_id"],
        "status": "passed" if all(item["passed"] for item in checks) else "partial",
        "checks": checks,
        "warnings": warnings,
        "scientific_review": "Compare every requested and automatically rerouted edge with the source/workorder; topology cues do not establish scientific correctness.",
        "visual_review": (
            "REQUIRED: open the edited PNG and rasterized PDF. Give a blind reader only the PNG; "
            "recover affected endpoints, genuine shared-node branches/joins, nonconnection hops, similar labels and unchanged edges."
        ),
        "topology_limit": "Only proper interior segment crossings receive hops. Endpoint touches and shared-node branches need direct visual review; collinear overlaps are rejected.",
    }
    core.write_json(report_path, report)
    print(json.dumps({
        "status": report["status"], "svg": str(svg_path), "png": str(png_path),
        "pdf": str(pdf_path), "pdf_preview": str(pdf_preview_path) if pdf_preview_path.is_file() else None,
        "reproduce_job": str(reproduce_path), "report": str(report_path), "moved_nodes": sorted(moved_nodes), "reconnected_edges": sorted(reconnected_edges),
        "crossing_cues": len(topology_after),
    }, ensure_ascii=False))
    return 0 if report["status"] == "passed" else 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--operations", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stem", default="edited")
    parser.add_argument("--renderer", choices=("auto", "cairosvg", "browser"), default="auto")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--overwrite", action="store_true")
    arguments = parser.parse_args()
    try:
        return edit_command(
            arguments.source.resolve(), arguments.operations.resolve(), arguments.out.resolve(),
            arguments.stem, arguments.renderer, arguments.dpi, arguments.overwrite,
        )
    except (
        core.SchematicError, OSError, ET.ParseError, KeyError, TypeError,
        ValueError, json.JSONDecodeError,
    ) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
