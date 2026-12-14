#!/usr/bin/env python3
"""Render and independently verify evidence-bound biological pathway diagrams.

The tool checks evidence structure, visual encodings, editable SVG, and real exports.
It does not certify that an Agent read the evidence correctly or that a mechanism is true.
"""
from __future__ import annotations

import argparse
import os
import materials
import delivery
import copy
import io
import csv
import hashlib
import json
import math
import platform
import re
import struct
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

def load_graphics():
    global matplotlib, fm, plt, np, Line2D, Circle, Ellipse, FancyArrowPatch, FancyBboxPatch, Rectangle, Text, columns
    import matplotlib
    
    matplotlib.use("Agg")
    import matplotlib.font_manager as fm
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.lines import Line2D
    from matplotlib.patches import Circle, Ellipse, FancyArrowPatch, FancyBboxPatch, Rectangle
    from matplotlib.text import Text
    
    import columns


TOOL_VERSION = "2.5.0"
JOB_SCHEMA = "evidencebound-pathway-job/v2"
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,79}$")
PLACEHOLDER_RE = re.compile(r"TO_BE_COMPLETED|MISSING_CASE_ID|PENDING_|REPLACE_ME", re.I)
CLAIM_LABELS = {
    "observed_association": "[observed association]",
    "supported_direction": "[supported direction]",
    "author_hypothesis": "[AUTHOR HYPOTHESIS]",
}
# These unambiguous proposal phrases require source re-adjudication. They do not
# infer claim_status and do not replace review of other hedge/interpretation language.
PROPOSAL_RE = re.compile(
    r"\b(?:it is possible that|we hypothesi[sz](?:e|ed) that|we propose that|"
    r"our hypothesis is that)\b", re.I)
ENTITY_TYPES = {
    "gene", "protein", "complex", "family", "small_molecule", "process", "cell_type", "other"
}
DIRECTED_RELATIONS = {
    "promotion", "activation", "inhibition", "phosphorylation", "ubiquitination", "acetylation",
    "methylation", "modification", "recruitment", "translocation", "transport",
    "degradation", "production", "expression", "regulation", "other",
}
RELATION_LABELS = {
    "promotion": "promotes", "activation": "activates", "inhibition": "inhibits", "binding": "binds",
    "phosphorylation": "phosphorylates", "ubiquitination": "ubiquitinates",
    "acetylation": "acetylates", "methylation": "methylates", "modification": "modifies",
    "recruitment": "recruits", "translocation": "translocates", "transport": "transports",
    "degradation": "promotes degradation of", "production": "produces",
    "expression": "expression/product", "regulation": "regulates", "other": "relates to",
}
MODIFICATIONS = {"phosphorylation", "ubiquitination", "acetylation", "methylation", "modification"}
UNRESOLVED_ASPECTS = {"existence", "direction", "sign", "relation", "directness", "magnitude"}
NODE_STYLES = {
    "gene": ("#FFF2CC", "#9C6500", "round,pad=0.02,rounding_size=0.01"),
    "protein": ("#DCEEFF", "#0072B2", "round,pad=0.02,rounding_size=0.12"),
    "complex": ("#E9DDF7", "#6A51A3", "round,pad=0.02,rounding_size=0.06"),
    "family": ("#F0E6F6", "#6A51A3", "square,pad=0.02"),
    "small_molecule": ("#DDF2E8", "#00865A", "ellipse"),
    "process": ("#F2F2F2", "#666666", "square,pad=0.02"),
    "cell_type": ("#FBE4EC", "#A3486B", "ellipse"),
    "other": ("#FFFFFF", "#555555", "square,pad=0.02"),
}
FONT_CANDIDATES = [
    "Noto Sans CJK SC", "Noto Sans CJK JP", "WenQuanYi Zen Hei", "Source Han Sans SC", "Microsoft YaHei", "SimHei",
    "Noto Sans", "Arial", "DejaVu Sans",
]


class PathwayError(ValueError):
    """A scientific-mapping, input, or export check failed."""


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


def require(condition: bool, message: str) -> None:
    if not condition:
        raise PathwayError(message)


def unique_objects(items, kind: str) -> dict:
    require(isinstance(items, list), f"{kind} must be an array.")
    result = {}
    for index, item in enumerate(items):
        require(isinstance(item, dict), f"{kind}[{index}] must be an object.")
        identifier = item.get("id")
        require(isinstance(identifier, str) and ID_RE.fullmatch(identifier), f"Invalid {kind} id {identifier!r}.")
        require(identifier not in result, f"Duplicate {kind} id {identifier!r}.")
        result[identifier] = item
    return result


def validate_ref(ref, source_ids: set[str], where: str, require_text: bool = True,
                 allow_short_raw_value: bool = False) -> None:
    require(isinstance(ref, dict), f"{where}: evidence reference must be an object.")
    require(ref.get("source_id") in source_ids, f"{where}: unknown source_id {ref.get('source_id')!r}.")
    locator = ref.get("locator")
    require(isinstance(locator, str) and len(locator.strip()) >= 3, f"{where}: provide a precise source locator.")
    require(locator.strip().lower() not in {"paper", "source", "unknown", "n/a", "see paper"},
            f"{where}: locator {locator!r} cannot be independently checked.")
    excerpt = ref.get("excerpt")
    observation = ref.get("observation")
    minimum_length = 1 if allow_short_raw_value else 8
    if require_text:
        require((isinstance(excerpt, str) and len(excerpt.strip()) >= minimum_length) or
                (isinstance(observation, str) and len(observation.strip()) >= minimum_length),
                f"{where}: supply an exact excerpt/raw cell value or a concrete visual observation from that locator.")
    if excerpt is not None:
        require(isinstance(excerpt, str) and len(excerpt) <= 4000, f"{where}: invalid or overlong excerpt.")
    if observation is not None:
        require(isinstance(observation, str) and len(observation) <= 4000, f"{where}: invalid observation.")


def refs_json(refs) -> str:
    return json.dumps(refs, ensure_ascii=False, separators=(",", ":"))


