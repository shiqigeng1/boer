#!/usr/bin/env python3
"""Deterministic checks and exports for evidence-led academic presentation plans.

Plan checks, deck checks and exports use only Python's standard library. Structural checks never certify the
scientific correctness of a claim; the Agent must compare claims with real sources.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import os
import platform
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

SCHEMA = "evidence-led-talk-plan/v1"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
TEXT_SUFFIXES = {".md", ".txt", ".csv", ".tsv", ".json", ".xml", ".html", ".htm", ".tex"}
CORE_KINDS = {"question", "method", "primary_result", "limitation"}
QA_REQUIRED = {"method", "data", "limitation"}
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def norm(value: object) -> str:
    return " ".join(str(value).split()).strip()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return value


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def finding(severity: str, code: str, path: str, message: str) -> dict:
    return {"severity": severity, "code": code, "path": path, "message": message}


def validate_plan(plan_path: Path) -> tuple[dict, dict]:
    plan_path = plan_path.resolve()
    plan = read_json(plan_path)
    findings = []
    if plan.get("schema_version") != SCHEMA:
        findings.append(finding("error", "SCHEMA_VERSION", "schema_version", f"Expected {SCHEMA}."))
    if not norm(plan.get("case_id")):
        findings.append(finding("error", "CASE_ID", "case_id", "A non-empty case_id is required."))

    raw_evidence = plan.get("evidence")
    evidence_list = raw_evidence if isinstance(raw_evidence, list) else []
    if not evidence_list:
        findings.append(finding("error", "EVIDENCE_REQUIRED", "evidence", "At least one evidence record is required."))
    evidence = {}
    core_ids = set()
    text_checked = 0
    text_skipped = 0
    for index, item in enumerate(evidence_list):
        path = f"evidence[{index}]"
        if not isinstance(item, dict):
            findings.append(finding("error", "EVIDENCE_TYPE", path, "Evidence record must be an object."))
            continue
        eid = item.get("id")
        if not isinstance(eid, str) or not ID_RE.fullmatch(eid):
            findings.append(finding("error", "EVIDENCE_ID", path + ".id", "Use a unique 1-64 character safe ID."))
            continue
        if eid in evidence:
            findings.append(finding("error", "EVIDENCE_ID_DUPLICATE", path + ".id", eid))
            continue
        evidence[eid] = item
        for field in ("kind", "source_file", "locator", "source_excerpt", "claim"):
            if not norm(item.get(field)):
                findings.append(finding("error", "EVIDENCE_FIELD", f"{path}.{field}", "Must be non-empty."))
        if not isinstance(item.get("core"), bool):
            findings.append(finding("error", "CORE_FLAG", path + ".core", "Use true or false explicitly."))
        elif item["core"]:
            core_ids.add(eid)
            if not norm(item.get("qualifiers")):
                findings.append(finding("error", "CORE_QUALIFIERS", path + ".qualifiers", "State scope, conditions, or none explicitly."))
        tokens = item.get("page_tokens", [])
        if not isinstance(tokens, list) or any(not isinstance(token, str) or len(token.strip()) < 2 for token in tokens):
            findings.append(finding("error", "PAGE_TOKENS_TYPE", path + ".page_tokens", "Use a list of literal strings of at least 2 characters."))
        else:
            for token in tokens:
                if norm(token) not in norm(item.get("source_excerpt")) and norm(token) not in norm(item.get("qualifiers")):
                    findings.append(finding("error", "PAGE_TOKEN_SOURCE", path + ".page_tokens", f"Token must be copied from source_excerpt or qualifiers: {token}"))
            if item.get("core") and item.get("kind") in {"primary_result", "limitation"} and not tokens:
                findings.append(finding("error", "CORE_PAGE_TOKENS_REQUIRED", path + ".page_tokens", "Core results and limitations must declare the exact on-slide tokens (numbers, CI, n, scope) that every version has to display."))
        source_name = item.get("source_file")
        excerpt = norm(item.get("source_excerpt"))
        if source_name and excerpt:
            source_path = Path(str(source_name))
            if not source_path.is_absolute():
                source_path = plan_path.parent / source_path
            if not source_path.is_file():
                findings.append(finding("error", "SOURCE_MISSING", path + ".source_file", str(source_path)))
            elif source_path.suffix.lower() in TEXT_SUFFIXES:
                source_text = source_path.read_text(encoding="utf-8-sig", errors="replace")
                if excerpt not in norm(source_text):
                    findings.append(finding("error", "SOURCE_EXCERPT_MISMATCH", path + ".source_excerpt", "Not an exact whitespace-normalized excerpt of the text source."))
                else:
                    text_checked += 1
            else:
                text_skipped += 1

    core_kinds = {item.get("kind") for eid, item in evidence.items() if eid in core_ids}
    missing_core = sorted(CORE_KINDS - core_kinds)
    if missing_core:
        findings.append(finding("error", "CORE_KINDS_MISSING", "evidence", "Core evidence must include question, method, primary_result, and limitation; missing: " + ", ".join(missing_core)))

    versions_raw = plan.get("versions")
    versions = versions_raw if isinstance(versions_raw, list) else []
    if not versions:
        findings.append(finding("error", "VERSION_REQUIRED", "versions", "At least one audience/time version is required."))
    version_map = {}
    main_usage = {}
    backup_usage = {}

    def check_ids(ids: object, path: str, allow_empty: bool = True) -> list[str]:
        if not isinstance(ids, list) or (not allow_empty and not ids):
            findings.append(finding("error", "EVIDENCE_ID_LIST", path, "Must be a list" + ("." if allow_empty else " with at least one ID.")))
            return []
        result = []
        for pos, eid in enumerate(ids):
            if eid not in evidence:
                findings.append(finding("error", "EVIDENCE_ID_UNKNOWN", f"{path}[{pos}]", str(eid)))
            else:
                result.append(eid)
        return result

    def check_slide(slide: object, path: str, backup: bool) -> dict:
        if not isinstance(slide, dict):
            findings.append(finding("error", "SLIDE_TYPE", path, "Slide must be an object."))
            return {"id": path, "evidence_ids": []}
        sid = slide.get("id")
        if not isinstance(sid, str) or not ID_RE.fullmatch(sid):
            findings.append(finding("error", "SLIDE_ID", path + ".id", "Use a unique safe slide ID."))
            sid = path
        for field in ("title", "claim", "audience_purpose", "speaker_notes", "transition", "layout"):
            if not norm(slide.get(field)):
                findings.append(finding("error", "SLIDE_FIELD", f"{path}.{field}", "Must be non-empty."))
        seconds = slide.get("seconds")
        if not isinstance(seconds, int) or isinstance(seconds, bool):
            findings.append(finding("error", "SLIDE_SECONDS_TYPE", path + ".seconds", "Use an integer."))
        elif backup and seconds != 0:
            findings.append(finding("error", "BACKUP_SECONDS", path + ".seconds", "Backup slides use 0 seconds and are outside the timed deck."))
        elif not backup and seconds <= 0:
            findings.append(finding("error", "SLIDE_SECONDS", path + ".seconds", "Main-slide seconds must be positive."))
        elif not backup and seconds < 15:
            findings.append(finding("warning", "SLIDE_TOO_FAST", path + ".seconds", "Review whether fewer than 15 seconds is speakable."))
        elif not backup and seconds > 300:
            findings.append(finding("warning", "SLIDE_TOO_LONG", path + ".seconds", "Review whether more than 5 minutes fits the one-claim page."))
        ids = check_ids(slide.get("evidence_ids"), path + ".evidence_ids", allow_empty=(slide.get("kind") == "title"))
        text_items = slide.get("on_slide_text")
        if not isinstance(text_items, list) or not text_items or any(not norm(value) for value in text_items):
            findings.append(finding("error", "ON_SLIDE_TEXT", path + ".on_slide_text", "Provide every exact text string expected on the slide."))
        elif norm(slide.get("claim")) not in {norm(value) for value in text_items}:
            findings.append(finding("error", "CLAIM_NOT_ON_SLIDE", path + ".on_slide_text", "The exact claim must occur in on_slide_text and in the deck."))
        if norm(slide.get("speaker_notes")) in {norm(slide.get("claim")), norm(slide.get("title"))}:
            findings.append(finding("error", "NOTES_DUPLICATE_PAGE", path + ".speaker_notes", "Notes must add explanation, transition, or caveat rather than repeat the claim."))
        visual = slide.get("visual")
        if not isinstance(visual, dict) or not norm(visual.get("kind")):
            findings.append(finding("error", "VISUAL_REQUIRED", path + ".visual", "Use an explicit visual object; kind may be none."))
        else:
            visual_ids = check_ids(visual.get("evidence_ids", []), path + ".visual.evidence_ids")
            if not set(visual_ids).issubset(ids):
                findings.append(finding("error", "VISUAL_EVIDENCE_ORPHAN", path + ".visual.evidence_ids", "Visual evidence must also be bound to the slide."))
            if visual.get("kind") == "source_figure":
                asset = visual.get("asset_path")
                if not norm(asset):
                    findings.append(finding("error", "FIGURE_ASSET_MISSING", path + ".visual.asset_path", "A source figure needs an actual extracted asset path."))
                else:
                    asset_path = Path(str(asset))
                    if not asset_path.is_absolute():
                        asset_path = plan_path.parent / asset_path
                    if not asset_path.is_file():
                        findings.append(finding("error", "FIGURE_ASSET_MISSING", path + ".visual.asset_path", str(asset_path)))
            if visual.get("kind") == "native_table" and not isinstance(visual.get("rows"), list):
                findings.append(finding("error", "TABLE_ROWS", path + ".visual.rows", "Native editable tables require row data."))
        return {"id": sid, "evidence_ids": ids, "seconds": seconds, "kind": slide.get("kind")}

    for vindex, version in enumerate(versions):
        vpath = f"versions[{vindex}]"
        if not isinstance(version, dict):
            findings.append(finding("error", "VERSION_TYPE", vpath, "Version must be an object."))
            continue
        vid = version.get("version_id")
        if not isinstance(vid, str) or not ID_RE.fullmatch(vid):
            findings.append(finding("error", "VERSION_ID", vpath + ".version_id", "Use a unique safe version ID."))
            continue
        if vid in version_map:
            findings.append(finding("error", "VERSION_ID_DUPLICATE", vpath + ".version_id", vid))
            continue
        version_map[vid] = version
        audience = version.get("audience")
        if not isinstance(audience, dict):
            findings.append(finding("error", "AUDIENCE_REQUIRED", vpath + ".audience", "Audience object is required."))
        else:
            for field in ("profile", "prior_knowledge", "decision"):
                if not norm(audience.get(field)):
                    findings.append(finding("error", "AUDIENCE_FIELD", f"{vpath}.audience.{field}", "Must be non-empty."))
            if not isinstance(audience.get("concerns"), list) or not audience.get("concerns"):
                findings.append(finding("error", "AUDIENCE_CONCERNS", vpath + ".audience.concerns", "List likely questions or decision concerns."))
        if not norm(version.get("time_basis")):
            findings.append(finding("error", "TIME_BASIS", vpath + ".time_basis", "State whether total time includes Q&A and buffer."))
        total = version.get("total_seconds")
        qa_seconds = version.get("qa_seconds")
        buffer_seconds = version.get("buffer_seconds")
        for field, value in (("total_seconds", total), ("qa_seconds", qa_seconds), ("buffer_seconds", buffer_seconds)):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0 or (field == "total_seconds" and value == 0):
                findings.append(finding("error", "TIME_FIELD", f"{vpath}.{field}", "Use non-negative integer seconds; total must be positive."))
        slides_raw = version.get("slides")
        slides = slides_raw if isinstance(slides_raw, list) else []
        if version.get("slide_count") != len(slides):
            findings.append(finding("error", "SLIDE_COUNT", vpath + ".slide_count", "Must equal the number of timed main slides."))
        backups_raw = version.get("backup_slides", [])
        backups = backups_raw if isinstance(backups_raw, list) else []
        checked_slides = [check_slide(slide, f"{vpath}.slides[{i}]", False) for i, slide in enumerate(slides)]
        checked_backups = [check_slide(slide, f"{vpath}.backup_slides[{i}]", True) for i, slide in enumerate(backups)]
        all_ids = [slide["id"] for slide in checked_slides + checked_backups]
        if len(all_ids) != len(set(all_ids)):
            findings.append(finding("error", "SLIDE_ID_DUPLICATE", vpath, "Slide IDs must be unique within a version."))
        if isinstance(total, int) and isinstance(qa_seconds, int) and isinstance(buffer_seconds, int) and all(isinstance(s["seconds"], int) for s in checked_slides):
            actual = sum(s["seconds"] for s in checked_slides) + qa_seconds + buffer_seconds
            if actual != total:
                findings.append(finding("error", "TIME_SUM", vpath, f"slide seconds + Q&A + buffer = {actual}, expected {total}."))
        main_usage[vid] = {eid for slide in checked_slides for eid in slide["evidence_ids"]}
        backup_usage[vid] = {eid for slide in checked_backups for eid in slide["evidence_ids"]}
        missing = sorted(core_ids - main_usage[vid])
        if missing:
            findings.append(finding("error", "CORE_NOT_ON_MAIN_SLIDES", vpath, "Every version must retain all core evidence on main slides: " + ", ".join(missing)))
        # Evidence IDs alone do not prove that the conditions survived compression.
        # Require the declared literal tokens on the main slides that cite each core record.
        for eid in sorted(core_ids):
            tokens = evidence[eid].get("page_tokens", [])
            if not tokens:
                continue
            cited_text = norm(" ".join(
                str(text)
                for raw in slides
                if isinstance(raw, dict) and eid in (raw.get("evidence_ids") or [])
                for text in (raw.get("on_slide_text") or [])
            ))
            missing_tokens = [token for token in tokens if norm(token) not in cited_text]
            if missing_tokens:
                findings.append(finding("error", "CORE_PAGE_TOKEN_MISSING", vpath, f"{eid}: main slides citing this core evidence must retain exact tokens: {missing_tokens}"))
        conclusion_slides = [s for s, raw in zip(checked_slides, slides) if s["kind"] == "conclusion"]
        if not conclusion_slides:
            findings.append(finding("error", "CONCLUSION_SLIDE", vpath, "At least one timed conclusion slide is required."))
        else:
            conclusion_ids = {eid for slide in conclusion_slides for eid in slide["evidence_ids"]}
            if not any(eid in conclusion_ids for eid in core_ids if evidence[eid].get("kind") == "limitation"):
                findings.append(finding("error", "CONCLUSION_LIMITATION", vpath, "Conclusion must carry a core limitation on the main slide."))
            if not any(eid in conclusion_ids for eid in core_ids if evidence[eid].get("kind") in {"primary_result", "conclusion"}):
                findings.append(finding("error", "CONCLUSION_EVIDENCE", vpath, "Conclusion must retain primary-result or source-conclusion evidence."))
        qa = version.get("qa")
        qa_list = qa if isinstance(qa, list) else []
        categories = set()
        for qindex, item in enumerate(qa_list):
            qpath = f"{vpath}.qa[{qindex}]"
            if not isinstance(item, dict):
                findings.append(finding("error", "QA_TYPE", qpath, "Q&A item must be an object."))
                continue
            categories.add(item.get("category"))
            if not norm(item.get("question")) or not isinstance(item.get("answer_points"), list) or not item.get("answer_points"):
                findings.append(finding("error", "QA_CONTENT", qpath, "Question and at least one answer point are required."))
            check_ids(item.get("evidence_ids"), qpath + ".evidence_ids", allow_empty=False)
            if item.get("category") in {"limitation", "interpretation", "generalization"} and not norm(item.get("boundary")):
                findings.append(finding("error", "QA_BOUNDARY", qpath + ".boundary", "State the answer's evidence boundary."))
            backup_ids = item.get("backup_slide_ids", [])
            if not isinstance(backup_ids, list) or not set(backup_ids).issubset({s["id"] for s in checked_backups}):
                findings.append(finding("error", "QA_BACKUP_LINK", qpath + ".backup_slide_ids", "References must name declared backup slides."))
        missing_qa = sorted(QA_REQUIRED - categories)
        if missing_qa:
            findings.append(finding("error", "QA_COVERAGE", vpath + ".qa", "Prepare method, data, and limitation questions; missing: " + ", ".join(missing_qa)))

    for vindex, version in enumerate(versions):
        if not isinstance(version, dict):
            continue
        vid = version.get("version_id")
        base = version.get("compression_of")
        changes = version.get("compression_changes", [])
        if not base:
            if changes:
                findings.append(finding("error", "COMPRESSION_BASE", f"versions[{vindex}].compression_changes", "Changes require compression_of."))
            continue
        if base not in version_map or base not in main_usage or vid not in main_usage:
            findings.append(finding("error", "COMPRESSION_BASE_UNKNOWN", f"versions[{vindex}].compression_of", str(base)))
            continue
        if not isinstance(version.get("total_seconds"), int) or not isinstance(version_map[base].get("total_seconds"), int) or version["total_seconds"] >= version_map[base]["total_seconds"]:
            findings.append(finding("error", "COMPRESSION_TIME", f"versions[{vindex}].total_seconds", "Compressed version must have a smaller total time than its base."))
        if not isinstance(changes, list):
            findings.append(finding("error", "COMPRESSION_CHANGES", f"versions[{vindex}].compression_changes", "Must be a list."))
            continue
        change_by_evidence = {}
        for cindex, change in enumerate(changes):
            cpath = f"versions[{vindex}].compression_changes[{cindex}]"
            if not isinstance(change, dict) or change.get("evidence_id") not in evidence:
                findings.append(finding("error", "COMPRESSION_CHANGE", cpath, "Each change needs a valid evidence_id."))
                continue
            eid = change["evidence_id"]
            action = change.get("action")
            change_by_evidence[eid] = action
            if action not in {"condense", "backup", "omit"}:
                findings.append(finding("error", "COMPRESSION_ACTION", cpath + ".action", "Use condense, backup, or omit."))
            if not norm(change.get("reason")):
                findings.append(finding("error", "COMPRESSION_REASON", cpath + ".reason", "Tie the choice to audience and time."))
            if eid in core_ids and action in {"backup", "omit"}:
                findings.append(finding("error", "CORE_REMOVED", cpath, "Core evidence cannot be omitted or moved only to backup."))
            if action == "backup" and eid not in backup_usage.get(vid, set()):
                findings.append(finding("error", "BACKUP_RETENTION_MISSING", cpath, "Backup action requires the evidence on a declared backup slide."))
            if action == "omit" and eid in main_usage[vid] | backup_usage.get(vid, set()):
                findings.append(finding("error", "OMIT_STILL_USED", cpath, "Omitted evidence remains on a slide."))
        removed_from_main = main_usage[base] - main_usage[vid]
        if not removed_from_main:
            findings.append(finding("error", "LONG_VERSION_NO_NEW_EVIDENCE", f"versions[{vindex}].compression_of", "The longer base version must add at least one evidence record on its main slides beyond the compressed version; extra time cannot be only repetition."))
        unrecorded = sorted(eid for eid in removed_from_main if eid not in change_by_evidence)
        if unrecorded:
            findings.append(finding("error", "COMPRESSION_UNRECORDED", f"versions[{vindex}].compression_changes", "Record disposition for: " + ", ".join(unrecorded)))

    findings.append(finding("info", "SCIENCE_CHECK_SCOPE", "evidence", f"Exact excerpt checks passed for {text_checked} text records; {text_skipped} non-text records require manual PDF/figure verification. Structural checks never certify science."))
    errors = sum(item["severity"] == "error" for item in findings)
    warnings = sum(item["severity"] == "warning" for item in findings)
    status = "failed" if errors else ("passed_with_warnings" if warnings else "passed")
    report = {
        "schema_version": "evidence-led-talk-validation/v1",
        "checked_at_utc": utc_now(),
        "plan_path": str(plan_path),
        "case_id": plan.get("case_id"),
        "status": status,
        "summary": {"errors": errors, "warnings": warnings, "versions": len(version_map), "evidence_records": len(evidence), "core_evidence_records": len(core_ids), "text_excerpts_checked": text_checked, "non_text_excerpts_requiring_manual_check": text_skipped},
        "scientific_content_certified": False,
        "findings": findings,
    }
    return report, plan


def command_check_plan(args: argparse.Namespace) -> int:
    report, _ = validate_plan(args.plan)
    if args.report:
        write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["summary"]["errors"]:
        return 1
    if args.strict and report["summary"]["warnings"]:
        return 2
    return 0


def ordered_slide_paths(archive: zipfile.ZipFile) -> list[str]:
    presentation = ET.fromstring(archive.read("ppt/presentation.xml"))
    rels = ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
    targets = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels.findall(f"{{{PKG_REL_NS}}}Relationship") if rel.attrib.get("Type", "").endswith("/slide")}
    paths = []
    for node in presentation.findall(f".//{{{P_NS}}}sldId"):
        rid = node.attrib.get(f"{{{R_NS}}}id")
        if rid in targets:
            paths.append(posixpath.normpath(posixpath.join("ppt", targets[rid])))
    return paths


def xml_text(payload: bytes) -> str:
    root = ET.fromstring(payload)
    paragraphs = []
    for paragraph in root.iter(f"{{{A_NS}}}p"):
        # PowerPoint may split one sentence into several runs. Join runs within
        # a paragraph verbatim; add whitespace only between actual paragraphs.
        text = "".join(node.text or "" for node in paragraph.iter(f"{{{A_NS}}}t"))
        # OOXML escapes carriage returns inside a run as _x000D_; they are
        # whitespace in the notes field, not part of a time value or claim.
        text = text.replace("_x000D_", " ").replace("_x000A_", " ").replace("_x0009_", " ")
        if text:
            paragraphs.append(text)
    return norm(" ".join(paragraphs))


def notes_path_for_slide(archive: zipfile.ZipFile, slide_path: str) -> str | None:
    directory, filename = posixpath.split(slide_path)
    rel_path = posixpath.join(directory, "_rels", filename + ".rels")
    if rel_path not in archive.namelist():
        return None
    rels = ET.fromstring(archive.read(rel_path))
    for rel in rels.findall(f"{{{PKG_REL_NS}}}Relationship"):
        if rel.attrib.get("Type", "").endswith("/notesSlide"):
            return posixpath.normpath(posixpath.join(directory, rel.attrib["Target"]))
    return None


def command_check_deck(args: argparse.Namespace) -> int:
    plan_report, plan = validate_plan(args.plan)
    findings = [item for item in plan_report["findings"] if item["severity"] == "error"]
    version = next((v for v in plan.get("versions", []) if v.get("version_id") == args.version), None)
    if version is None:
        findings.append(finding("error", "VERSION_NOT_FOUND", "version", args.version))
        slides = []
    else:
        slides = list(version.get("slides", [])) + list(version.get("backup_slides", []))
    deck = args.deck.resolve()
    details = []
    fonts = set()
    masters = 0
    if not deck.is_file():
        findings.append(finding("error", "DECK_MISSING", "deck", str(deck)))
    else:
        try:
            with zipfile.ZipFile(deck) as archive:
                slide_paths = ordered_slide_paths(archive)
                masters = len([name for name in archive.namelist() if re.fullmatch(r"ppt/slideMasters/slideMaster\d+\.xml", name)])
                if not masters:
                    findings.append(finding("error", "MASTER_MISSING", "ppt/slideMasters", "No actual slide master found."))
                if len(slide_paths) != len(slides):
                    findings.append(finding("error", "DECK_SLIDE_COUNT", "ppt/presentation.xml", f"Deck has {len(slide_paths)} slides; plan requires {len(slides)} including backups."))
                for index, slide in enumerate(slides):
                    label = slide.get("id", str(index + 1))
                    if index >= len(slide_paths):
                        break
                    slide_path = slide_paths[index]
                    actual_text = xml_text(archive.read(slide_path))
                    root = ET.fromstring(archive.read(slide_path))
                    for element in root.iter():
                        if element.tag in {f"{{{A_NS}}}latin", f"{{{A_NS}}}ea", f"{{{A_NS}}}cs"} and element.attrib.get("typeface"):
                            fonts.add(element.attrib["typeface"])
                    expected_text = [slide.get("title", ""), slide.get("claim", "")] + list(slide.get("on_slide_text", []))
                    missing_text = sorted({norm(text) for text in expected_text if norm(text) and norm(text) not in actual_text})
                    if missing_text:
                        findings.append(finding("error", "DECK_TEXT_MISMATCH", f"slides[{index}]", f"{label}: missing exact editable text: {missing_text}"))
                    notes_path = notes_path_for_slide(archive, slide_path)
                    notes_text = ""
                    if not notes_path or notes_path not in archive.namelist():
                        findings.append(finding("error", "NOTES_MISSING", f"slides[{index}]", f"{label}: notes slide is absent."))
                    else:
                        notes_text = xml_text(archive.read(notes_path))
                        if norm(slide.get("speaker_notes")) not in notes_text:
                            findings.append(finding("error", "NOTES_CONTENT_MISMATCH", f"slides[{index}]", f"{label}: planned speaker notes not found."))
                        if norm(slide.get("transition")) not in notes_text:
                            findings.append(finding("error", "NOTES_TRANSITION_MISSING", f"slides[{index}]", f"{label}: planned transition not found."))
                        for eid in slide.get("evidence_ids", []):
                            if eid not in notes_text:
                                findings.append(finding("error", "NOTES_SOURCE_MISSING", f"slides[{index}]", f"{label}: evidence ID {eid} absent from notes."))
                        expected_time = "backup" if slide.get("seconds") == 0 else f"{slide.get('seconds')} s"
                        # Parse the labelled field instead of searching the whole notes
                        # string: "30 s" is a substring of the incorrect "130 s".
                        time_values = re.findall(r"\[Time\]\s*(.*?)(?=\s*\[(?:Claim|Talk|Transition|Sources)\]|$)", notes_text)
                        if not time_values:
                            findings.append(finding("error", "NOTES_TIME_MISSING", f"slides[{index}]", f"{label}: expected [Time] field with exact value {expected_time}."))
                        elif len(time_values) != 1:
                            findings.append(finding("error", "NOTES_TIME_AMBIGUOUS", f"slides[{index}]", f"{label}: expected exactly one [Time] field, found {len(time_values)}."))
                        elif norm(time_values[0]) != expected_time:
                            findings.append(finding("error", "NOTES_TIME_MISMATCH", f"slides[{index}]", f"{label}: [Time] is {norm(time_values[0])!r}; planned value is {expected_time!r}."))
                    details.append({"slide_id": label, "slide_path": slide_path, "notes_path": notes_path, "editable_text_matched": not missing_text, "seconds": slide.get("seconds"), "evidence_ids": slide.get("evidence_ids", [])})
        except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
            findings.append(finding("error", "PPTX_INVALID", "deck", str(exc)))
    status = "failed" if findings else "passed"
    report = {
        "schema_version": "evidence-led-talk-deck-check/v1",
        "checked_at_utc": utc_now(),
        "case_id": plan.get("case_id"),
        "version_id": args.version,
        "deck_path": str(deck),
        "deck_sha256": sha256(deck) if deck.is_file() else None,
        "status": status,
        "summary": {"errors": len(findings), "planned_slides_including_backups": len(slides), "checked_slides": len(details), "slide_masters": masters},
        "editable_text_and_notes_verified": not findings,
        "scientific_content_certified": False,
        "fonts_declared": sorted(fonts),
        "slides": details,
        "findings": findings,
    }
    if args.report:
        write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not findings else 1


def export_plan(plan_path: Path, outdir: Path) -> dict:
    report, plan = validate_plan(plan_path)
    if report["summary"]["errors"]:
        write_json(outdir / "validation_report.json", report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        raise ValueError("Plan validation failed; exports were not created.")
    outdir.mkdir(parents=True, exist_ok=True)
    evidence = {item["id"]: item for item in plan["evidence"]}
    files = []
    for version in plan["versions"]:
        vid = version["version_id"]
        def map_slide(slide: dict, number: int, backup: bool) -> dict:
            return {
                "page": f"B{number}" if backup else number,
                "slide_id": slide["id"],
                "kind": slide.get("kind"),
                "title": slide["title"],
                "claim": slide["claim"],
                "seconds": slide["seconds"],
                "audience_purpose": slide["audience_purpose"],
                "on_slide_text": slide["on_slide_text"],
                "visual": slide["visual"],
                "sources": [evidence[eid] for eid in slide.get("evidence_ids", [])],
                "speaker_notes": slide["speaker_notes"],
                "transition": slide["transition"],
                "layout": slide["layout"],
            }
        mapping = {
            "schema_version": "evidence-led-talk-map/v1",
            "case_id": plan["case_id"],
            "version_id": vid,
            "audience": version["audience"],
            "time_basis": version["time_basis"],
            "timing_equation": {"slide_seconds": sum(s["seconds"] for s in version["slides"]), "qa_seconds": version["qa_seconds"], "buffer_seconds": version["buffer_seconds"], "total_seconds": version["total_seconds"]},
            "core_evidence_ids": [eid for eid, item in evidence.items() if item.get("core")],
            "slides": [map_slide(slide, i + 1, False) for i, slide in enumerate(version["slides"])],
            "backup_slides": [map_slide(slide, i + 1, True) for i, slide in enumerate(version.get("backup_slides", []))],
            "compression_of": version.get("compression_of"),
            "compression_changes": version.get("compression_changes", []),
        }
        map_path = outdir / f"{vid}.evidence_map.json"
        write_json(map_path, mapping)
        files.append(map_path.name)
        lines = [
            f"# {vid}: {version['audience']['profile']}", "",
            f"- Case: `{plan['case_id']}`",
            f"- Time basis: {version['time_basis']}",
            f"- Timing: {mapping['timing_equation']['slide_seconds']} s slides + {version['qa_seconds']} s Q&A + {version['buffer_seconds']} s buffer = {version['total_seconds']} s.", "",
            "## Timed slides", "",
            "| Page | Seconds | Claim | Evidence |", "|---:|---:|---|---|",
        ]
        for slide in version["slides"]:
            lines.append(f"| {slide['id']} | {slide['seconds']} | {slide['claim']} | {', '.join(slide.get('evidence_ids', [])) or 'none'} |")
        lines += ["", "## Compression decisions", ""]
        if version.get("compression_of"):
            lines.append(f"Base: `{version['compression_of']}`.")
            for change in version.get("compression_changes", []):
                lines.append(f"- `{change['evidence_id']}` — **{change['action']}**: {change['reason']}")
        else:
            lines.append("Base version; no compression applied.")
        lines += ["", "## Prepared questions", ""]
        for item in version.get("qa", []):
            lines += [f"### {item['category']}: {item['question']}", ""]
            lines.extend(f"- {point}" for point in item["answer_points"])
            lines.append(f"- Evidence: {', '.join(item['evidence_ids'])}")
            if item.get("backup_slide_ids"):
                lines.append(f"- Backup: {', '.join(item['backup_slide_ids'])}")
            if item.get("boundary"):
                lines.append(f"- Boundary: {item['boundary']}")
            lines.append("")
        qa_path = outdir / f"{vid}.qa.md"
        qa_path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
        files.append(qa_path.name)
    write_json(outdir / "plan_validation.json", report)
    files.append("plan_validation.json")
    manifest = {"schema_version": "evidence-led-talk-export/v1", "case_id": plan["case_id"], "created_at_utc": utc_now(), "files": files, "scientific_content_certified": False}
    write_json(outdir / "manifest.json", manifest)
    return manifest


def command_export(args: argparse.Namespace) -> int:
    manifest = export_plan(args.plan, args.outdir)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


def render_record(outdir: Path, deck: Path, status: str, **extra: object) -> dict:
    record = {"schema_version": "evidence-led-talk-render/v1", "created_at_utc": utc_now(), "deck_path": str(deck), "deck_sha256": sha256(deck) if deck.is_file() else None, "status": status, **extra}
    write_json(outdir / "render_record.json", record)
    return record


def render_with_powerpoint(deck: Path, directory: Path, dpi: int) -> dict:
    """Export using the installed presentation application's native converter."""
    if platform.system() != "Windows":
        raise OSError("The PowerPoint COM backend requires Windows.")
    try:
        import pythoncom
        import pywintypes
        from win32com.client import DispatchEx
    except ImportError as exc:
        raise OSError("The Windows backend requires pywin32 in this Python environment.") from exc

    application = None
    presentation = None
    pythoncom.CoInitialize()
    try:
        application = DispatchEx("PowerPoint.Application")
        # Open this deck read-only, without a presentation window.
        presentation = application.Presentations.Open(str(deck), -1, 0, 0)
        count = int(presentation.Slides.Count)
        pdf = directory / (deck.stem + ".pdf")
        presentation.SaveAs(str(pdf), 32)  # ppSaveAsPDF
        images = directory / "png"
        images.mkdir()
        size = presentation.PageSetup
        width = max(1, round(float(size.SlideWidth) * dpi / 72))
        height = max(1, round(float(size.SlideHeight) * dpi / 72))
        for index in range(1, count + 1):
            presentation.Slides.Item(index).Export(str(images / f"slide-{index:03}.png"), "PNG", width, height)
        return {"application_name": str(application.Name), "version": str(application.Version), "slide_count": count}
    except pywintypes.com_error as exc:
        raise OSError(f"The presentation application could not export the deck: {exc}") from exc
    finally:
        try:
            if presentation is not None:
                presentation.Close()
        finally:
            # Some COM servers reuse a running application. Release our references
            # without quitting the user's application or closing other documents.
            presentation = None
            application = None
            pythoncom.CoUninitialize()


