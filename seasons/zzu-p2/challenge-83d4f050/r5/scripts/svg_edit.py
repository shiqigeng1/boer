#!/usr/bin/env python3
"""Apply auditable, source-preserving text/style edits to an existing SVG."""

from __future__ import annotations

import argparse
import copy
import html
import importlib.util
import json
import os
import re
import platform
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from pathway_tool import (PathwayError as FigureError, ID_RE, png_details, read_json,
                          scope_group_id, scope_row_text, scope_svg_attributes, sha256_file,
                          source_hashes, validate_job, wrap_label, write_json)

# Adapted from the user's reviewed source-preserving SVG editor; no scientific mappings are reused.
TOOL_VERSION = "1.5.0"
GEOMETRY_ATTRIBUTES = {
    "x",
    "y",
    "x1",
    "x2",
    "y1",
    "y2",
    "cx",
    "cy",
    "r",
    "rx",
    "ry",
    "d",
    "points",
    "width",
    "height",
    "viewBox",
    "transform",
}
STYLE_ATTRIBUTES = {
    "fill",
    "stroke",
    "stroke-width",
    "stroke-linecap",
    "stroke-linejoin",
    "opacity",
    "fill-opacity",
    "stroke-opacity",
    "font-size",
    "font-family",
    "font-weight",
    "font-style",
    "text-anchor",
}


def parse_svg(path: Path) -> tuple[ET.ElementTree, ET.Element]:
    raw=path.read_bytes()
    if len(raw)>25_000_000 or b"<!ENTITY" in raw.upper() or b"\x00" in raw:
        raise FigureError("Use a UTF-8, static SVG without entities.")
    namespaces = []
    for _, item in ET.iterparse(path, events=("start-ns",)):
        if item not in namespaces:
            namespaces.append(item)
    for prefix, uri in namespaces:
        if not re.fullmatch(r"ns\d+",prefix): ET.register_namespace(prefix, uri)
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    tree = ET.parse(path, parser=parser)
    root = tree.getroot()
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise FigureError(f"Source is not an SVG document: {path}")
    seen=set()
    for node in root.iter():
        tag=local_name(node).lower()
        if tag in {"script","foreignobject","animate","animatetransform","animatemotion","set","iframe","audio","video"}:
            raise FigureError("Only static diagrams are accepted.")
        if node.get("id") and node.get("id") in seen:
            raise FigureError("Duplicate SVG id: "+node.get("id"))
        seen.add(node.get("id"))
        for key,value in node.attrib.items():
            name=key.split("}")[-1].lower()
            if name.startswith("on") or name in {"base","src"} or (name=="href" and not value.startswith("#")):
                raise FigureError("Remove active or externally linked content before editing.")
        for css in [*node.attrib.values(),node.text if tag=="style" else ""]:
            if css and ("@import" in css.lower() or re.search(r"url\s*\((?!#[\w.:-]+\))",css,re.I)):
                raise FigureError("Only internal SVG references are accepted.")
    return tree, root


def local_name(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1] if isinstance(element.tag,str) else ""


def element_text(element: ET.Element) -> str:
    return "".join(element.itertext())


def geometry_snapshot(root: ET.Element) -> list:
    snapshot = []
    for element in root.iter():
        identity = (
            element.tag,
            element.attrib.get("id"),
            tuple(sorted((key, value) for key, value in element.attrib.items() if key in GEOMETRY_ATTRIBUTES)),
        )
        snapshot.append(identity)
    return snapshot