def validate_job(job: dict) -> dict:
    require(isinstance(job, dict) and job.get("schema_version") == JOB_SCHEMA,
            f"schema_version must be {JOB_SCHEMA!r}.")
    require(isinstance(job.get("case_id"), str) and job["case_id"].strip() and
            not PLACEHOLDER_RE.search(job["case_id"]), "An actual case_id is required.")
    output_stem = job.get("output_stem", "pathway")
    require(isinstance(output_stem, str) and ID_RE.fullmatch(output_stem),
            "output_stem must be a safe identifier without path separators.")
    sources = unique_objects(job.get("sources"), "sources")
    require(sources, "At least one source is required.")
    for source_id, source in sources.items():
        require(any(source.get(key) for key in ("title", "path", "doi", "url")),
                f"Source {source_id}: give a title, path, DOI, or URL.")
        require(isinstance(source.get("version"), str) and source["version"].strip(),
                f"Source {source_id}: declare its version or state that the supplied material has none.")
    source_ids = set(sources)
    compartments = unique_objects(job.get("compartments"), "compartments")
    require(compartments, "Provide compartments, including an explicit localization-unresolved band if needed.")
    unresolved_compartments = set()
    orders = set()
    for compartment_id, compartment in compartments.items():
        kind = compartment.get("kind", "region")
        require(kind in {"region", "membrane", "unresolved"}, f"Compartment {compartment_id}: unsupported kind.")
        require(isinstance(compartment.get("label"), str) and compartment["label"].strip(),
                f"Compartment {compartment_id}: label is required.")
        order = compartment.get("order")
        require(isinstance(order, int) and not isinstance(order, bool) and order >= 0,
                f"Compartment {compartment_id}: nonnegative integer order is required.")
        require(order not in orders, f"Compartment order {order} is duplicated.")
        orders.add(order)
        if kind == "unresolved":
            unresolved_compartments.add(compartment_id)
            require(compartment.get("generated_from_missing_evidence") is True,
                    f"Compartment {compartment_id}: identify the unresolved band as a generated qualification.")
        else:
            evidence = compartment.get("evidence")
            require(isinstance(evidence, list) and evidence, f"Compartment {compartment_id}: evidence is required.")
            for ref in evidence:
                validate_ref(ref, source_ids, f"compartment {compartment_id}")
    nodes = unique_objects(job.get("nodes"), "nodes")
    require(nodes, "At least one biological entity or process node is required.")
    ranks = set()
    for node_id, node in nodes.items():
        require(node.get("entity_type") in ENTITY_TYPES,
                f"Node {node_id}: entity_type must distinguish gene/protein/complex/family/process/etc.; compartments are not nodes.")
        require(isinstance(node.get("label"), str) and node["label"].strip(), f"Node {node_id}: label required.")
        compartment_id = node.get("compartment")
        require(compartment_id in compartments, f"Node {node_id}: unknown compartment {compartment_id!r}.")
        evidence = node.get("evidence")
        require(isinstance(evidence, list) and evidence, f"Node {node_id}: entity-name evidence is required.")
        for ref in evidence:
            validate_ref(ref, source_ids, f"node {node_id}")
        if compartment_id not in unresolved_compartments:
            localization = node.get("localization_evidence")
            require(isinstance(localization, list) and localization,
                    f"Node {node_id}: localization needs its own evidence, not merely an entity citation.")
            for ref in localization:
                validate_ref(ref, source_ids, f"node {node_id} localization", require_text=False)
        else:
            require("localization" not in node or node["localization"] == "not_determined",
                    f"Node {node_id}: mark localization as not_determined.")
        if compartments[compartment_id].get("kind") == "membrane":
            require(node.get("spatial_role") == "transmembrane",
                    f"Node {node_id}: a membrane-band node requires sourced spatial_role=transmembrane; "
                    "use an evidenced association annotation/reconstruction for peripheral proteins instead.")
        rank = node.get("rank")
        require(isinstance(rank, int) and not isinstance(rank, bool) and rank >= 0,
                f"Node {node_id}: assign an explicit nonnegative layout rank; ranks are layout, not new evidence.")
        ranks.add(rank)  # Many nodes may intentionally share a layout rank.
        if node.get("entity_type") == "gene":
            require(node.get("nomenclature_note"), f"Gene {node_id}: record species/source nomenclature; do not silently humanize it.")
        if node.get("canonical_identifier") and not node.get("identifier_evidence"):
            raise PathwayError(f"Node {node_id}: a normalized identifier needs identifier_evidence.")
        for ref in node.get("identifier_evidence", []):
            validate_ref(ref, source_ids, f"node {node_id} identifier")
    edges = unique_objects(job.get("edges"), "edges")
    for edge_id, edge in edges.items():
        source_id, target_id = edge.get("source"), edge.get("target")
        require(source_id in nodes and target_id in nodes, f"Edge {edge_id}: source and target must be registered nodes.")
        require(source_id != target_id, f"Edge {edge_id}: self-loops need evidence-backed molecular-state nodes instead.")
        relation, direction = edge.get("relation"), edge.get("direction")
        require(relation in RELATION_LABELS, f"Edge {edge_id}: unsupported relation {relation!r}.")
        require(direction in {"source_to_target", "undirected", "undetermined"},
                f"Edge {edge_id}: invalid direction.")
        if relation in DIRECTED_RELATIONS:
            require(direction != "undirected", f"Edge {edge_id}: {relation} cannot be drawn as undirected.")
        if relation == "binding":
            require(direction != "source_to_target", f"Edge {edge_id}: binding alone is not directional activation.")
        if direction == "undetermined":
            require("direction" in edge.get("unresolved_aspects", []),
                    f"Edge {edge_id}: undetermined direction must be declared unresolved.")
        aspects = edge.get("unresolved_aspects", [])
        require(isinstance(aspects, list) and len(aspects) == len(set(aspects)) and
                set(aspects) <= UNRESOLVED_ASPECTS, f"Edge {edge_id}: invalid unresolved_aspects.")
        if direction == "undetermined" or direction == "undirected" and relation != "binding":
            require("direction" in aspects or relation == "other", f"Edge {edge_id}: direction qualifier is inconsistent.")
        if relation == "regulation":
            require("sign" in aspects, f"Edge {edge_id}: regulation without a stated sign must mark sign unresolved.")
        if relation != "regulation":
            require("sign" not in aspects, f"Edge {edge_id}: use regulation for an undetermined sign.")
        if "direction" in aspects:
            require(direction == "undetermined", f"Edge {edge_id}: unknown direction cannot receive an arrow.")
        if aspects:
            require(isinstance(edge.get("uncertainty"), str) and len(edge["uncertainty"].strip()) >= 8,
                    f"Edge {edge_id}: explain precisely which aspect remains undetermined.")
        directness = edge.get("directness", "not_determined")
        require(directness in {"direct", "indirect", "not_determined"}, f"Edge {edge_id}: invalid directness.")
        require((directness == "not_determined") == ("directness" in aspects),
                f"Edge {edge_id}: directness=not_determined and unresolved_aspects must agree.")
        evidence = edge.get("evidence")
        require(isinstance(evidence, list) and evidence, f"Edge {edge_id}: at least one source is required for every edge.")
        for ref in evidence:
            validate_ref(ref, source_ids, f"edge {edge_id}")
        claim_status = edge.get("claim_status")
        require(claim_status in CLAIM_LABELS,
                f"Edge {edge_id}: explicit claim_status is required: observed_association, "
                "supported_direction, or author_hypothesis. Do not infer it silently from syntax or source wording.")
        if claim_status == "author_hypothesis":
            require("existence" in aspects,
                    f"Edge {edge_id}: an author hypothesis must declare existence unresolved; its proposed direction may remain source_to_target.")
            require(directness == "not_determined",
                    f"Edge {edge_id}: an author hypothesis must not be encoded as established direct or indirect molecular contact.")
        elif claim_status == "supported_direction":
            require(direction == "source_to_target",
                    f"Edge {edge_id}: supported_direction requires explicit source_to_target; do not upgrade an unresolved or undirected association.")
            require(not set(aspects) & {"existence", "direction"},
                    f"Edge {edge_id}: supported_direction cannot conceal unresolved existence or direction.")
        elif claim_status == "observed_association":
            require(direction != "source_to_target", f"Edge {edge_id}: association alone cannot assert direction; use binding or undetermined direction.")
            require("existence" not in aspects,
                    f"Edge {edge_id}: a proposition whose existence is unresolved is not an observed association; review whether it is an author hypothesis.")
        quoted_claim = "\n".join(str(ref.get(key, "")) for ref in evidence for key in ("excerpt", "observation"))
        if PROPOSAL_RE.search(quoted_claim):
            require(claim_status == "author_hypothesis",
                    f"Edge {edge_id}: the quoted proposition explicitly uses hypothesis language; re-adjudicate claim_status from the source, preserving the hedge rather than deleting it.")
        if edge.get("label") is not None:
            require(isinstance(edge["label"], str) and len(edge["label"]) <= 160,
                    f"Edge {edge_id}: display label must be short and source-qualified.")
        if relation == "translocation":
            require(nodes[source_id]["compartment"] != nodes[target_id]["compartment"],
                    f"Edge {edge_id}: translocation must connect distinct source and destination states in different compartments.")
    for raw in job.get("omissions", []):
        require(isinstance(raw, dict) and raw.get("candidate") and raw.get("reason"),
                "Every omitted relationship needs a candidate and reason.")
        validate_ref(raw.get("evidence"), source_ids, "omission")
    mappings = unique_objects(job.get("data_mappings", []), "data_mappings")
    mapped_targets = set()
    for mapping_id, mapping in mappings.items():
        targets = mapping.get("targets")
        require(isinstance(targets, list) and targets and all(target in nodes for target in targets),
                f"Mapping {mapping_id}: targets must be registered nodes; this tool encodes node-level data only.")
        require(mapping.get("aesthetic") in {"fill", "size", "stroke_width"},
                f"Mapping {mapping_id}: choose fill, size, or stroke_width.")
        current_targets = {(target, mapping["aesthetic"]) for target in targets}
        require(not mapped_targets.intersection(current_targets),
                f"Mapping {mapping_id}: a node has two source mappings for the same visual channel.")
        mapped_targets.update(current_targets)
        entries = mapping.get("entries")
        require(isinstance(entries, list) and entries, f"Mapping {mapping_id}: entries are required.")
        covered = set()
        labels = set()
        for entry in entries:
            entry_targets = entry.get("targets")
            require(isinstance(entry_targets, list) and entry_targets and set(entry_targets) <= set(targets),
                    f"Mapping {mapping_id}: entry targets must belong to the mapping targets.")
            require(not covered.intersection(entry_targets), f"Mapping {mapping_id}: conflicting duplicate value assignment.")
            covered.update(entry_targets)
            require("source_value" in entry and entry.get("label"), f"Mapping {mapping_id}: raw source value and legend label required.")
            require(entry["label"] not in labels, f"Mapping {mapping_id}: duplicate legend label.")
            labels.add(entry["label"])
            visual = entry.get("aesthetic_value")
            if mapping["aesthetic"] == "fill":
                from matplotlib import colors as mcolors
                require(isinstance(visual, str) and mcolors.is_color_like(visual), f"Mapping {mapping_id}: invalid color.")
            else:
                require(isinstance(visual, (int, float)) and not isinstance(visual, bool) and math.isfinite(visual) and visual > 0,
                        f"Mapping {mapping_id}: visual scale must be a finite positive number.")
                if mapping["aesthetic"] == "size":
                    require(0.3 <= visual <= 3, f"Mapping {mapping_id}: size scale outside 0.3–3.")
                else:
                    require(0.2 <= visual <= 12, f"Mapping {mapping_id}: stroke width outside 0.2–12 pt.")
            validate_ref(entry.get("evidence"), source_ids, f"mapping {mapping_id}", allow_short_raw_value=True)
        require(covered == set(targets), f"Mapping {mapping_id}: not every target has a source-backed encoding.")
        require(mapping.get("legend_title"), f"Mapping {mapping_id}: legend_title is required, including unit when applicable.")
    scopes = validate_scope_contexts(job, edges, source_ids)
    return {"sources": sources, "compartments": compartments, "nodes": nodes, "edges": edges,
            "mappings": mappings, "scope_contexts": scopes}


def nested_get(value, path: str):
    current = value
    for part in ([path] if path in value else path.split('.')):
        if not isinstance(current, dict) or part not in current:
            raise PathwayError(f"Missing original output_contract field: {path}")
        current = current[part]
    if isinstance(current, str) and (not current.strip() or PLACEHOLDER_RE.search(current)):
        raise PathwayError(f"Unresolved result field {path}: {current!r}")
    if current is None:
        raise PathwayError(f"Unresolved result field {path} is null.")
    return current


def check_result_contract(job: dict, result: dict) -> None:
    required = job.get("required_result_fields")
    require(isinstance(required, list) and required and all(isinstance(path, str) and path for path in required),
            "required_result_fields must enumerate every original output_contract path.")
    for path in required:
        nested_get(result, path)
    if job.get("original_output_contract"):
        materials.check_types(job["original_output_contract"],result)
    if isinstance(job.get("original_output_contract"),dict) and job["original_output_contract"].get("additionalProperties") is False:
        require(set(result)<=set(materials.fields(job["original_output_contract"]))|{"case_id"},"Closed output contract has unknown keys")
    if "case_id" in required or "case_id" in materials.fields(job.get("original_output_contract", {})):
        require(result.get("case_id") == job["case_id"], "result.case_id disagrees with the case.")


def init_case(case_path: Path, task_path: Path, work_dir: Path, out_dir: Path) -> None:
    case = read_json(case_path)
    require(task_path.is_file(), "Missing task file. Locate the actual task before drawing.")
    require(isinstance(case, dict), "case.json must contain an object.")
    case_id = case.get("case_id",case.get("id"))
    if not isinstance(case_id, str) or not case_id.strip():
        case_id = "MISSING_CASE_ID_REPLACE_FROM_CASE"
    contract = case.get("output_contract", {})
    required = materials.checklist(contract)
    if "case_id" not in required:
        required.insert(0, "case_id")
    result = {"case_id": case_id}
    for key, value in materials.fields(contract).items():
        if key != "case_id":
            result[key] = materials.scaffold(value, key)
    job_path = work_dir / "pathway.job.json"
    result_path = out_dir / "result.json"
    require(not job_path.exists() and not result_path.exists(), "Refusing to overwrite an existing job or result scaffold.")
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    job = {
        "schema_version": JOB_SCHEMA, "case_id": case_id, "output_stem": "pathway",
        "snippets": {}, "strict_quotes": True, "source_case": case_path.name, "source_task": task_path.name,
        "original_output_contract": contract, "required_result_fields": required,
        "sources": [], "compartments": [], "nodes": [], "edges": [], "data_mappings": [],
        "omissions": [], "uncertainty": ["Scaffold only: inspect every actual supplied material before drawing."],
        "change_records": [], "figure": {"title": "TO_BE_COMPLETED_FROM_ACTUAL_CASE"},
        "result": result,
    }
    write_json(job_path, job)
    result["_scaffold"] = {"status": "partial", "case_file": str(case_path), "task_file": str(task_path),
                           "reason": "No scientific extraction or export has occurred yet."}
    write_json(result_path, result)
    inventory=materials.index(case_path,task_path,work_dir)
    print(json.dumps({"indexed":inventory,"job": str(job_path), "partial_result": str(result_path), "required_result_fields": required}, ensure_ascii=False))


def choose_font(style: dict, texts: list[str]) -> tuple[str, str]:
    candidates = style.get("font_families") or FONT_CANDIDATES
    require(isinstance(candidates, list) and candidates, "style.font_families must be a non-empty list.")
    installed = {item.name: item.fname for item in fm.fontManager.ttflist}
    errors = []
    from matplotlib.ft2font import FT2Font
    for name in candidates:
        if name not in installed:
            errors.append(f"{name}: not installed")
            continue
        face = FT2Font(installed[name])
        missing = sorted({char for text in texts for char in text
                          if not char.isspace() and face.get_char_index(ord(char)) == 0})
        if not missing:
            return name, installed[name]
        errors.append(f"{name}: missing glyphs {''.join(missing[:30])}")
    raise PathwayError("No requested font covers every literal label: " + "; ".join(errors))