def command_render(args: argparse.Namespace) -> int:
    deck = args.deck.resolve()
    outdir = args.outdir.resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    if not deck.is_file():
        print(json.dumps(render_record(outdir, deck, "failed", errors=["Deck not found."]), ensure_ascii=False, indent=2))
        return 1
    backend = args.backend
    soffice = shutil.which(os.environ.get("SOFFICE", "soffice")) or shutil.which("libreoffice")
    if backend == "auto":
        backend = "soffice" if soffice else ("powerpoint" if platform.system() == "Windows" else "soffice")
    errors = []
    command = []
    office = {}
    pdf = None
    pngs = []
    # Only count artifacts produced by this invocation, including on a retry.
    with tempfile.TemporaryDirectory(prefix=".office-render-", dir=outdir) as stage_name:
        stage = Path(stage_name)
        stage_pdf = stage / f"{deck.stem}.pdf"
        try:
            if args.dpi <= 0:
                raise ValueError("DPI must be positive.")
            if backend == "powerpoint":
                command = ["PowerPoint.Application", "Presentations.Open", "SaveAs(PDF)", "Slide.Export(PNG)"]
                office = render_with_powerpoint(deck, stage, args.dpi)
            elif backend == "soffice":
                if not soffice:
                    raise FileNotFoundError("LibreOffice/soffice not found. Set SOFFICE to its executable.")
                profile = (stage / "office-profile").as_uri()
                command = [soffice, f"-env:UserInstallation={profile}", "--headless", "--convert-to", "pdf", "--outdir", str(stage), str(deck)]
                subprocess.run(command, capture_output=True, text=True, check=True)
                if stage_pdf.is_file():
                    pdftoppm = shutil.which("pdftoppm")
                    if not pdftoppm:
                        raise FileNotFoundError("pdftoppm is required for PNG previews.")
                    subprocess.run([pdftoppm, "-png", "-r", str(args.dpi), str(stage_pdf), str(stage / "slide")], capture_output=True, text=True, check=True)
        except subprocess.CalledProcessError as exc:
            errors.append(f"{exc.cmd[0]} returned {exc.returncode}: {exc.stderr}")
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
        if stage_pdf.is_file() and stage_pdf.stat().st_size:
            pdf = stage_pdf.replace(outdir / stage_pdf.name)
        else:
            errors.append("Rendered PDF is missing or empty.")
        if backend == "powerpoint":
            images = sorted((stage / "png").glob("slide-*.png"))
        else:
            images = sorted(stage.glob("slide-*.png"))
        for image in images:
            if not image.stat().st_size:
                errors.append(f"Empty PNG preview: {image.name}")
                continue
            dest = outdir / image.relative_to(stage)
            dest.parent.mkdir(exist_ok=True)
            pngs.append(image.replace(dest))
    if not pngs:
        errors.append("Rendered PNG previews are missing.")
    expected = args.expected_slides if args.expected_slides is not None else office.get("slide_count")
    if expected is not None and len(pngs) != expected:
        errors.append(f"Rendered {len(pngs)} PNG pages; expected {expected}.")
    status = "failed" if errors else "passed"
    record = render_record(outdir, deck, status, backend=backend, command=command, office=office, pdf_path=str(pdf) if pdf else None, pdf_sha256=sha256(pdf) if pdf else None, png_files=[{"path": str(path), "sha256": sha256(path)} for path in pngs], png_count=len(pngs), expected_slides=args.expected_slides, errors=errors, actual_office_render=not errors, note="PDF/PNG must still be visually inspected for clipping, font substitution, contrast, and source fidelity.")
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


