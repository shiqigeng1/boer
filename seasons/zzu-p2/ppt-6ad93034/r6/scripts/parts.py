"""Office package access, run-aware replacements and PDF/PNG export."""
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
try:
    from lxml import etree as ET
except ImportError:
    import xml.etree.ElementTree as ET

from chart_values import inspect_slide_charts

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
class GuardError(RuntimeError):
    """A deterministic, user-actionable workflow failure."""


def write_json(path,value,*args):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2),encoding="utf8")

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
        if node.tag == f"{{{NS['a']}}}fld":
            yield nodes
            nodes = []
        elif node.tag == TEXT_TAG:
            if hasattr(node,"getparent") and node.getparent().tag.endswith("}fld"):
                continue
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
    return posixpath.normpath(posixpath.join(posixpath.dirname(source_part), target)).lstrip("/")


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
                    "slide_links": [{"relationship":rid,"target":resolve_part(part,rel["Target"])}
                                    for rid,rel in relationship_map(archive, f"{posixpath.dirname(part)}/_rels/{posixpath.basename(part)}.rels").items()
                                    if rel.get("Type","").endswith("/slide") and rel.get("TargetMode")!="External"],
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
        literal=re.escape(old)
        if re.fullmatch(r"[+-]?\d+(?:[.]\d+)?%?",old):
            literal=r"(?<![\d.,+\-])"+literal+r"(?!\d|[.,]\d)"
        starts = [match.start() for match in re.finditer(literal, text)]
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
    container = shape
    if "cell" in change:
        row,col = change["cell"]
        if min(row,col)<1:
            raise GuardError("one-based table coordinates required")
        container = shape.findall(".//a:tr", NS)[row-1].findall("a:tc", NS)[col-1]
        if container.get("vMerge") or container.get("hMerge"):
            raise GuardError("select the anchor of the merged cell")
    elif metadata["kind"] == "graphicFrame":
        raise GuardError("table requires a cell selector; use chart_values for charts")
    for paragraph in container.findall(".//a:p", NS):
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
    after_text = metadata["text"] = read_text(container)
    if new and new not in after_text:
        raise GuardError("Replacement text is not present after the requested edit")
    if old not in new and change.get("old_must_disappear", True) and old in after_text and not re.fullmatch(r"[+-]?\d+(?:[.]\d+)?%?",old):
        raise GuardError("Old text remains in the selected shape after replacement")
    return {
        "slide": slide,
        "part": part,
        "shape_id": metadata["shape_id"],
        "shape_name": metadata["shape_name"],
        "old": old,
        "new": new,
        "occurrences": actual,
        "cell": change.get("cell"), "resulting_text": after_text,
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
        command = [sys.executable, "-B", str(Path(__file__).with_name("office.py")), "render",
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