def png_details(path: Path) -> dict:
    raw = path.read_bytes()
    require(raw[:8] == b"\x89PNG\r\n\x1a\n", "PNG signature is invalid.")
    width, height = struct.unpack(">II", raw[16:24])
    from PIL import Image, ImageStat
    with Image.open(path) as image:
        image.load()
        image.thumbnail((900, 900))
        rgb=image.convert("RGB")
        std=max(ImageStat.Stat(rgb).stddev)
        ink=sum(min(pixel)<248 for pixel in (rgb.get_flattened_data() if hasattr(rgb,"get_flattened_data") else rgb.getdata()))/(rgb.width*rgb.height)
    ppi = None
    for match in re.finditer(b"pHYs", raw):
        start = match.end()
        if start + 9 <= len(raw):
            x_ppm, _y_ppm, unit = struct.unpack(">IIB", raw[start:start + 9])
            if unit == 1:
                ppi = x_ppm * 0.0254
                break
    return {"width_px": width, "height_px": height, "dpi_from_chunk": ppi,
            "nonwhite_fraction": float(ink),
            "pixel_std": float(std)}


def wrap_label(label: str, width: int = 24) -> str:
    # Existing newlines delimit paragraphs; they must not disable wrapping of
    # overlong individual lines, including the joined limitations/omissions text.
    if "\n" in label:
        return "\n".join(wrap_label(part, width) for part in label.split("\n"))
    if len(label) <= width:
        return label
    words = label.split()
    if len(words)==1:
        if any(ord(c)>0x2fff for c in label) and len(label)>width:
            return "\n".join(label[i:i+width] for i in range(0,len(label),width))
        return label
    lines, current = [], ""
    for word in words:
        if current and len(current) + 1 + len(word) > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return "\n".join(lines)


SCOPE_WRAP_WIDTH = 155
SCOPE_LINE_HEIGHT = 20
SCOPE_ROW_GAP = 8
SCOPE_HEADER_HEIGHT = 30


def validate_scope_contexts(job: dict, edges: dict, source_ids: set[str]) -> dict:
    """Validate explicit scopes without inferring biology from their wording."""
    figure = job.get("figure", {})
    require(isinstance(figure, dict), "figure must be an object.")
    scope_required = figure.get("require_scope_contexts", False)
    require(isinstance(scope_required, bool), "figure.require_scope_contexts must be boolean when supplied.")
    seen_context_ids = set()
    result = {}
    for edge_id, edge in edges.items():
        contexts = edge.get("scope_contexts", [])
        require(isinstance(contexts, list), f"Edge {edge_id}: scope_contexts must be an array when supplied.")
        if scope_required:
            require(bool(contexts), f"Edge {edge_id}: this conditional figure requires at least one explicit scope_context.")
        validated_contexts = []
        for context in contexts:
            require(isinstance(context, dict), f"Edge {edge_id}: every scope_context must be an object.")
            context_id = context.get("id")
            require(isinstance(context_id, str) and ID_RE.fullmatch(context_id),
                    f"Edge {edge_id}: invalid scope_context id {context_id!r}.")
            require(context_id not in seen_context_ids,
                    f"scope_context id {context_id!r} is not unique within the job.")
            seen_context_ids.add(context_id)
            for key in ("label", "display_locator"):
                value = context.get(key)
                require(isinstance(value, str) and value.strip() == value and 3 <= len(value) <= 180 and "\n" not in value,
                        f"Context {context_id}: {key} must be 3-180 characters, without leading/trailing whitespace or newlines.")
                require(not PLACEHOLDER_RE.search(value), f"Context {context_id}: {key} is an unresolved placeholder.")
            context_source = context.get("source_id")
            require(context_source in source_ids, f"Context {context_id}: unknown source_id {context_source!r}.")
            evidence = context.get("evidence")
            require(isinstance(evidence, list) and evidence,
                    f"Context {context_id}: supply evidence for the condition/assay qualification itself.")
            for ref in evidence:
                validate_ref(ref, source_ids, f"scope_context {context_id}", allow_short_raw_value=True)
            require(context_source in {ref.get("source_id") for ref in evidence},
                    f"Context {context_id}: source_id must agree with at least one of its evidence references.")
            validated_contexts.append(copy.deepcopy(context))
        if validated_contexts:
            result[edge_id] = validated_contexts
    return result


def scope_row_text(edge_id: str, context: dict) -> str:
    """The one canonical visible row used by rendering and scoped SVG editing."""
    return (f"{edge_id} · {context['id']} · {context['label']} "
            f"[{context['source_id']}; {context['display_locator']}]")


def scope_group_id(edge_id: str, context_id: str) -> str:
    return f"text-edge-{edge_id}-scope-{context_id}"


def scope_font_size(job: dict) -> float:
    return max(7.0, float(job.get("style", {}).get("font_size_pt", 10)) - 1.5)


def entity_semantics_text() -> str:
    return ("Default entity styles unless separately mapped: italic = gene; blue rounded = protein; purple = complex/family; "
            "green ellipse = small molecule; grey = process/context. [observed association] is an observation, not directed causality. "
            "[supported direction] is scoped to the cited experiment, not proof of direct contact. [AUTHOR HYPOTHESIS] is a proposal; "
            "its open arrow retains a proposed direction, not an experimental confirmation. Filled arrows may denote modification or transport. "
            "Dotted colored edges + [direct?] mean that the direct molecular basis is not established.")


def scope_line_height(job: dict) -> int:
    # Conservative point-to-pixel spacing at this renderer's figure dpi=100.
    # Actual text bounds and collisions are still checked after drawing.
    return max(SCOPE_LINE_HEIGHT, math.ceil(scope_font_size(job) * (100 / 72) * 1.3 + 6))


def scope_header_height(job: dict) -> int:
    return max(SCOPE_HEADER_HEIGHT, math.ceil(scope_font_size(job) * (100 / 72) + 12))


def scope_top_clearance(job: dict, rows: list[dict]) -> int:
    if not rows:
        return 0
    normal_gap = 147 - 103  # Existing entity-description artist to the mapping anchor.
    legend_font = max(7.0, float(job.get("style", {}).get("font_size_pt", 10)) - 2)
    legend_lines = wrap_label(entity_semantics_text(), 150).count("\n") + 1
    needed_height = legend_lines * legend_font * (100 / 72) * 1.25 + 6
    return max(20, math.ceil(needed_height + 14 - normal_gap))


def scope_layout(validated: dict) -> list[dict]:
    rows = []
    for edge_id, edge in validated["edges"].items():
        for context in validated.get("scope_contexts", {}).get(edge_id, []):
            lines = wrap_label(scope_row_text(edge_id, context), SCOPE_WRAP_WIDTH).splitlines()
            rows.append({"edge_id": edge_id, "context": context, "lines": lines,
                         "group_id": scope_group_id(edge_id, context["id"]),
                         "color": arrow_style(edge)[1]})
    return rows


def scope_layout_height(rows: list[dict], job: dict) -> int:
    if not rows:
        return 0
    line_height = scope_line_height(job)
    return scope_header_height(job) + sum(len(row["lines"]) * line_height + SCOPE_ROW_GAP for row in rows)


def scope_svg_attributes(edge_id: str, context: dict, base_font_size: float) -> dict:
    """Stable semantic bindings, separate from the live displayed text."""
    return {
        "data-role": "scope-context",
        "data-edge-id": edge_id,
        "data-context-id": context["id"],
        "data-source-id": context["source_id"],
        "data-display-locator": context["display_locator"],
        "data-scope-label": context["label"],
        "data-wrap-width": str(SCOPE_WRAP_WIDTH),
        "data-font-size-pt": str(max(7.0, float(base_font_size) - 1.5)),
        "class": "scoped-condition-row",
    }


# Classification repair: keep the evidence status distinct from direction and
# directness; source adjudication, rather than sentence shape, assigns it.
def edge_label(edge: dict) -> str:
    if edge.get("label"):
        text = edge["label"]
    else:
        text = RELATION_LABELS[edge["relation"]]
        if edge.get("site"):
            text += " " + edge["site"]
    if edge.get("site") and edge["site"] not in text:
        text+=" "+edge["site"]
    text = f"{CLAIM_LABELS[edge['claim_status']]} {text}"
    if "directness" in edge.get("unresolved_aspects", []):
        text += " [direct?]"
    if edge.get("directness") == "indirect":
        text += " [indirect]"
    if edge.get("unresolved_aspects"):
        text += " ?"
    codes = sorted({ref["source_id"] for ref in edge["evidence"]})
    return f"{edge['id']}: {text} [{','.join(codes)}]"


def footer_measure(job: dict, validated: dict) -> tuple[float, int]:
    note_texts = [f"Limitation: {item}" for item in job.get("uncertainty", [])]
    note_texts += [f"Omitted: {item['candidate']} — {item['reason']}" for item in job.get("omissions", [])]
    if job.get("figure",{}).get("notes_in_ledger_only") is True:
        note_texts=[]
    note_lines = sum(wrap_label(text, 155).count("\n") + 1 for text in note_texts)
    mapping_rows = sum(math.ceil(len(mapping["entries"]) / 3) + 1 for mapping in validated["mappings"].values())
    mapping_heights = sum(43 + 22 * math.ceil(len(mapping["entries"]) / 3)
                          for mapping in validated["mappings"].values())
    scoped_rows = scope_layout(validated)
    scope_height = scope_layout_height(scoped_rows, job)
    top_clearance = scope_top_clearance(job, scoped_rows)
    # The panel and the existing legend use shared measured-type reservation.
    # Unscoped jobs retain the previous footer positions and canvas height.
    return max(209.0, 209 + top_clearance + scope_height + mapping_heights + note_lines * 20), mapping_rows


def adjacent_path_rows(validated: dict) -> dict:
    """Place each simple path in its own row without altering a biological edge."""
    nodes = validated["nodes"]
    neighbors = {node_id: set() for node_id in nodes}
    if any(c.get("kind") == "membrane" for c in validated["compartments"].values()):
        return {}
    for edge in validated["edges"].values():
        a, b = edge["source"], edge["target"]
        if nodes[a]["compartment"] != nodes[b]["compartment"] or b in neighbors[a]:
            return {}
        neighbors[a].add(b)
        neighbors[b].add(a)
        if len(neighbors[a]) > 2 or len(neighbors[b]) > 2:
            return {}
    rows = defaultdict(list)
    visited = set()
    # Prefer the author's rank as a tie-break between the two valid path orientations.
    for start in sorted(nodes, key=lambda n: (nodes[n]["rank"], n)):
        if start in visited or len(neighbors[start]) > 1:
            continue
        row = []
        current = start
        while current is not None:
            row.append(current)
            visited.add(current)
            current = next((n for n in neighbors[current] if n not in visited), None)
        rows[nodes[start]["compartment"]].append(row)
    return dict(rows) if len(visited) == len(nodes) else {}