def find_targets(root: ET.Element, operation: dict, index: int) -> list[ET.Element]:
    match = operation.get("match")
    if not isinstance(match, dict) or len(match) != 1:
        raise FigureError(f"Operation {index + 1}: match must contain exactly one of id, text_exact or scope_context.")
    if "id" in match:
        targets = [element for element in root.iter() if element.attrib.get("id") == str(match["id"])]
    elif "scope_context" in match:
        selector = match["scope_context"]
        if not isinstance(selector, dict) or set(selector) != {"edge_id", "context_id"}:
            raise FigureError(f"Operation {index + 1}: scope_context requires exactly edge_id and context_id.")
        edge_id, context_id = selector["edge_id"], selector["context_id"]
        if not isinstance(edge_id, str) or not isinstance(context_id, str):
            raise FigureError(f"Operation {index + 1}: scope IDs must be strings.")
        targets = [element for element in root.iter()
                   if element.attrib.get("id") == scope_group_id(edge_id, context_id)
                   and element.attrib.get("data-role") == "scope-context"
                   and element.attrib.get("data-edge-id") == edge_id
                   and element.attrib.get("data-context-id") == context_id]
    elif "text_exact" in match:
        targets = [
            element
            for element in root.iter()
            if local_name(element) in {"text", "tspan"} and not len(element) and element_text(element) == str(match["text_exact"])
        ]
    else:
        raise FigureError(f"Operation {index + 1}: unsupported selector.")
    expected = int(operation.get("expected_count", 1))
    if expected<1: raise FigureError("expected_count must be positive")
    if len(targets) != expected:
        raise FigureError(
            f"Operation {index + 1}: selector matched {len(targets)} elements; expected {expected}. "
            "No output was written."
        )
    return targets


def set_style_property(element: ET.Element, key: str, value: str) -> dict:
    if not value.strip() or re.search(r"[;{}\\<>!@]|url\s*\(|/\*",value,re.I):
        raise FigureError("Supply a single static style value.")
    old_attributes = {key: element.attrib.get(key)}
    old_style = element.attrib.get("style")
    element.set(key, value)
    declarations = [item.strip() for item in (old_style or "").split(";") if item.strip()]
    replaced = False
    updated = []
    for declaration in declarations:
        property_name, separator, current_value = declaration.partition(":")
        if separator and property_name.strip() == key:
            updated.append(f"{key}: {value}")
            replaced = True
        else:
            updated.append(declaration)
    if not replaced:
        updated.append(f"{key}: {value}")
    element.set("style", "; ".join(updated))
    return {
        "tag": local_name(element),
        "id": element.attrib.get("id"),
        "old_attributes": old_attributes,
        "new_attributes": {key: value},
        "old_style": old_style,
        "new_style": element.attrib.get("style"),
    }


def prepare_scoped_edits(root: ET.Element, operations: list[dict], job_path: Path | None,
                         case_id: str) -> dict | None:
    indices = [index for index, operation in enumerate(operations)
               if operation.get("op") == "set_scope_label"]
    if not indices:
        return None
    if job_path is None or not job_path.is_file():
        raise FigureError("set_scope_label requires --job pointing to the figure's retained source job.")
    original = read_json(job_path)
    validated = validate_job(original)
    if original.get("case_id") != case_id:
        raise FigureError("The retained source job and edit specification have different case_id values.")
    bindings = {}
    seen_pairs = set()
    for index in indices:
        selector = operations[index].get("match", {}).get("scope_context", {})
        edge_id, context_id = selector.get("edge_id"), selector.get("context_id")
        if not isinstance(edge_id, str) or not isinstance(context_id, str) or not ID_RE.fullmatch(edge_id) or not ID_RE.fullmatch(context_id):
            raise FigureError(f"Operation {index + 1}: invalid edge_id or context_id for a scoped edit.")
        pair = edge_id, context_id
        if pair in seen_pairs:
            raise FigureError("One edit specification cannot edit the same scoped context twice.")
        seen_pairs.add(pair)
        candidates = [context for context in validated["scope_contexts"].get(edge_id, [])
                      if context["id"] == context_id]
        if len(candidates) != 1:
            raise FigureError(f"Operation {index + 1}: {pair} is not a scope context in the retained source job.")
        context = candidates[0]
        targets = find_targets(root, operations[index], index)
        group = targets[0]
        expected_attributes = scope_svg_attributes(
            edge_id, context, original.get("style", {}).get("font_size_pt", 10))
        mismatches = {key: {"expected": value, "actual": group.get(key)}
                      for key, value in expected_attributes.items() if group.get(key) != value}
        if mismatches:
            raise FigureError(f"Operation {index + 1}: SVG/job scope bindings disagree: {mismatches}")
        text_nodes = [element for element in group.iter() if local_name(element) == "text"]
        expected_lines = wrap_label(scope_row_text(edge_id, context), int(expected_attributes["data-wrap-width"])).splitlines()
        if any(list(node) for node in text_nodes) or ["".join(node.itertext()) for node in text_nodes] != expected_lines:
            raise FigureError(f"Operation {index + 1}: visible SVG scope text does not match the retained job; regenerate instead of guessing.")
        source_ref = operations[index].get("source_ref")
        if not isinstance(source_ref, dict) or source_ref.get("source_id") != context["source_id"]:
            raise FigureError(f"Operation {index + 1}: scoped edit requires the original source_ref.source_id.")
        if source_ref.get("locator") != context["display_locator"]:
            raise FigureError(f"Operation {index + 1}: source_ref.locator must equal the bound display_locator.")
        evidence_key = "excerpt" if source_ref.get("excerpt") else "observation"
        supplied_evidence = source_ref.get(evidence_key)
        if not isinstance(supplied_evidence, str) or len(supplied_evidence.strip()) < 8:
            raise FigureError(f"Operation {index + 1}: provide the original excerpt or concrete observation for this scope.")
        if not any(ref.get("source_id") == context["source_id"] and ref.get(evidence_key) == supplied_evidence
                   for ref in context["evidence"]):
            raise FigureError(f"Operation {index + 1}: evidence does not match a reference bound to this context.")
        source = validated["sources"][context["source_id"]]
        allowed_documents = {context["source_id"]}
        allowed_documents.update(value for key in ("title", "path", "url", "doi")
                                 if isinstance((value := source.get(key)), str))

        def registered_doi_key(value):
            """Recognize a DOI already registered in this source, never a new source."""
            if not isinstance(value, str):
                return None
            value = value.strip()
            lowered = value.lower()
            for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:"):
                if lowered.startswith(prefix):
                    value = value[len(prefix):].strip()
                    lowered = value.lower()
                    break
            if lowered.startswith("10.") and "/" in lowered:
                return value.rstrip("/").casefold()
            return None

        allowed_dois = {key for key in (registered_doi_key(value) for value in allowed_documents)
                        if key is not None}
        supplied_document = source_ref.get("document")
        if supplied_document not in allowed_documents and registered_doi_key(supplied_document) not in allowed_dois:
            raise FigureError(f"Operation {index + 1}: document must identify the registered source (its ID, title, path, URL or DOI).")
        bindings[index] = {"edge_id": edge_id, "context": context, "expected_attributes": expected_attributes}
    return {"job": original, "validated": validated, "path": job_path, "bindings": bindings}


