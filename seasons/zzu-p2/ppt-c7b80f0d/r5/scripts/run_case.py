#!/usr/bin/env python3
"""Discover, build, verify, and finalize evidence-based paper deck outputs.

The module deliberately delegates PPTX generation to the sibling deck_builder.py.
All generated paths are derived from CLI arguments or this file's location.  It
never installs software and never treats machine checks as human visual review.
"""

from __future__ import annotations

import argparse
import copy
import datetime as _datetime
import hashlib
import json
from importlib.util import find_spec
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import PIL
from PIL import Image, ImageDraw
import pptx
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import deck_builder  # noqa: E402
import seminar
from delivery_edit import edit_delivery_title  # noqa: E402
from figure_panels import verify_panel_assets  # noqa: E402


DISCOVERED_EXTENSIONS = {"pdf", "pptx", "potx", "png", "jpg", "jpeg", "txt", "md", "csv", "json"}
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9_.-]+")
SLIDE_PNG_RE = re.compile(r"^slide-(\d+)\.png$", re.IGNORECASE)
CONTACT_PNG_RE = re.compile(r"^contact-(\d+)\.png$", re.IGNORECASE)
REVIEW_SCHEMA = "paper-deck-rendered-review/v1"
FILE_LIKE_SUFFIXES = {
    ".pptx", ".pdf", ".png", ".jpg", ".jpeg", ".json", ".md", ".txt", ".csv", ".potx"
}
RESERVED_RESULT_KEYS = {
    "case_id", "sources", "artifacts", "verification", "uncertainties", "change_records", "status"
}


# ----------------------------- common utilities -----------------------------