def place_adjacent_paths(job: dict, validated: dict, rows: dict, footer_height: float) -> dict:
    font_size = float(job.get("style", {}).get("font_size_pt", 10))
    # Width and height are logical pixels at 100 dpi. Reserve both the node label
    # and the independently editable type caption, including size-mapped glyphs.
    scales = {n: 1.0 for n in validated["nodes"]}
    for mapping in validated["mappings"].values():
        if mapping["aesthetic"] == "size":
            for entry in mapping["entries"]:
                for node_id in entry["targets"]:
                    scales[node_id] = entry["aesthetic_value"]
    import arrangement
    dimensions = {}
    for n, node in validated["nodes"].items():
        dimensions[n] = arrangement.size(node,font_size,scales[n],wrap_label)
    widest = max(w * scales[n] for n, (w, h) in dimensions.items())
    tallest = max(h * scales[n] for n, (w, h) in dimensions.items())
    edge_lines = [wrap_label(edge_label(e), 36).splitlines() for e in validated["edges"].values()]
    edge_font = max(7, font_size - 1)
    label_width = max((len(line) for lines in edge_lines for line in lines), default=0) * edge_font * 1.15
    col_step = widest + label_width + 40
    row_above = max(tallest / 2, 42 + max(map(len, edge_lines), default=0) * edge_font * 1.8)
    row_pitch = row_above + tallest / 2 + 35
    longest = max(len(row) for group in rows.values() for row in group)
    width = max(1280, widest + 100 + (longest - 1) * col_step)
    band_ranges, positions = {}, {}
    top = 138
    for band in sorted(validated["compartments"].values(), key=lambda c: c["order"]):
        group = rows.get(band["id"], [])
        end = top + 56 + max(1, len(group)) * row_pitch
        band_ranges[band["id"]] = (top, end)
        for i, row in enumerate(group):
            left = (width - (len(row) - 1) * col_step) / 2
            for j, n in enumerate(row):
                w, h = dimensions[n]
                positions[n] = {"x": left + j * col_step, "y": top + 56 + row_above + i * row_pitch,
                                "width": w, "height": h}
        top = end
    height = top + footer_height
    for pos in positions.values():
        pos["y"] = height - pos["y"]
    return {"positions": positions, "width": width, "height": height, "warnings": [],
            "band_ranges": band_ranges, "routing_mode": "adjacent_paths"}


def calculate_layout(job: dict, validated: dict) -> dict:
    load_graphics()
    nodes, compartments = validated["nodes"], validated["compartments"]
    mode = job.get("figure", {}).get("layout", "auto")
    require(mode in ("auto", "ranked", "adjacent_paths"), "figure.layout must be auto, ranked, or adjacent_paths.")
    scoped_rows = scope_layout(validated)
    footer_height, mapping_rows = footer_measure(job, validated)
    n_styles=len({(arrow_style(e),e["relation"],e["claim_status"],e["direction"]=="undetermined") for e in validated["edges"].values()})
    extra=max(0,math.ceil(n_styles/3)-2)*math.ceil(float(job.get("style",{}).get("font_size_pt",10))*2.4)
    footer_height+=extra+52
    cards=[]
    if len(validated["edges"])>=3 and not (mode=="adjacent_paths" or mode=="auto" and scoped_rows and adjacent_path_rows(validated) and not validated.get("attempt")):
        line=math.ceil(max(8,float(job.get("style",{}).get("font_size_pt",10))-1)*2.14)
        for k,e in validated["edges"].items():
            pair=e["source"]+" "+("to" if e["direction"]=="source_to_target" else "and")+" "+e["target"]
            body=wrap_label(edge_label(e)+"   /   "+pair,69)
            cards.append((k,body,line*(1+body.count("\n"))+9))
        pad=sum(max(x[2] for x in cards[i:i+2]) for i in range(0,len(cards),2))+22
        footer_height+=pad
    footer = {"cards":cards,"footer_height": footer_height, "mapping_rows": mapping_rows, "scope_rows": scoped_rows,
              "scope_top_gap": 199 + extra + scope_top_clearance(job, scoped_rows),
              "scope_line_height": scope_line_height(job), "scope_header_height": scope_header_height(job)}
    if mode == "adjacent_paths" or (mode == "auto" and scoped_rows and not validated.get("attempt")):
        rows = adjacent_path_rows(validated)
        if rows:
            return {**place_adjacent_paths(job, validated, rows, footer_height), **footer}
        require(mode != "adjacent_paths", "adjacent_paths requires separate simple paths inside non-membrane bands; "
                "use ranked layout for cycles, parallel edges, cross-band edges, or nodes with over two neighbors.")
    import arrangement
    return {**arrangement.bands(job,validated,footer_height,wrap_label), **footer}


def add_node(ax, node: dict, position: dict, encoding: dict, font_size: float, zorder: int = 5):
    identifier, kind = node["id"], node["entity_type"]
    fill, stroke, _shape = NODE_STYLES[kind]
    scale, stroke_width = 1.0, 1.5
    for mapping in encoding.values():
        for entry in mapping["entries"]:
            if identifier in entry["targets"]:
                if mapping["aesthetic"] == "fill":
                    fill = entry["aesthetic_value"]
                elif mapping["aesthetic"] == "size":
                    scale = entry["aesthetic_value"]
                else:
                    stroke_width = entry["aesthetic_value"]
    x, y = position["x"], position["y"]
    width, height = position["width"] * scale, position["height"] * scale
    if kind in {"small_molecule", "cell_type"}:
        patch = Ellipse((x, y), width, height, facecolor=fill, edgecolor=stroke, linewidth=stroke_width, zorder=zorder)
    else:
        boxstyle = "round,pad=0.02,rounding_size=8" if kind in {"protein", "complex"} else "square,pad=0.02"
        patch = FancyBboxPatch((x - width / 2, y - height / 2), width, height, boxstyle=boxstyle,
                               facecolor=fill, edgecolor=stroke, linewidth=stroke_width, zorder=zorder)
    patch.set_gid(f"node-{identifier}")
    ax.add_patch(patch)
    label = ax.text(x, y + 8 * scale, wrap_label(node["label"], 22), ha="center", va="center",
                    fontsize=font_size * scale, fontstyle="italic" if kind == "gene" else "normal",
                    color="#17212B", zorder=zorder + 1, linespacing=1.12)
    label.set_gid(f"text-node-{identifier}-label")
    type_label = ax.text(x, y - height / 2 + (height*.17 if kind in {"small_molecule","cell_type"} else 9), f"{identifier} · {kind.replace('_', ' ')}", ha="center", va="bottom",
                         fontsize=max(7.2, font_size - 2), color="#4F5B66", zorder=zorder + 1)
    type_label.set_gid(f"text-node-{identifier}-type")
    return {"patch": patch, "label": label, "type_label": type_label, "width": width, "height": height}


def arrow_style(edge: dict) -> tuple[str, str, str, bool]:
    aspects = set(edge.get("unresolved_aspects", []))
    uncertain_topology = bool(aspects & {"existence", "relation", "direction"})
    color = "#6B7280" if aspects & {"existence", "relation", "direction", "sign"} else {
        "promotion": "#165B99", "activation": "#0072B2", "inhibition": "#D55E00", "binding": "#009E73",
        "degradation": "#A45A00", "translocation": "#007F7B", "transport": "#007F7B",
    }.get(edge["relation"], "#6A51A3" if edge["relation"] in MODIFICATIONS else "#3E5363")
    linestyle = (0, (4, 3)) if aspects & {"existence", "relation", "direction", "sign"} else ((0, (1, 2)) if aspects else "solid")
    if edge["claim_status"] == "author_hypothesis":
        # Keep a proposed direction visible, but never use an established filled arrow or T-bar.
        hypothesis_dash = (0, (8, 2.5))
        if edge["direction"] in {"undirected", "undetermined"}:
            return "-", "#6B7280", hypothesis_dash, True
        return "->", "#6B7280", hypothesis_dash, False
    if uncertain_topology:
        return "-", color, linestyle, True
    if edge["direction"] == "undetermined":
        return "-", "#6B7280", (0, (4, 3)), True
    if edge["relation"] == "binding" or edge["direction"] == "undirected":
        return "-", color, linestyle, False
    if edge["relation"] == "inhibition":
        return "-[", color, linestyle, False
    if "sign" in aspects or edge["relation"] == "regulation":
        return "->", color, linestyle, False
    return "-|>", color, linestyle, False


def clear_ranked_routes(fig,ax,artists,arrows,labels,edges,footer,height):
    """Route against measured text and node boxes, then reserve label positions."""
    import matplotlib.transforms as transforms
    renderer=fig.canvas.get_renderer()
    obstacles={nid:v["patch"].get_window_extent(renderer).padded(6) for nid,v in artists.items()}
    fixed=[t.get_window_extent(renderer).padded(4) for t in ax.texts if t not in labels.values() and t.get_text().strip()]
    paths={}
    pair_rad={}
    for k,a in arrows.items():
        e=edges[k]
        pair=tuple(sorted((e["source"],e["target"])))
        used=pair_rad.setdefault(pair,[])
        orientation=1 if pair[0]==e["source"] else -1
        rad0=a.get_connectionstyle().rad
        free=False
        for rad in dict.fromkeys([0,rad0,.08,-.08,.16,-.16,.24,-.24,.34,-.34,.45,-.45,.58,-.58,.72,-.72,.9,-.9]):
            if any(abs(rad*orientation-r)<.15 for r in used):
                continue
            a.set_connectionstyle(f"arc3,rad={rad}")
            path=a.get_transform().transform_path(a.get_path())
            # CLOSEPOLY dummy coordinates are not part of the drawn line.
            if path.codes is not None:
                path=type(path)(path.vertices[path.codes!=79],path.codes[path.codes!=79])
            ext=path.get_extents()
            if ext.x0<17 or ext.y0<footer+4 or ext.y1>height-125 or ext.x1>fig.bbox.x1-17:
                continue
            if any(path.intersects_bbox(box,filled=False) for n,box in obstacles.items() if n not in pair):
                continue
            if e["relation"]=="inhibition" and path.intersects_bbox(obstacles[e["target"]].padded(-3),filled=False):
                continue
            if any(path.intersects_bbox(box,filled=False) for box in fixed):
                continue
            if any(edges[old]["target"]==e["target"] and
                   np.linalg.norm(path.vertices[2]-other.vertices[2]) < (21 if "inhibition" in (e["relation"],edges[old]["relation"]) else 11)
                   for old,other in paths.items()):
                continue
            used.append(rad*orientation)
            paths[k]=path
            free=True
            break
        require(free,f"Edge {k} blocked by a node or caption. Change ranks, separate bands or split the figure.")
        for circle in ax.patches:
            if not isinstance(circle,Circle) or not (circle.get_gid() or "").startswith("edge-"+k+"-unresolved-endpoint-"):
                continue
            circle.center=ax.transData.inverted().transform(path.vertices[0 if circle.get_gid().endswith("source") else 2])
    reserved=list(obstacles.values())+fixed
    for k,t in labels.items():
        path=paths[k]
        a,b,c=path.vertices[:3]
        extent=t.get_window_extent(renderer)
        dx,dy=extent.width/2+5,extent.height/2+5
        options=[]
        for f in (.5,.34,.66,.22,.78):
            x,y=a*(1-f)**2+2*b*(1-f)*f+c*f*f
            for d in (0,14,28,44,64,84,108,132):
                for xx,yy in [(x,y+dy+5+d),(x,y-dy-5-d),(x-dx-6-d,y),(x+dx+6+d,y)]:
                    if xx-dx<22 or xx+dx>fig.bbox.x1-22 or yy-dy<footer+4 or yy+dy>height-128:
                        continue
                    bb=transforms.Bbox.from_extents(xx-dx,yy-dy,xx+dx,yy+dy)
                    if bb.count_overlaps(reserved) or any(p.intersects_bbox(bb,filled=False) for p in paths.values()):
                        continue
                    score=abs(xx-x)+abs(yy-y)+abs(f-(.22 if len(edges)>=3 else .5))*140
                    options.append((score,xx,yy,bb))
                if options and options[0][0]<d:
                    break
        require(options,f"Label {k} cannot clear routes. Reduce display text or split the panel.")
        _,xx,yy,box=min(options,key=lambda o:o[0])
        t.set_position(ax.transData.inverted().transform((xx,yy)))
        reserved.append(box)
    fig.canvas.draw()