def enclosing_scope_context(element: ET.Element, parents: dict) -> ET.Element | None:
    current = element
    while current is not None:
        if current.get("data-role") == "scope-context":
            return current
        current = parents.get(current)
    return None


def apply_scope_label(target: ET.Element, operation: dict, binding: dict, index: int) -> dict:
    old_value = binding["context"]["label"]
    new_value = operation.get("value")
    if operation.get("old_value") != old_value:
        raise FigureError(f"Operation {index + 1}: old_value must exactly match the scoped label in the retained source job.")
    if not isinstance(new_value, str) or new_value.strip() != new_value or not 3 <= len(new_value) <= 180 or "\n" in new_value:
        raise FigureError(f"Operation {index + 1}: replacement scope label must be 3-180 characters without newlines or edge whitespace.")
    if new_value == old_value or operation.get("reason") is None or not operation["reason"]:
        raise FigureError(f"Operation {index + 1}: a genuine change and an explicit reason are required.")
    edge_id, context_id = binding["edge_id"], binding["context"]["id"]
    updated_context = dict(binding["context"])
    updated_context["label"] = new_value
    width = int(binding["expected_attributes"]["data-wrap-width"])
    lines = wrap_label(scope_row_text(edge_id, updated_context), width).splitlines()
    text_nodes = [element for element in target.iter() if local_name(element) == "text"]
    if len(lines) != len(text_nodes):
        raise FigureError(
            f"Operation {index + 1}: new scoped text requires {len(lines)} lines but the existing row has {len(text_nodes)}. "
            "Re-render the layout; do not clip or delete the qualifier.")
    for node, line in zip(text_nodes, lines):
        node.text = line
    target.set("data-scope-label", new_value)
    return {
        "operation_index": index + 1,
        "op": "set_scope_label",
        "target_id": target.attrib.get("id"),
        "old": old_value,
        "new": new_value,
        "source_ref": operation["source_ref"],
        "reason": operation["reason"],
        "scope_binding": {
            "edge_id": edge_id, "context_id": context_id,
            "source_id": binding["context"]["source_id"],
            "display_locator": binding["context"]["display_locator"],
            "evidence": copy.deepcopy(binding["context"]["evidence"]),
            "line_count_unchanged": True,
            "geometry_and_ids_unchanged": True,
        },
    }


