#!/usr/bin/env python3
"""Evidence-preserving academic PPTX creation, guarded editing and render diff.

The inspect/edit/verify commands use only the Python standard library, except
that pixel comparison requires Pillow. Creation uses python-pptx, or the bundled
PowerPoint bridge on Windows. No input presentation is ever edited in place.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

def _load_chart_support():
    """Load the companion beside this file, independent of current working directory."""
    resource = Path(__file__).with_name("chart_values.py").resolve(strict=True)
    spec = importlib.util.spec_from_file_location("_pptx_guard_chart_values", resource)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load chart support from {resource}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_chart_support = _load_chart_support()
ChartDataError = _chart_support.ChartDataError
apply_value_edit = _chart_support.apply_value_edit
inspect_slide_charts = _chart_support.inspect_slide_charts
chart_number = _chart_support.numeric
readback = _chart_support.readback

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
}
for prefix, uri in (
    ("a", NS["a"]),
    ("p", NS["p"]),
    ("r", NS["r"]),
    ("mc", "http://schemas.openxmlformats.org/markup-compatibility/2006"),
    ("p14", "http://schemas.microsoft.com/office/powerpoint/2010/main"),
    ("a14", "http://schemas.microsoft.com/office/drawing/2010/main"),
):
    ET.register_namespace(prefix, uri)

SLIDE_RE = re.compile(r"^ppt/slides/slide(\d+)\.xml$")
IMAGE_RE = re.compile(r"slide-(\d+)\.png$", re.IGNORECASE)
APPLICATION_VERSION_RE = re.compile(r"[0-9]+(?:\.[0-9]+){1,3}")
VERSION = "1.3.0"


class GuardError(RuntimeError):
    """A deterministic, user-actionable workflow failure."""


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise GuardError(f"Input JSON does not exist: {path}") from exc
    except json.JSONDecodeError as exc:
        raise GuardError(f"Invalid UTF-8 JSON {path}: {exc}") from exc


def _protected_path_collisions(destination: Path, protected_paths=(), temporary: Path | None = None) -> set[str]:
    """Return protected paths reached by destination pathname or actual file identity."""
    destination = destination.resolve()
    targets = [destination]
    if temporary is not None:
        targets.append(temporary.resolve())
    protected = {item.resolve() for item in protected_paths if item is not None}
    collisions = {str(item) for item in protected if any(target == item for target in targets)}
    for item in protected:
        for target in targets:
            try:
                alias = target.exists() and item.exists() and target.samefile(item)
            except OSError as error:
                raise GuardError(f"Cannot verify destination/input file identity safely: {target}, {item}") from error
            if alias:
                collisions.add(str(item))
    return collisions


def preflight_output_destination(path: Path, protected_paths=()) -> Path:
    """Reject both equal pathnames and samefile aliases before command output creation."""
    destination = path.resolve()
    collisions = _protected_path_collisions(destination, protected_paths)
    if collisions:
        raise GuardError(f"Refusing to overwrite a protected command input as output: {', '.join(collisions)}")
    return destination


def preflight_report_destination(path: Path, protected_paths=(), force: bool = False) -> Path:
    """Check report and atomic-temp destinations before any caller writes output."""
    destination = path.resolve()
    temporary = destination.with_name(destination.name + ".tmp")
    collisions = _protected_path_collisions(destination, protected_paths, temporary)
    if collisions:
        raise GuardError(
            f"Refusing to overwrite a protected input or its temporary-report target: {', '.join(collisions)}"
        )
    if destination.exists() and not force:
        raise GuardError(f"Refusing to overwrite existing report: {destination}; choose a new path or --force")
    return destination


def write_json(path: Path, value, force: bool = False, protected_paths=()) -> None:
    destination = preflight_report_destination(path, protected_paths, force)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, destination)


TEXT_TAG = f"{{{NS['a']}}}t"
HARD_BREAK_TAG = f"{{{NS['a']}}}br"
TAB_TAG = f"{{{NS['a']}}}tab"


def paragraph_text(paragraph) -> str:
    """Keep manual line breaks and tabs distinct from adjacent text runs."""
    pieces = []
    for node in paragraph.iter():
        if node.tag == TEXT_TAG:
            pieces.append(node.text or "")
        elif node.tag == HARD_BREAK_TAG:
            pieces.append("\n")
        elif node.tag == TAB_TAG:
            pieces.append("\t")
    return "".join(pieces)


def contiguous_text_nodes(paragraph):
    """Yield text runs that may be joined without crossing a visible boundary."""
    nodes = []
    for node in paragraph.iter():
        if node.tag == TEXT_TAG:
            nodes.append(node)
        elif node.tag in (HARD_BREAK_TAG, TAB_TAG):
            yield nodes
            nodes = []
    yield nodes


def read_text(value) -> str:
    """Return text delimited by paragraphs, manual line breaks and tabs."""
    return "\n".join(paragraph_text(paragraph) for paragraph in value.findall(".//a:p", NS))


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def relationship_map(archive: zipfile.ZipFile, rels_name: str):
    if rels_name not in archive.namelist():
        return {}
    root = ET.fromstring(archive.read(rels_name))
    return {
        rel.attrib["Id"]: rel.attrib
        for rel in root.findall("pr:Relationship", NS)
    }


def resolve_part(source_part: str, target: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(source_part), target))


def slide_parts(archive: zipfile.ZipFile) -> list[str]:
    """Resolve actual presentation order instead of assuming filename order."""
    pres_name = "ppt/presentation.xml"
    pres_rels = "ppt/_rels/presentation.xml.rels"
    root = ET.fromstring(archive.read(pres_name))
    rels = relationship_map(archive, pres_rels)
    ordered = []
    for slide_id in root.findall("./p:sldIdLst/p:sldId", NS):
        rid = slide_id.attrib.get(f"{{{NS['r']}}}id")
        if rid not in rels:
            raise GuardError(f"Presentation slide relationship is missing: {rid}")
        ordered.append(resolve_part(pres_name, rels[rid]["Target"]))
    if not ordered:
        fallback = [name for name in archive.namelist() if SLIDE_RE.match(name)]
        ordered = sorted(fallback, key=lambda name: int(SLIDE_RE.match(name).group(1)))
    return ordered


def notes_part(archive: zipfile.ZipFile, slide_part: str) -> str | None:
    rels_name = f"{posixpath.dirname(slide_part)}/_rels/{posixpath.basename(slide_part)}.rels"
    for rel in relationship_map(archive, rels_name).values():
        if rel.get("Type", "").endswith("/notesSlide"):
            return resolve_part(slide_part, rel["Target"])
    return None


def shape_metadata(shape):
    tag = shape.tag.rsplit("}", 1)[-1]
    paths = {
        "sp": "./p:nvSpPr/p:cNvPr",
        "graphicFrame": "./p:nvGraphicFramePr/p:cNvPr",
        "pic": "./p:nvPicPr/p:cNvPr",
    }
    if tag not in paths:
        return None
    metadata = shape.find(paths[tag], NS)
    if metadata is None:
        return None
    placeholder = shape.find(".//p:nvPr/p:ph", NS)
    return {
        "shape_id": metadata.attrib.get("id"),
        "shape_name": metadata.attrib.get("name", ""),
        "kind": tag,
        "placeholder": dict(placeholder.attrib) if placeholder is not None else None,
        "text": read_text(shape),
    }


def iter_supported_shapes(root):
    for tag in ("sp", "graphicFrame", "pic"):
        yield from root.findall(f".//p:{tag}", NS)


def select_shape(root, change):
    shape_id = change.get("shape_id")
    shape_name = change.get("shape_name")
    if shape_id is None and not shape_name:
        raise GuardError("Each change needs shape_id or shape_name; inspect the deck before editing")
    matches = []
    for shape in iter_supported_shapes(root):
        metadata = shape_metadata(shape)
        if metadata is None:
            continue
        id_ok = shape_id is None or metadata["shape_id"] == str(shape_id)
        name_ok = not shape_name or metadata["shape_name"] == shape_name
        if id_ok and name_ok:
            matches.append(shape)
    if len(matches) != 1:
        raise GuardError(
            f"Shape selector must match exactly once: id={shape_id!r}, name={shape_name!r}; "
            f"actual matches={len(matches)}"
        )
    return matches[0]


def inspect_presentation(path: Path):
    if not path.is_file():
        raise GuardError(f"PPTX does not exist: {path}")
    try:
        with zipfile.ZipFile(path) as archive:
            ordered = slide_parts(archive)
            slides = []
            for page, part in enumerate(ordered, 1):
                root = ET.fromstring(archive.read(part))
                shapes = [shape_metadata(shape) for shape in iter_supported_shapes(root)]
                shapes = [shape for shape in shapes if shape is not None]
                note_name = notes_part(archive, part)
                notes_root = ET.fromstring(archive.read(note_name)) if note_name else None
                notes = read_text(notes_root) if notes_root is not None else ""
                note_shapes = [shape_metadata(shape) for shape in iter_supported_shapes(notes_root)] if notes_root is not None else []
                slides.append({
                    "slide": page,
                    "part": part,
                    "notes_part": note_name,
                    "text": read_text(root),
                    "shapes": shapes,
                    "charts": inspect_slide_charts(archive, part, root),
                    "notes": notes,
                    "notes_shapes": [shape for shape in note_shapes if shape is not None],
                })
            protected_parts = {}
            for name in archive.namelist():
                if name.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")) and not name.endswith("/"):
                    protected_parts[name] = sha256(archive.read(name))
            return {
                "pptx": str(path.resolve()),
                "pptx_sha256": sha256(path.read_bytes()),
                "slide_count": len(ordered),
                "slides": slides,
                "master_layout_theme_part_sha256": protected_parts,
            }
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise GuardError(f"Cannot inspect PPTX {path}: {exc}") from exc



def replace_occurrences_in_paragraph(paragraph, old: str, new: str) -> int:
    if not old:
        raise GuardError("The old text must be non-empty")
    actual = 0
    for nodes in contiguous_text_nodes(paragraph):
        text = "".join(node.text or "" for node in nodes)
        starts = [match.start() for match in re.finditer(re.escape(old), text)]
        for start in reversed(starts):
            end = start + len(old)
            positions = []
            cursor = 0
            for node in nodes:
                value = node.text or ""
                positions.append((cursor, cursor + len(value), node))
                cursor += len(value)
            affected = [(left, right, node) for left, right, node in positions if left < end and right > start]
            if not affected:
                raise GuardError("Internal text-run mapping failed during replacement")
            first_left, _, first_node = affected[0]
            _, last_right, last_node = affected[-1]
            prefix = (first_node.text or "")[: start - first_left]
            suffix = (last_node.text or "")[end - (last_right - len(last_node.text or "")):]
            if first_node is last_node:
                first_node.text = prefix + new + suffix
            else:
                first_node.text = prefix + new
                for _, _, node in affected[1:-1]:
                    node.text = ""
                last_node.text = suffix
        actual += len(starts)
    return actual


def apply_change_to_root(root, change, slide: int, part: str):
    old = change.get("old")
    new = change.get("new")
    if not isinstance(old, str) or not isinstance(new, str):
        raise GuardError("Each change requires string fields old and new")
    expected = change.get("expected_occurrences", 1)
    if not isinstance(expected, int) or expected < 1:
        raise GuardError("expected_occurrences must be a positive integer")
    shape = select_shape(root, change)
    metadata = shape_metadata(shape)
    actual = 0
    for paragraph in shape.findall(".//a:p", NS):
        actual += replace_occurrences_in_paragraph(paragraph, old, new)
    if actual != expected:
        crosses_boundary = old in re.sub(r"[\r\n\t]", "", read_text(shape))
        boundary_hint = (
            " Text joined only by removing a manual line break, tab or paragraph boundary is not a match; "
            "target the continuous text or each visible line explicitly."
            if crosses_boundary else ""
        )
        raise GuardError(
            f"Expected {expected} occurrence(s) in slide {slide}, shape {metadata['shape_id']}, "
            f"but found {actual}; no output was written." + boundary_hint
        )
    after_text = metadata["text"] = read_text(shape)
    if new and new not in after_text:
        raise GuardError("Replacement text is not present after the requested edit")
    if old not in new and change.get("old_must_disappear", True) and old in after_text:
        raise GuardError("Old text remains in the selected shape after replacement")
    return {
        "slide": slide,
        "part": part,
        "shape_id": metadata["shape_id"],
        "shape_name": metadata["shape_name"],
        "old": old,
        "new": new,
        "occurrences": actual,
        "resulting_shape_text": after_text,
    }


def serialize_xml(root) -> bytes:
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def package_delta(before: Path, after: Path):
    with zipfile.ZipFile(before) as original, zipfile.ZipFile(after) as edited:
        before_names = set(original.namelist())
        after_names = set(edited.namelist())
        shared = before_names & after_names
        changed = sorted(name for name in shared if original.read(name) != edited.read(name))
        return {
            "added_parts": sorted(after_names - before_names),
            "removed_parts": sorted(before_names - after_names),
            "changed_parts": changed,
            "unchanged_part_count": sum(original.read(name) == edited.read(name) for name in shared),
        }


def guarded_edit(args):
    before = args.before.resolve()
    after = args.after.resolve()
    instruction_path = args.instruction.resolve()
    destination = args.out.resolve() if args.out else after.with_suffix(".edit.json")
    if before == after:
        raise GuardError("Refusing in-place editing; --after must differ from --before")
    if after == instruction_path:
        raise GuardError("Refusing to overwrite the protected edit instruction")
    preflight_output_destination(after, (before, instruction_path))
    preflight_report_destination(destination, (before, after, instruction_path), args.force)
    if after.exists() and not args.force:
        raise GuardError(f"Refusing to overwrite existing deck: {after}")
    instruction = read_json(instruction_path)
    slide_number = instruction.get("slide")
    if not isinstance(slide_number, int) or slide_number < 1:
        raise GuardError("Edit instruction requires a positive one-based slide number")
    changes = instruction.get("changes", [])
    note_changes = instruction.get("notes_changes", [])
    if not changes and not instruction.get("chart_values"):
        raise GuardError("Edit instruction requires at least one slide change")
    after.parent.mkdir(parents=True, exist_ok=True)
    temporary_handle = tempfile.NamedTemporaryFile(
        prefix=after.stem + "-", suffix=".pptx.tmp", dir=after.parent, delete=False
    )
    temporary_path = Path(temporary_handle.name)
    temporary_handle.close()
    try:
        with zipfile.ZipFile(before) as original:
            ordered = slide_parts(original)
            if slide_number > len(ordered):
                raise GuardError(f"Slide {slide_number} is outside the 1..{len(ordered)} deck range")
            target_part = ordered[slide_number - 1]
            if instruction.get("chart_values"):
                if changes or note_changes:
                    raise GuardError("Chart-value editing and text/notes editing require separate instructions and verification runs")
                if not isinstance(instruction["chart_values"], list) or len(instruction["chart_values"]) != 1 or not isinstance(instruction["chart_values"][0], dict):
                    raise GuardError("A chart edit requires chart_values to contain exactly one structured value request")
                chart_request = dict(instruction["chart_values"][0], slide=slide_number)
                try:
                    modified, chart_record = apply_value_edit(original, target_part, chart_request)
                except ChartDataError as error:
                    raise GuardError(str(error)) from error
                applied = [chart_record]
            else:
                target_root = ET.fromstring(original.read(target_part))
                applied = [apply_change_to_root(target_root, change, slide_number, target_part) for change in changes]
                modified = {target_part: serialize_xml(target_root)}
                target_notes = notes_part(original, target_part)
                if note_changes:
                    if not target_notes:
                        raise GuardError("The target slide has no editable notes part; refusing to invent a notes relationship")
                    notes_root = ET.fromstring(original.read(target_notes))
                    applied.extend(apply_change_to_root(notes_root, change, slide_number, target_notes) for change in note_changes)
                    modified[target_notes] = serialize_xml(notes_root)
            with zipfile.ZipFile(temporary_path, "w") as output:
                output.comment = original.comment
                for info in original.infolist():
                    data = modified.get(info.filename, original.read(info.filename))
                    output.writestr(copy.copy(info), data)
        os.replace(temporary_path, after)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
    delta = package_delta(before, after)
    allowed = set(modified)
    unexpected = sorted((set(delta["changed_parts"]) | set(delta["added_parts"]) | set(delta["removed_parts"])) - allowed)
    missing_expected = sorted(allowed - set(delta["changed_parts"]))
    report = {
        "schema_version": "pptx-guard-edit-v1",
        "status": "edited" if not unexpected and not missing_expected else "failed",
        "case_id": instruction.get("case_id"),
        "before": str(before),
        "after": str(after),
        "instruction": str(instruction_path),
        "target_slide": slide_number,
        "allowed_changed_parts": sorted(allowed),
        "unexpected_parts": unexpected,
        "expected_parts_without_byte_change": missing_expected,
        "reason": instruction.get("reason"),
        "source": instruction.get("source"),
        "changes": applied,
        "package_delta": delta,
    }
    write_json(destination, report, args.force, (before, after, instruction_path))
    print(json.dumps({"status": report["status"], "report": str(destination), "after": str(after)}, ensure_ascii=False))
    if unexpected or missing_expected:
        raise GuardError("Edited deck failed package-level scope verification; inspect the edit report")


def new_directory(path: Path):
    if path.exists() and any(path.iterdir()):
        raise GuardError(f"Render directory must be new or empty: {path}")
    path.mkdir(parents=True, exist_ok=True)


def run_process(command, timeout: int):
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except FileNotFoundError as exc:
        raise GuardError(f"Renderer executable was not found: {command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise GuardError(f"Renderer exceeded the explicit {timeout}s timeout") from exc


def rendered_images(folder: Path):
    images = {}
    for path in folder.glob("slide-*.png"):
        match = IMAGE_RE.match(path.name)
        if match:
            images[int(match.group(1))] = path
    return images


def normalize_pdftoppm_images(folder: Path):
    raw = sorted(folder.glob("slide-*.png"), key=lambda path: int(re.search(r"-(\d+)\.png$", path.name).group(1)))
    for path in raw:
        number = int(re.search(r"-(\d+)\.png$", path.name).group(1))
        destination = folder / f"slide-{number:03d}.png"
        if path.name != destination.name:
            path.replace(destination)


def render_presentation(args):
    source = args.pptx.resolve()
    output_dir = args.outdir.resolve()
    if not source.is_file():
        raise GuardError(f"PPTX does not exist: {source}")
    new_directory(output_dir)
    renderer = args.renderer
    if renderer == "auto":
        renderer = "powerpoint" if os.name == "nt" and importlib.util.find_spec("win32com") else "soffice"
    if renderer == "powerpoint":
        if os.name != "nt":
            raise GuardError("Use the soffice renderer on Linux; PowerPoint requires Windows.")
        command = [sys.executable, "-B", str(Path(__file__).with_name("windows_office.py")), "render",
                   str(source), str(output_dir)]
        display_command = command
    else:
        executable = shutil.which("soffice") or shutil.which("libreoffice")
        if not executable:
            raise GuardError("LibreOffice rendering requested, but neither soffice nor libreoffice is available")
        command = [executable, "--headless", "--convert-to", "pdf", "--outdir", str(output_dir), str(source)]
        display_command = command
    try:
        if renderer == "soffice":
            with tempfile.TemporaryDirectory(prefix="pptx-guard-profile-") as profile:
                command.insert(1, "-env:UserInstallation=" + Path(profile).resolve().as_uri())
                completed = run_process(command, args.timeout)
        else:
            completed = run_process(command, args.timeout)
    except GuardError as exc:
        write_json(output_dir / "render.json", {"status": "failed", "renderer": renderer, "error": str(exc)})
        raise
    if renderer == "soffice" and completed.returncode == 0:
        pdf = output_dir / (source.stem + ".pdf")
        if not pdf.is_file():
            raise GuardError("LibreOffice returned success but did not create the expected PDF")
        converter = shutil.which("pdftoppm")
        if not converter:
            raise GuardError("pdftoppm is required to turn the actual exported PDF into page PNGs")
        raster = run_process([converter, "-r", str(args.dpi), "-png", str(pdf), str(output_dir / "slide")], args.timeout)
        if raster.returncode != 0:
            raise GuardError(f"pdftoppm failed: {raster.stderr.strip()}")
        normalize_pdftoppm_images(output_dir)
    expected_count = inspect_presentation(source)["slide_count"]
    images = rendered_images(output_dir)
    pdf_candidates = list(output_dir.glob("*.pdf"))
    export_complete = len(images) == expected_count and len(pdf_candidates) == 1
    report = {
        "schema_version": "pptx-guard-render-v1",
        "status": "rendered" if export_complete else "failed",
        "renderer": renderer,
        "pdf_exported": len(pdf_candidates) == 1,
        "source": str(source),
        "command": display_command,
        "exit_code": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "expected_slide_count": expected_count,
        "rendered_page_count": len(images),
        "pdf": str(pdf_candidates[0]) if pdf_candidates else None,
        "pngs": [str(images[number]) for number in sorted(images)],
        "visual_review_required": True,
        "note": "Successful export does not by itself prove absence of clipping, overflow, font substitution or illegible labels.",
    }
    write_json(output_dir / "render.json", report, args.force)
    print(json.dumps({"status": report["status"], "render_dir": str(output_dir), "pages": len(images)}, ensure_ascii=False))
    if completed.returncode != 0 or report["status"] != "rendered":
        raise GuardError(f"Renderer failed or produced incomplete pages; inspect {output_dir / 'render.json'}")


def create_with_python_pptx(plan_path: Path, output: Path, template: Path | None):
    try:
        from pptx import Presentation
        from pptx.enum.shapes import PP_PLACEHOLDER
        from pptx.util import Inches, Pt
    except ImportError as exc:
        raise GuardError(
            "Non-Windows creation requires python-pptx (recommended version 1.0.x), "
            "or use a native Office path declared by the runtime; inspect/edit/verify have no such dependency"
        ) from exc
    plan = read_json(plan_path)
    if not plan.get("slides"):
        raise GuardError("The page plan must contain at least one slide")
    prs = Presentation(str(template)) if template else Presentation()
    if len(prs.slides) and not plan.get("keep_existing_slides", False):
        raise GuardError("The template already contains slides; specify keep_existing_slides=true or use the edit workflow")
    for spec in plan.get("slides", []):
        if spec.get("layout_name"):
            layouts = [layout for layout in prs.slide_layouts if layout.name == spec["layout_name"]]
            if len(layouts) != 1:
                raise GuardError(f"layout_name must match exactly one layout: {spec['layout_name']}")
            layout = layouts[0]
        else:
            candidates = list(prs.slide_layouts)
            layout = candidates[1] if len(candidates) > 1 and spec.get("role") != "title" else candidates[0]
        slide = prs.slides.add_slide(layout)
        title = slide.shapes.title
        if title is None and spec.get("claim"):
            raise GuardError("Selected layout has no title placeholder for the requested claim; choose an explicit layout_name")
        if title is not None and spec.get("claim"):
            title.text = str(spec["claim"])
            if not template:
                title.name = "SlideClaim"
        placeholders = list(slide.placeholders)
        body = None
        if spec.get("body_placeholder_idx") is not None:
            body = next((shape for shape in placeholders if shape.placeholder_format.idx == spec["body_placeholder_idx"]), None)
        if body is None:
            body = next((shape for shape in placeholders if shape != title and shape.placeholder_format.type in (
                PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT, PP_PLACEHOLDER.SUBTITLE
            )), None)
        if body is None and spec.get("bullets"):
            raise GuardError("Selected layout has no body placeholder; set body_placeholder_idx or use another explicit layout")
        if body is not None and spec.get("bullets") is not None:
            if not template:
                body.name = "PresentationSubtitle" if spec.get("role") == "title" else "SupportingPoints"
            frame = body.text_frame
            frame.clear()
            for index, bullet in enumerate(spec.get("bullets", [])):
                paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
                paragraph.text = str(bullet)
        evidence = spec.get("evidence")
        evidence_written = False
        if evidence and spec.get("evidence_placeholder_idx") is not None:
            evidence_shape = next((shape for shape in placeholders if shape.placeholder_format.idx == spec["evidence_placeholder_idx"]), None)
            if evidence_shape is not None:
                evidence_shape.text = str(evidence)
                evidence_written = True
        if evidence and not template and not evidence_written:
            footer = slide.shapes.add_textbox(Inches(0.45), prs.slide_height - Inches(0.60),
                                             prs.slide_width - Inches(0.90), Inches(0.40))
            footer.name = "EvidenceLocator"
            footer.text_frame.word_wrap = True
            footer.text_frame.paragraphs[0].text = str(evidence)
            footer.text_frame.paragraphs[0].font.size = Pt(9)
            evidence_written = True
        figure = spec.get("figure")
        if figure:
            figure_path = (plan_path.parent / figure["path"]).resolve() if not Path(figure["path"]).is_absolute() else Path(figure["path"]).resolve()
            if not figure_path.is_file():
                raise GuardError(f"Figure source does not exist: {figure_path}")
            if figure.get("placeholder_idx") is not None:
                picture_slot = next((shape for shape in placeholders if shape.placeholder_format.idx == figure["placeholder_idx"]), None)
                if picture_slot is None:
                    raise GuardError(f"Requested picture placeholder is absent: {figure['placeholder_idx']}")
                picture_slot.insert_picture(str(figure_path))
            else:
                position = figure.get("position_inches")
                if not position or len(position) != 4:
                    raise GuardError("Floating figures need position_inches=[left,top,width,height]; zero width or height preserves aspect ratio")
                left, top, width, height = position
                slide.shapes.add_picture(
                    str(figure_path), Inches(left), Inches(top),
                    width=Inches(width) if width else None, height=Inches(height) if height else None,
                )
        notes = spec.get("speaker_notes", "")
        if notes or (evidence and not evidence_written):
            note_body = notes if evidence_written or not evidence else f"{notes}\n\nEvidence: {evidence}".strip()
            slide.notes_slide.notes_text_frame.text = note_body
    prs.save(str(output))


def create_presentation(args):
    output = args.output.resolve()
    if output.exists() and not args.force:
        raise GuardError(f"Refusing to overwrite existing deck: {output}")
    plan_path = args.plan.resolve()
    destination = args.out.resolve()
    source_text = read_json(plan_path)
    protected_inputs = [plan_path]
    protected_paths = [plan_path, output]
    for source_key in ("starting_deck", "source_pptx"):
        source_value = source_text.get(source_key)
        if source_value:
            resolved_source = Path(source_value)
            if not resolved_source.is_absolute():
                resolved_source = plan_path.parent / resolved_source
            resolved_source = resolved_source.resolve()
            protected_inputs.append(resolved_source)
            protected_paths.append(resolved_source)
            if resolved_source == output:
                raise GuardError(f"Protected source presentation must not be used as --output: {source_key}")
            if not resolved_source.is_file():
                raise GuardError(f"Source presentation does not exist: {resolved_source} ({source_key})")
    slides = source_text.get("slides", [])
    if isinstance(slides, list):
        for spec in slides:
            figure = spec.get("figure") if isinstance(spec, dict) else None
            figure_value = figure.get("path") if isinstance(figure, dict) else None
            if not isinstance(figure_value, str) or not figure_value:
                continue
            figure_path = Path(figure_value)
            if not figure_path.is_absolute():
                figure_path = plan_path.parent / figure_path
            figure_path = figure_path.resolve()
            protected_inputs.append(figure_path)
            protected_paths.append(figure_path)
    template = args.template.resolve() if args.template else None
    if template and template == output:
        raise GuardError("Refusing to overwrite the template")
    if template and not template.is_file():
        raise GuardError(f"Template does not exist: {template}")
    if template:
        protected_inputs.append(template)
        protected_paths.append(template)
    preflight_output_destination(output, protected_inputs)
    preflight_report_destination(destination, protected_paths, args.force)
    output.parent.mkdir(parents=True, exist_ok=True)
    backend = args.backend
    if backend == "auto":
        backend = "python-pptx"
        if not template and os.name == "nt" and not importlib.util.find_spec("pptx"):
            backend = "powerpoint"
    if backend == "powerpoint":
        if template or os.name != "nt":
            raise GuardError("For an explicit template or a Linux host, select the python-pptx backend.")
        worker = Path(__file__).with_name("windows_office.py")
        completed = run_process([sys.executable, "-B", str(worker), "create", str(plan_path), str(output)], args.timeout)
        if completed.returncode != 0:
            raise GuardError(f"PowerPoint creation failed: {completed.stderr or completed.stdout}")
    else:
        create_with_python_pptx(plan_path, output, template)
    report = inspect_presentation(output)
    report.update({"backend": backend, "plan": str(plan_path), "template": str(template) if template else None})
    write_json(destination, report, args.force, protected_paths)
    print(json.dumps({"status": "created", "pptx": str(output), "inspection": str(destination)}, ensure_ascii=False))


def compare_renders(before_dir: Path, after_dir: Path, target: int, slide_count: int, diff_dir: Path):
    try:
        from PIL import Image, ImageChops, ImageDraw
    except ImportError as exc:
        raise GuardError("Pillow is required for real pixel comparison; file hashes alone are not accepted as a visual diff") from exc
    before = rendered_images(before_dir)
    after = rendered_images(after_dir)
    expected = set(range(1, slide_count + 1))
    pages = []
    if set(before) != expected or set(after) != expected:
        raise GuardError(
            f"Rendered page sets differ from the deck: before={sorted(before)}, after={sorted(after)}, expected={sorted(expected)}"
        )
    diff_dir.mkdir(parents=True, exist_ok=True)
    for page in range(1, slide_count + 1):
        with Image.open(before[page]) as before_source, Image.open(after[page]) as after_source:
            original = before_source.convert("RGB")
            edited = after_source.convert("RGB")
            if original.size != edited.size:
                pages.append({"slide": page, "status": "size_changed", "before_size": original.size, "after_size": edited.size})
                continue
            difference = ImageChops.difference(original, edited)
            bbox = difference.getbbox()
            mask = difference.convert("L").point(lambda value: 255 if value else 0)
            changed_pixels = mask.histogram()[255]
            pages.append({
                "slide": page,
                "target": page == target,
                "size": list(original.size),
                "pixel_identical": bbox is None,
                "changed_pixels": changed_pixels,
                "changed_fraction": changed_pixels / float(original.size[0] * original.size[1]),
                "difference_bbox": list(bbox) if bbox else None,
                "status": "unchanged" if bbox is None else "changed",
            })
            if bbox and page == target:
                difference.save(diff_dir / f"slide-{page:03d}-diff.png")
                comparison = Image.new("RGB", (original.width * 2, original.height + 42), "white")
                comparison.paste(original, (0, 42))
                comparison.paste(edited, (original.width, 42))
                draw = ImageDraw.Draw(comparison)
                draw.text((12, 13), "BEFORE - actual render", fill="black")
                draw.text((original.width + 12, 13), "AFTER - actual render", fill="black")
                comparison.save(diff_dir / f"slide-{page:03d}-before-after.png")
    return pages


def finite_decimal_equal(left, right) -> bool:
    """Compare native numeric evidence without allowing invalid/NaN text to escape."""
    try:
        return chart_number(left, "native numeric evidence") == chart_number(right, "expected numeric evidence")
    except (ChartDataError, TypeError, ValueError, AttributeError):
        return False


def captured_value_equal(before, after) -> bool:
    """Categories/labels are captured text or arrays, not aliases for numerically equal values."""
    if type(before) is not type(after):
        return False
    if isinstance(before, list):
        return len(before) == len(after) and all(captured_value_equal(a, b) for a, b in zip(before, after))
    return before == after


def numeric_array_equal(before, after) -> bool:
    return (
        isinstance(before, list) and isinstance(after, list) and len(before) == len(after)
        and all(finite_decimal_equal(a, b) for a, b in zip(before, after))
    )


def load_native_proof(path: Path | None, option_name: str):
    if path is None:
        return None, f"required {option_name} was not supplied"
    try:
        return read_json(path), None
    except (GuardError, OSError) as error:
        return None, str(error)


def native_proof_validation_errors(
    proof, source: Path, source_sha256: str, chart_request: dict, chart_readback: dict,
    expected_number, before: bool,
):
    """Validate real v2 evidence and independently recalculate all critical comparisons."""
    if not isinstance(proof, dict):
        return ["proof root must be a JSON object"]
    errors = []
    point_index = chart_readback["point_index"]
    expected_label = chart_request.get("expected_label")
    expected_metadata = {
        "schema_version": "pptx-guard-native-chart-proof-v2",
        "status": "passed",
        "source": str(source),
        "source_sha256_before_read": source_sha256,
        "source_sha256_after_read": source_sha256,
        "slide": chart_request["slide"],
        "chart_title": chart_readback["chart_title"],
        "series": chart_request["series"],
        "point_index": point_index,
        "worksheet": chart_readback["worksheet"],
        "cell": chart_readback["cell"],
        "source_unchanged_after_reopen": True,
        "fresh_process_readonly_reopen": True,
        "observation_only": before,
        "label_check": "observed_only" if before else "exact_text" if expected_label is not None else "numeric_equivalence",
    }
    for key, expected in expected_metadata.items():
        if key not in proof or not captured_value_equal(proof[key], expected):
            errors.append(f"{key} does not match the required {('before' if before else 'final')} proof value")
    if "expected_label" not in proof:
        errors.append("expected_label field is missing")
    elif proof["expected_label"] is not None and (not isinstance(proof["expected_label"], str) or not proof["expected_label"]):
        errors.append("expected_label must be null or a non-empty string")
    if not finite_decimal_equal(proof.get("expected_value"), expected_number):
        errors.append("expected_value is not the finite numeric requested old/new value")
    if not finite_decimal_equal(proof.get("worksheet_value"), expected_number):
        errors.append("worksheet_value does not independently match the expected value")

    checks = proof.get("checks")
    if not isinstance(checks, dict):
        errors.append("checks must be a JSON object")
        checks = {}
    for key in (
        "worksheet_value_matches", "cache_value_matches", "display_label_observed",
        "categories_readable", "native_source_readback_passed",
    ):
        if checks.get(key) is not True:
            errors.append(f"checks.{key} is not true")
    if before:
        if proof.get("expected_label") is not None:
            errors.append("before observation expected_label must be null; it is not a final label claim")
        if "display_label_matches" not in checks or checks["display_label_matches"] is not None:
            errors.append("before observation checks.display_label_matches must be null")
    elif checks.get("display_label_matches") is not True:
        errors.append("final checks.display_label_matches is not true")

    for key in ("presentation_application", "workbook_application"):
        application = proof.get(key)
        if not isinstance(application, dict) or not isinstance(application.get("name"), str) or not application["name"].strip():
            errors.append(f"{key}.name is missing")
        version = application.get("version") if isinstance(application, dict) else None
        if not isinstance(version, str) or not version.strip():
            errors.append(f"{key}.version is missing or is not a non-empty string")
        elif len(version) > 64 or not APPLICATION_VERSION_RE.fullmatch(version.strip()):
            errors.append(f"{key}.version must contain between two and four numeric dot-separated components")

    values = proof.get("series_values")
    if not isinstance(values, list) or not isinstance(point_index, int) or isinstance(point_index, bool) or not 0 <= point_index < len(values):
        errors.append("series_values is missing the selected point index")
    elif not finite_decimal_equal(values[point_index], expected_number):
        errors.append("series_values selected point does not independently match the expected value")

    display_label = proof.get("display_label")
    if not isinstance(display_label, str):
        errors.append("display_label was not observed as text")
    elif not before:
        if expected_label is not None:
            if proof.get("expected_label") != expected_label:
                errors.append("proof expected_label does not match chart_values[0].expected_label")
            if display_label != expected_label:
                errors.append("display_label does not exactly match chart_values[0].expected_label")
        else:
            if proof.get("expected_label") is not None:
                errors.append("proof declares an undeclared exact expected_label")
            if not finite_decimal_equal(display_label, expected_number):
                errors.append("display_label is not finite-decimal equivalent to the requested new value")

    if proof.get("selected_categories_readable") is not True:
        errors.append("selected_categories_readable is not true")
    snapshots = proof.get("series_snapshots")
    if not isinstance(snapshots, list):
        errors.append("series_snapshots is not an array")
    else:
        selected = [item for item in snapshots if isinstance(item, dict) and item.get("name") == chart_request["series"]]
        if len(selected) != 1:
            errors.append("series_snapshots does not contain exactly one selected series")
        else:
            snapshot = selected[0]
            snapshot_values = snapshot.get("values")
            snapshot_categories = snapshot.get("categories")
            snapshot_labels = snapshot.get("labels")
            if snapshot.get("categories_readable") is not True:
                errors.append("selected series snapshot categories_readable is not true")
            if not numeric_array_equal(values, snapshot_values):
                errors.append("series_values is inconsistent with the selected series snapshot")
            if not captured_value_equal(proof.get("selected_categories"), snapshot_categories):
                errors.append("selected_categories is inconsistent with the selected series snapshot")
            if not isinstance(snapshot_labels, list) or not isinstance(point_index, int) or isinstance(point_index, bool) or not 0 <= point_index < len(snapshot_labels):
                errors.append("selected snapshot labels are missing the target index")
            elif not isinstance(display_label, str) or not captured_value_equal(display_label, snapshot_labels[point_index]):
                errors.append("display_label is inconsistent with the selected series snapshot")
    return errors


def compare_native_chartstate(before_proof, after_proof, selected_series: str, point_index: int):
    """Compare collection-order snapshots while exempting only the selected target value/label."""
    before_snapshots = before_proof.get("series_snapshots") if isinstance(before_proof, dict) else None
    after_snapshots = after_proof.get("series_snapshots") if isinstance(after_proof, dict) else None
    details = {
        "selected_series": selected_series,
        "target_point_index": point_index,
        "before_series_count": len(before_snapshots) if isinstance(before_snapshots, list) else None,
        "after_series_count": len(after_snapshots) if isinstance(after_snapshots, list) else None,
        "selected_series_ordinals": {"before": [], "after": []},
        "mismatches": [],
        "missing_before_evidence": [],
        "missing_after_evidence": [],
        "unchanged": False,
    }
    missing = {"before": details["missing_before_evidence"], "after": details["missing_after_evidence"]}
    mismatches = details["mismatches"]
    if not isinstance(before_snapshots, list):
        missing["before"].append("series_snapshots array is absent")
    if not isinstance(after_snapshots, list):
        missing["after"].append("series_snapshots array is absent")
        return details
    if not isinstance(before_snapshots, list):
        return details

    before_selected = [index for index, item in enumerate(before_snapshots)
                       if isinstance(item, dict) and item.get("name") == selected_series]
    after_selected = [index for index, item in enumerate(after_snapshots)
                      if isinstance(item, dict) and item.get("name") == selected_series]
    details["selected_series_ordinals"] = {
        "before": [index + 1 for index in before_selected],
        "after": [index + 1 for index in after_selected],
    }
    if len(before_selected) != 1:
        missing["before"].append("exactly one selected series is required in collection-order snapshots")
    if len(after_selected) != 1:
        missing["after"].append("exactly one selected series is required in collection-order snapshots")
    if len(before_selected) == 1 and len(after_selected) == 1 and before_selected != after_selected:
        mismatches.append({"field": "selected_series_order", "before": before_selected[0] + 1, "after": after_selected[0] + 1})
    if len(before_snapshots) != len(after_snapshots):
        mismatches.append({"field": "series_count", "before": len(before_snapshots), "after": len(after_snapshots)})

    selected_ordinals = set(before_selected) | set(after_selected)
    for ordinal in range(max(len(before_snapshots), len(after_snapshots))):
        snapshots = {}
        for phase, collection in (("before", before_snapshots), ("after", after_snapshots)):
            if ordinal >= len(collection):
                missing[phase].append(f"series ordinal {ordinal + 1} is absent")
                continue
            if not isinstance(collection[ordinal], dict):
                missing[phase].append(f"series ordinal {ordinal + 1} is not an object")
                continue
            snapshots[phase] = collection[ordinal]
        if len(snapshots) != 2:
            continue
        before_snapshot = snapshots["before"]
        after_snapshot = snapshots["after"]
        before_name = before_snapshot.get("name")
        after_name = after_snapshot.get("name")
        series_name = before_name if isinstance(before_name, str) else after_name
        is_selected = ordinal in selected_ordinals or before_name == selected_series or after_name == selected_series
        if not isinstance(before_name, str) or not isinstance(after_name, str) or before_name != after_name:
            mismatches.append({
                "series_ordinal": ordinal + 1, "field": "name",
                "before": before_name, "after": after_name,
            })

        arrays = {"before": {}, "after": {}}
        for phase, snapshot in snapshots.items():
            for field in ("values", "categories", "labels"):
                value = snapshot.get(field)
                if not isinstance(value, list):
                    missing[phase].append(f"series ordinal {ordinal + 1} {field} array is absent")
                else:
                    arrays[phase][field] = value
            if snapshot.get("categories_readable") is not True:
                missing[phase].append(f"series ordinal {ordinal + 1} categories_readable is not true")
            if all(field in arrays[phase] for field in ("values", "categories", "labels")):
                lengths = {field: len(arrays[phase][field]) for field in ("values", "categories", "labels")}
                if len(set(lengths.values())) != 1:
                    mismatches.append({
                        "series_ordinal": ordinal + 1, "series": series_name,
                        "field": "snapshot_shape", "phase": phase, "lengths": lengths,
                    })

        for field in ("values", "categories", "labels"):
            if field not in arrays["before"] or field not in arrays["after"]:
                continue
            before_values = arrays["before"][field]
            after_values = arrays["after"][field]
            if len(before_values) != len(after_values):
                mismatches.append({
                    "series_ordinal": ordinal + 1, "series": series_name, "field": field + "_length",
                    "before": len(before_values), "after": len(after_values),
                })
            for index, (before_value, after_value) in enumerate(zip(before_values, after_values)):
                if is_selected and index == point_index and field in ("values", "labels"):
                    continue
                if field == "values":
                    equal = finite_decimal_equal(before_value, after_value)
                elif field == "labels":
                    equal = isinstance(before_value, str) and isinstance(after_value, str) and captured_value_equal(before_value, after_value)
                else:
                    equal = captured_value_equal(before_value, after_value)
                if not equal:
                    mismatches.append({
                        "series_ordinal": ordinal + 1, "series": series_name,
                        "field": field, "point_index": index,
                        "before": before_value, "after": after_value,
                    })
    details["unchanged"] = not mismatches and not missing["before"] and not missing["after"]
    return details


def verify_edit(args):
    before = args.before.resolve()
    after = args.after.resolve()
    instruction_path = args.instruction.resolve()
    native_before_path = getattr(args, "native_before_chart_proof", None)
    native_before_path = native_before_path.resolve() if native_before_path else None
    native_path = getattr(args, "native_chart_proof", None)
    native_path = native_path.resolve() if native_path else None
    destination = args.out.resolve()
    protected_paths = [before, after, instruction_path, native_before_path, native_path]
    preflight_report_destination(destination, protected_paths, args.force)
    instruction = read_json(instruction_path)
    target = instruction.get("slide")
    if not isinstance(target, int) or target < 1:
        raise GuardError("Edit instruction has no valid target slide")
    chart_mode = bool(instruction.get("chart_values"))
    before_inventory = inspect_presentation(before)
    after_inventory = inspect_presentation(after)
    if before_inventory["slide_count"] != after_inventory["slide_count"]:
        raise GuardError("Slide count changed during a local edit")
    if target > after_inventory["slide_count"]:
        raise GuardError("Target slide is outside the edited deck")
    delta = package_delta(before, after)
    with zipfile.ZipFile(before) as archive:
        ordered = slide_parts(archive)
        allowed = {ordered[target - 1]}
        if instruction.get("notes_changes"):
            note_name = notes_part(archive, ordered[target - 1])
            if note_name:
                allowed.add(note_name)
    chart_readbacks = []
    native_before_proof = None
    native_proof = None
    native_before_errors = []
    native_final_errors = []
    native_before_proof_valid = False
    native_proof_valid = False
    native_chartstate_comparison = None
    if chart_mode:
        if not isinstance(instruction["chart_values"], list) or len(instruction["chart_values"]) != 1 or not isinstance(instruction["chart_values"][0], dict):
            raise GuardError("Verification requires exactly one structured chart_values request")
        chart_request = dict(instruction["chart_values"][0], slide=target)
        try:
            with zipfile.ZipFile(before) as original:
                before_chart = readback(original, ordered[target - 1], chart_request, True)
            with zipfile.ZipFile(after) as edited:
                after_part = slide_parts(edited)[target - 1]
                after_chart = readback(edited, after_part, chart_request, False)
        except ChartDataError as error:
            raise GuardError(str(error)) from error
        chart_readbacks = [{"phase": "before", "values": before_chart}, {"phase": "after", "values": after_chart}]
        if [before_chart["chart_part"], before_chart["embedded_workbook_part"]] != [after_chart["chart_part"], after_chart["embedded_workbook_part"]]:
            raise GuardError("Chart or embedded-workbook identity changed; refusing to treat replacement/relinking as one value edit")
        allowed = {after_chart["chart_part"], after_chart["embedded_workbook_part"]}

        native_before_proof, before_load_error = load_native_proof(native_before_path, "--native-before-chart-proof")
        native_proof, final_load_error = load_native_proof(native_path, "--native-chart-proof")
        expected_old = chart_number(chart_request["old"], "requested old value")
        expected_new = chart_number(chart_request["new"], "requested new value")
        if before_load_error:
            native_before_errors = [before_load_error]
        else:
            native_before_errors = native_proof_validation_errors(
                native_before_proof, before, sha256(before.read_bytes()), chart_request, before_chart, expected_old, True,
            )
        if final_load_error:
            native_final_errors = [final_load_error]
        else:
            native_final_errors = native_proof_validation_errors(
                native_proof, after, sha256(after.read_bytes()), chart_request, after_chart, expected_new, False,
            )
        native_before_proof_valid = not native_before_errors
        native_proof_valid = not native_final_errors
        native_chartstate_comparison = compare_native_chartstate(
            native_before_proof, native_proof, chart_request["series"], after_chart["point_index"],
        )
    changed_or_structural = set(delta["changed_parts"]) | set(delta["added_parts"]) | set(delta["removed_parts"])
    unexpected = sorted(changed_or_structural - allowed)
    text_checks = []
    final_slide = after_inventory["slides"][target - 1]
    for part_kind, shape_list, requested_changes in (
        ("slide", final_slide["shapes"], instruction.get("changes", [])),
        ("notes", final_slide.get("notes_shapes", []), instruction.get("notes_changes", [])),
    ):
        for change in requested_changes:
            selected = [shape for shape in shape_list
                        if (change.get("shape_id") is None or shape["shape_id"] == str(change["shape_id"]))
                        and (not change.get("shape_name") or shape["shape_name"] == change["shape_name"])]
            selected_text = "\n".join(shape["text"] for shape in selected)
            text_checks.append({
                "part_kind": part_kind,
                "shape_id": change.get("shape_id"),
                "shape_name": change.get("shape_name"),
                "selector_match_count": len(selected),
                "new_text_present": bool(change.get("new")) and change.get("new") in selected_text,
                "old_text_absent": change.get("old") in change.get("new", "") or change.get("old") not in selected_text,
            })
    pages = compare_renders(args.before_render_dir.resolve(), args.after_render_dir.resolve(), target, after_inventory["slide_count"], args.diff_dir.resolve())
    target_page = pages[target - 1]
    other_pages = [page for index, page in enumerate(pages, 1) if index != target]
    checks = {
        "same_slide_count": before_inventory["slide_count"] == after_inventory["slide_count"],
        "only_allowed_package_parts_changed": not unexpected and not delta["added_parts"] and not delta["removed_parts"],
        "requested_text_applied": all(item["selector_match_count"] == 1 and item["new_text_present"] and item["old_text_absent"] for item in text_checks),
        "target_render_changed": target_page["status"] == "changed",
        "non_target_renders_pixel_identical": all(page["status"] == "unchanged" for page in other_pages),
        "all_render_dimensions_unchanged": all(page["status"] != "size_changed" for page in pages),
    }
    if chart_mode:
        expected_number = chart_number(chart_request["new"], "requested new value")
        checks.update({
            "embedded_worksheet_and_value_cache_updated": chart_number(after_chart["worksheet_value"], "final worksheet value") == expected_number and chart_number(after_chart["cached_value"], "final chart cache") == expected_number,
            "native_reopen_display_label_and_workbook_verified": native_before_proof_valid and native_proof_valid,
            "unselected_native_chartstate_unchanged": bool(native_chartstate_comparison["unchanged"]),
        })
        native_check_names = {
            "native_reopen_display_label_and_workbook_verified", "unselected_native_chartstate_unchanged",
        }
        package_and_render_checks = all(value for key, value in checks.items() if key not in native_check_names)
        report_status = "passed" if all(checks.values()) else "partial" if package_and_render_checks else "failed"
    else:
        report_status = "passed" if all(checks.values()) else "failed"
    report = {
        "schema_version": "pptx-guard-verification-v2" if chart_mode else "pptx-guard-verification-v1",
        "status": report_status,
        "case_id": instruction.get("case_id"),
        "before": str(before),
        "after": str(after),
        "target_slide": target,
        "allowed_changed_parts": sorted(allowed),
        "unexpected_parts": unexpected,
        "package_delta": delta,
        "text_checks": text_checks,
        "chart_readbacks": chart_readbacks,
        "native_chart_proof": native_proof,
        "native_proof_status": "validated for this exact output SHA" if native_proof_valid else "missing or inconsistent; no package-only label claim" if chart_mode else "not applicable to text-only editing",
        "render_diff": pages,
        "checks": checks,
        "source": instruction.get("source"),
        "reason": instruction.get("reason"),
        "manual_visual_review_required": True,
        "note": "Pixel identity proves no detected non-target render change. The target page still needs visual inspection for clipping, overflow and scientific fidelity.",
    }
    if chart_mode:
        report.update({
            "native_before_chart_proof": native_before_proof,
            "native_before_proof_status": "validated for this exact before-source SHA" if native_before_proof_valid else "missing or inconsistent; no before-source observation claim",
            "native_proof_validation": {
                "before": {
                    "path": str(native_before_path) if native_before_path else None,
                    "valid": native_before_proof_valid,
                    "errors": native_before_errors,
                },
                "final": {
                    "path": str(native_path) if native_path else None,
                    "valid": native_proof_valid,
                    "errors": native_final_errors,
                },
            },
            "native_chartstate_comparison": native_chartstate_comparison,
        })
    write_json(destination, report, args.force, protected_paths)
    print(json.dumps({"status": report["status"], "checks": checks, "report": str(destination)}, ensure_ascii=False))
    if report["status"] != "passed":
        raise GuardError("Verification did not complete all required checks; inspect verification JSON, native-label evidence and target/non-target renders")


def audit_result(args):
    case_path = args.case.resolve()
    result_path = args.result.resolve()
    destination = args.out.resolve()
    protected_paths = (case_path, result_path)
    preflight_report_destination(destination, protected_paths, args.force)
    case = read_json(case_path)
    result = read_json(result_path)
    contract = case.get("output_contract", {})
    missing = []
    recognized = True
    required = []
    if isinstance(contract, dict):
        if isinstance(contract.get("fields"), dict):
            required = list(contract["fields"])
        elif isinstance(contract.get("properties"), dict):
            required = list(contract.get("required", contract["properties"]))
        elif isinstance(contract.get("required"), list):
            required = contract["required"]
        elif contract and all(isinstance(value, str) for value in contract.values()):
            required = list(contract)
        else:
            recognized = False
    elif isinstance(contract, list) and all(isinstance(item, str) for item in contract):
        required = contract
    elif contract:
        recognized = False
    missing = [name for name in required if name not in result]
    expected_case_id = case.get("case_id", case.get("id"))
    case_id_ok = "case_id" in result and (expected_case_id is None or result["case_id"] == expected_case_id)
    checks = {
        "case_id_present_and_matches": case_id_ok,
        "all_recognized_contract_fields_present": recognized and not missing,
        "contract_shape_recognized": recognized,
    }
    report = {
        "status": "passed" if all(checks.values()) else "failed",
        "expected_case_id": expected_case_id,
        "required_fields": required,
        "missing_fields": missing,
        "checks": checks,
        "note": "An unrecognized output_contract must be mapped manually; this audit never invents replacement fields.",
    }
    write_json(destination, report, args.force, protected_paths)
    print(json.dumps(report, ensure_ascii=False))
    if report["status"] != "passed":
        raise GuardError("Result contract audit failed")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    inspect_parser = sub.add_parser("inspect", help="Extract slide-order, editable text, shape selectors, notes and template hashes")
    inspect_parser.add_argument("--pptx", type=Path, required=True)
    inspect_parser.add_argument("--out", type=Path)
    inspect_parser.add_argument("--force", action="store_true")

    create_parser = sub.add_parser("create", help="Create an editable deck from a JSON page plan; never overwrite an input template")
    create_parser.add_argument("--plan", type=Path, required=True)
    create_parser.add_argument("--output", type=Path, required=True)
    create_parser.add_argument("--out", type=Path, required=True, help="New inspection JSON path")
    create_parser.add_argument("--template", type=Path)
    create_parser.add_argument("--backend", choices=("auto", "powerpoint", "python-pptx"), default="auto")
    create_parser.add_argument("--timeout", type=int, default=180)
    create_parser.add_argument("--force", action="store_true")


    render_parser = sub.add_parser("render", help="Export actual PDF and one PNG per slide using PowerPoint or LibreOffice")
    render_parser.add_argument("--pptx", type=Path, required=True)
    render_parser.add_argument("--outdir", type=Path, required=True)
    render_parser.add_argument("--renderer", choices=("auto", "powerpoint", "soffice"), default="auto")
    render_parser.add_argument("--dpi", type=int, default=144)
    render_parser.add_argument("--timeout", type=int, default=240)
    render_parser.add_argument("--force", action="store_true")

    edit_parser = sub.add_parser("edit", help="Apply exact text changes to one slide without rewriting any non-target package part")
    edit_parser.add_argument("--before", type=Path, required=True)
    edit_parser.add_argument("--after", type=Path, required=True)
    edit_parser.add_argument("--instruction", type=Path, required=True)
    edit_parser.add_argument("--out", type=Path)
    edit_parser.add_argument("--force", action="store_true")

    verify_parser = sub.add_parser("verify", help="Verify requested text, package scope, actual rendered target change and unchanged other pages")
    verify_parser.add_argument("--before", type=Path, required=True)
    verify_parser.add_argument("--after", type=Path, required=True)
    verify_parser.add_argument("--instruction", type=Path, required=True)
    verify_parser.add_argument("--before-render-dir", type=Path, required=True)
    verify_parser.add_argument("--after-render-dir", type=Path, required=True)
    verify_parser.add_argument("--diff-dir", type=Path, required=True)
    verify_parser.add_argument("--native-before-chart-proof", type=Path, help="Required actual v2 BEFORE-source observe-only report used to prove unaffected native chart state is unchanged")
    verify_parser.add_argument("--native-chart-proof", type=Path, help="Required actual fresh-process v2 Office/WPS final readback report for this exact output file")
    verify_parser.add_argument("--out", type=Path, required=True)
    verify_parser.add_argument("--force", action="store_true")

    audit_parser = sub.add_parser("audit-result", help="Check case_id and recognizable output_contract fields without inventing schema")
    audit_parser.add_argument("--case", type=Path, required=True)
    audit_parser.add_argument("--result", type=Path, required=True)
    audit_parser.add_argument("--out", type=Path, required=True)
    audit_parser.add_argument("--force", action="store_true")
    return parser


def main():
    args = build_parser().parse_args()
    if args.command == "inspect":
        source = args.pptx.resolve()
        destination = args.out.resolve() if args.out else None
        if destination:
            preflight_report_destination(destination, (source,), args.force)
        report = inspect_presentation(source)
        if destination:
            write_json(destination, report, args.force, (source,))
            print(json.dumps({"status": "inspected", "slides": report["slide_count"], "report": str(destination)}, ensure_ascii=False))
        else:
            print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.command == "create":
        create_presentation(args)
    elif args.command == "render":
        render_presentation(args)
    elif args.command == "edit":
        guarded_edit(args)
    elif args.command == "verify":
        verify_edit(args)
    elif args.command == "audit-result":
        audit_result(args)


if __name__ == "__main__":
    try:
        main()
    except (GuardError, ChartDataError) as error:
        print(f"pptx_guard error: {error}", file=sys.stderr)
        sys.exit(2)
    except (zipfile.BadZipFile, ET.ParseError, OSError) as error:
        print(f"pptx_guard error: {error}", file=sys.stderr)
        sys.exit(2)