def render_figure(job: dict, validated: dict, paths: dict) -> tuple[dict, list[str]]:
    layout_info = calculate_layout(job, validated)
    import arrangement
    positions, width, height = layout_info["positions"], layout_info["width"], layout_info["height"]
    if width*height*(float(job.get("style",{}).get("dpi",240))/100)**2>85000000:
        raise PathwayError("Over 85 MP. Lower preview DPI if permitted, or split by supported branch and retain a crosswalk.")
    layout_warnings, footer_height = layout_info["warnings"], layout_info["footer_height"]
    style = job.get("style", {})
    dpi = int(style.get("dpi", 240))
    require(72 <= dpi <= 900, "Export DPI must be between 72 and 900.")
    font_size = float(style.get("font_size_pt", 10))
    require(7 <= font_size <= 24, "font_size_pt must be between 7 and 24.")
    title = job.get("figure", {}).get("title", "Evidence-bound pathway")
    texts = [title,job.get("figure",{}).get("legend_note","")]+[str(v.get("reason","")) for v in job.get("omissions",[])]+[str(v) for v in job.get("uncertainty",[])]
    texts += [n["label"] + n["entity_type"] for n in validated["nodes"].values()]
    texts += [c["label"] for c in validated["compartments"].values()]
    texts += [edge_label(edge) for edge in validated["edges"].values()]
    texts += [entry["label"] for mapping in validated["mappings"].values() for entry in mapping["entries"]]
    texts += [scope_row_text(row["edge_id"], row["context"]) for row in layout_info["scope_rows"]]
    texts += [ref["locator"] for e in validated["edges"].values() for ref in e["evidence"]]
    font_name, font_path = choose_font(style, texts)
    plt.rcParams.update({"font.family": font_name, "font.size": font_size, "svg.fonttype": "none",
                         "svg.hashsalt": "evidencebound-pathway-v1", "pdf.fonttype": 42, "ps.fonttype": 42,
                         "axes.unicode_minus": False, "text.parse_math": False})
    fig = plt.figure(figsize=(width / 100, height / 100), dpi=100, facecolor="white")
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, width)
    ax.set_ylim(0, height)
    ax.axis("off")
    title_artist = ax.text(28, height - 17, wrap_label(title, 84), ha="left", va="top", fontsize=font_size + 4,
                           fontweight="bold", color="#17212B", zorder=8)
    title_artist.set_gid("annotation-title")
    subtitle_text = ("Condition/source rows below bind scope qualifiers and short locators to their edge IDs; complete evidence is in the ledgers."
                     if layout_info["scope_rows"] else
                     "Each edge shows its registry ID and source IDs; precise locators and excerpts are in the accompanying ledgers.")
    subtitle = ax.text(28, height - 100, subtitle_text,
                       ha="left", va="center", fontsize=font_size - 1, color="#52616B", zorder=8)
    subtitle.set_gid("annotation-subtitle")
    ordered_compartments = sorted(validated["compartments"].values(), key=lambda c: c["order"])
    band_ranges = layout_info["band_ranges"]
    for index, compartment in enumerate(ordered_compartments):
        upper_from_top, lower_from_top = band_ranges[compartment["id"]]
        y_bottom, band_height = height - lower_from_top, lower_from_top - upper_from_top
        unresolved = compartment.get("kind") == "unresolved"
        face = "#F4F4F4" if unresolved else ("#EAF7FA" if index % 2 == 0 else "#FFFFFF")
        band = Rectangle((16, y_bottom), width - 32, band_height, facecolor=face,
                         edgecolor="#9BAAB4" if compartment.get("kind") != "membrane" else "#007F7B",
                         linewidth=2.4 if compartment.get("kind") == "membrane" else 0.8,
                         linestyle=(0, (3, 3)) if unresolved else "solid", zorder=0)
        band.set_gid(f"compartment-{compartment['id']}")
        ax.add_patch(band)
        label = ax.text(28, y_bottom + band_height - 16, compartment["label"], ha="left", va="top",
                        fontsize=font_size, fontweight="bold", color="#425563", zorder=1)
        label.set_gid(f"text-compartment-{compartment['id']}-label")
    artists = {}
    for node_id, node in validated["nodes"].items():
        artists[node_id] = add_node(ax, node, positions[node_id], validated["mappings"], font_size)
    pair_members = defaultdict(list)
    for edge in validated["edges"].values():
        pair_members[tuple(sorted((edge["source"], edge["target"])))].append(edge)
    expected_ids = ["annotation-title", "annotation-subtitle"]
    for node_id, node_artists in artists.items():
        expected_ids.extend([f"node-{node_id}", f"text-node-{node_id}-label", f"text-node-{node_id}-type"])
    expected_ids += [f"compartment-{cid}" for cid in validated["compartments"]]
    edge_labels={}
    adjacent = layout_info["routing_mode"] == "adjacent_paths"
    route_artists = {}
    for edge_id, edge in validated["edges"].items():
        source, target = artists[edge["source"]], artists[edge["target"]]
        pair = tuple(sorted((edge["source"], edge["target"])))
        group = pair_members[pair]
        slot = group.index(edge)
        s_pos, t_pos = positions[edge["source"]], positions[edge["target"]]
        same_level = abs(s_pos["y"] - t_pos["y"]) < 3
        backward = s_pos["x"] > t_pos["x"]
        if adjacent:
            rad = 0.0
        elif backward:
            rad = -(0.18 + 0.085 * slot)
        elif not same_level:
            rad = 0.16 + 0.07 * slot
        else:
            rad = (slot - (len(group) - 1) / 2) * 0.15
        if not backward and same_level and len(group) == 1:
            rad = 0.0
        # Slot-dependent curves separate forward loops and parallel binding/regulatory edges.
        style_arrow, color, line_style, endpoints = arrow_style(edge)
        arrow = FancyArrowPatch((s_pos["x"], s_pos["y"]), (t_pos["x"], t_pos["y"]),
                                patchA=source["patch"], patchB=target["patch"], shrinkA=5, shrinkB=13 if style_arrow=="-[" else 6,
                                arrowstyle="-[,widthB=0.85,lengthB=0" if style_arrow=="-[" else style_arrow, mutation_scale=9 if edge["relation"] == "inhibition" else 16,
                                linewidth=1.8, color=color, linestyle=line_style,
                                connectionstyle=f"arc3,rad={rad}", zorder=3)
        arrow.set_gid(f"edge-{edge_id}")
        ax.add_patch(arrow)
        route_artists[edge_id] = arrow
        expected_ids.append(f"edge-{edge_id}")
        if endpoints or edge.get("direction") == "undetermined":
            # An undetermined direction is symmetric; a proposed oriented association gets only its proposed target marker.
            endpoint_specs = [("target", t_pos, target, 1)]
            if edge.get("direction") == "undetermined":
                endpoint_specs.insert(0, ("source", s_pos, source, -1))
            dx, dy = t_pos["x"] - s_pos["x"], t_pos["y"] - s_pos["y"]
            length = max(1.0, math.hypot(dx, dy))
            for role, position, artist, sign in endpoint_specs:
                center = (position["x"] - sign * dx / length * (artist["width"] / 2 + 5),
                          position["y"] - sign * dy / length * (artist["height"] / 2 + 5))
                circle = Circle(center, 5, facecolor="white", edgecolor=color, linewidth=1.4, zorder=4)
                circle.set_gid(f"edge-{edge_id}-unresolved-endpoint-{role}")
                ax.add_patch(circle)
                expected_ids.append(circle.get_gid())
        dx, dy = t_pos["x"] - s_pos["x"], t_pos["y"] - s_pos["y"]
        label_x = (s_pos["x"] + t_pos["x"]) / 2 + rad * dy * 0.65
        label_y = (s_pos["y"] + t_pos["y"]) / 2 - rad * dx * 0.65
        if adjacent:
            # Reserve the bar half-height (one mutation unit) in the same
            # logical pixels as the canvas. Final extents are checked after draw.
            label_y += (arrow.get_mutation_scale() * fig.dpi / 72 + 8
                        if style_arrow == "-[" else 12)
        elif rad == 0:
            label_y += 58  # Keep forward labels above nodes, not in the narrow gap between their boxes.
        else:
            label_y += 5 if not backward else (-5 - slot * 22)
        label = ax.text(label_x, label_y, (edge_id if layout_info["cards"] else wrap_label(edge_label(edge), 36)), ha="center", va="bottom" if adjacent else "center",
                        fontsize=max(7, font_size - 1), color=color, zorder=7, linespacing=1.12,
                        bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.9, "pad": 1.5})
        label.set_gid(f"text-edge-{edge_id}-label")
        edge_labels[edge_id]=label
        expected_ids.append(label.get_gid())
    # Use exactly the same strokes and endpoints as the current edge set.
    # Draw the same mark at the target end, never a centered tick.
    from matplotlib.legend_handler import HandlerBase
    class EndpointKey(HandlerBase):
        def create_artists(self,legend,orig,xdescent,ydescent,width,height,fontsize,trans):
            tip,col,ls,circle,pair=orig.figure_symbol
            x,y=-xdescent,height*.5-ydescent
            end=x+width
            path=FancyArrowPatch((x,y),(end,y),arrowstyle="-[,widthB=.52,lengthB=0" if tip=="-[" else tip,
                                 shrinkA=0,shrinkB=0,mutation_scale=fontsize,linewidth=1.5,
                                 linestyle=ls,color=col,transform=trans)
            marks=[path]
            if circle:
                for px in ([x,end] if pair else [end]):
                    marks.append(Circle((px,y),fontsize*.23,edgecolor=col,facecolor="white",transform=trans))
            return marks
    handles=[]
    unique={}
    for e in validated["edges"].values():
        tip,col,ls,circle=arrow_style(e)
        key=(tip,col,ls,circle,e["relation"],e["claim_status"],e["direction"]=="undetermined")
        unique.setdefault(key,[]).append(e["id"])
    for (tip,col,ls,circle,relation,claim,pair),ids in unique.items():
        marker="o" if circle else {"->":">","-|>":">","-":"None","-[":"|"}[tip]
        descriptor=relation+" / "+{"author_hypothesis":"proposed","supported_direction":"supported",
                                    "observed_association":"observed"}[claim]
        handles.append(Line2D([0],[0],color=col,lw=1.8,ls=ls,marker=marker,markevery=[-1],
                             markerfacecolor="white" if tip=="->" or circle else col,
                             markersize=12 if marker=="|" else 6,label=descriptor))
        handles[-1].figure_symbol=(tip,col,ls,circle,pair)
    if not handles:
        handles=[Line2D([0],[0],color="none",label="No interactions asserted")]
    extra_legend=max(0,math.ceil(len(handles)/3)-2)*math.ceil(font_size*2.4)
    legend = ax.legend(handles=handles,handler_map={h:EndpointKey() for h in handles if hasattr(h,"figure_symbol")}, loc="upper left", bbox_to_anchor=(24 / width, (footer_height - 40) / height),
                       ncol=3, frameon=False, fontsize=max(7, font_size - 1), handletextpad=0.5, columnspacing=1.5,
                       borderaxespad=0)
    legend.set_gid("legend-relations")
    expected_ids.append("legend-relations")
    legend_title = ax.text(24, footer_height - 18, "Entity / edge semantics", fontsize=font_size - 0.5,
                           fontweight="bold", color="#344955", va="top")
    legend_title.set_gid("legend-title")
    expected_ids.append("legend-title")
    entity_text = job.get("figure",{}).get("legend_note") or entity_semantics_text()
    entity = ax.text(24, footer_height - 103 - extra_legend, wrap_label(entity_text, 150), fontsize=max(7, font_size - 2),
                     color="#52616B", va="top", linespacing=1.25)
    entity.set_gid("legend-entities")
    expected_ids.append("legend-entities")
    mapping_cursor = footer_height - layout_info["scope_top_gap"]
    cards=layout_info["cards"]
    if cards:
        for i in range(0,len(cards),2):
            for j,(k,body,_) in enumerate(cards[i:i+2]):
                item=ax.text(24+j*(width-48)/2,mapping_cursor,body,va="top",fontsize=max(8,font_size-1),
                             color="#263D51",linespacing=1.18)
                item.set_gid("annotation-key-"+k)
                expected_ids.append(item.get_gid())
            mapping_cursor-=max(x[2] for x in cards[i:i+2])
        mapping_cursor-=22
    for mapping in validated["mappings"].values():
        mapping_title = ax.text(24, mapping_cursor, mapping["legend_title"], fontsize=max(7, font_size - 2),
                                fontweight="bold", color="#344955", va="top")
        mapping_title.set_gid(f"legend-data-{mapping['id']}-title")
        expected_ids.append(mapping_title.get_gid())
        for index, entry in enumerate(mapping["entries"]):
            column, row = index % 3, index // 3
            x = 24 + column * (width - 48) / 3
            y = mapping_cursor - 31 - row * 22
            suffix = ""
            if mapping["aesthetic"] == "fill":
                swatch = Rectangle((x, y - 6), 12, 12, facecolor=entry["aesthetic_value"], edgecolor="#555555", linewidth=0.5)
                ax.add_patch(swatch)
            elif mapping["aesthetic"] == "size":
                swatch = Circle((x + 6, y), 5 * math.sqrt(entry["aesthetic_value"]), facecolor="#DCEEFF", edgecolor="#0072B2")
                ax.add_patch(swatch)
                suffix = f"; linear-size ×{entry['aesthetic_value']}"
            else:
                swatch = Line2D([x, x + 12], [y, y], color="#3E5363", linewidth=entry["aesthetic_value"])
                ax.add_line(swatch)
                suffix = f"; {entry['aesthetic_value']} pt"
            swatch.set_gid(f"legend-data-{mapping['id']}-swatch-{index}")
            swatch_label = ax.text(x + 19, y, f"{entry['label']}: {entry['source_value']}{suffix}", fontsize=max(7, font_size - 2),
                                   color="#344955", va="center")
            swatch_label.set_gid(f"legend-data-{mapping['id']}-label-{index}")
            expected_ids.extend([swatch.get_gid(), swatch_label.get_gid()])
        mapping_cursor -= 31 + (len(mapping["entries"]) + 2) // 3 * 22 + 12
    scope_cursor = mapping_cursor
    if layout_info["scope_rows"]:
        scope_title = ax.text(24, scope_cursor,
                              "Condition and source bindings · edge ID · context ID · qualifier [source; original locator]",
                              fontsize=max(7, font_size - 1.5), fontweight="bold", color="#344955", va="top")
        scope_title.set_gid("annotation-scope-contexts-title")
        expected_ids.append(scope_title.get_gid())
        scope_cursor -= layout_info["scope_header_height"]
        for row in layout_info["scope_rows"]:
            scope_label = ax.text(24, scope_cursor, "\n".join(row["lines"]),
                                  fontsize=max(7, font_size - 1.5), color=row["color"],
                                  va="top", linespacing=1.3, zorder=7)
            scope_label.set_gid(row["group_id"])
            expected_ids.append(scope_label.get_gid())
            scope_cursor -= len(row["lines"]) * layout_info["scope_line_height"] + SCOPE_ROW_GAP
    note_texts = [f"Limitation: {item}" for item in job.get("uncertainty", [])]
    note_texts += [f"Omitted: {item['candidate']} — {item['reason']}" for item in job.get("omissions", [])]
    if job.get("figure",{}).get("notes_in_ledger_only") is True:
        note_texts=[]
    notes_y = scope_cursor - 42
    notes = ax.text(24, notes_y, wrap_label("\n".join(note_texts), 155), fontsize=max(7, font_size - 2),
                    color="#5B626A", va="top", linespacing=1.3)
    notes.set_gid("annotation-limitations")
    if notes.get_text().strip():
        expected_ids.append("annotation-limitations")
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    if not adjacent and route_artists:
        clear_ranked_routes(fig,ax,artists,route_artists,edge_labels,validated["edges"],footer_height,height)
    bounds_audit=arrangement.check(fig,ax,layout_info,validated,artists,route_artists,edge_labels)
    figure_box = fig.bbox
    visible_texts = [artist for artist in fig.findobj(match=Text)
                     if artist.get_visible() and artist.get_text().strip()]
    clipped = []
    collisions = []
    text_bounds = {}
    for artist in visible_texts:
        bounds = artist.get_window_extent(renderer=renderer)
        text_bounds[artist] = bounds
        if bounds.x0 < figure_box.x0 - 1 or bounds.y0 < figure_box.y0 - 1 or bounds.x1 > figure_box.x1 + 1 or bounds.y1 > figure_box.y1 + 1:
            clipped.append(artist.get_gid() or artist.get_text()[:50])
    for index, first in enumerate(visible_texts):
        for second in visible_texts[index + 1:]:
            a, b = text_bounds[first], text_bounds[second]
            overlap_x, overlap_y = min(a.x1, b.x1) - max(a.x0, b.x0), min(a.y1, b.y1) - max(a.y0, b.y0)
            if overlap_x > 1 and overlap_y > 1 and overlap_x * overlap_y > 4:
                bbox = lambda value: [round(float(item), 2) for item in (value.x0, value.y0, value.x1, value.y1)]
                collisions.append({"first_id": first.get_gid() or first.get_text()[:35], "first_bbox": bbox(a),
                                   "second_id": second.get_gid() or second.get_text()[:35], "second_bbox": bbox(b),
                                   "overlap_area": round(overlap_x * overlap_y, 2)})
    require(not clipped, f"Text extends beyond the canvas: {clipped}; increase layout rather than crop a mechanism label.")
    if adjacent:
        # Inspect the actual arrow artist (including its terminal mark) in display
        # coordinates, after glyph scaling and text placement.
        for edge_id, arrow in route_artists.items():
            edge = validated["edges"][edge_id]
            # Every path in this mode is horizontal. Its tight display bbox also
            # covers the open/filled tip or bar, without the backend's dummy
            # CLOSEPOLY vertex used to terminate a filled arrowhead.
            route_box = arrow.get_window_extent(renderer)
            for n, node_artist in artists.items():
                if n not in (edge["source"], edge["target"]):
                    require(not route_box.overlaps(node_artist["patch"].get_window_extent(renderer)),
                            f"Route {edge_id} intersects unrelated node {n}.")
            for text, bounds in text_bounds.items():
                require(not route_box.overlaps(bounds.padded(2)),
                        f"Route {edge_id} intersects visible text: {text.get_gid() or text.get_text()[:40]}.")
    require(not collisions, "Visible text collisions detected; split a dense figure or adjust layout without deleting evidence: "
                            + json.dumps(collisions[:20], ensure_ascii=False))
    with io.BytesIO() as raw_svg:
        try:
            fig.savefig(raw_svg, format="svg", metadata={"Date": None, "Creator": "pathway_tool.py"})
            fig.savefig(paths["png"], format="png", dpi=dpi, facecolor="white")
            fig.savefig(paths["pdf"], format="pdf", metadata={"Creator": "pathway_tool.py", "Title": title})
        finally:
            plt.close(fig)
        raw_svg.seek(0)
        layerize_svg(raw_svg, paths["svg"], layout_info["scope_rows"], font_size)
        delivery.bind(paths["svg"],validated)
    details = png_details(paths["png"])
    require(details["nonwhite_fraction"] > 0.001 and details["pixel_std"] > 0.1, "PNG preview is blank or nearly blank.")
    layout = {node_id: {key: value for key, value in position.items()} for node_id, position in positions.items()}
    return {"width_px_logical": width, "height_px_logical": height, "positions": layout, "band_ranges":band_ranges, "geometry":bounds_audit,
            "routing_mode": layout_info["routing_mode"],
            "checked_clearance_edges": list(route_artists),
            "expected_svg_ids": expected_ids, "font_family": font_name, "font_path": font_path,
            "scope_row_count": len(layout_info["scope_rows"]),
            "dpi": dpi, "png": details, "warnings": layout_warnings}, expected_ids