def update_scoped_job(state: dict, operations: list[dict], out_dir: Path, stem: str) -> Path:
    job = copy.deepcopy(state["job"])
    for index, operation in enumerate(operations):
        if operation.get("op") != "set_scope_label":
            continue
        binding = state["bindings"][index]
        for edge in job["edges"]:
            if edge["id"] != binding["edge_id"]:
                continue
            matches = [context for context in edge["scope_contexts"] if context["id"] == binding["context"]["id"]]
            if len(matches) != 1:
                raise FigureError("Scoped edit could no longer identify its input job context.")
            matches[0]["label"] = operation["value"]
    # Preserve the original input files while making the updated JSON re-runnable from its new folder.
    original_dir = state["path"].parent
    def rebased(value):
        source_path = (original_dir / str(value)).resolve() if not Path(str(value)).is_absolute() else Path(str(value)).resolve()
        return os.path.relpath(source_path, out_dir.resolve())
    for field in ("source_case", "source_task"):
        if isinstance(job.get(field), str):
            job[field] = rebased(job[field])
    for source in job["sources"]:
        if isinstance(source.get("path"), str):
            source["path"] = rebased(source["path"])
    job.setdefault("change_records", []).append(
        "Scoped condition label edited with unchanged edge/context/source bindings; see the SVG edit report. The original job and source files remain unchanged.")
    result = job.get("result")
    if isinstance(result, dict):
        if isinstance(result.get("status"), str):
            result["status"] = "partial"
        # The edit report belongs to this edition. The canonical job must be portable.
        job["last_scope_edit"]=[{"selector":op["match"],"prior":op["old_value"],
                                 "value":op["value"],"source_ref":op["source_ref"]}
                                for op in operations if op.get("op")=="set_scope_label"]
    validate_job(job)
    for edge in job["edges"]:
        if edge["id"] not in {binding["edge_id"] for binding in state["bindings"].values()}:
            continue
        for updated in edge["scope_contexts"]:
            old = state["validated"]["scope_contexts"][edge["id"]]
            match = [item for item in old if item["id"] == updated["id"]]
            if len(match) != 1:
                raise FigureError("Scoped source index changed during the job update.")
            before = {key: value for key, value in match[0].items() if key != "label"}
            after = {key: value for key, value in updated.items() if key != "label"}
            if before != after:
                raise FigureError("A scoped label edit changed its source or locator binding.")
    source_hashes(state["validated"]["sources"], original_dir)
    source_hashes(validate_job(job)["sources"], out_dir)
    destination = out_dir / f"{stem}.edited.job.json"
    write_json(destination, job)
    return destination