def _utc_now() -> str:
    return _datetime.datetime.now(_datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def _reject_json_constant(value: str) -> None:
    raise ValueError("Non-finite JSON number is not allowed: {}".format(value))


def _json_load(path: Path) -> Any:
    path = Path(path).expanduser().resolve()
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            return json.load(handle, parse_constant=_reject_json_constant)
    except json.JSONDecodeError as exc:
        raise ValueError("Invalid UTF-8 JSON in {}: {}".format(path, exc)) from exc
    except (OSError, UnicodeError) as exc:
        raise RuntimeError("Cannot read UTF-8 JSON {}: {}".format(path, exc)) from exc


def _json_object(path: Path) -> dict:
    value = _json_load(path)
    if not isinstance(value, dict):
        raise ValueError("JSON root must be an object: {}".format(path))
    return value


def _json_write(path: Path, value: Any) -> None:
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
    except (OSError, UnicodeError, ValueError) as exc:
        raise RuntimeError("Cannot write finite UTF-8 JSON {}: {}".format(path, exc)) from exc


def _text_write(path: Path, value: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(value)
    except (OSError, UnicodeError) as exc:
        raise RuntimeError("Cannot write UTF-8 text {}: {}".format(path, exc)) from exc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with Path(path).open("rb") as handle:
            while True:
                block = handle.read(1024 * 1024)
                if not block:
                    break
                digest.update(block)
    except OSError as exc:
        raise RuntimeError("Cannot hash {}: {}".format(path, exc)) from exc
    return digest.hexdigest()


def _inside(path: Path, root: Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except (ValueError, OSError):
        return False


def _relative_posix(path: Path, root: Path) -> str:
    return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()


def _nonempty_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("{} must be a non-empty string".format(label))
    return value


def _tail(value: Any, limit: int = 6000) -> str:
    text = "" if value is None else str(value)
    return text[-limit:]


def _execute(command: Sequence[Any], timeout: int = 240) -> dict:
    actual = [str(part) for part in command]
    try:
        completed = subprocess.run(
            actual,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return {
            "command": actual,
            "returncode": int(completed.returncode),
            "stdout": completed.stdout or "",
            "stderr": completed.stderr or "",
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {
            "command": actual,
            "returncode": None,
            "stdout": "",
            "stderr": "Process start/execution failure: {}".format(exc),
        }


def _process_public(record: Mapping[str, Any]) -> dict:
    return {
        "command": list(record.get("command", [])),
        "returncode": record.get("returncode"),
        "stdout_tail": _tail(record.get("stdout", "")),
        "stderr_tail": _tail(record.get("stderr", "")),
    }


def _case_id(case: Mapping[str, Any]) -> Tuple[str, dict]:
    direct = case.get("case_id")
    if isinstance(direct, str) and direct.strip():
        return direct, {"field": "case.case_id", "adopted_alternate_field": False}
    candidates: Dict[str, str] = {}
    for field in ("caseId", "caseID", "id", "uuid"):
        value = case.get(field)
        if isinstance(value, str) and value.strip():
            candidates[field] = value
    distinct = sorted(set(candidates.values()))
    if len(distinct) != 1:
        raise ValueError(
            "case.case_id is required; without it exactly one unique non-empty caseId/caseID/id/uuid value is required"
        )
    adopted = distinct[0]
    if isinstance(direct, str) and direct.strip() and direct != adopted:
        raise ValueError("case.case_id conflicts with alternate ID fields")
    fields = sorted(candidates)
    return adopted, {
        "field": "case." + fields[0] if len(fields) == 1 else ["case." + field for field in fields],
        "adopted_alternate_field": True,
        "adopted_value": adopted,
    }


def _resolve_input_root(manifest: Mapping[str, Any], work: Path, manifest_path: Path) -> Path:
    raw = manifest.get("input_root")
    if raw in (None, ""):
        return (work / "input").resolve()
    if not isinstance(raw, str):
        raise ValueError("manifest.input_root must be a string")
    path = Path(raw).expanduser()
    if path.is_absolute():
        return path.resolve()
    candidates = [manifest_path.parent / path, work / path, work / "input" / path]
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    return candidates[0].resolve()


def _source_path(source: Mapping[str, Any], manifest: Mapping[str, Any], work: Path, manifest_path: Path) -> Path:
    references: List[str] = []
    for field in ("path", "relative_path"):
        value = source.get(field)
        if isinstance(value, str) and value:
            references.append(value)
    if not references:
        raise ValueError("Source {!r} has no path or relative_path".format(source.get("source_id")))
    input_root = _resolve_input_root(manifest, work, manifest_path)
    bases = [input_root, manifest_path.parent, work / "input", work]
    candidates: List[Path] = []
    for reference in references:
        raw = Path(reference).expanduser()
        possibilities = [raw] if raw.is_absolute() else [base / raw for base in bases]
        for possibility in possibilities:
            resolved = possibility.resolve()
            if resolved not in candidates:
                candidates.append(resolved)
    expected = str(source.get("sha256", "")).lower()
    existing = [candidate for candidate in candidates if candidate.is_file()]
    if not existing:
        raise ValueError("Source {!r} does not exist at its declared path(s)".format(source.get("source_id")))
    mismatch = None
    for candidate in existing:
        digest = _sha256(candidate)
        if digest == expected and SHA256_RE.fullmatch(expected):
            return candidate
        mismatch = candidate
    raise ValueError("Source {!r} SHA-256 mismatch; first existing candidate: {}".format(source.get("source_id"), mismatch))


def _meaningful(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if value is None or value is False:
        return False
    if isinstance(value, (list, dict, tuple, set)):
        return bool(value)
    return True


def _issue(code: str, message: str, category: str = "structure", **details: Any) -> dict:
    result = {"code": code, "category": category, "message": message}
    result.update(details)
    return result


# ------------------------------ discovery -----------------------------------

def _command_version(executable: Optional[str], arguments: Sequence[str]) -> dict:
    if not executable:
        return {"available": False, "path": None, "version": None}
    record = _execute([executable] + list(arguments), timeout=20)
    output = (record.get("stderr") or record.get("stdout") or "").strip()
    first_line = output.splitlines()[0] if output else None
    return {
        "available": record.get("returncode") == 0,
        "path": str(Path(executable).resolve()) if executable else None,
        "version": first_line,
        "returncode": record.get("returncode"),
    }


def _office_progid() -> Optional[str]:
    if os.name != "nt" or find_spec("comtypes") is None:
        return None
    import winreg
    for name in ("PowerPoint.Application", "KWPP.Application", "WPP.Application"):
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, name + r"\CLSID") as key:
                if winreg.QueryValueEx(key, None)[0]:
                    return name
        except OSError:
            continue
    return None


def _renderer_detection() -> dict:
    progid = _office_progid()
    tools = {}
    for name in ("soffice", "libreoffice", "pdftoppm"):
        path = shutil.which(name)
        tools[name] = {"available": bool(path), "path": path}
    tools["powerpoint"] = {"available": bool(progid), "prog_id": progid}
    if tools["soffice"]["available"] or tools["libreoffice"]["available"]:
        tools["auto"] = "soffice"
    else:
        tools["auto"] = "powerpoint" if progid else "none"
    return tools


def _versions() -> dict:
    return {
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "python-pptx": getattr(pptx, "__version__", "unknown"),
        "Pillow": getattr(PIL, "__version__", "unknown"),
        "pdfinfo": _command_version(shutil.which("pdfinfo"), ["-v"]),
        "pdftotext": _command_version(shutil.which("pdftotext"), ["-v"]),
        "pdftoppm": _command_version(shutil.which("pdftoppm"), ["-v"]),
    }


def _safe_stem(path: Path) -> str:
    ascii_stem = unicodedata.normalize("NFKD", path.stem).encode("ascii", "ignore").decode("ascii")
    safe = SAFE_STEM_RE.sub("_", ascii_stem).strip("._")
    return (safe or "source")[:80]


def _inches(value: Any) -> Optional[float]:
    try:
        return round(float(value) / 914400.0, 6)
    except (TypeError, ValueError):
        return None


def _placeholder_details(shape: Any) -> Optional[dict]:
    if not getattr(shape, "is_placeholder", False):
        return None
    try:
        fmt = shape.placeholder_format
        return {
            "idx": int(fmt.idx),
            "type": str(fmt.type),
            "name": str(shape.name),
            "x": _inches(shape.left),
            "y": _inches(shape.top),
            "w": _inches(shape.width),
            "h": _inches(shape.height),
            "text": shape.text if getattr(shape, "has_text_frame", False) else "",
        }
    except Exception as exc:
        return {"error": "placeholder inspection failed: {}".format(exc)}


def _shape_inventory(shape: Any) -> dict:
    record = {
        "name": str(shape.name),
        "type": str(shape.shape_type),
        "x": _inches(shape.left),
        "y": _inches(shape.top),
        "w": _inches(shape.width),
        "h": _inches(shape.height),
        "placeholder": _placeholder_details(shape),
        "text": shape.text if getattr(shape, "has_text_frame", False) else "",
    }
    if getattr(shape, "has_table", False):
        record["table"] = [[cell.text for cell in row.cells] for row in shape.table.rows]
        record["text"] = "\n".join(cell for row in record["table"] for cell in row)
    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        record["children"] = [_shape_inventory(child) for child in shape.shapes]
    return record


def _pptx_inventory(source_path: Path, source_id: str) -> dict:
    try:
        prs = Presentation(str(source_path))
    except Exception as exc:
        raise RuntimeError("python-pptx cannot open {}: {}".format(source_path, exc)) from exc
    masters = []
    global_layout_index = 0
    for master_index, master in enumerate(prs.slide_masters):
        layouts = []
        for master_layout_index, layout in enumerate(master.slide_layouts):
            layouts.append({
                "name": str(layout.name),
                "index": global_layout_index,
                "master_layout_index": master_layout_index,
                "placeholders": [_placeholder_details(shape) for shape in layout.placeholders],
                "shapes": [_shape_inventory(shape) for shape in layout.shapes],
            })
            global_layout_index += 1
        masters.append({"index": master_index, "layouts": layouts})
    slides = []
    for index, slide in enumerate(prs.slides, start=1):
        slides.append({
            "index": index,
            "slide_layout_name": str(slide.slide_layout.name),
            "shapes": [_shape_inventory(shape) for shape in slide.shapes],
        })
    return {
        "schema_version": "paper-deck-source-inventory/v1",
        "source_id": source_id,
        "slide_width_inches": float(prs.slide_width) / 914400.0,
        "slide_height_inches": float(prs.slide_height) / 914400.0,
        "slide_masters": masters,
        "slides": slides,
        "modified_source": False,
    }


def _pdf_info(path: Path) -> Tuple[dict, dict]:
    executable = shutil.which("pdfinfo")
    if not executable:
        return {}, {"returncode": None, "error": "pdfinfo not found on PATH", "command": []}
    record = _execute([executable, str(path)], timeout=90)
    if record.get("returncode") != 0:
        return {}, record
    match_pages = re.search(r"(?m)^Pages:\s*(\d+)\s*$", record.get("stdout", ""))
    match_encrypted = re.search(r"(?m)^Encrypted:\s*(.*?)\s*$", record.get("stdout", ""))
    if not match_pages or not match_encrypted:
        record = dict(record)
        record["error"] = "pdfinfo output lacks Pages or Encrypted"
        return {}, record
    details = {
        "pdf_pages": int(match_pages.group(1)),
        "encrypted": not match_encrypted.group(1).strip().lower().startswith("no"),
        "encrypted_detail": match_encrypted.group(1).strip(),
    }
    return details, record


def _split_pdf_pages(raw: str, expected_pages: Optional[int]) -> Tuple[List[dict], Optional[str]]:
    segments = raw.split("\f")
    if expected_pages is not None:
        while len(segments) > expected_pages and segments and not segments[-1].strip():
            segments.pop()
        warning = None
        if len(segments) < expected_pages:
            warning = "pdftotext emitted {} page separators for {} physical pages; missing page segments are empty".format(
                len(segments), expected_pages
            )
            segments.extend([""] * (expected_pages - len(segments)))
        elif len(segments) > expected_pages:
            return [], "pdftotext emitted non-empty text beyond declared physical page count"
        page_count = expected_pages
    else:
        if len(segments) > 1 and not segments[-1].strip():
            segments.pop()
        page_count = len(segments)
        warning = "physical PDF page count unavailable; page splitting relies only on pdftotext form feeds"
    return [{"pdf_page": index, "text": text} for index, text in enumerate(segments[:page_count], start=1)], warning


def command_discover(args: argparse.Namespace) -> Tuple[int, dict]:
    case_path = Path(args.case).expanduser().resolve()
    task_path = Path(args.task).expanduser().resolve()
    input_dir = Path(args.input_dir).expanduser().resolve()
    work = Path(args.work).expanduser().resolve()
    case = _json_object(case_path)
    case_id, adoption = _case_id(case)
    try:
        task_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise RuntimeError("Cannot read UTF-8 task.md {}: {}".format(task_path, exc)) from exc
    if not input_dir.is_dir():
        raise ValueError("--input-dir must be an existing directory: {}".format(input_dir))
    work.mkdir(parents=True, exist_ok=True)
    pdf_text_dir = work / "pdf_text"
    pdf_text_dir.mkdir(parents=True, exist_ok=True)
    (work / "output").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(str(case_path), str(work / "case.json"))
    shutil.copyfile(str(task_path), str(work / "task.md"))

    excluded_roots = [work, work / "output"]
    paths: List[Path] = []
    for root, dirnames, filenames in os.walk(str(input_dir), followlinks=False):
        root_path = Path(root).resolve()
        dirnames[:] = sorted(
            [name for name in dirnames if not any(_inside(root_path / name, excluded) for excluded in excluded_roots)]
        )
        for filename in filenames:
            candidate = root_path / filename
            if any(_inside(candidate, excluded) for excluded in excluded_roots):
                continue
            suffix = candidate.suffix.lower().lstrip(".")
            if suffix in DISCOVERED_EXTENSIONS and candidate.is_file():
                paths.append(candidate)
    paths.sort(key=lambda path: _relative_posix(path, input_dir))

    sources: List[dict] = []
    limitations: List[dict] = []
    detection = _renderer_detection()
    versions = _versions()
    for index, path in enumerate(paths, start=1):
        relative = _relative_posix(path, input_dir)
        source_id = "src_{:02d}_{}".format(index, _safe_stem(path))
        suffix = path.suffix.lower().lstrip(".")
        kind = suffix if suffix in {"pdf", "pptx", "potx"} else "other"
        source: Dict[str, Any] = {
            "source_id": source_id,
            "path": str(path.resolve()),
            "relative_path": relative,
            "input_root": str(input_dir),
            "path_exists": True,
            "kind": kind,
            "file_extension": "." + suffix,
            "pdf_pages": None,
        }
        try:
            source["size"] = path.stat().st_size
            source["sha256"] = _sha256(path)
        except (OSError, RuntimeError) as exc:
            source["path_exists"] = False
            source["error"] = str(exc)
            limitations.append(_issue("source_not_readable", str(exc), "input", source_id=source_id))
            sources.append(source)
            continue

        if kind == "pdf":
            info, info_process = _pdf_info(path)
            source["pdfinfo_status"] = "ok" if info else "error"
            source["pdfinfo_command"] = info_process.get("command", [])
            if info:
                source.update(info)
            else:
                detail = info_process.get("error") or _tail(info_process.get("stderr") or info_process.get("stdout"))
                source["pdfinfo_error"] = detail
                source["encrypted"] = None
                limitations.append(_issue("pdfinfo_failed", detail, "input", source_id=source_id))
            text_relative = "pdf_text/{}.txt".format(source_id)
            pages_relative = "pdf_text/{}.pages.json".format(source_id)
            text_path = work / text_relative
            pages_path = work / pages_relative
            source["text_file"] = text_relative
            source["text_pages_file"] = pages_relative
            executable = shutil.which("pdftotext")
            if not executable:
                source["text_status"] = "error"
                source["text_error"] = "pdftotext not found on PATH"
                limitations.append(_issue("pdftotext_unavailable", source["text_error"], "scientific", source_id=source_id))
            else:
                text_process = _execute(
                    [executable, "-layout", "-enc", "UTF-8", str(path), str(text_path)], timeout=240
                )
                source["pdftotext_command"] = text_process.get("command", [])
                source["pdftotext_returncode"] = text_process.get("returncode")
                if text_process.get("returncode") != 0 or not text_path.is_file():
                    detail = _tail(text_process.get("stderr") or text_process.get("stdout")) or "pdftotext did not create output"
                    source["text_status"] = "error"
                    source["text_error"] = detail
                    limitations.append(_issue("pdftotext_failed", detail, "scientific", source_id=source_id))
                    try:
                        if text_path.exists():
                            text_path.unlink()
                        if pages_path.exists():
                            pages_path.unlink()
                    except OSError:
                        pass
                else:
                    try:
                        raw = text_path.read_text(encoding="utf-8")
                        pages, alignment_warning = _split_pdf_pages(raw, info.get("pdf_pages"))
                        if not pages and info.get("pdf_pages", 0):
                            raise ValueError(alignment_warning or "No physical PDF page text records")
                        pages_document = {
                            "schema_version": "paper-deck-pdf-text-pages/v1",
                            "source_id": source_id,
                            "page_count": len(pages),
                            "pages": pages,
                        }
                        _json_write(pages_path, pages_document)
                        empty_pages = [page["pdf_page"] for page in pages if not page["text"].strip()]
                        if len(empty_pages) == len(pages) and pages:
                            source["text_status"] = "empty"
                            source["text_error"] = "PDF text layer is empty or unreadable on every physical page"
                            limitations.append(_issue(
                                "pdf_text_layer_unreadable",
                                source["text_error"] + "; scanned/image-only content cannot flexibly pass text verification",
                                "scientific", source_id=source_id, pdf_pages=empty_pages,
                            ))
                        elif empty_pages:
                            source["text_status"] = "partial"
                            limitations.append(_issue(
                                "pdf_pages_without_text",
                                "Some physical PDF pages have no readable text layer",
                                "scientific", source_id=source_id, pdf_pages=empty_pages,
                            ))
                        else:
                            source["text_status"] = "ok"
                        if alignment_warning:
                            source["text_alignment_warning"] = alignment_warning
                            limitations.append(_issue(
                                "pdf_text_page_alignment", alignment_warning, "scientific", source_id=source_id
                            ))
                    except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
                        source["text_status"] = "error"
                        source["text_error"] = str(exc)
                        limitations.append(_issue("pdf_text_split_failed", str(exc), "scientific", source_id=source_id))
                        try:
                            if pages_path.exists():
                                pages_path.unlink()
                        except OSError:
                            pass
        elif kind in {"pptx", "potx"}:
            inventory_relative = "{}.inventory.json".format(source_id)
            source["inventory_file"] = inventory_relative
            try:
                inventory = _pptx_inventory(path, source_id)
                _json_write(work / inventory_relative, inventory)
                source["inventory_status"] = "ok"
            except RuntimeError as exc:
                source["inventory_status"] = "error"
                source["inventory_error"] = str(exc)
                limitations.append(_issue("pptx_inventory_failed", str(exc), "input", source_id=source_id))
        sources.append(source)

    manifest = {
        "schema_version": "paper-deck-input-manifest/v1",
        "manifest_path": str((work / "input_manifest.json").resolve()),
        "work_dir": str(work),
        "case_id": case_id,
        "case_id_adoption": adoption,
        "case_metadata": copy.deepcopy(case),
        "output_contract": copy.deepcopy(case.get("output_contract")),
        "input_root": str(input_dir),
        "task_snapshot": "task.md",
        "case_snapshot": "case.json",
        "sources": sources,
        "input_limitations": limitations,
        "limitations": copy.deepcopy(limitations),
        "available_renderer": detection,
        "versions": versions,
        "discovered_at_utc": _utc_now(),
    }
    _json_write(work / "input_manifest.json", manifest)
    return 0, {
        "status": "ok" if all(source.get("path_exists") for source in sources) else "partial",
        "command": "discover",
        "case_id": case_id,
        "manifest_path": str((work / "input_manifest.json").resolve()),
        "source_count": len(sources),
        "limitation_count": len(limitations),
    }


# -------------------------------- build -------------------------------------

def _load_build_context(plan_arg: Path, work_arg: Path, out_arg: Path) -> Tuple[dict, dict, Path, Path, Path]:
    plan_path = Path(plan_arg).expanduser().resolve()
    work = Path(work_arg).expanduser().resolve()
    out = Path(out_arg).expanduser().resolve()
    manifest_path = (work / "input_manifest.json").resolve()
    manifest = _json_object(manifest_path)
    embedded_manifest = manifest.get("manifest_path")
    if embedded_manifest:
        candidate = Path(str(embedded_manifest)).expanduser()
        if not candidate.is_absolute():
            candidate = work / candidate
        if candidate.resolve() != manifest_path:
            raise ValueError("manifest.manifest_path does not identify work/input_manifest.json")
    embedded_work = manifest.get("work_dir")
    if embedded_work:
        candidate_work = Path(str(embedded_work)).expanduser()
        if not candidate_work.is_absolute():
            candidate_work = manifest_path.parent / candidate_work
        if candidate_work.resolve() != work:
            raise ValueError("manifest.work_dir differs from --work")
    plan = _json_object(plan_path)
    manifest_case_id, _ = _case_id(manifest.get("case_metadata", manifest))
    if manifest.get("case_id") != manifest_case_id:
        raise ValueError("manifest case_id does not match case_metadata")
    if plan.get("case_id") != manifest.get("case_id"):
        raise ValueError("plan.case_id must exactly match manifest/case contract case_id")
    manifest["manifest_path"] = str(manifest_path)
    return plan, manifest, manifest_path, work, out


def command_build(args: argparse.Namespace) -> Tuple[int, dict]:
    plan, manifest, manifest_path, work, out = _load_build_context(args.plan, args.work, args.out)
    report_content = deck_builder._build_with_manifest_path(plan, manifest, work, out, manifest_path)
    build_report = {
        "schema_version": "paper-deck-build-report/v1",
        "case_id": manifest["case_id"],
        "manifest_path": str(manifest_path),
        "work_dir": str(work),
        "out_dir": str(out),
        "built_at_utc": _utc_now(),
        "result": report_content,
        "repeat_run_behavior": "deck_builder opens a new/base presentation and overwrites the four declared outputs; slides are not appended to a prior output",
    }
    _json_write(work / "build_report.json", build_report)
    partial, _ = seminar.contract_values(manifest.get("output_contract"), plan.get("result_fields",{}), out, plan, {}, False)
    for key in manifest.get("output_contract",{}) if isinstance(manifest.get("output_contract"),dict) else []:
        partial.setdefault(key,None)
    partial.update(case_id=manifest["case_id"],status="partial",presentation="presentation.pptx",
                   verification={"status":"pending"},uncertainties=["Build checkpoint only. Verify and inspect before delivery."],
                   sources=[{"source_id":s["source_id"],"sha256":s["sha256"]} for s in manifest["sources"]])
    _json_write(out / "result.json",partial)
    return 0, {
        "status": "ok",
        "command": "build",
        "case_id": manifest["case_id"],
        "build_report": str((work / "build_report.json").resolve()),
        "presentation": str((out / "presentation.pptx").resolve()),
        "slide_count": report_content.get("deck", {}).get("slide_count"),
        "warnings": report_content.get("warnings", []),
    }


# ----------------------------- text verification ----------------------------

def _normalize_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold().replace("\u00ad", "")
    # Join words broken by a line-ending hyphen before normalizing whitespace.
    text = re.sub(r"(?<=\w)[\-\u2010\u2011\u2012\u2013]\s*\r?\n\s*(?=\w)", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _normalized_compact(value: str) -> str:
    return re.sub(r"\s+", "", _normalize_text(value))


def _locator_pattern(locator: str, kind: str) -> Optional[re.Pattern]:
    text = unicodedata.normalize("NFKC", locator).strip()
    if kind == "figure":
        label = r"(?:fig(?:ure)?|图)"
        raw = re.search(r"(?i)(?:fig(?:ure)?\.?|图)\s*[:#]?\s*(\d+(?:\.\d+)*[a-z]?(?:\s*\(\s*[a-z0-9]+\s*\))?)", text)
    elif kind == "table":
        label = r"(?:table|tab|表)"
        raw = re.search(r"(?i)(?:table|tab\.?|表)\s*[:#]?\s*(\d+(?:\.\d+)*[a-z]?(?:\s*\(\s*[a-z0-9]+\s*\))?)", text)
    else:
        return None
    if not raw:
        return None
    number = re.sub(r"\s+", "", raw.group(1)).lower()
    subfigure = re.match(r"^(\d+(?:\.\d+)*)(?:([a-z])|\(([a-z0-9]+)\))$", number)
    if subfigure:
        base = re.escape(subfigure.group(1))
        suffix = subfigure.group(2) or subfigure.group(3)
        if len(suffix) == 1:
            number_pattern = base + r"(?:\s*" + re.escape(suffix) + r"|\s*\(\s*" + re.escape(suffix) + r"\s*\))"
        else:
            number_pattern = base + r"\s*\(\s*" + re.escape(suffix) + r"\s*\)"
    else:
        number_pattern = re.escape(number).replace(r"\.", r"\s*\.\s*")
    return re.compile(r"(?i)(?<![\w])" + label + r"\s*[.:]?\s*" + number_pattern + r"(?![\w])")


def _locator_mentioned(locator: str, kind: str, page_number: Optional[int], citation: str) -> bool:
    if page_number is not None:
        page_pattern = re.compile(
            r"(?i)(?<![\w])(?:p(?:ages?)?|pp|页)\s*[.:]?\s*[#]?\s*" + str(page_number) + r"(?!\d)"
        )
        if page_pattern.search(citation):
            return True
        # Standard closed page ranges such as ``pp.19–20`` identify both
        # physical endpoints; requiring ``p.20`` again rejected a real citation.
        range_pattern = re.compile(
            r"(?i)(?<![\w])(?:p(?:ages?)?|pp|页)\s*[.:]?\s*[#]?\s*(\d{1,5})"
            r"\s*[-–—]\s*(\d{1,5})(?!\d)"
        )
        for match in range_pattern.finditer(citation):
            first, last = int(match.group(1)), int(match.group(2))
            if first <= page_number <= last:
                return True
    pattern = _locator_pattern(locator, kind)
    if pattern is not None and pattern.search(citation):
        return True
    normalized_locator = _normalize_text(locator)
    return bool(normalized_locator and normalized_locator in _normalize_text(citation))


def _visible_shape(shape: Any, prs: Any) -> bool:
    try:
        if shape.width <= 0 or shape.height <= 0:
            return False
        if shape.left + shape.width <= 0 or shape.top + shape.height <= 0:
            return False
        if shape.left >= prs.slide_width or shape.top >= prs.slide_height:
            return False
        elements = shape._element.xpath('.//*[local-name()="cNvPr"]')
        if elements and elements[0].get("hidden") in {"1", "true", "True"}:
            return False
    except Exception:
        return False
    return True


def _text_shapes(slide: Any, prs: Any) -> List[Any]:
    result = []
    for shape in slide.shapes:
        if getattr(shape, "has_text_frame", False) and _visible_shape(shape, prs):
            result.append(shape)
    return result


def _paragraphs(shape: Any) -> List[str]:
    return [paragraph.text for paragraph in shape.text_frame.paragraphs]


def _slide_tables(slide: Any) -> List[List[List[str]]]:
    return [
        [[cell.text for cell in row.cells] for row in shape.table.rows]
        for shape in slide.shapes if getattr(shape, "has_table", False)
    ]


def _find_slide_record(map_record: Mapping[str, Any], specs_by_id: Mapping[str, Tuple[int, dict]]) -> Tuple[Optional[int], Optional[dict]]:
    found = specs_by_id.get(map_record.get("slide_id"))
    return found if found else (None, None)


def _cover_for_slide(spec: Optional[Mapping[str, Any]], plan_index: Optional[int], slide: Any, base_mode: str, position: int) -> bool:
    if spec is None:
        return position == 1
    if base_mode == "edit":
        return spec.get("base_slide") == 1
    if plan_index != 0:
        return False
    if spec.get("layout_name") is None and spec.get("layout_index") == 0:
        return True
    name = str(slide.slide_layout.name).strip().casefold()
    return name in {"title slide", "title", "cover", "cover slide", "封面", "封面页", "标题幻灯片"} or "cover" in name


def _validate_visible_citations(
    record: Mapping[str, Any],
    visible_citations: List[str],
    sources: Mapping[str, dict],
) -> List[dict]:
    issues: List[dict] = []
    for evidence in record.get("evidence", []):
        source_id = evidence.get("source_id")
        source = sources.get(source_id, {})
        aliases = [str(source_id or "").casefold()]
        relative = source.get("relative_path")
        if isinstance(relative, str):
            aliases.extend([relative.casefold(), Path(relative).name.casefold()])
        aliases = [alias for alias in aliases if alias]
        page = evidence.get("pdf_page")
        locator = str(evidence.get("locator", ""))
        kind = str(evidence.get("locator_kind", "page"))
        matched = False
        for citation in visible_citations:
            folded = unicodedata.normalize("NFKC", citation).casefold()
            if not any(alias in folded for alias in aliases):
                continue
            if _locator_mentioned(locator, kind, page, citation):
                matched = True
                break
        if not matched:
            issues.append(_issue(
                "visible_citation_missing_page_or_locator",
                "No visible citation maps source {!r} to its PDF page/locator".format(source_id),
                "scientific",
                slide_id=record.get("slide_id"), evidence_id=evidence.get("evidence_id"),
                required_source_aliases=aliases, required_pdf_page=page, required_locator=locator,
            ))
    return issues


def _verify_evidence_item(
    evidence: Mapping[str, Any],
    record: Mapping[str, Any],
    source: Mapping[str, Any],
    source_path: Path,
    work: Path,
    errors: List[dict],
    warnings: List[dict],
    informations: List[dict],
) -> None:
    slide_id = record.get("slide_id")
    evidence_id = evidence.get("evidence_id")
    mode = evidence.get("verification_mode", "mixed")
    quote = evidence.get("quote", "")
    if not isinstance(quote, str) or not quote.strip():
        errors.append(_issue("evidence_quote_empty", "Evidence quote is empty", "scientific", slide_id=slide_id, evidence_id=evidence_id))
        return
    if len(unicodedata.normalize("NFKC", quote).strip()) < 10:
        warnings.append(_issue(
            "short_evidence_quote", "Quote has fewer than 10 characters and needs especially careful review",
            "scientific", slide_id=slide_id, evidence_id=evidence_id, character_count=len(quote.strip()),
        ))
    kind = evidence.get("locator_kind", "page")
    locators = [evidence.get("locator")]
    if "locators" in evidence:
        if not isinstance(evidence.get("locators"), list) or not all(
            isinstance(item, str) and item.strip() for item in evidence.get("locators", [])
        ):
            errors.append(_issue(
                "invalid_locators", "evidence.locators must be a list of non-empty strings", "scientific",
                slide_id=slide_id, evidence_id=evidence_id,
            ))
            return
        locators.extend(evidence["locators"])
    locators = [item for item in locators if isinstance(item, str) and item.strip()]

    if source.get("kind") == "pdf":
        page_number = evidence.get("pdf_page")
        expected_count = source.get("pdf_pages")
        if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1:
            errors.append(_issue(
                "evidence_pdf_page_invalid", "PDF evidence needs a positive integer pdf_page", "scientific",
                slide_id=slide_id, evidence_id=evidence_id,
            ))
            return
        if not isinstance(expected_count, int) or isinstance(expected_count, bool) or page_number > expected_count:
            errors.append(_issue(
                "evidence_pdf_page_out_of_range", "Evidence page {} is outside manifest page range {!r}".format(page_number, expected_count),
                "scientific", slide_id=slide_id, evidence_id=evidence_id,
            ))
            return
        if source.get("text_status") not in {"ok", "partial"}:
            errors.append(_issue(
                "pdf_text_extraction_not_usable",
                "Manifest text_status={!r}; a failed/empty extraction or stale page map cannot satisfy evidence verification".format(source.get("text_status")),
                "scientific", slide_id=slide_id, evidence_id=evidence_id,
                source_id=source.get("source_id"), pdf_page=page_number,
            ))
            return
        pages_relative = source.get("text_pages_file")
        if not isinstance(pages_relative, str) or not pages_relative:
            errors.append(_issue(
                "pdf_text_pages_missing", "Source has no declared physical-page text map", "scientific",
                slide_id=slide_id, evidence_id=evidence_id, source_id=source.get("source_id"),
            ))
            return
        pages_path = (work / pages_relative).resolve()
        if not _inside(pages_path, work) or not pages_path.is_file():
            errors.append(_issue(
                "pdf_text_pages_unreadable", "Physical-page text map is missing or outside work", "scientific",
                slide_id=slide_id, evidence_id=evidence_id, source_id=source.get("source_id"),
            ))
            return
        try:
            page_document = _json_object(pages_path)
            pages = page_document.get("pages")
            if not isinstance(pages, list) or len(pages) != expected_count:
                raise ValueError("physical-page text list length differs from manifest pdf_pages")
            current = pages[page_number - 1]
            if current.get("pdf_page") != page_number or not isinstance(current.get("text"), str):
                raise ValueError("physical page numbering is not contiguous or text is not a string")
            page_text = current["text"]
            all_page_texts = [item.get("text", "") for item in pages]
        except (ValueError, RuntimeError, AttributeError, IndexError) as exc:
            errors.append(_issue(
                "pdf_text_pages_invalid", str(exc), "scientific", slide_id=slide_id,
                evidence_id=evidence_id, source_id=source.get("source_id"), pdf_page=page_number,
            ))
            return
        if not page_text.strip():
            errors.append(_issue(
                "evidence_pdf_text_layer_unreadable",
                "Declared evidence page has no readable text layer; visual/mixed mode cannot bypass this limitation",
                "scientific", slide_id=slide_id, evidence_id=evidence_id,
                source_id=source.get("source_id"), pdf_page=page_number,
            ))
            return
        normalized_quote = _normalize_text(quote)
        normalized_page = _normalize_text(page_text)
        if not normalized_quote or (normalized_quote not in normalized_page and quote not in page_text):
            item = _issue(
                "evidence_quote_not_found",
                "Normalized quote was not found in the real declared physical PDF page",
                "scientific", slide_id=slide_id, evidence_id=evidence_id,
                source_id=source.get("source_id"), pdf_page=page_number,
                verification_mode=mode, pending_visual_recheck=mode in {"visual", "mixed"},
            )
            if mode == "text":
                errors.append(item)
            elif mode in {"visual", "mixed"}:
                warnings.append(item)
            else:
                errors.append(_issue(
                    "verification_mode_invalid", "Unknown verification_mode {!r}".format(mode), "scientific",
                    slide_id=slide_id, evidence_id=evidence_id,
                ))

        if kind in {"figure", "table"}:
            for locator in locators:
                pattern = _locator_pattern(locator, kind)
                if pattern is None:
                    errors.append(_issue(
                        "locator_syntax_unverifiable", "Cannot parse declared {} locator {!r}".format(kind, locator),
                        "scientific", slide_id=slide_id, evidence_id=evidence_id, pdf_page=page_number,
                    ))
                elif not pattern.search(page_text):
                    errors.append(_issue(
                        "locator_not_on_declared_page", "{} locator {!r} is absent from declared PDF page {}".format(kind, locator, page_number),
                        "scientific", slide_id=slide_id, evidence_id=evidence_id, pdf_page=page_number,
                    ))
        elif kind == "section":
            for locator in locators:
                # A locator can combine a printed section number with a topic
                # hint (e.g. "Section 1, weighted loss"). Never stringify the
                # "Section" label and hint as one heading. Match a numbered
                # heading when available, otherwise preserve the stated topic
                # as an explicitly unverified paragraph hint.
                body = re.sub(r"(?i)^\s*(?:section|sec\.?|§)\s*", "", locator).strip()
                number_match = re.match(r"^(\d+(?:\.\d+)*)\s*(?:[,:\-–—]\s*(.*))?$", body)
                number = number_match.group(1) if number_match else None
                heading_or_hint = (number_match.group(2) or "").strip() if number_match else body
                loose_page = " ".join(all_page_texts[max(0, page_number - 2):page_number])
                matched_heading = False
                if number:
                    heading_pattern = re.compile(
                        r"(?im)^\s*" + re.escape(number) + r"(?:\s+)[^\n\r]{1,140}$"
                    )
                    headings = heading_pattern.findall(loose_page)
                    matched_heading = bool(headings)
                    if heading_or_hint:
                        compact_headings = [_normalized_compact(item) for item in headings]
                        compact_target = _normalized_compact(number + " " + heading_or_hint)
                        matched_heading = any(
                            compact_target == heading or compact_target in heading
                            for heading in compact_headings
                        )
                else:
                    matched_heading = bool(
                        heading_or_hint and _normalized_compact(heading_or_hint) in _normalized_compact(loose_page)
                    )
                if not matched_heading:
                    issue = _issue(
                        "section_locator_pending", "Section heading is absent from nearby extracted text; if this is a descriptive paragraph hint, refine it to the printed heading",
                        "scientific", slide_id=slide_id, evidence_id=evidence_id, pdf_page=page_number, locator=locator,
                        detected_number=number, heading_or_hint=heading_or_hint,
                    )
                    if mode == "text":
                        errors.append(issue)
                    else:
                        warnings.append(issue)
        elif kind in {"equation", "page"}:
            informations.append(_issue(
                "locator_not_machine_decidable", "Equation/page locator is reported but not automatically certified",
                "scientific", slide_id=slide_id, evidence_id=evidence_id, pdf_page=page_number,
                locator=evidence.get("locator"),
            ))
        else:
            informations.append(_issue(
                "locator_report_only", "This locator kind has no automatic structural text-layer certification",
                "scientific", slide_id=slide_id, evidence_id=evidence_id, locator_kind=kind,
            ))
        return

    # Non-PDF sources are checked only against real text or a real PPT inventory.
    if "pdf_page" in evidence and evidence.get("pdf_page") is not None:
        errors.append(_issue(
            "unexpected_pdf_page_for_non_pdf", "Non-PDF evidence must not claim a PDF page", "scientific",
            slide_id=slide_id, evidence_id=evidence_id, source_id=source.get("source_id"),
        ))
    extension = str(source.get("file_extension", "")).lower()
    source_text = None
    if extension in {".txt", ".md", ".csv", ".json"}:
        try:
            source_text = source_path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            errors.append(_issue(
                "source_text_unreadable", str(exc), "scientific", slide_id=slide_id, evidence_id=evidence_id,
            ))
            return
    elif source.get("kind") in {"pptx", "potx"} and source.get("inventory_file"):
        try:
            inventory = _json_object((work / source["inventory_file"]).resolve())
            source_text = json.dumps(inventory, ensure_ascii=False)
        except (RuntimeError, ValueError, KeyError) as exc:
            errors.append(_issue(
                "source_inventory_unreadable", str(exc), "scientific", slide_id=slide_id, evidence_id=evidence_id,
            ))
            return
    if source_text is None:
        issue = _issue(
            "quote_requires_source_review", "This non-text source cannot be quote-matched automatically",
            "scientific", slide_id=slide_id, evidence_id=evidence_id,
        )
        if mode == "text":
            errors.append(issue)
        else:
            warnings.append(issue)
    elif _normalize_text(quote) not in _normalize_text(source_text):
        issue = _issue(
            "evidence_quote_not_found_in_source", "Normalized quote is absent from the declared non-PDF source",
            "scientific", slide_id=slide_id, evidence_id=evidence_id,
        )
        if mode == "text":
            errors.append(issue)
        else:
            warnings.append(issue)


# ---------------------- quantitative result evidence ------------------------

def _result_claim_page_map(
    spec: Mapping[str, Any], sources: Mapping[str, dict], work: Path,
    page_file_cache: Dict[str, Any],
) -> Tuple[dict, List[dict]]:
    """Read only the physical pages actually bound to this slide's results."""
    evidence = {
        item.get("evidence_id"): item for item in spec.get("evidence", [])
        if isinstance(item, Mapping)
    } if isinstance(spec.get("evidence", []), list) else {}
    requested = set()
    for claim in spec.get("result_claims", []) if isinstance(spec.get("result_claims", []), list) else []:
        if not isinstance(claim, Mapping):
            continue
        for source in claim.get("sources", []) if isinstance(claim.get("sources", []), list) else []:
            if isinstance(source, Mapping) and isinstance(source.get("evidence_id"), str):
                requested.add(source["evidence_id"])
    page_map = {}
    issues: List[dict] = []
    for evidence_id in sorted(requested):
        item = evidence.get(evidence_id)
        if not isinstance(item, Mapping):
            continue
        source_id = item.get("source_id")
        page_number = item.get("pdf_page")
        source = sources.get(source_id)
        if source is None:
            continue
        if source.get("kind") != "pdf" or isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1:
            issues.append(_issue(
                "result_pdf_text_page_unavailable",
                "Structured result evidence requires a declared physical PDF page with readable text",
                "scientific", slide_id=spec.get("slide_id"), evidence_id=evidence_id,
            ))
            continue
        relative = source.get("text_pages_file")
        if not isinstance(relative, str) or not relative:
            issues.append(_issue(
                "result_pdf_text_page_unavailable", "No physical-page text map is declared",
                "scientific", slide_id=spec.get("slide_id"), evidence_id=evidence_id,
            ))
            continue
        path = (work / relative).resolve()
        if not _inside(path, work) or not path.is_file():
            issues.append(_issue(
                "result_pdf_text_page_unavailable", "Physical-page text map is absent or outside work",
                "scientific", slide_id=spec.get("slide_id"), evidence_id=evidence_id,
            ))
            continue
        key = str(path)
        if key not in page_file_cache:
            try:
                page_file_cache[key] = _json_object(path)
            except (OSError, RuntimeError, ValueError) as exc:
                issues.append(_issue(
                    "result_pdf_text_map_invalid", str(exc), "scientific",
                    slide_id=spec.get("slide_id"), evidence_id=evidence_id,
                ))
                page_file_cache[key] = None
        document = page_file_cache[key]
        pages = document.get("pages", []) if isinstance(document, Mapping) else []
        if not isinstance(pages, list) or page_number > len(pages):
            issues.append(_issue(
                "result_pdf_text_page_out_of_range", "The bound physical page is outside the declared page map",
                "scientific", slide_id=spec.get("slide_id"), evidence_id=evidence_id,
            ))
            continue
        current = pages[page_number - 1]
        if not isinstance(current, Mapping) or current.get("pdf_page") != page_number or not isinstance(current.get("text"), str):
            issues.append(_issue(
                "result_pdf_text_page_invalid", "The stored physical page number/text is invalid",
                "scientific", slide_id=spec.get("slide_id"), evidence_id=evidence_id,
            ))
            continue
        page_map[evidence_id] = {"source_id": source_id, "pdf_page": page_number, "text": current["text"]}
    return page_map, issues


# ------------------------------ edit probe ----------------------------------

def _title_shape_for_probe(slide: Any, prs: Any) -> Any:
    title = slide.shapes.title
    if title is not None and getattr(title, "has_text_frame", False):
        return title
    candidates = _text_shapes(slide, prs)
    if not candidates:
        raise ValueError("First slide has no editable title text shape for the probe")
    return sorted(candidates, key=lambda shape: (shape.top, shape.left))[0]


def _slide_shape_text_inventory(prs: Any) -> List[List[str]]:
    return [
        [shape.text for shape in slide.shapes if getattr(shape, "has_text_frame", False)]
        for slide in prs.slides
    ]


def _editable_probe(out: Path, work: Path) -> dict:
    final_path = out / "presentation.pptx"
    quality = work / "quality"
    quality.mkdir(parents=True, exist_ok=True)
    probe_path = quality / "editable-probe.pptx"
    before_hash = _sha256(final_path)
    final_before = Presentation(str(final_path))
    before_inventory = _slide_shape_text_inventory(final_before)
    shutil.copyfile(str(final_path), str(probe_path))
    probe = Presentation(str(probe_path))
    title = _title_shape_for_probe(probe.slides[0], probe)
    old_title = title.text
    title.text_frame.text = old_title + " [EDIT PROBE]"
    probe.save(str(probe_path))
    reopened_probe = Presentation(str(probe_path))
    reopened_title = _title_shape_for_probe(reopened_probe.slides[0], reopened_probe).text
    if reopened_title != old_title + " [EDIT PROBE]":
        raise RuntimeError("Edited title did not survive probe save/reopen")
    final_after = Presentation(str(final_path))
    after_hash = _sha256(final_path)
    after_inventory = _slide_shape_text_inventory(final_after)
    if before_hash != after_hash or before_inventory != after_inventory:
        raise RuntimeError("Edit probe changed the final presentation")
    probe_inventory = _slide_shape_text_inventory(reopened_probe)
    if len(probe.slides) != len(final_before.slides):
        raise RuntimeError("Edit probe changed slide count")
    for index in range(1, len(probe_inventory)):
        if probe_inventory[index] != before_inventory[index]:
            raise RuntimeError("Edit probe changed a slide other than the first")
    report = {
        "schema_version": "paper-deck-editable-probe/v1",
        "status": "pass",
        "probe_path": _relative_posix(probe_path, work),
        "probe_path_relative_to": "work",
        "original_title": old_title,
        "probe_title": reopened_title,
        "probe_saved_and_reopened": True,
        "final_sha256_before": before_hash,
        "final_sha256_after": after_hash,
        "final_unchanged": True,
        "only_first_slide_probe_title_changed": True,
        "human_editable_source_opened": False,
        "timestamp_utc": _utc_now(),
    }
    _json_write(quality / "editable_probe.json", report)
    return report


# ------------------------------- rendering ----------------------------------

def _pdf_page_count(path: Path) -> Tuple[Optional[int], dict]:
    executable = shutil.which("pdfinfo")
    if not executable:
        return None, {"command": [], "returncode": None, "stderr": "pdfinfo not found on PATH", "stdout": ""}
    record = _execute([executable, str(path)], timeout=90)
    match = re.search(r"(?m)^Pages:\s*(\d+)\s*$", record.get("stdout", ""))
    return (int(match.group(1)) if match and record.get("returncode") == 0 else None), record


def _inspect_png(path: Path) -> dict:
    with Image.open(str(path)) as image:
        image.load()
        width, height = image.size
        if width <= 0 or height <= 0 or path.stat().st_size <= 0:
            raise ValueError("PNG has zero dimensions or zero size")
        return {"width": int(width), "height": int(height), "size": path.stat().st_size, "sha256": _sha256(path)}


def _contact_sheets(out: Path, slide_pngs: Sequence[Path]) -> List[dict]:
    if not slide_pngs:
        return []
    previews = out / "previews"
    records = []
    for group_index in range(0, len(slide_pngs), 4):
        group = slide_pngs[group_index:group_index + 4]
        canvas = Image.new("RGB", (1640, 1000), "white")
        draw = ImageDraw.Draw(canvas)
        for local_index, png_path in enumerate(group):
            row, column = divmod(local_index, 2)
            cell_x = 20 + column * 810
            cell_y = 20 + row * 490
            draw.text((cell_x, cell_y), "Slide {}".format(group_index + local_index + 1), fill="black")
            with Image.open(str(png_path)) as original:
                image = original.convert("RGB")
                image.thumbnail((780, 440), getattr(Image, "Resampling", Image).LANCZOS)
                paste_x = cell_x + (780 - image.width) // 2
                paste_y = cell_y + 32 + (440 - image.height) // 2
                canvas.paste(image, (paste_x, paste_y))
        target = previews / "contact-{:02d}.png".format(group_index // 4 + 1)
        canvas.save(str(target), format="PNG")
        inspected = _inspect_png(target)
        inspected.update({"path": _relative_posix(target, out), "slide_numbers": list(range(group_index + 1, group_index + 1 + len(group)))})
        records.append(inspected)
    return records


def _renderer_choice(requested: str, manifest: Mapping[str, Any]) -> Tuple[str, Optional[str]]:
    detected = _renderer_detection()
    if requested == "auto":
        requested = detected["auto"]
    if requested == "none":
        return "none", None
    if requested == "powerpoint":
        progid = detected["powerpoint"]["prog_id"]
        if not progid:
            raise ValueError("Windows Office rendering requires a registered presentation application and comtypes")
        return "powerpoint", progid
    if requested == "soffice":
        executable = detected["soffice"]["path"] or detected["libreoffice"]["path"]
        if not executable:
            raise ValueError("LibreOffice rendering requires soffice or libreoffice on PATH")
        return "soffice", executable
    raise ValueError("Unknown renderer {!r}".format(requested))


def _check_render_outputs(out: Path, expected_slides: int) -> Tuple[List[dict], List[dict], List[dict], List[dict]]:
    errors: List[dict] = []
    warnings: List[dict] = []
    png_records: List[dict] = []
    paths: List[Path] = []
    pdf_path = out / "presentation.pdf"
    pdf_pages, process = _pdf_page_count(pdf_path) if pdf_path.is_file() and pdf_path.stat().st_size > 0 else (None, {"command": []})
    pdf_record = {
        "path": "presentation.pdf",
        "exists": pdf_path.is_file(),
        "size": pdf_path.stat().st_size if pdf_path.is_file() else 0,
        "sha256": _sha256(pdf_path) if pdf_path.is_file() and pdf_path.stat().st_size > 0 else None,
        "pdf_pages": pdf_pages,
        "pdfinfo": _process_public(process),
    }
    if not pdf_path.is_file() or pdf_path.stat().st_size <= 0:
        errors.append(_issue("rendered_pdf_missing", "presentation.pdf is absent or empty", "rendering"))
    if pdf_pages != expected_slides:
        errors.append(_issue(
            "rendered_pdf_page_count_mismatch", "Rendered PDF pages {!r} != PPTX slides {}".format(pdf_pages, expected_slides), "rendering"
        ))
    previews = out / "previews"
    candidates = []
    if previews.is_dir():
        for path in previews.iterdir():
            if path.is_file():
                match = SLIDE_PNG_RE.fullmatch(path.name)
                if match:
                    candidates.append((int(match.group(1)), path))
    candidates.sort(key=lambda item: item[0])
    numbers = [number for number, _ in candidates]
    if numbers != list(range(1, expected_slides + 1)):
        errors.append(_issue(
            "rendered_png_sequence_mismatch", "PNG slide numbers {} do not exactly match 1..{}".format(numbers, expected_slides), "rendering"
        ))
    for number, path in candidates:
        try:
            record = _inspect_png(path)
            record["path"] = _relative_posix(path, out)
            record["pdf_page"] = number
            png_records.append(record)
            paths.append(path)
        except (OSError, ValueError, Image.UnidentifiedImageError) as exc:
            errors.append(_issue("rendered_png_invalid", str(exc), "rendering", path=str(path)))
    if len(png_records) != expected_slides:
        errors.append(_issue(
            "rendered_png_page_count_mismatch", "Valid rendered PNG pages {} != PPTX slides {}".format(len(png_records), expected_slides), "rendering"
        ))
    return errors, warnings, png_records, [{"pdf": pdf_record, "paths": paths}]


def _render_deck(renderer: str, manifest: Mapping[str, Any], work: Path, out: Path, slide_count: int) -> dict:
    report: Dict[str, Any] = {
        "schema_version": "paper-deck-render-report/v1",
        "case_id": manifest.get("case_id"),
        "renderer_requested": renderer,
        "renderer_selected": None,
        "renderer_version": None,
        "timestamp_utc": _utc_now(),
        "commands": [],
        "status": "fail",
        "presentation": {"path": "presentation.pptx", "slide_count": slide_count, "sha256": _sha256(out / "presentation.pptx")},
        "errors": [],
        "warnings": [],
        "pdf": None,
        "previews": [],
        "contact_sheets": [],
        "human_visual_review": False,
    }
    try:
        selected, executable = _renderer_choice(renderer, manifest)
    except ValueError as exc:
        report["errors"].append(_issue("renderer_unavailable", str(exc), "rendering"))
        report["status"] = "fail"
        return report
    report["renderer_selected"] = selected
    if selected == "none":
        report["status"] = "missing"
        report["errors"].append(_issue(
            "rendering_missing", "--renderer none produced no real PDF/PNG render and therefore cannot pass QA", "rendering"
        ))
        return report

    pdf_path = out / "presentation.pdf"
    try:
        if pdf_path.exists():
            pdf_path.unlink()
    except OSError as exc:
        report["errors"].append(_issue("stale_pdf_not_removable", str(exc), "rendering"))
        return report
    previews = out / "previews"
    previews.mkdir(parents=True, exist_ok=True)
    for old in previews.iterdir():
        if old.is_file() and (SLIDE_PNG_RE.fullmatch(old.name) or CONTACT_PNG_RE.fullmatch(old.name)):
            old.unlink()

    source = (out / "presentation.pptx").resolve()
    with tempfile.TemporaryDirectory(prefix="deck-render-", dir=str(work)) as temporary:
        staging = Path(temporary).resolve()
        staged_pdf = staging / "presentation.pdf"
        if selected == "soffice":
            profile = (staging / "profile").as_uri()
            command = [executable, "-env:UserInstallation=" + profile, "--headless", "--convert-to",
                       "pdf:impress_pdf_Export", "--outdir", str(staging), str(source)]
            report["renderer_version"] = _command_version(executable, ["--version"])
        else:
            command = [sys.executable, "-B", str(SCRIPT_DIR / "office_pdf.py"), executable,
                       str(source), str(staged_pdf)]
        process = _execute(command, timeout=420)
        report["commands"].append(_process_public(process))
        report["external_returncode"] = process.get("returncode")
        if process.get("returncode") != 0 or not staged_pdf.is_file() or staged_pdf.stat().st_size == 0:
            report["errors"].append(_issue("office_pdf_failed", _tail(process.get("stderr")) or
                                           "Office did not produce a fresh PDF", "rendering"))
            return report
        if selected == "powerpoint":
            try:
                report["renderer_version"] = json.loads(process.get("stdout", ""))
            except ValueError:
                report["errors"].append(_issue("office_identity_missing", "No Office provider record", "rendering"))
                return report
        pdftoppm = shutil.which("pdftoppm")
        if not pdftoppm:
            report["errors"].append(_issue("pdftoppm_unavailable", "Install Poppler to render page images", "rendering"))
            return report
        rasterize = [pdftoppm, "-r", "120", "-png", str(staged_pdf), str(staging / "slide")]
        raster = _execute(rasterize, timeout=420)
        report["commands"].append(_process_public(raster))
        pages = {}
        for page in staging.glob("slide-*.png"):
            match = SLIDE_PNG_RE.fullmatch(page.name)
            if match:
                pages[int(match.group(1))] = page
        if raster.get("returncode") != 0 or sorted(pages) != list(range(1, slide_count + 1)):
            report["errors"].append(_issue("pdf_raster_failed", "Expected one PNG for every PPTX slide", "rendering"))
            return report
        shutil.copyfile(staged_pdf, pdf_path)
        for number, page in pages.items():
            shutil.copyfile(page, previews / "slide-{:02d}.png".format(number))

    after_hash = _sha256(out / "presentation.pptx")
    if after_hash != report["presentation"]["sha256"]:
        report["errors"].append(_issue(
            "renderer_modified_source_pptx", "Rendering changed the final PPTX hash; ReadOnly/source immutability failed", "rendering",
            before_sha256=report["presentation"]["sha256"], after_sha256=after_hash,
        ))
    report["presentation"]["sha256_after_render"] = after_hash
    render_errors, render_warnings, png_records, aux = _check_render_outputs(out, slide_count)
    report["errors"].extend(render_errors)
    report["warnings"].extend(render_warnings)
    if aux:
        report["pdf"] = aux[0]["pdf"]
        slide_paths = aux[0]["paths"]
    else:
        slide_paths = []
    report["previews"] = png_records
    if not report["errors"] and len(png_records) == slide_count:
        try:
            report["contact_sheets"] = _contact_sheets(out, slide_paths)
        except (OSError, ValueError, Image.UnidentifiedImageError) as exc:
            report["errors"].append(_issue("contact_sheet_failed", str(exc), "rendering"))
    report["actual_outputs_checked"] = {
        "pdf_nonzero": bool(report.get("pdf", {}).get("exists") and report.get("pdf", {}).get("size", 0) > 0),
        "pdf_pages_equal_pptx": bool(report.get("pdf", {}).get("pdf_pages") == slide_count),
        "png_pages_equal_pptx": len(png_records) == slide_count,
        "png_dimensions_and_sizes_nonzero": len(png_records) == slide_count and all(
            item.get("width", 0) > 0 and item.get("height", 0) > 0 and item.get("size", 0) > 0 for item in png_records
        ),
        "contact_sheets_from_actual_pngs": bool(report["contact_sheets"]),
    }
    report["finished_timestamp_utc"] = _utc_now()
    report["status"] = "pass" if not report["errors"] and all(report["actual_outputs_checked"].values()) else "fail"
    return report


# -------------------------------- verify ------------------------------------

def command_verify(args: argparse.Namespace) -> Tuple[int, dict]:
    plan, manifest, manifest_path, work, out = _load_build_context(args.plan, args.work, args.out)
    case_id = manifest["case_id"]
    errors: List[dict] = []
    warnings: List[dict] = []
    informations: List[dict] = []
    limitations = copy.deepcopy(manifest.get("input_limitations", []))
    timing_plan = plan.get("timing_plan")
    timing_report = {"encoded": isinstance(timing_plan, dict), "status": "not_encoded", "details": timing_plan}
    if timing_plan is not None:
        if not isinstance(timing_plan, dict):
            errors.append(_issue("timing_plan_invalid", "timing_plan must be an object with limit_seconds and allocations", "structure"))
            timing_report["status"] = "fail"
        else:
            limit = timing_plan.get("limit_seconds")
            allocations = timing_plan.get("allocations")
            if isinstance(limit, bool) or not isinstance(limit, (int, float)) or limit <= 0:
                errors.append(_issue("timing_limit_invalid", "timing_plan.limit_seconds must be a positive number", "structure"))
            if not isinstance(allocations, dict):
                errors.append(_issue("timing_allocations_invalid", "timing_plan.allocations must map every slide_id to positive seconds", "structure"))
            else:
                expected_ids = {slide.get("slide_id") for slide in plan.get("slides", [])}
                if set(allocations) != expected_ids:
                    errors.append(_issue("timing_slide_coverage_mismatch", "timing_plan allocations must cover each planned slide exactly once", "structure"))
                if not all(isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 for value in allocations.values()):
                    errors.append(_issue("timing_slide_seconds_invalid", "Every timing allocation must be a positive number of seconds", "structure"))
                else:
                    total = sum(allocations.values())
                    timing_report.update({"planned_seconds": total, "margin_seconds": limit - total if isinstance(limit, (int, float)) else None})
                    if isinstance(limit, (int, float)) and total > limit:
                        errors.append(_issue("timing_budget_exceeded", "Planned speaking time {} seconds exceeds {} seconds".format(total, limit), "structure"))
                    if not any(item.get("category") == "structure" for item in errors):
                        timing_report["status"] = "pass"
            if any(item.get("category") == "structure" for item in errors):
                timing_report["status"] = "fail"
    else:
        informations.append(_issue("timing_plan_not_encoded", "No planned speaking-time budget was encoded; this is not a measured runtime", "structure"))
    slide_reports: List[dict] = []
    plan_path = Path(args.plan).expanduser().resolve()
    snapshot_path = out / "deck_plan_snapshot.json"
    evidence_path = out / "evidence_map.json"
    notes_path = out / "speaker_notes.md"
    pptx_path = out / "presentation.pptx"

    snapshot = _json_object(snapshot_path)
    evidence_map = _json_object(evidence_path)
    if snapshot != plan:
        errors.append(_issue("plan_snapshot_mismatch", "out/deck_plan_snapshot.json is not exactly the supplied plan", "structure"))
    if evidence_map.get("case_id") != case_id or snapshot.get("case_id") != case_id:
        errors.append(_issue("case_alignment_failed", "Plan snapshot/evidence map do not match the case_id", "structure"))
    if evidence_map.get("schema_version") != "paper-deck-evidence-map/v1":
        errors.append(_issue("evidence_map_schema", "Unexpected evidence map schema", "structure"))
    map_slides = evidence_map.get("slides")
    specs = plan.get("slides", [])
    if not isinstance(map_slides, list) or not isinstance(specs, list):
        raise ValueError("evidence_map.slides and plan.slides must be lists")
    specs_by_id: Dict[str, Tuple[int, dict]] = {}
    for index, spec in enumerate(specs):
        if not isinstance(spec, dict) or not isinstance(spec.get("slide_id"), str):
            raise ValueError("Every plan slide needs a slide_id")
        if spec["slide_id"] in specs_by_id:
            raise ValueError("Duplicate plan slide_id: {}".format(spec["slide_id"]))
        specs_by_id[spec["slide_id"]] = (index, spec)
    if plan.get("base_mode") != "edit" and [item.get("slide_id") for item in map_slides] != [item.get("slide_id") for item in specs]:
        errors.append(_issue("evidence_map_slide_order", "Evidence map slide IDs/order differ from plan", "structure"))
    for spec_id in specs_by_id:
        if sum(1 for item in map_slides if item.get("slide_id") == spec_id) != 1:
            errors.append(_issue("evidence_map_slide_missing_or_duplicate", spec_id, "structure"))

    try:
        prs = Presentation(str(pptx_path))
    except Exception as exc:
        raise RuntimeError("Cannot safely reopen final PPTX: {}".format(exc)) from exc
    if len(prs.slides) != len(map_slides) or len(prs.slides) != evidence_map.get("slide_count"):
        errors.append(_issue("slide_count_mismatch", "PPTX, evidence map list, and evidence map slide_count differ", "structure"))
    sources_list = manifest.get("sources", [])
    sources = {source.get("source_id"): source for source in sources_list if isinstance(source, dict)}
    source_paths: Dict[str, Path] = {}
    for source in sources_list:
        source_id = source.get("source_id") if isinstance(source, dict) else None
        try:
            path = _source_path(source, manifest, work, manifest_path)
            digest = _sha256(path)
            size = path.stat().st_size
            if digest != str(source.get("sha256", "")).lower() or size != source.get("size"):
                raise ValueError("current SHA-256/size differ from manifest")
            if source.get("path_exists") is not True:
                raise ValueError("manifest path_exists is not true")
            source_paths[source_id] = path
        except (ValueError, RuntimeError, OSError, AttributeError) as exc:
            errors.append(_issue("source_revalidation_failed", str(exc), "scientific", source_id=source_id))
    if len(source_paths) != len(sources_list):
        warnings.append(_issue("not_all_sources_revalidated", "At least one manifest source failed hash/path revalidation", "scientific"))

    result_pdf_page_cache: Dict[str, Any] = {}
    seminar.caps(manifest["case_metadata"],plan,len(prs.slides),errors,timing_report)
    base_path=source_paths.get(plan.get("base_source_id"))
    starter_deck=Presentation(str(base_path)) if plan.get("base_mode")=="edit" and base_path else None
    line_cache={}
    for position, slide in enumerate(prs.slides, start=1):
        if position > len(map_slides):
            break
        record = map_slides[position - 1]
        slide_id = record.get("slide_id")
        plan_index, spec = _find_slide_record(record, specs_by_id)
        slide_report: Dict[str, Any] = {
            "position": position,
            "slide_id": slide_id,
            "title_match": False,
            "bullets_match": False,
            "tables_match": False,
            "citations_match": False,
            "notes_match": False,
        }
        if not isinstance(record, dict):
            errors.append(_issue("evidence_map_record_invalid", "Slide map record is not an object", "structure", position=position))
            continue
        if spec is not None:
            comparable_fields = ["claim_id", "claim", "citations", "evidence"]
            if "result_claims" in spec:
                comparable_fields.append("result_claims")
            for field in comparable_fields:
                default = "" if field in {"claim_id", "claim"} else []
                if record.get(field, default) != spec.get(field, default):
                    errors.append(_issue(
                        "evidence_map_plan_field_mismatch", "Field {} differs between plan and evidence map".format(field),
                        "structure", slide_id=slide_id,
                    ))
            expected_bullets = []
            for bullet in spec.get("bullets", []):
                expected_bullets.append(bullet if isinstance(bullet, dict) else {"text": bullet, "level": 0, "evidence_ids": []})
        else:
            expected_bullets = record.get("bullets", [])
            if plan.get("base_mode") != "edit":
                errors.append(_issue("unexpected_unplanned_slide", slide_id, "structure"))
        expected_title = record.get("title", "")
        if spec is not None:
            is_cover = _cover_for_slide(spec, plan_index, slide, plan.get("base_mode", "plain"), position)
            expected_title_from_plan = spec.get("title", "") if is_cover or not str(spec.get("claim", "")).strip() else spec.get("claim")
            if expected_title != expected_title_from_plan:
                errors.append(_issue("title_plan_map_mismatch", "Evidence map title differs from plan title/claim cover rule", "structure", slide_id=slide_id))
        else:
            is_cover = position == 1
        text_shapes = _text_shapes(slide, prs)
        texts = [shape.text for shape in text_shapes]
        title_shape = slide.shapes.title
        if title_shape is not None and getattr(title_shape, "has_text_frame", False) and title_shape.text == expected_title:
            slide_report["title_match"] = True
        elif expected_title in texts:
            slide_report["title_match"] = True
        if not slide_report["title_match"]:
            errors.append(_issue("pptx_title_mismatch", "Visible PPTX title does not match plan/evidence map", "structure", slide_id=slide_id))

        expected_bullet_text = [item.get("text", "") if isinstance(item, dict) else str(item) for item in expected_bullets]
        bullet_shape = None
        for shape in text_shapes:
            if _paragraphs(shape) == expected_bullet_text:
                bullet_shape = shape
                break
        if not expected_bullet_text:
            bullet_shape = True
            slide_report["bullets_match"] = True
            if spec is not None and "bullets" in spec and (plan["base_mode"]!="edit" or spec.get("clear_body")):
                placeholders = sorted(slide.placeholders, key=lambda shape: shape.placeholder_format.idx)
                bodies = [shape for shape in placeholders if shape.placeholder_format.type in {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT} and shape.has_text_frame]
                if bodies and bodies[0].text.strip():
                    slide_report["bullets_match"] = False
                    errors.append(_issue("pptx_bullets_expected_empty", "Planned empty bullets left text in the body placeholder", "structure", slide_id=slide_id))
        elif bullet_shape is not None:
            actual_levels = [paragraph.level for paragraph in bullet_shape.text_frame.paragraphs]
            expected_levels = [int(item.get("level", 0)) if isinstance(item, dict) else 0 for item in expected_bullets]
            if actual_levels == expected_levels:
                slide_report["bullets_match"] = True
            else:
                errors.append(_issue("pptx_bullet_levels_mismatch", "Bullet paragraph levels differ from plan", "structure", slide_id=slide_id))
        if not slide_report["bullets_match"] and expected_bullet_text:
            errors.append(_issue("pptx_bullets_mismatch", "No visible body text frame exactly matches all planned bullets", "structure", slide_id=slide_id))

        expected_tables = []
        expected_text_elements = []
        elements = record.get("elements", [])
        if spec is not None and elements != spec.get("elements", []):
            # Image maps legitimately add asset/locator details; other kinds must remain equal.
            for index, (mapped, original) in enumerate(zip(elements, spec.get("elements", []))):
                if original.get("kind") != "image" and mapped != original:
                    errors.append(_issue("evidence_element_mismatch", "Non-image element {} differs from plan".format(index), "structure", slide_id=slide_id))
                elif original.get("kind") == "image" and any(mapped.get(key) != value for key, value in original.items()):
                    errors.append(_issue(
                        "evidence_image_mapping_changed_plan", "Image element {} changed a declared plan field".format(index),
                        "structure", slide_id=slide_id,
                    ))
            if len(elements) != len(spec.get("elements", [])):
                errors.append(_issue("evidence_element_count_mismatch", "Mapped element count differs from plan", "structure", slide_id=slide_id))
        for element in elements:
            if element.get("kind") == "table":
                expected_tables.append([[cell if isinstance(cell, str) else str(cell) for cell in row] for row in element.get("rows", [])])
            elif element.get("kind") == "text":
                expected_text_elements.append(element.get("text", ""))
            if element.get("caption"):
                expected_text_elements.append(element.get("caption"))
        actual_tables = _slide_tables(slide)
        if spec is not None:
            budgets=(timing_plan or {}).get("allocations") if isinstance(timing_plan,dict) else None
            seminar.check_slide(slide,spec,actual_tables,sources,work,line_cache,slide_report,errors,warnings,
                                budgets.get(slide_id) if isinstance(budgets,dict) else None)
        unmatched_tables = list(actual_tables)
        tables_ok = True
        for expected in expected_tables:
            if expected in unmatched_tables:
                unmatched_tables.remove(expected)
            else:
                tables_ok = False
        if plan.get("base_mode") != "edit" and len(actual_tables) != len(expected_tables):
            tables_ok = False
        slide_report["tables_match"] = tables_ok
        if not tables_ok:
            errors.append(_issue("pptx_table_cells_or_count_mismatch", "Table cells/table count differ from mapped plan", "structure", slide_id=slide_id))
        for expected_text in expected_text_elements:
            if expected_text not in texts:
                errors.append(_issue("pptx_text_element_mismatch", "Planned text/caption is absent from visible slide text", "structure", slide_id=slide_id, text=expected_text))

        expected_citations = record.get("citations", [])
        visible_citations: List[str] = []
        citation_match = False
        for shape in text_shapes:
            paragraphs = _paragraphs(shape)
            if paragraphs == expected_citations:
                citation_match = True
                visible_citations.extend(paragraphs)
            # Explicit text elements with citation role are also real visible citations.
        for element in elements:
            if element.get("kind") == "text" and element.get("role") == "citation" and element.get("text") in texts:
                visible_citations.append(element.get("text"))
        if not expected_citations:
            citation_match = True
        slide_report["citations_match"] = citation_match
        if not citation_match:
            errors.append(_issue("visible_citations_mismatch", "No visible non-notes text frame exactly matches planned citations", "scientific", slide_id=slide_id))
        if not is_cover:
            if not record.get("evidence"):
                errors.append(_issue("noncover_evidence_missing", "Non-cover slide has no evidence", "scientific", slide_id=slide_id))
            if not expected_citations or not visible_citations:
                errors.append(_issue("noncover_visible_citations_missing", "Non-cover slide lacks visible citations; notes/hidden metadata do not count", "scientific", slide_id=slide_id))
            else:
                errors.extend(_validate_visible_citations(record, visible_citations, sources))

        if spec is not None:
            panel_errors = verify_panel_assets(spec, record, work, slide.shapes, sources)
            for panel_error in panel_errors:
                errors.append(_issue(panel_error["code"], panel_error["message"], panel_error["category"], slide_id=slide_id))
            slide_report["panel_view_errors"] = panel_errors
            slide_report["panel_view_count"] = sum(
                len(element.get("panel_views", [])) for element in spec.get("elements", []) if isinstance(element, dict)
            )

        notes = slide.notes_slide.notes_text_frame.text
        # deck_builder intentionally omits notes from evidence_map.json (they
        # live in speaker_notes.md and the PPTX), so planned notes are the
        # authoritative comparison for planned slides.
        expected_notes = deck_builder.result_notes(spec) if spec is not None else record.get("notes", "")
        if spec is not None and notes != expected_notes:
            errors.append(_issue("notes_plan_mismatch", "PPTX notes differ from plan notes plus generated result-evidence notes", "structure", slide_id=slide_id))
        if "notes" in record and notes != record.get("notes"):
            errors.append(_issue("notes_map_mismatch", "PPTX notes differ from evidence map", "structure", slide_id=slide_id))
        visible_full_text = "\n".join(texts + ["\n".join(cell for row in table for cell in row) for table in actual_tables])
        if not notes.strip():
            errors.append(_issue("notes_empty", "Every slide needs non-empty speaker notes", "structure", slide_id=slide_id))
        elif _normalize_text(notes) == _normalize_text(visible_full_text):
            errors.append(_issue("notes_equal_visible_text", "Speaker notes must not be exactly the entire visible slide text", "structure", slide_id=slide_id))
        slide_report["notes_match"] = (notes == expected_notes if spec is not None else True) and bool(notes.strip())

        picture_count = 0
        for shape in slide.shapes:
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                picture_count += 1
                offset=(spec or record).get("base_slide",position)
                if starter_deck is not None and type(offset) is int and 0<offset<=len(starter_deck.slides):
                    if seminar.same_picture(starter_deck.slides[offset-1],shape):
                        slide_report.setdefault("unchanged_source_pictures",[]).append(shape.shape_id)
                        continue
                try:
                    description = shape._element.nvPicPr.cNvPr.get("descr", "")
                except Exception:
                    description = ""
                if not description.strip():
                    errors.append(_issue("picture_alt_description_missing", "Picture lacks readable source alt description", "structure", slide_id=slide_id, shape_name=shape.name))
                else:
                    match = re.search(r"Source:\s*([^;]+);\s*PDF page:\s*(\d+);\s*Locator:\s*(.+)", description, re.DOTALL)
                    if not match:
                        errors.append(_issue("picture_alt_description_invalid", "Picture alt description lacks Source/PDF page/Locator", "structure", slide_id=slide_id))
                    else:
                        alt_source = match.group(1).strip()
                        alt_page = int(match.group(2))
                        if alt_source not in sources:
                            errors.append(_issue("picture_alt_source_unknown", alt_source, "scientific", slide_id=slide_id))
                        else:
                            page_count = sources[alt_source].get("pdf_pages")
                            if isinstance(page_count, int) and not (1 <= alt_page <= page_count):
                                errors.append(_issue("picture_alt_page_out_of_range", alt_page, "scientific", slide_id=slide_id))
                        if not match.group(3).strip():
                            errors.append(_issue("picture_alt_locator_empty", "Picture alt locator is empty", "structure", slide_id=slide_id))
        for evidence in record.get("evidence", []):
            source = sources.get(evidence.get("source_id"))
            source_path = source_paths.get(evidence.get("source_id"))
            if source is None or source_path is None:
                errors.append(_issue(
                    "evidence_source_unavailable", "Evidence source is absent from manifest or failed source hash validation", "scientific",
                    slide_id=slide_id, evidence_id=evidence.get("evidence_id"), source_id=evidence.get("source_id"),
                ))
            else:
                _verify_evidence_item(evidence, record, source, source_path, work, errors, warnings, informations)
        if spec is not None and "result_claims" in spec:
            results_errors = deck_builder.validate_result_claims(spec)
            pages, page_issues = _result_claim_page_map(spec, sources, work, result_pdf_page_cache)
            errors.extend(page_issues)
            results_errors.extend(deck_builder.validate_result_sources(spec, pages))
            for result_error in results_errors:
                errors.append(_issue(
                    result_error.partition(":")[0], result_error, "scientific",
                    slide_id=slide_id,
                ))
            slide_report["result_reconstruction_errors"] = results_errors + page_issues
            slide_report["result_claims_count"] = len(spec.get("result_claims", [])) if isinstance(spec.get("result_claims"), list) else 0
        else:
            slide_report["result_reconstruction_errors"] = []
            slide_report["result_claims_count"] = 0
        slide_report.update({
            "shape_count": len(slide.shapes),
            "editable_text_shape_count": len(text_shapes),
            "editable_character_count": sum(len(text) for text in texts),
            "table_count": len(actual_tables),
            "expected_table_count": len(expected_tables),
            "picture_count": picture_count,
            "visible_citations": visible_citations,
            "notes_nonempty": bool(notes.strip()),
            "is_cover": is_cover,
        })
        slide_reports.append(slide_report)

    notes_markdown = notes_path.read_text(encoding="utf-8") if notes_path.is_file() else ""
    if not notes_markdown or case_id not in notes_markdown:
        errors.append(_issue("speaker_notes_markdown_missing", "speaker_notes.md is missing or has wrong/missing case_id", "structure"))
    for position, slide in enumerate(prs.slides, start=1):
        notes = slide.notes_slide.notes_text_frame.text
        if notes not in notes_markdown:
            errors.append(_issue(
                "speaker_notes_markdown_content_mismatch", "PPTX notes are not present in speaker_notes.md",
                "structure", position=position,
            ))

    probe_report = None
    try:
        probe_report = _editable_probe(out, work)
    except Exception as exc:
        errors.append(_issue("editable_probe_failed", str(exc), "edit"))
        probe_report = {"status": "fail", "error": str(exc), "final_unchanged": None, "human_editable_source_opened": False}
        _json_write(work / "quality" / "editable_probe.json", probe_report)

    render_report = _render_deck(args.renderer, manifest, work, out, len(prs.slides))
    errors.extend(render_report.get("errors", []))
    warnings.extend(render_report.get("warnings", []))
    _json_write(out / "render_report.json", render_report)

    seminar.check_pdf(out,render_report,prs,slide_reports,warnings)
    _json_write(work/"review_form.json",seminar.review_form(out,render_report,slide_reports))
    categories = {item.get("category") for item in errors}
    scientific_pass = "scientific" not in categories
    structure_pass = "structure" not in categories
    edit_pass = "edit" not in categories and probe_report is not None and probe_report.get("status") == "pass"
    rendering_pass = render_report.get("status") == "pass" and "rendering" not in categories
    overall_pass = scientific_pass and structure_pass and edit_pass and rendering_pass
    if overall_pass:
        status = "pass"
    elif scientific_pass and structure_pass and edit_pass:
        status = "partial"
    else:
        status = "fail"
    qa_report = {
        "schema_version": "paper-deck-qa-report/v1",
        "case_id": case_id,
        "status": status,
        "generated_at_utc": _utc_now(),
        "plan_path": str(plan_path),
        "manifest_path": str(manifest_path),
        "presentation": {
            "path": "presentation.pptx",
            "sha256": _sha256(pptx_path),
            "slide_count": len(prs.slides),
        },
        "checks": {
            "scientific_pass": scientific_pass,
            "structure_pass": structure_pass,
            "editable_probe_pass": edit_pass,
            "rendering_pass": rendering_pass,
            "plan_snapshot_match": snapshot == plan,
            "evidence_map_case_match": evidence_map.get("case_id") == case_id,
            "all_source_sha256_rechecked": len(source_paths) == len(sources_list),
            "all_notes_nonempty_distinct": all(item.get("notes_match") and item.get("notes_nonempty") for item in slide_reports),
            "human_visual_review": False,
            "warnings_marked_as_human_reviewed": False,
        },
        "slide_count": len(slide_reports),
        "timing_plan": timing_report,
        "slides": slide_reports,
        "editable_probe": probe_report,
        "render_report": "render_report.json",
        "errors": errors,
        "warnings": warnings,
        "information": informations,
        "limitations": limitations,
        "summary": {
            "error_count": len(errors), "warning_count": len(warnings),
            "scientific": "pass" if scientific_pass else "fail",
            "structure": "pass" if structure_pass else "fail",
            "edit_probe": "pass" if edit_pass else "fail",
            "render": render_report.get("status"),
            "warning_interpretation": "Warnings remain machine findings/pending checks; none is an automatic human visual approval",
        },
    }
    _json_write(out / "qa_report.json", qa_report)
    return (0 if status == "pass" else 1), {
        "status": status,
        "command": "verify",
        "case_id": case_id,
        "qa_report": str((out / "qa_report.json").resolve()),
        "render_report": str((out / "render_report.json").resolve()),
        "summary": qa_report["summary"],
    }


# -------------------------------- finalize ----------------------------------

def _validate_result_field_paths(value: Any, out: Path, label: str = "plan.result_fields", allow_missing_review: bool = False) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            _validate_result_field_paths(child, out, label + "." + str(key), allow_missing_review)
        return
    if isinstance(value, list):
        for index, child in enumerate(value):
            _validate_result_field_paths(child, out, label + "[{}]".format(index), allow_missing_review)
        return
    if not isinstance(value, str):
        return
    leaf = label.rsplit(".", 1)[-1].casefold()
    path_key = any(token in leaf for token in ("path", "file", "artifact", "presentation", "pptx", "pdf", "preview", "report"))
    looks_like_file = bool(re.search(r"\.[A-Za-z0-9]{1,8}$", value)) or "/" in value or "\\" in value or value.startswith(".")
    if not (path_key or looks_like_file):
        return
    raw = Path(value).expanduser()
    if raw.is_absolute() or re.match(r"^[A-Za-z]:", value):
        raise ValueError("{} must be a relative path inside out, not an absolute path".format(label))
    resolved = (out / raw).resolve()
    if not _inside(resolved, out):
        raise ValueError("{} escapes out through ../ or a link".format(label))
    if Path(value).suffix.lower() in FILE_LIKE_SUFFIXES and not resolved.is_file():
        if allow_missing_review and resolved == (out / "visual_review.json").resolve():
            # A required visual-review field may remain unresolved in an honest
            # partial result; only a validated review can make status complete.
            return
        raise ValueError("{} identifies a file that does not exist inside out: {}".format(label, value))


def _metadata_sources(plan: Mapping[str, Any], manifest: Mapping[str, Any], work: Path, manifest_path: Path) -> List[dict]:
    declared = {source.get("source_id"): source for source in manifest.get("sources", []) if isinstance(source, dict)}
    metadata = plan.get("result_metadata", {})
    supplied = metadata.get("sources")
    if supplied is not None:
        if not isinstance(supplied, list) or not supplied:
            raise ValueError("plan.result_metadata.sources, when present, must be a non-empty list")
        validated = []
        for index, descriptor in enumerate(supplied):
            if not isinstance(descriptor, dict) or not _meaningful(descriptor):
                raise ValueError("result_metadata.sources[{}] must be a meaningful source descriptor".format(index))
            source_id = descriptor.get("source_id")
            if source_id not in declared:
                raise ValueError("result_metadata source_id is not in manifest: {!r}".format(source_id))
            original = declared[source_id]
            if descriptor.get("sha256", original.get("sha256")) != original.get("sha256"):
                raise ValueError("result_metadata source hash does not match manifest for {}".format(source_id))
            result = copy.deepcopy(descriptor)
            result.setdefault("path", original.get("relative_path"))
            result.setdefault("sha256", original.get("sha256"))
            _source_path(original, manifest, work, manifest_path)
            validated.append(result)
        return validated
    used_ids = []
    if plan.get("base_source_id"):
        used_ids.append(plan["base_source_id"])
    for slide in plan.get("slides", []):
        for evidence in slide.get("evidence", []):
            used_ids.append(evidence.get("source_id"))
        for element in slide.get("elements", []):
            if element.get("kind") == "image":
                used_ids.append(element.get("source_id"))
    result = []
    for source_id in used_ids:
        if source_id in declared and source_id not in {item.get("source_id") for item in result}:
            source = declared[source_id]
            _source_path(source, manifest, work, manifest_path)
            result.append({
                "source_id": source_id, "path": source.get("relative_path"),
                "input_root": source.get("input_root"), "sha256": source.get("sha256"),
                "size": source.get("size"), "kind": source.get("kind"),
            })
    return result


def _validate_opened_preview(value: Any, out: Path) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Every opened_previews entry must be a non-empty path string")
    path = Path(value).expanduser()
    if path.is_absolute():
        candidates = [path.resolve()]
    else:
        # Prefer out-relative manifest paths, while also accepting an explicitly
        # cwd-relative out/previews path and <out-name>/previews/... notation.
        candidates = [(out / path).resolve(), path.resolve(), (out.parent / path).resolve()]
    previews = (out / "previews").resolve()
    resolved = next((candidate for candidate in candidates if _inside(candidate, previews) and candidate.is_file()), None)
    if resolved is None or resolved.suffix.lower() != ".png":
        raise ValueError("opened_previews entry is not a real PNG inside out/previews: {}".format(value))
    _inspect_png(resolved)
    return _relative_posix(resolved, out)


def _validate_visual_review(review_path: Path, plan: Mapping[str, Any], evidence_map: Mapping[str, Any], out: Path) -> dict:
    result: Dict[str, Any] = {"status": "fail", "errors": [], "opened_previews": [], "reviewer": None}
    if not review_path.is_file():
        result["errors"].append(_issue("visual_review_missing", "Visual review JSON does not exist: {}".format(review_path), "visual_review"))
        return result
    try:
        review = _json_object(review_path)
        if review.get("schema_version") != REVIEW_SCHEMA:
            raise ValueError("visual review schema_version must be {!r}".format(REVIEW_SCHEMA))
        reviewer = review.get("reviewer")
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ValueError("visual review reviewer must be a non-empty string")
        result["reviewer"] = reviewer
        expected_deck_hash = _sha256(out / "presentation.pptx")
        if review.get("presentation_sha256") != expected_deck_hash:
            raise ValueError("visual review presentation_sha256 must bind this exact current PPTX, not an earlier draft")
        result["presentation_sha256"] = expected_deck_hash
        opened = review.get("opened_previews")
        if not isinstance(opened, list) or not opened:
            raise ValueError("opened_previews must be a non-empty list of real out/previews PNG paths")
        normalized_opened = [_validate_opened_preview(item, out) for item in opened]
        result["opened_previews"] = normalized_opened
        rendered=_json_object(out/"render_report.json").get("previews",[])
        if not rendered or set(normalized_opened)!={r["path"] for r in rendered}:
            raise ValueError("Open and name every individual current slide PNG; contact sheets alone cannot establish readability")
        by_slide={s["slide_id"]:p for s,p in zip(evidence_map["slides"],rendered)}
        reviewed = review.get("reviewed_slides")
        if not isinstance(reviewed, list):
            raise ValueError("reviewed_slides must be a list")
        counts: Dict[str, int] = {}
        for index, item in enumerate(reviewed):
            if not isinstance(item, dict):
                raise ValueError("reviewed_slides[{}] must be an object".format(index))
            slide_id = item.get("slide_id")
            if not isinstance(slide_id, str) or not slide_id:
                raise ValueError("reviewed_slides[{}].slide_id is required".format(index))
            actual=by_slide.get(slide_id,{})
            if item.get("preview",actual.get("path"))!=actual.get("path") or item.get("preview_sha256",actual.get("sha256"))!=actual.get("sha256"):
                raise ValueError("Review references a stale or wrong page for "+slide_id)
            counts[slide_id] = counts.get(slide_id, 0) + 1
            for field in ("layout_pass", "notes_checked", "evidence_checked"):
                if item.get(field) is not True:
                    raise ValueError("reviewed slide {} must have {}=true".format(slide_id, field))
            observations = item.get("observations")
            problems = item.get("problems", item.get("any_problems"))
            if not _meaningful(observations) and not _meaningful(problems):
                raise ValueError("reviewed slide {} needs actual observations or problems".format(slide_id))
            if "problems" in item and not isinstance(item["problems"], list):
                raise ValueError("reviewed slide {} problems must be a list".format(slide_id))
        expected_plan_ids = [slide.get("slide_id") for slide in plan.get("slides", [])]
        for slide_id in expected_plan_ids:
            if counts.get(slide_id) != 1:
                raise ValueError("plan slide {} must have exactly one review record".format(slide_id))
        actual_ids = [slide.get("slide_id") for slide in evidence_map.get("slides", [])]
        if sorted(counts) != sorted(actual_ids) or any(counts[slide_id] != 1 for slide_id in actual_ids):
            raise ValueError("reviewed_slides must cover each actual output slide exactly once, including preserved edit slides")
        if review.get("editable_source_opened") is not True:
            raise ValueError("editable_source_opened must be explicitly true; machine edit probe is not a substitute")
        uncertainties = review.get("remaining_uncertainties")
        if not isinstance(uncertainties, list):
            raise ValueError("remaining_uncertainties must be a list (empty is allowed)")
        for index, uncertainty in enumerate(uncertainties):
            if not _meaningful(uncertainty):
                raise ValueError("remaining_uncertainties[{}] is empty".format(index))
        result.update({
            "status": "pass",
            "reviewed_at": review.get("reviewed_at") if isinstance(review.get("reviewed_at"), str) and review.get("reviewed_at").strip() else None,
            "reviewed_slide_count": len(reviewed),
            "editable_source_opened": True,
            "remaining_uncertainties": copy.deepcopy(uncertainties),
            "review": review,
        })
        return result
    except (ValueError, RuntimeError, OSError, Image.UnidentifiedImageError) as exc:
        result["errors"].append(_issue("visual_review_invalid", str(exc), "visual_review"))
        return result


def _artifacts(out: Path) -> List[dict]:
    result = []
    if not out.is_dir():
        return result
    for root, dirnames, filenames in os.walk(str(out), followlinks=False):
        dirnames.sort()
        for filename in sorted(filenames):
            path = Path(root) / filename
            if path.resolve() == (out / "result.json").resolve():
                continue
            if not path.is_file():
                continue
            resolved = path.resolve()
            if not _inside(resolved, out):
                raise ValueError("Artifact symlink escapes out: {}".format(path))
            result.append({"path": _relative_posix(resolved, out), "size": resolved.stat().st_size, "sha256": _sha256(resolved)})
    result.sort(key=lambda item: item["path"])
    return result


def _append_unique(target: List[Any], values: Iterable[Any]) -> None:
    seen = {json.dumps(item, ensure_ascii=False, sort_keys=True) for item in target}
    for value in values:
        if not _meaningful(value):
            continue
        token = json.dumps(value, ensure_ascii=False, sort_keys=True)
        if token not in seen:
            target.append(copy.deepcopy(value))
            seen.add(token)


def command_finalize(args: argparse.Namespace) -> Tuple[int, dict]:
    plan, manifest, manifest_path, work, out = _load_build_context(args.plan, args.work, args.out)
    case = _json_object(work / "case.json")
    case_id, _ = _case_id(case)
    if case_id != manifest.get("case_id") or plan.get("case_id") != case_id:
        raise ValueError("Snapshot case, manifest, and plan case_id values differ")
    snapshot = _json_object(out / "deck_plan_snapshot.json")
    if snapshot != plan:
        raise ValueError("Final plan differs from out/deck_plan_snapshot.json")
    evidence_map = _json_object(out / "evidence_map.json")
    qa_path = out / "qa_report.json"
    render_path = out / "render_report.json"
    qa = _json_object(qa_path) if qa_path.is_file() else {}
    render = _json_object(render_path) if render_path.is_file() else {}

    # Validate/copy the genuine current-deck review before checking contract
    # fields that may legitimately require visual_review.json as an output.
    review_path = Path(args.visual_review).expanduser()
    if not review_path.is_absolute():
        review_path = (Path.cwd() / review_path)
    review_path = review_path.resolve()
    visual = _validate_visual_review(review_path, plan, evidence_map, out)
    visual_copy = out / "visual_review.json"
    if visual.get("status") == "pass":
        if review_path != visual_copy.resolve():
            shutil.copyfile(str(review_path), str(visual_copy))
        visual["evidence_copy"] = "visual_review.json"
    elif visual_copy.exists():
        # Never leave a prior review attached to a later, unreviewed result.
        visual_copy.unlink()

    contract = case.get("output_contract")
    if isinstance(contract, dict):
        result = {}
    elif "output_contract" in case:
        result = {"output_contract": copy.deepcopy(contract)}
    else:
        result = {}
    result_fields = plan.get("result_fields", {})
    if not isinstance(result_fields, dict):
        raise ValueError("plan.result_fields must be an optional object")
    result_fields, field_issues = seminar.contract_values(contract,result_fields,out,plan,render,visual.get("status")=="pass")
    _validate_result_field_paths(result_fields, out)
    for key, value in result_fields.items():
        result[key] = copy.deepcopy(value)
    if "case_id" in result and result["case_id"] != case_id:
        raise ValueError("output_contract/result_fields case_id conflicts with case.case_id")

    result_metadata = plan.get("result_metadata", {})
    if not isinstance(result_metadata, dict):
        raise ValueError("plan.result_metadata must be an object")
    allowed_metadata = {"sources", "uncertainties", "change_records", "status_extra"}
    unknown_metadata = sorted(set(result_metadata) - allowed_metadata)
    if unknown_metadata:
        raise ValueError("Unsupported plan.result_metadata fields: {}".format(unknown_metadata))
    for field in ("uncertainties", "change_records"):
        if field in result_metadata:
            value = result_metadata[field]
            if not isinstance(value, list) or not value or not all(_meaningful(item) for item in value):
                raise ValueError("result_metadata.{} must be non-empty and contain actual content when supplied".format(field))
    if "status_extra" in result_metadata:
        value = result_metadata["status_extra"]
        if not isinstance(value, dict) or not value or not all(isinstance(key, str) and key.strip() for key in value):
            raise ValueError("result_metadata.status_extra must be a non-empty object with meaningful field names")
    sources = _metadata_sources(plan, manifest, work, manifest_path)

    incomplete: List[dict] = list(field_issues)
    qa_pass = qa.get("status") == "pass" and qa.get("case_id") == case_id and qa.get("checks", {}).get("rendering_pass") is True
    render_pass = render.get("status") == "pass" and render.get("case_id") == case_id
    if not qa_pass:
        incomplete.append(_issue("qa_not_passed", "qa_report.json is missing, stale, wrong-case, or not pass", "finalization"))
    if not render_pass:
        incomplete.append(_issue("render_not_passed", "render_report.json is missing, wrong-case, or not pass", "finalization"))
    current_pptx = out / "presentation.pptx"
    if not current_pptx.is_file():
        incomplete.append(_issue("presentation_missing", "presentation.pptx is missing", "finalization"))
        current_hash = None
    else:
        current_hash = _sha256(current_pptx)
        if qa.get("presentation", {}).get("sha256") != current_hash or render.get("presentation", {}).get("sha256") != current_hash:
            incomplete.append(_issue("verification_stale_for_pptx", "Current PPTX hash differs from QA/render verification", "finalization"))
            qa_pass = False
            render_pass = False
    if visual.get("status") == "pass":
        current_render_pngs = {
            item.get("path"): item.get("sha256")
            for item in list(render.get("previews", [])) + list(render.get("contact_sheets", []))
        }
        for opened in visual.get("opened_previews", []):
            expected_hash = current_render_pngs.get(opened)
            actual_hash = _sha256(out / opened) if (out / opened).is_file() else None
            if not expected_hash or actual_hash != expected_hash:
                incomplete.append(_issue(
                    "opened_preview_not_current_render",
                    "Opened preview is absent from the current render report or its SHA-256 differs: {}".format(opened),
                    "visual_review", path=opened, expected_sha256=expected_hash, actual_sha256=actual_hash,
                ))
    for item in visual.get("errors", []):
        incomplete.append(item)
    visual_pass = visual.get("status") == "pass"
    structure_verified = (
        qa.get("case_id") == case_id
        and qa.get("presentation", {}).get("sha256") == current_hash
        and current_hash is not None
        and qa.get("checks", {}).get("scientific_pass") is True
        and qa.get("checks", {}).get("structure_pass") is True
        and qa.get("checks", {}).get("editable_probe_pass") is True
    )
    complete = qa_pass and render_pass and visual_pass and not incomplete
    status = "complete" if complete else "partial"

    uncertainties: List[Any] = []
    _append_unique(uncertainties, result_metadata.get("uncertainties", []))
    if visual_pass:
        _append_unique(uncertainties, visual.get("remaining_uncertainties", []))
        review = visual.get("review", {})
        for reviewed in review.get("reviewed_slides", []):
            _append_unique(uncertainties, reviewed.get("problems", reviewed.get("any_problems", [])))
    _append_unique(uncertainties, incomplete)
    generated_at = _utc_now()
    if "output_contract" in case:
        result.setdefault("output_contract",copy.deepcopy(case["output_contract"]))
    result["case_id"] = case_id
    result["status"] = status
    result["sources"] = sources
    result["verification"] = {
        "status": "pass" if complete else "partial",
        "structures": {
            "status": "pass" if structure_verified else "fail",
            "scientific_pass": qa.get("checks", {}).get("scientific_pass"),
            "structure_pass": qa.get("checks", {}).get("structure_pass"),
            "editable_probe_pass": qa.get("checks", {}).get("editable_probe_pass"),
            "slide_count": qa.get("slide_count"),
            "presentation_sha256": current_hash,
            "qa_report": "qa_report.json",
        },
        "render": {
            "status": render.get("status"),
            "renderer_requested": render.get("renderer_requested"),
            "renderer_selected": render.get("renderer_selected"),
            "renderer_version": render.get("renderer_version"),
            "actual_outputs_checked": render.get("actual_outputs_checked"),
            "pdf": render.get("pdf"),
            "preview_count": len(render.get("previews", [])),
            "contact_sheet_count": len(render.get("contact_sheets", [])),
            "render_report": "render_report.json",
        },
        "visual_review": {key: value for key, value in visual.items() if key != "review"},
        "qa_error_count": len(qa.get("errors", [])),
        "qa_warning_count": len(qa.get("warnings", [])),
        "visual_review_completed": visual_pass,
        "human_visual_review": False,
        "visual_review_role": visual.get("reviewer"),
    }
    result["uncertainties"] = uncertainties
    result["change_records"] = copy.deepcopy(result_metadata.get("change_records", []))
    if "status_extra" in result_metadata:
        result["status_extra"] = copy.deepcopy(result_metadata["status_extra"])
    result["incomplete_items"] = incomplete
    result["timing"] = {
        **(result_fields.get("timing") if isinstance(result_fields.get("timing"),dict) else {}),
        "planned_seconds":qa.get("timing_plan",{}).get("planned_seconds"),
        "allocations":(plan.get("timing_plan") or {}).get("allocations") if isinstance(plan.get("timing_plan"),dict) else None,
        "generated_at_utc": generated_at,
        "review_time_utc": visual.get("reviewed_at"),
        "review_time_source": "visual_review.reviewed_at" if visual.get("reviewed_at") else None,
        "note": "generated_at_utc is program generation time, not a claimed reviewer time",
    }
    # Artifacts are measured only after the validated review copy is present and
    # after every report has been loaded; result.json itself is always excluded.
    result["artifacts"] = _artifacts(out)
    for key in ("verification","artifacts","sources","change_records","uncertainties","timing"):
        if key in result_fields and key!="timing" and result_fields[key]!=result[key]:
            result["run_"+key]=result[key]
            result[key]=result_fields[key]
    _json_write(out / "result.json", result)
    return (0 if complete else 1), {
        "status": status,
        "command": "finalize",
        "case_id": case_id,
        "result_path": str((out / "result.json").resolve()),
        "artifact_count": len(result["artifacts"]),
        "incomplete_items": incomplete,
        "generated_at_utc": generated_at,
    }


# ---------------------------------- CLI --------------------------------------

def command_edit_delivery(args: argparse.Namespace) -> Tuple[int, dict]:
    plan, manifest, manifest_path, work, out = _load_build_context(args.plan, args.work, args.out)
    plan_path = Path(args.plan).expanduser().resolve()
    if not _inside(plan_path, work):
        raise ValueError("--plan must remain within this case's work directory")
    backup_dir = Path(args.backup_dir).expanduser().resolve()
    if not _inside(backup_dir, work):
        raise ValueError("--backup-dir must remain within this case's work directory")
    snapshot_path = out / "deck_plan_snapshot.json"
    map_path = out / "evidence_map.json"
    notes_path = out / "speaker_notes.md"
    deck_path = out / "presentation.pptx"
    snapshot = _json_object(snapshot_path)
    evidence_map = _json_object(map_path)
    try:
        notes_text = notes_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise RuntimeError("Cannot read current speaker_notes.md: {}".format(exc)) from exc

    def source_integrity() -> list:
        records = []
        for source in manifest.get("sources", []):
            source_path = _source_path(source, manifest, work, manifest_path)
            digest = _sha256(source_path)
            if digest != str(source.get("sha256", "")).lower() or source_path.stat().st_size != source.get("size"):
                raise ValueError("An original source failed hash/size validation before/after delivery editing")
            records.append({"source_id": source["source_id"], "sha256": digest})
        return records

    source_before = source_integrity()
    report = edit_delivery_title(
        plan_path=plan_path, snapshot_path=snapshot_path, map_path=map_path,
        notes_path=notes_path, deck_path=deck_path, backup_dir=backup_dir,
        plan=plan, snapshot=snapshot, evidence_map=evidence_map, notes_text=notes_text,
        slide_id=args.slide_id, old_title=args.old_title, new_title=args.new_title, utc_now=_utc_now,
    )
    source_after = source_integrity()
    report["source_hashes_preserved_during_edit"] = source_before == source_after
    report["verified_original_sources"] = source_after
    _json_write(backup_dir / "edit_delivery.json", report)
    return 0, {
        "status": "edited_and_native_reopened",
        "command": "edit-delivery",
        "case_id": manifest["case_id"],
        "edit_report": str((backup_dir / "edit_delivery.json").resolve()),
        "presentation_sha256": report["delivery_sha256_after"],
        "requires_real_application_render_and_current_visual_review": True,
    }


class _JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError(message)


def _parser() -> argparse.ArgumentParser:
    parser = _JsonArgumentParser(description="Evidence-based PPTX case pipeline (discover/build/verify/finalize)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    discover = subparsers.add_parser("discover", help="Snapshot case inputs and inspect real sources")
    discover.add_argument("--case", required=True)
    discover.add_argument("--task", required=True)
    discover.add_argument("--input-dir", required=True)
    discover.add_argument("--work", required=True)
    discover.set_defaults(handler=command_discover)

    build = subparsers.add_parser("build", help="Build four audit deliverables using deck_builder")
    build.add_argument("--plan", required=True)
    build.add_argument("--work", required=True)
    build.add_argument("--out", required=True)
    build.set_defaults(handler=command_build)

    verify = subparsers.add_parser("verify", help="Recheck sources/content/editability and render outputs")
    verify.add_argument("--plan", required=True)
    verify.add_argument("--work", required=True)
    verify.add_argument("--out", required=True)
    verify.add_argument("--renderer", choices=("auto", "powerpoint", "soffice", "none"), default="auto")
    verify.set_defaults(handler=command_verify)

    edit = subparsers.add_parser("edit-delivery", help="Edit the actual delivered non-cover title with backups and synchronized notes/maps")
    edit.add_argument("--plan", required=True)
    edit.add_argument("--work", required=True)
    edit.add_argument("--out", required=True)
    edit.add_argument("--slide-id", required=True)
    edit.add_argument("--old-title", required=True)
    edit.add_argument("--new-title", required=True)
    edit.add_argument("--backup-dir", required=True, help="New directory within work; preserves all pre-edit artifacts")
    edit.set_defaults(handler=command_edit_delivery)

    finalize = subparsers.add_parser("finalize", help="Write result.json only from actual QA/render/review state")
    finalize.add_argument("--plan", required=True)
    finalize.add_argument("--work", required=True)
    finalize.add_argument("--out", required=True)
    finalize.add_argument("--visual-review", required=True)
    finalize.set_defaults(handler=command_finalize)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        args = _parser().parse_args(argv)
        code, payload = args.handler(args)
        print(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False))
        return int(code)
    except Exception as exc:
        # No traceback/formal result is fabricated on an error. Every CLI error
        # is machine-readable UTF-8 JSON on stdout and returns non-zero.
        payload = {
            "status": "error",
            "error_type": type(exc).__name__,
            "message": str(exc),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