def layerize_svg(source: io.BytesIO, destination: Path, scope_rows: list[dict] | None = None,
                 base_font_size: float = 10.0) -> None:
    """Add layers and explicit scope bindings without changing artist geometry."""
    namespaces = []
    for _, item in ET.iterparse(source, events=("start-ns",)):
        if item not in namespaces:
            namespaces.append(item)
    for prefix, uri in namespaces:
        ET.register_namespace(prefix, uri)
    ET.register_namespace("inkscape", "http://www.inkscape.org/namespaces/inkscape")
    source.seek(0)
    tree = ET.parse(source)
    root = tree.getroot()
    by_id = defaultdict(list)
    for element in root.iter():
        if element.get("id"):
            by_id[element.get("id")].append(element)
    for row in scope_rows or []:
        matched = by_id.get(row["group_id"], [])
        require(len(matched) == 1 and matched[0].tag.rsplit("}", 1)[-1] == "g",
                f"Expected exactly one SVG text group for scope {row['group_id']}.")
        for key, value in scope_svg_attributes(row["edge_id"], row["context"], base_font_size).items():
            matched[0].set(key, value)
    parent_map = {child: parent for parent in root.iter() for child in parent}
    groups = defaultdict(list)
    for element in root.iter():
        identifier = element.attrib.get("id", "")
        for prefix, name in (("compartment-", "compartments"), ("text-compartment-", "compartments"),
                             ("edge-", "relations"), ("text-edge-", "edge-labels"),
                             ("node-", "entities"), ("text-node-", "entities"),
                             ("legend-", "legend"), ("annotation-", "annotations")):
            if identifier.startswith(prefix):
                groups[(parent_map[element], name)].append(element)
                break
    for (parent, name), elements in groups.items():
        first_index = min(list(parent).index(element) for element in elements)
        layer = ET.Element("g", {"id": f"layer-{name}", "class": "semantic-layer"})
        layer.set("{http://www.inkscape.org/namespaces/inkscape}groupmode", "layer")
        layer.set("{http://www.inkscape.org/namespaces/inkscape}label", name)
        for element in elements:
            parent.remove(element)
            layer.append(element)
        parent.insert(first_index, layer)
    # Connector paths stay below entity boxes, while each edge label and its existing
    # background must be painted above entities, matching the raster/PDF z-order.
    # Move the existing group (never clone its text or alter coordinates/geometry).
    layer_parents = {child: parent for parent in root.iter() for child in parent}
    for edge_label_layer in [element for element in root.iter()
                             if element.attrib.get("id") == "layer-edge-labels"]:
        if edge_label_layer in layer_parents:
            parent = layer_parents[edge_label_layer]
            parent.remove(edge_label_layer)
            parent.append(edge_label_layer)
    tree.write(destination, encoding="utf-8", xml_declaration=True, short_empty_elements=True)
    reparsed = ET.parse(destination).getroot()
    ids = [element.attrib["id"] for element in reparsed.iter() if element.attrib.get("id")]
    require(len(ids) == len(set(ids)), "Layered SVG contains duplicate element IDs.")