def apply_operations(root: ET.Element, operations: list[dict], scoped_state: dict | None = None) -> list[dict]:
    records = []
    parent_map = {child: parent for parent in root.iter() for child in parent}
    for index, operation in enumerate(operations):
        source_ref = operation.get("source_ref")
        if not isinstance(source_ref, dict) or not source_ref.get("document") or not source_ref.get("locator"):
            raise FigureError(
                f"Operation {index + 1}: source_ref.document and source_ref.locator are required."
            )
        if not operation.get("reason"):
            raise FigureError(f"Operation {index + 1}: a scientific/editorial reason is required.")
        targets = find_targets(root, operation, index)
        kind = operation.get("op")
        if kind != "set_scope_label":
            for target in targets:
                if enclosing_scope_context(target, parent_map) is not None or any(
                        element.get("data-role") == "scope-context" for element in target.iter()):
                    raise FigureError(
                        f"Operation {index + 1}: use set_scope_label for a scoped context row; do not alter it through generic text/style edits.")
        if kind == "set_scope_label":
            records.append(apply_scope_label(targets[0], operation, scoped_state["bindings"][index], index))
        elif kind == "set_text":
            if "value" not in operation:
                raise FigureError(f"Operation {index + 1}: set_text requires value.")
            for target in targets:
                semantic_target_id = target.attrib.get("id")
                text_targets = [target]
                if local_name(target) not in {"text", "tspan"}:
                    text_targets = [element for element in target.iter()
                                    if local_name(element) in {"text", "tspan"}]
                    if len(text_targets) != 1:
                        raise FigureError(
                            f"Operation {index + 1}: semantic group {semantic_target_id!r} must contain exactly one "
                            "text/tspan element; no output was written."
                        )
                text_target = text_targets[0]
                if len(text_target)==1 and local_name(text_target[0])=="tspan" and not (text_target.text or "").strip() and not (text_target[0].tail or "").strip():
                    text_target=text_target[0]
                old = element_text(text_target)
                if "old_value" in operation and old!=operation["old_value"]:
                    raise FigureError(f"Operation {index+1}: stale old_value. No output written.")
                if len(text_target):
                    raise FigureError("Select the exact leaf tspan. Nested formatting must not be discarded.")
                if not str(operation["value"]).strip():
                    raise FigureError("An empty replacement needs an explicit manual review.")
                new=str(operation["value"])
                if not isinstance(operation["value"],str) or "\n" in new:
                    raise FigureError("Use a single text line, or edit the layout and reflow.")
                # Cheap rejection of a gross overflow in a simple, untransformed label.
                if all(key in text_target.attrib for key in ("x","font-size")) and not any(x.get("transform") for x in root.iter()):
                    try:
                        x=float(text_target.get("x"))
                        font=float(text_target.get("font-size"))
                        limit=float(root.get("viewBox").split()[2])
                    except (AttributeError,IndexError,ValueError):
                        pass
                    else:
                        anchor=text_target.get("text-anchor","start")
                        room={"start":limit-x,"middle":2*min(x,limit-x),"end":x}.get(anchor,limit)
                        if len(new)>len(old) and len(new)*font*.37>room:
                            raise FigureError("Replacement likely exceeds the canvas. Reflow or shorten with permission.")
                text_target.text = new
                records.append(
                    {
                        "operation_index": index + 1,
                        "op": kind,
                        "target_id": semantic_target_id,
                        "text_element_id": text_target.attrib.get("id"),
                        "old": old,
                        "new": str(operation["value"]),
                        "source_ref": source_ref,
                        "reason": operation["reason"],
                    }
                )
        elif kind == "set_style":
            properties = operation.get("properties")
            if not isinstance(properties, dict) or not properties:
                raise FigureError(f"Operation {index + 1}: set_style requires non-empty properties.")
            forbidden = sorted(set(properties) - STYLE_ATTRIBUTES)
            if forbidden:
                raise FigureError(
                    f"Operation {index + 1}: properties are not permitted for source-preserving style edits: {forbidden}"
                )
            for target in targets:
                drawable_tags = {"g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan", "use"}
                affected = [target] + [
                    descendant
                    for descendant in target.iter()
                    if descendant is not target and local_name(descendant) in drawable_tags
                ]
                if local_name(target)=="g" and any(local_name(item) in {"text","tspan"} for item in affected) and any(local_name(item) not in {"text","tspan","g"} for item in affected):
                    raise FigureError("Mixed shape/text group. Select the exact foreground or background object.")
                element_changes = []
                for element in affected:
                    for key, value in properties.items():
                        element_changes.append(set_style_property(element, key, str(value)))
                records.append(
                    {
                        "operation_index": index + 1,
                        "op": kind,
                        "target_id": target.attrib.get("id"),
                        "new": {key: str(value) for key, value in properties.items()},
                        "element_changes": element_changes,
                        "source_ref": source_ref,
                        "reason": operation["reason"],
                    }
                )
        else:
            raise FigureError(f"Operation {index + 1}: op must be set_text, set_style or set_scope_label.")
    return records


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


def size_css(svg):
    # A viewBox is a coordinate system, not a physical dimension.
    _,root=parse_svg(svg)
    box=root.get("viewBox","").replace(",", " ").split()
    units={"":1,"px":1,"in":96,"pt":96/72,"pc":16,"mm":96/25.4,"cm":96/2.54}
    def length(attr):
        part=re.fullmatch(r"([0-9]*\.?[0-9]+)(px|pt|in|pc|mm|cm)?",root.get(attr,"").strip())
        return float(part[1])*units[part[2] or ""] if part else None
    w,h=length("width"),length("height")
    if len(box)==4:
        x,y=map(float,box[2:])
        if x<=0 or y<=0: raise FigureError("Invalid viewBox")
        if not w and not h: w,h=x,y
        if not w: w=h*x/y
        if not h: h=w*y/x
    if not w or not h: raise FigureError("Supply explicit SVG dimensions or a viewBox before export.")
    return w,h