def command_check_rehearsal(args: argparse.Namespace) -> int:
    """Compare measured read-aloud seconds with the page-level time budget."""
    plan_report, plan = validate_plan(args.plan)
    findings = [item for item in plan_report["findings"] if item["severity"] == "error"]
    version = next((v for v in plan.get("versions", []) if v.get("version_id") == args.version), None)
    if version is None:
        findings.append(finding("error", "VERSION_NOT_FOUND", "version", args.version))
        planned_slides = []
    else:
        planned_slides = version.get("slides", [])
    timings = read_json(args.timings)
    if timings.get("version_id") != args.version:
        findings.append(finding("error", "REHEARSAL_VERSION", "timings.version_id", "Timing record must name the checked version."))
    entries = timings.get("slides")
    if not isinstance(entries, list):
        findings.append(finding("error", "REHEARSAL_SLIDES", "timings.slides", "Provide a list of measured main-slide records."))
        entries = []
    by_id = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not norm(entry.get("slide_id")):
            findings.append(finding("error", "REHEARSAL_ENTRY", f"timings.slides[{index}]", "Each record needs a slide_id."))
            continue
        sid = entry["slide_id"]
        if sid in by_id:
            findings.append(finding("error", "REHEARSAL_DUPLICATE", f"timings.slides[{index}]", sid))
        by_id[sid] = entry
    rows = []
    measured_total = 0.0
    planned_total = 0
    for slide in planned_slides:
        sid = slide.get("id")
        planned = slide.get("seconds")
        if isinstance(planned, int) and not isinstance(planned, bool):
            planned_total += planned
        entry = by_id.get(sid)
        if entry is None:
            findings.append(finding("error", "REHEARSAL_MISSING_SLIDE", "timings.slides", f"No measurement for {sid}."))
            continue
        measured = entry.get("measured_seconds")
        if isinstance(measured, bool) or not isinstance(measured, (int, float)) or not math.isfinite(measured) or measured <= 0:
            findings.append(finding("error", "REHEARSAL_SECONDS", f"timings.slides[{sid}]", "measured_seconds must be a positive finite number."))
            continue
        measured_total += float(measured)
        overrun = float(measured) - float(planned)
        if overrun > 0:
            findings.append(finding("error", "REHEARSAL_SLIDE_OVERRUN", f"timings.slides[{sid}]", f"Measured {measured:.2f}s exceeds planned {planned}s by {overrun:.2f}s."))
        rows.append({"slide_id": sid, "planned_seconds": planned, "measured_seconds": float(measured), "overrun_seconds": round(overrun, 3)})
    planned_ids = {slide.get("id") for slide in planned_slides}
    for sid in sorted(set(by_id) - planned_ids):
        findings.append(finding("error", "REHEARSAL_EXTRA_SLIDE", "timings.slides", f"Measurement is not a main slide: {sid}."))
    if isinstance(timings.get("total_measured_seconds"), (int, float)) and not isinstance(timings.get("total_measured_seconds"), bool):
        declared = float(timings["total_measured_seconds"])
        if abs(declared - measured_total) > 0.01:
            findings.append(finding("error", "REHEARSAL_TOTAL_MISMATCH", "timings.total_measured_seconds", f"Declared {declared:.2f}s but page measurements sum to {measured_total:.2f}s."))
    qa = version.get("qa_seconds", 0) if version else 0
    buffer = version.get("buffer_seconds", 0) if version else 0
    budget = planned_total + qa + buffer
    if measured_total > budget:
        findings.append(finding("error", "REHEARSAL_TOTAL_OVERRUN", "timings", f"Measured {measured_total:.2f}s exceeds total budget {budget}s."))
    status = "failed" if findings else "passed"
    report = {"schema_version": "evidence-led-talk-rehearsal-check/v1", "checked_at_utc": utc_now(), "case_id": plan.get("case_id"), "version_id": args.version, "method": timings.get("method"), "status": status, "summary": {"errors": len(findings), "planned_talk_seconds": planned_total, "measured_talk_seconds": round(measured_total, 3), "total_budget_seconds": budget, "within_budget": not findings}, "scientific_content_certified": False, "slides": rows, "findings": findings}
    if args.report:
        write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not findings else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    check = subparsers.add_parser("check-plan", help="Validate timing, evidence, compression, and Q&A structure.")
    check.add_argument("--plan", type=Path, required=True)
    check.add_argument("--report", type=Path)
    check.add_argument("--strict", action="store_true")
    check.set_defaults(func=command_check_plan)
    export = subparsers.add_parser("export", help="Export page-level evidence maps, timing, and Q&A notes.")
    export.add_argument("--plan", type=Path, required=True)
    export.add_argument("--outdir", type=Path, required=True)
    export.set_defaults(func=command_export)
    deck = subparsers.add_parser("check-deck", help="Check PPTX slide order, editable text, notes, sources, and time markers.")
    deck.add_argument("--plan", type=Path, required=True)
    deck.add_argument("--version", required=True)
    deck.add_argument("--deck", type=Path, required=True)
    deck.add_argument("--report", type=Path)
    deck.set_defaults(func=command_check_deck)
    rehearsal = subparsers.add_parser("check-rehearsal", help="Check measured read-aloud timings against the planned seconds.")
    rehearsal.add_argument("--plan", type=Path, required=True)
    rehearsal.add_argument("--version", required=True)
    rehearsal.add_argument("--timings", type=Path, required=True)
    rehearsal.add_argument("--report", type=Path)
    rehearsal.set_defaults(func=command_check_rehearsal)
    render = subparsers.add_parser("render", help="Render a real PPTX to PDF and PNG with LibreOffice or PowerPoint.")
    render.add_argument("--deck", type=Path, required=True)
    render.add_argument("--outdir", type=Path, required=True)
    render.add_argument("--backend", choices=("auto", "soffice", "powerpoint"), default="auto")
    render.add_argument("--expected-slides", type=int)
    render.add_argument("--dpi", type=int, default=120)
    render.set_defaults(func=command_render)
    args = parser.parse_args()
    try:
        return args.func(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