def artifact_paths(out_dir: Path, stem: str) -> dict:
    return {"svg": out_dir / f"{stem}.svg", "png": out_dir / f"{stem}.png", "pdf": out_dir / f"{stem}.pdf",
            "provenance": out_dir / f"{stem}.provenance.json", "report": out_dir / f"{stem}.render_report.json",
            "reproduce": out_dir / f"{stem}.reproduce.job.json", "result": out_dir / "result.json",
            "sources": out_dir / f"{stem}.sources.tsv", "nodes": out_dir / f"{stem}.nodes.tsv",
            "edges": out_dir / f"{stem}.edges.tsv", "mappings": out_dir / f"{stem}.data_mappings.tsv",
            "omissions": out_dir / f"{stem}.omissions.tsv"}


def write_tsv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter="\t", extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_ledgers(job: dict, validated: dict, paths: dict, source_records: dict) -> None:
    write_tsv(paths["sources"], ["source_id", "title", "version", "doi", "url", "path", "sha256", "file_checked"],
              [{"source_id": key, **value, **source_records[key]} for key, value in validated["sources"].items()])
    write_tsv(paths["nodes"], ["node_id", "label", "entity_type", "compartment", "rank", "state", "source_nomenclature",
                              "canonical_identifier", "entity_evidence", "localization_evidence"],
              [{"node_id": key, "label": value["label"], "entity_type": value["entity_type"],
                "compartment": value["compartment"], "rank": value["rank"], "state": value.get("state", ""),
                "source_nomenclature": value.get("nomenclature_note", ""),
                "canonical_identifier": value.get("canonical_identifier", ""),
                "entity_evidence": refs_json(value["evidence"]),
                "localization_evidence": refs_json(value.get("localization_evidence", []))}
               for key, value in validated["nodes"].items()])
    edge_columns = ["edge_id", "source_node_id", "source_label", "target_node_id", "target_label",
                    "relation", "direction", "claim_status", "directness", "unresolved_aspects", "uncertainty", "evidence"]
    if validated["scope_contexts"]:
        edge_columns.append("scope_contexts")
    write_tsv(paths["edges"], edge_columns,
              [{"edge_id": key, "source_node_id": value["source"],
                "source_label": validated["nodes"][value["source"]]["label"], "target_node_id": value["target"],
                "target_label": validated["nodes"][value["target"]]["label"], "relation": value["relation"],
                "direction": value["direction"], "claim_status": value["claim_status"], "directness": value.get("directness", "not_determined"),
                "unresolved_aspects": ";".join(value.get("unresolved_aspects", [])),
                "uncertainty": value.get("uncertainty", ""), "evidence": refs_json(value["evidence"]),
                "scope_contexts": refs_json(validated["scope_contexts"].get(key, []))}
               for key, value in validated["edges"].items()])
    write_tsv(paths["mappings"], ["mapping_id", "aesthetic", "legend_title", "node_ids", "source_value", "visual_value", "legend_label", "evidence"],
              [{"mapping_id": key, "aesthetic": value["aesthetic"], "legend_title": value["legend_title"],
                "node_ids": ";".join(entry["targets"]), "source_value": entry["source_value"],
                "visual_value": entry["aesthetic_value"], "legend_label": entry["label"], "evidence": refs_json(entry["evidence"])}
               for key, value in validated["mappings"].items() for entry in value["entries"]])
    write_tsv(paths["omissions"], ["candidate", "reason", "evidence"],
              [{**item, "evidence": refs_json(item["evidence"])} for item in job.get("omissions", [])])


def source_hashes(sources: dict, job_dir: Path) -> dict:
    records = {}
    for source_id, source in sources.items():
        record = {"file_checked": False, "sha256": ""}
        if source.get("path"):
            path = Path(source["path"])
            if not path.is_absolute():
                path = job_dir / path
            if path.is_file():
                path = path.resolve()
                actual = sha256_file(path)
                if source.get("sha256"):
                    require(actual == source["sha256"], f"Source hash mismatch for {source_id}: {path}")
                record = {"path": str(path), "file_checked": True, "sha256": actual}
            elif source.get("required_local_file"):
                raise PathwayError(f"Required local source is missing for {source_id}: {path}")
        records[source_id] = record
    return records


def verify_artifacts(provenance: dict, base_dir: Path) -> dict:
    require(all(Path(value).name==value for value in provenance["artifacts"].values()),"Artifact names must be local.")
    paths = {key: base_dir / relative for key, relative in provenance["artifacts"].items()}
    checks = []

    def check(name: str, passed: bool, **details):
        checks.append({"name": name, "passed": bool(passed), **details})

    for key in ("svg", "png", "pdf", "provenance", "sources", "nodes", "edges", "mappings", "omissions", "reproduce"):
        path = paths[key]
        check(f"exists:{key}", path.is_file(), path=path.name)
        if path.is_file():
            check(f"sha256:{key}", path == paths["provenance"] or sha256_file(path) == provenance["sha256"][key],
                  actual=sha256_file(path), expected=provenance["sha256"].get(key))
    if "bindings" in paths:
        for key in provenance["sha256"]:
            if key=="bindings" or "." in key:
                check("file:"+key,paths[key].is_file() and sha256_file(paths[key])==provenance["sha256"][key])
        original=provenance["job"]
        if paths["bindings"].is_file():
            ledger=read_json(paths["bindings"])
            check("binding_ledger_consistent",ledger["references"]==materials.resolve(copy.deepcopy(original),base_dir))
            check("panel_ledger_consistent",json.dumps(ledger["panels"],sort_keys=True)==json.dumps(provenance["layout"]["columns"],sort_keys=True))
        if original.get("figure",{}).get("column_views",False):
            projected=columns.panel_data(original,arrow_style,RELATION_LABELS)
            for mm in (85,178):
                seen=[]
                for sheet in provenance["layout"]["columns"]:
                    if sheet["mm"]!=mm: continue
                    seen.extend(sheet["edges"])
                    file=paths[sheet["name"]+".svg"]
                    if not file.is_file(): continue
                    root=ET.parse(file).getroot()
                    groups={g.get("id"):g for g in root.iter()}
                    check("print_width:"+sheet["name"],abs(float(root.get("width").rstrip("pt"))*25.4/72-mm)<.01)
                    for r in sheet["edges"]:
                        g=groups.get("arrow-"+r["edge"])
                        check("panel_binding:"+str(mm)+":"+r["edge"], g is not None and
                            g.get("data-claim")==r["symbol"]["claim"] and g.get("data-evidence")==r["cite"]
                            and g.get("data-source")==r["source"] and g.get("data-target")==r["target"]
                            and json.loads(g.get("data-scope","[]"))==r["contexts"])
                check("panel_coverage:"+str(mm),json.dumps(seen,sort_keys=True)==json.dumps(projected,sort_keys=True))
    scope_error = None
    try:
        scope_rows = scope_layout(validate_job(provenance["job"]))
    except (PathwayError, ValueError, KeyError, TypeError) as exc:
        scope_rows, scope_error = [], str(exc)
    check("scope_declarations_valid", scope_error is None, error=scope_error)
    svg_path = paths["svg"]
    svg_text = ""
    if svg_path.is_file():
        root = ET.parse(svg_path).getroot()
        svg_text = re.sub(r"\s+", " ", " ".join("".join(element.itertext()) for element in root.iter()
                                                if element.tag.rsplit("}", 1)[-1] == "text"))
        ids = [element.attrib["id"] for element in root.iter() if element.attrib.get("id")]
        required = set(provenance["layout"]["expected_svg_ids"])
        check("svg_ids_unique", len(ids) == len(set(ids)), count=len(ids))
        check("all_semantic_svg_ids_present", required <= set(ids), missing=sorted(required - set(ids)))
        for row in scope_rows:
            context = row["context"]
            matches = [element for element in root.iter() if element.get("id") == row["group_id"]]
            present = len(matches) == 1
            check(f"scope_group_present:{context['id']}", present, expected=row["group_id"])
            if not present:
                continue
            group = matches[0]
            expected_attributes = scope_svg_attributes(
                row["edge_id"], context, provenance["job"].get("style", {}).get("font_size_pt", 10))
            mismatches = {key: {"expected": value, "actual": group.get(key)}
                          for key, value in expected_attributes.items() if group.get(key) != value}
            check(f"scope_binding_metadata:{context['id']}", not mismatches, mismatches=mismatches)
            actual_lines = ["".join(element.itertext()) for element in group.iter()
                            if element.tag.rsplit("}", 1)[-1] == "text"]
            check(f"scope_visible_text:{context['id']}", actual_lines == row["lines"],
                  expected=row["lines"], actual=actual_lines)
        actual_scope_groups = [element for element in root.iter()
                               if element.get("data-role") == "scope-context"]
        check("scope_groups_have_no_unrecorded_rows", len(actual_scope_groups) == len(scope_rows),
              actual=len(actual_scope_groups), expected=len(scope_rows))
        semantic_layer_names = {f"layer-{name}" for name in ("compartments", "entities", "relations", "legend", "annotations")}
        if provenance["job"]["edges"]:
            semantic_layer_names.add("layer-edge-labels")
        check("named_semantic_layers_present", semantic_layer_names <= set(ids), missing=sorted(semantic_layer_names - set(ids)))
        if provenance["job"]["edges"]:
            by_id = {element.attrib["id"]: element for element in root.iter() if element.attrib.get("id")}
            parent_map = {child: parent for parent in root.iter() for child in parent}
            layer_order = {}
            for layer_name in ("relations", "entities", "edge-labels"):
                layer = by_id.get(f"layer-{layer_name}")
                if layer is not None and layer in parent_map:
                    layer_order[layer_name] = (parent_map[layer], list(parent_map[layer]).index(layer))
            order_ok = (len(layer_order) == 3 and len({id(parent) for parent, index in layer_order.values()}) == 1 and
                        layer_order["edge-labels"][1] > max(layer_order["relations"][1], layer_order["entities"][1]))
            check("edge_labels_above_paths_and_entities", order_ok,
                  sibling_order={name: index for name, (parent, index) in layer_order.items()})
            top_label_layer = by_id.get("layer-edge-labels")
            top_label_ids = ({element.attrib["id"] for element in top_label_layer.iter() if element.attrib.get("id")}
                             if top_label_layer is not None else set())
            expected_edge_labels = {identifier for identifier in required if identifier.startswith("text-edge-")}
            check("all_edge_labels_in_top_layer", expected_edge_labels <= top_label_ids,
                  missing=sorted(expected_edge_labels - top_label_ids))
        check("no_raster_substitute", not any(element.tag.rsplit("}", 1)[-1] == "image" for element in root.iter()))
        text_count = sum(element.tag.rsplit("}", 1)[-1] == "text" for element in root.iter())
        node_count = len(provenance["job"]["nodes"])
        check("live_svg_text", text_count >= node_count, text_elements=text_count, node_count=node_count)
    if paths["png"].is_file():
        details = png_details(paths["png"])
        expected = provenance["export"]
        width_ok = abs(details["width_px"] - round(expected["logical_width"] / 100 * expected["dpi"])) <= 1
        height_ok = abs(details["height_px"] - round(expected["logical_height"] / 100 * expected["dpi"])) <= 1
        check("png_dimensions_match", width_ok and height_ok, actual=details)
        check("png_not_blank", details["nonwhite_fraction"] > 0.001 and details["pixel_std"] > 0.1)
        if details["dpi_from_chunk"] is not None:
            check("png_dpi_matches", abs(details["dpi_from_chunk"] - expected["dpi"]) < 0.2, actual=details["dpi_from_chunk"])
    if paths["pdf"].is_file():
        raw = paths["pdf"].read_bytes()
        check("real_pdf_signature_and_eof", raw.startswith(b"%PDF-") and b"%%EOF" in raw[-2048:], bytes=len(raw))
    for source_id, record in provenance.get("source_files", {}).items():
        if record.get("file_checked"):
            source_path = Path(record.get("path", ""))
            check(f"source_retained:{source_id}", source_path.is_file(), path=str(source_path))
            if source_path.is_file():
                actual_hash = sha256_file(source_path)
                check(f"source_hash_unchanged:{source_id}", actual_hash == record.get("sha256"), actual=actual_hash)
    check("exists:result", paths["result"].is_file(), path=paths["result"].name)
    job = provenance["job"]
    check("job_schema_current", job.get("schema_version") == JOB_SCHEMA, actual=job.get("schema_version"), expected=JOB_SCHEMA)
    for edge in job["edges"]:
        edge_id, claim_status = edge["id"], edge.get("claim_status")
        check(f"edge_registered_with_evidence:{edge_id}", bool(edge.get("evidence")) and
              edge["source"] in {node["id"] for node in job["nodes"]} and edge["target"] in {node["id"] for node in job["nodes"]})
        check(f"edge_claim_status_recorded:{edge_id}", claim_status in CLAIM_LABELS, actual=claim_status)
        visible_claim = f"{edge_id}: {CLAIM_LABELS.get(claim_status, '')}"
        check(f"edge_claim_status_visible_in_svg:{edge_id}",
              claim_status in CLAIM_LABELS and visible_claim in svg_text, expected_visible_text=visible_claim)
    missing_reference_ids = []
    registered_sources = {source["id"] for source in job["sources"]}
    for kind in ("nodes", "edges", "compartments"):
        for item in job[kind]:
            for ref in item.get("evidence", []) + item.get("localization_evidence", []):
                if ref.get("source_id") not in registered_sources:
                    missing_reference_ids.append(f"{kind}:{item['id']}:{ref.get('source_id')}")
    check("evidence_references_resolve", not missing_reference_ids, issues=missing_reference_ids)
    if paths["result"].is_file():
        result = read_json(paths["result"])
        try:
            found=delivery.check(result,base_dir,paths["report"].name if not paths["report"].exists() and provenance.get("_staging") else None)
            check("open_declared_files",True,files=found)
        except Exception as exc:
            check("open_declared_files",False,error=str(exc))
        try:
            check_result_contract(job, result)
            check("original_result_contract_complete", True)
        except ValueError as exc:
            check("original_result_contract_complete", False, error=str(exc))
        check("result_case_id_matches", result.get("case_id") == job["case_id"])
    return {"schema_version": "evidencebound-pathway-verification/v2", "tool_version": TOOL_VERSION,
            "status": "passed" if all(item["passed"] for item in checks) else "failed", "checks": checks,
            "scientific_and_visual_review_required": True,
            "mechanical_limit": "These checks cannot substitute for re-reading each cited source and inspecting actual PNG/PDF pixels."}