def render_with_cairosvg(svg_path: Path, png_path: Path, pdf_path: Path, dpi: int) -> str:
    if importlib.util.find_spec("cairosvg") is None:
        raise FigureError("CairoSVG is not installed; use --renderer browser or install cairosvg.")
    import cairosvg

    w,h=size_css(svg_path)
    cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), dpi=96,
                     output_width=round(w*dpi/96),output_height=round(h*dpi/96))
    cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path), dpi=96, output_width=w,output_height=h)
    return "cairosvg"


def render_with_browser(browser: str, svg_path: Path, png_path: Path, pdf_path: Path, width: int, height: int) -> str:
    with tempfile.TemporaryDirectory(prefix="sourcebound-svg-browser-") as profile:
        wrapper = Path(profile) / "preview.html"
        w,h=size_css(svg_path)
        svg_uri = html.escape(svg_path.resolve().as_uri(), quote=True)
        wrapper.write_text(
            "<!doctype html><html><head><meta charset=\"utf-8\"><style>"
            f"@page {{ size: {w}px {h}px; margin: 0; }}"
            f"html, body {{ margin: 0; padding: 0; width: {width}px; height: {height}px; overflow: hidden; }}"
            f"img {{ display: block; width: {width}px; height: {height}px; }}"
            f"@media print {{ html,body,img {{width:{w}px; height:{h}px; }} }}"
            f"</style></head><body><img src=\"{svg_uri}\" alt=\"SVG export preview\"></body></html>",
            encoding="utf-8",
        )
        common = [
            browser,
            "--headless",
            "--disable-gpu",
            "--no-first-run",
            "--hide-scrollbars",
            f"--user-data-dir={profile}",
        ]
        screenshot = common + [
            f"--window-size={width},{height}",
            f"--screenshot={png_path}",
            wrapper.resolve().as_uri(),
        ]
        printed = common + [
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}",
            wrapper.resolve().as_uri(),
        ]
        for command in (screenshot, printed):
            completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                                       errors="replace", timeout=90)
            if completed.returncode != 0:
                raise FigureError(f"Browser renderer failed: {completed.stderr.strip()[-1000:]}")
    return f"headless-browser:{Path(browser).name}"