def render(job_path: Path, out_dir: Path, overwrite: bool) -> None:
    import tempfile
    out_dir.mkdir(parents=True,exist_ok=True)
    job=read_json(job_path)
    stem=job.get("output_stem","pathway")
    require(isinstance(stem,str) and ID_RE.fullmatch(stem),"Invalid output stem")
    current=out_dir/"result.json"
    if current.exists():
        prior=read_json(current)
        require(prior.get("case_id")==job.get("case_id"),"A different case occupies the destination")
        require(overwrite or prior.get("_scaffold",{}).get("status")=="partial","Use a fresh destination or --overwrite")
    with tempfile.TemporaryDirectory(dir=out_dir.parent,prefix=".render-") as tmp:
        stage=Path(tmp)
        build(job_path,stage,overwrite,out_dir)
        protected={job_path.resolve()} | {(job_path.parent/s["path"]).resolve() for s in job.get("sources",[]) if s.get("path")}
        require(not any((out_dir/f.name).resolve() in protected for f in stage.iterdir()),"Use a directory separate from inputs.")
        delivery.commit(stage,out_dir,overwrite)
    print(json.dumps({"status":"passed","result":str(current),"report":str(out_dir/(stem+".render_report.json"))},ensure_ascii=False))


def build(job_path, out_dir, overwrite, destination):
    job = read_json(job_path)
    matches=materials.resolve(job,job_path.parent)
    validated = validate_job(job)
    result = copy.deepcopy(job.get("result"))
    require(isinstance(result, dict), "Populate job.result using all actual output_contract fields before rendering.")
    check_result_contract(job, result)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = job.get("output_stem", "pathway")
    paths = artifact_paths(out_dir, stem)
    require(all(path.is_absolute() for path in paths.values()), "Output paths must resolve to an explicit directory.")
    paths["bindings"]=out_dir/(stem+".bindings.json")
    if not overwrite:
        existing = [path.name for path in paths.values() if path.exists()]
        if existing==["result.json"]:
            old=read_json(paths["result"])
            if old.get("case_id")==job["case_id"] and old.get("_scaffold",{}).get("status")=="partial":
                existing=[]
        existing += [p.name for mm in (85,178) for p in out_dir.glob(f"{stem}.{mm}mm-*")]
        require(not existing, "Refusing to overwrite current work products: " + ", ".join(existing))
    source_records = source_hashes(validated["sources"], job_path.parent)
    load_graphics()
    failures=[]
    for attempt in range(4):
        validated["attempt"]=attempt
        try:
            exports, _expected_ids = render_figure(job, validated, paths)
            break
        except ValueError as exc:
            plt.close("all")
            failures.append(str(exc))
    else:
        raise PathwayError("All geometry passes failed: "+str(failures))
    exports["retry_history"]=failures
    write_ledgers(job, validated, paths, source_records)
    sheets=[]
    if job.get("figure",{}).get("column_views",False):
        sheets=columns.make(job,out_dir,stem,exports["font_family"],arrow_style,RELATION_LABELS)
    exports["columns"]=sheets
    for sheet in sheets:
        for ext in ("svg","png","pdf"):
            key=sheet["name"]+"."+ext
            paths[key]=out_dir/key
    for ref in matches:
        if ref["status"]=="unmatched text":
            exports["warnings"].append("Check unmatched quote: "+ref["owner"])
    write_json(paths["bindings"],{"references":matches,"panels":sheets,"limitations":"Location and text checks do not establish claim entailment. Review images, OCR, units, endpoints and all observations."})
    reproduce = copy.deepcopy(job)
    for src in reproduce["sources"]:
        if src.get("path") and not Path(src["path"]).is_absolute():
            src["path"]=os.path.relpath((job_path.parent/src["path"]).resolve(),out_dir)
    write_json(paths["reproduce"], reproduce)
    provenance = {
        "schema_version": "evidencebound-pathway-provenance/v2", "tool_version": TOOL_VERSION,
        "case_id": job["case_id"], "job": reproduce, "source_files": source_records,
        "artifacts": {key: path.name for key, path in paths.items()}, "layout": exports,
        "export": {"logical_width": exports["width_px_logical"], "logical_height": exports["height_px_logical"],
                   "dpi": exports["dpi"], "font_family": exports["font_family"], "font_path": exports["font_path"],
                   "png_color": "RGB/RGBA produced by Matplotlib; no CMYK conversion claimed",
                   "svg_text": "live text with semantic IDs", "pdf_fonttype": 42, "engine": f"Matplotlib {matplotlib.__version__}"},
        "runtime": {"python": sys.version.split()[0], "platform": platform.platform(), "matplotlib": matplotlib.__version__},
        "uncertainty": job.get("uncertainty", []), "change_records": job.get("change_records", []),
        "scientific_check": "Not mechanically certified: Agent must compare each node/edge/legend to the cited source and actual render.",
    }
    # Self-hash is not recursively defined; independent verification skips this one record.
    provenance["sha256"] = {key: sha256_file(paths[key]) for key in paths if key not in ("report","result","provenance")}
    provenance["sha256"]["provenance"] = "SELF_HASH_NOT_APPLICABLE"
    write_json(paths["provenance"], provenance)
    if (isinstance(job.get("original_output_contract"),dict) and job["original_output_contract"].get("additionalProperties") is False
        or set(result).intersection({"skill_artifacts","skill_render_report","skill_run_status"})):
        result=copy.deepcopy(job["result"])
    else:
        result["skill_artifacts"] = {key: path.name for key, path in paths.items() if key not in {"result", "report"}}
        result["skill_render_report"] = paths["report"].name
        result["skill_run_status"] = "rendered; source-to-image and actual PNG/PDF visual review still required"
    write_json(paths["result"], result)
    delivery.check(result,out_dir,paths["report"].name)
    final_report = verify_artifacts(dict(provenance,_staging=True), out_dir)
    write_json(paths["report"], final_report)
    delivery.check(result,out_dir)
    if final_report["status"]!="passed":
        print([c for c in final_report["checks"] if not c["passed"]],file=sys.stderr)
    require(final_report["status"] == "passed", "Artifact verification failed. Inspect the failed checks printed above. Prior delivery is unchanged.")


def verify(provenance_path: Path, out_path: Path) -> None:
    load_graphics()
    provenance = read_json(provenance_path)
    provenance.pop("_staging",None)
    require(out_path not in [provenance_path.parent/filename for key,filename in provenance["artifacts"].items() if key!="report"],"Use a separate verification report.")
    report = verify_artifacts(provenance, provenance_path.parent)
    write_json(out_path, report)
    print(json.dumps({"status": report["status"], "failed_checks": [c for c in report["checks"] if not c["passed"]],
                      "report": str(out_path)}, ensure_ascii=False, indent=2))
    require(report["status"] == "passed", "Independent artifact verification failed.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    init_parser = subparsers.add_parser("init", help="Create an honest early partial result and editable job scaffold.")
    init_parser.add_argument("--case", type=Path, required=True)
    init_parser.add_argument("--task", type=Path, required=True)
    init_parser.add_argument("--work", type=Path, required=True)
    init_parser.add_argument("--out", type=Path, required=True)
    render_parser = subparsers.add_parser("render", help="Validate a completed job and render editable SVG/PNG/PDF.")
    render_parser.add_argument("--job", type=Path, required=True)
    render_parser.add_argument("--out", type=Path, required=True)
    render_parser.add_argument("--overwrite", action="store_true", help="Explicitly replace this job's current work products.")
    verify_parser = subparsers.add_parser("verify", help="Independently recheck retained artifacts and original result fields.")
    verify_parser.add_argument("--provenance", type=Path, required=True)
    verify_parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    try:
        if arguments.command == "init":
            init_case(arguments.case.resolve(), arguments.task.resolve(), arguments.work.resolve(), arguments.out.resolve())
        elif arguments.command == "render":
            render(arguments.job.resolve(), arguments.out.resolve(), arguments.overwrite)
        else:
            verify(arguments.provenance.resolve(), arguments.out.resolve())
        return 0
    except Exception as exc:
        if arguments.command=="render" and arguments.job.is_file():
            delivery.salvage(arguments.job.resolve(),arguments.out.resolve(),str(exc))
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())