def edit_svg(
    source_path: Path,
    operations_path: Path,
    out_dir: Path,
    stem: str,
    renderer: str,
    dpi: int,
    overwrite: bool,
    job_path: Path | None = None,
) -> int:
    specification = read_json(operations_path)
    case_id = specification.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        raise FigureError("The edit specification must retain an actual case_id.")
    operations = specification.get("operations")
    if not isinstance(operations, list) or not operations or not all(isinstance(op,dict) for op in operations):
        raise FigureError("The edit specification must contain a non-empty operations list.")
    if not (72 <= dpi <= 1200):
        raise FigureError("DPI must be between 72 and 1200.")
    if not ID_RE.fullmatch(stem):
        raise FigureError("The output stem must be one safe filename stem.")
    out_dir.mkdir(parents=True, exist_ok=True)
    svg_path = out_dir / f"{stem}.svg"
    png_path = out_dir / f"{stem}.png"
    pdf_path = out_dir / f"{stem}.pdf"
    provenance_path = out_dir / f"{stem}.edit_provenance.json"
    report_path = out_dir / f"{stem}.edit_report.json"
    job_output_path = out_dir / f"{stem}.edited.job.json"
    inputs={x.resolve() for x in (source_path,operations_path,job_path) if x}
    targets=(svg_path,png_path,pdf_path,provenance_path,report_path,job_output_path)
    if any(f.resolve() in inputs or f.is_symlink() or (f.exists() and any(f.samefile(i) for i in inputs if i.exists())) for f in targets):
        raise FigureError("Input and output paths must be distinct even with --overwrite.")
    if not overwrite:
        existing = [str(path) for path in (svg_path, png_path, pdf_path, provenance_path, report_path, job_output_path) if path.exists()]
        if existing:
            raise FigureError("Refusing to overwrite existing outputs: " + ", ".join(existing))
    if overwrite and any(f.exists() for f in targets):
        raise FigureError("Keep the previous edition intact. Choose a fresh directory or a new stem.")
    tree, root = parse_svg(source_path)
    scoped_state = prepare_scoped_edits(root, operations, job_path, case_id)
    original_geometry = geometry_snapshot(root)
    original_ids = {element.attrib["id"] for element in root.iter() if element.attrib.get("id")}
    original_images = sum(local_name(element) == "image" for element in root.iter())
    changes = apply_operations(root, operations, scoped_state)
    if geometry_snapshot(root) != original_geometry:
        raise FigureError("A requested edit changed geometric attributes; no output was written.")
    remaining_ids = {element.attrib["id"] for element in root.iter() if element.attrib.get("id")}
    if original_ids != remaining_ids:
        raise FigureError("Element IDs changed during editing; no output was written.")
    if sum(local_name(element) == "image" for element in root.iter()) != original_images:
        raise FigureError("Raster image nodes changed during editing; no output was written.")
    updated_job_path = update_scoped_job(scoped_state, operations, out_dir, stem) if scoped_state is not None else None
    tree.write(svg_path, encoding="utf-8", xml_declaration=True, short_empty_elements=True)
    reparsed = parse_svg(svg_path)[1]
    if geometry_snapshot(reparsed) != original_geometry:
        raise FigureError("SVG serialization changed geometry; inspect the retained SVG before use.")
    scoped_records = [record for record in changes if record.get("op") == "set_scope_label"]
    for record in scoped_records:
        binding = record["scope_binding"]
        matches = [element for element in reparsed.iter() if element.get("id") == record["target_id"]]
        if len(matches) != 1:
            raise FigureError("A scoped row ID changed during serialization.")
        group = matches[0]
        expected = {"data-role": "scope-context", "data-edge-id": binding["edge_id"],
                    "data-context-id": binding["context_id"], "data-source-id": binding["source_id"],
                    "data-display-locator": binding["display_locator"], "data-scope-label": record["new"]}
        if any(group.get(key) != value for key, value in expected.items()):
            raise FigureError("A scoped source/context binding did not survive SVG serialization.")
    provenance = {
        "schema_version": "sourcebound-svg-edit-provenance/v1",
        "tool": {"name": "svg_edit.py", "version": TOOL_VERSION},
        "source": {
            "path": str(source_path),
            "sha256": sha256_file(source_path),
            "format": "SVG",
        },
        "source_version": specification.get("source_version"),
        "output": {"path": str(svg_path), "sha256": sha256_file(svg_path), "format": "SVG with editable text"},
        "case_id": specification.get("case_id"),
        "source_job": ({"path": str(scoped_state["path"]), "sha256": sha256_file(scoped_state["path"])}
                        if scoped_state is not None else None),
        "updated_job": ({"path": str(updated_job_path), "sha256": sha256_file(updated_job_path)}
                         if updated_job_path is not None else None),
        "changes": changes,
        "scope_context_bindings": [record["scope_binding"] for record in scoped_records],
        "source_preservation": {
            "geometry_unchanged": True,
            "element_ids_unchanged": True,
            "raster_image_count_unchanged": True,
        },
        "uncertainty": specification.get("uncertainty", []),
    }
    write_json(provenance_path, provenance)
    checks = [
        {"name": "editable_svg_reparsed", "passed": True},
        {"name": "source_geometry_unchanged", "passed": True},
        {"name": "source_element_ids_unchanged", "passed": True},
        {"name": "operation_count_matches", "passed": len(changes) > 0},
    ]
    if scoped_state is not None:
        checks.append({"name": "scope_context_bindings_preserved",
                       "passed": len(scoped_records) == len(scoped_state["bindings"]),
                       "scope_count": len(scoped_records), "updated_job": str(updated_job_path)})
    engine = None
    render_error = None
    try:
        errors=[]
        w,h=size_css(svg_path)
        if w*h*(dpi/96)**2>90_000_000:
            raise FigureError("Requested raster too large. Use a lower DPI or split.")
        choices=["cairosvg","browser","mupdf"] if renderer=="auto" else [renderer]
        for selected in choices:
            try:
                with tempfile.TemporaryDirectory(dir=out_dir) as tmp:
                    png,pdf=Path(tmp)/"view.png",Path(tmp)/"view.pdf"
                    if selected=="cairosvg":
                        used=render_with_cairosvg(svg_path,png,pdf,dpi)
                    elif selected=="browser":
                        browser=find_browser()
                        if not browser: raise FigureError("No browser found")
                        used=render_with_browser(browser,svg_path,png,pdf,max(1,round(w*dpi/96)),max(1,round(h*dpi/96)))
                    elif selected=="mupdf":
                        import pymupdf as mu
                        if any(local_name(t) in {"filter","mask","pattern","marker","style","use"} for t in root.iter()):
                            raise FigureError("Use a browser for this artwork. Complex paint, refs or CSS.")
                        with mu.open(stream=svg_path.read_bytes(),filetype="svg") as src, mu.open(stream=src.convert_to_pdf(),filetype="pdf") as orig, mu.open() as doc:
                            page=doc.new_page(width=w*.75,height=h*.75)
                            page.show_pdf_page(page.rect,orig,0,keep_proportion=False)
                            page.get_pixmap(dpi=dpi).save(png)
                            doc.save(pdf)
                        used="PyMuPDF (inspect font and anchor fidelity)"
                    else: raise FigureError("Rendering disabled")
                    if not pdf.read_bytes().startswith(b"%PDF-") or png_details(png)["nonwhite_fraction"]<.0001:
                        raise FigureError("Invalid preview")
                    png.replace(png_path)
                    pdf.replace(pdf_path)
                    engine=used
                break
            except Exception as e:
                errors.append(selected+": "+str(e)[:250])
        provenance["renderer_diagnostics"]=errors
        if not engine:
            raise FigureError("; ".join(errors))
        from PIL import Image
        with Image.open(png_path) as raster:
            raster.load()
            raster.save(png_path,dpi=(dpi,dpi))
        details = png_details(png_path)
        w,h=size_css(svg_path)
        checks.append({"name":"png_size_matches_svg","passed":abs(details["width_px"]-w*dpi/96)<=1
                       and abs(details["height_px"]-h*dpi/96)<=1,"css_pixels":[w,h]})
        checks.append(
            {
                "name": "png_preview_is_not_blank",
                "passed": details["nonwhite_fraction"] > 0.0001 and details["pixel_std"] > 0.001,
                **details,
            }
        )
        checks.append({"name": "pdf_preview_exists", "passed": pdf_path.read_bytes()[:8].startswith(b"%PDF-")})
    except (ImportError, ValueError, OSError, subprocess.SubprocessError) as exc:
        render_error = str(exc)
        checks.append({"name": "real_png_pdf_render", "passed": False, "error": render_error})
    if engine:
        provenance["export_hashes"]={p.name:sha256_file(p) for p in (pdf_path,png_path)}
    provenance["render_engine"] = engine
    provenance["render_error"] = render_error
    provenance["render_dpi_requested"] = dpi if engine else None
    write_json(provenance_path, provenance)
    report = {
        "schema_version": "sourcebound-svg-edit-report/v1",
        "status": "passed" if all(check["passed"] for check in checks) else "partial",
        "checks": checks,
        "editable_svg": str(svg_path),
        "mechanical_limit": "Open the rendered preview and compare it with the source; mechanical checks cannot judge scientific correctness or clipping.",
    }
    write_json(report_path, report)
    print(json.dumps({"status": report["status"], "report": str(report_path), "svg": str(svg_path)}, ensure_ascii=False))
    return 0 if report["status"] == "passed" else 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--operations", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stem", default="edited")
    parser.add_argument("--job", type=Path,
                        help="Retained source job; required for set_scope_label and used to emit the updated reproducible job.")
    parser.add_argument("--renderer", choices=("auto", "cairosvg", "browser", "mupdf", "none"), default="auto")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--overwrite", action="store_true",help="Reserved for compatibility. Use a new edition name to retain earlier work.")
    arguments = parser.parse_args()
    try:
        return edit_svg(
            arguments.source.resolve(),
            arguments.operations.resolve(),
            arguments.out.resolve(),
            arguments.stem,
            arguments.renderer,
            arguments.dpi,
            arguments.overwrite,
            arguments.job.resolve() if arguments.job else None,
        )
    except (ImportError, ValueError, OSError, ET.ParseError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
