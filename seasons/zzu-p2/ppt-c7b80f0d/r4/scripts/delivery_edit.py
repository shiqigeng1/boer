#!/usr/bin/env python3
"""Narrow, auditable editing of a delivered non-cover claim title.

The command deliberately does not prove the scientific meaning of a new title.
It requires a coherent build, exact text selection, one formatted paragraph/run,
fresh backups, synchronized notes/plan/map files and native PPTX readback.  An
actual presentation-application render and current visual review remain required.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
from typing import Any, Callable, Mapping

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(name + " must be a non-empty string")
    value.encode("utf-8")
    if "\n" in value or "\r" in value or any(ord(char) < 32 for char in value):
        raise ValueError(name + " must be one XML-safe paragraph; use a plan rebuild for mixed layout")
    return value


def _title_shape(slide: Any, old: str):
    candidates = []
    if slide.shapes.title is not None and slide.shapes.title.has_text_frame and slide.shapes.title.text == old:
        candidates.append(slide.shapes.title)
    if not candidates:
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text == old:
                candidates.append(shape)
    if len(candidates) != 1:
        raise ValueError("Exact title selection matched {} text shapes; refusing to guess".format(len(candidates)))
    shape = candidates[0]
    paragraphs = shape.text_frame.paragraphs
    if len(paragraphs) != 1 or len(paragraphs[0].runs) != 1:
        raise ValueError("Title editing preserves a single formatted paragraph/run; mixed formatting needs a plan rebuild")
    run = paragraphs[0].runs[0]
    return shape, run, run._r.rPr.xml if run._r.rPr is not None else None


def _visible_snapshot(presentation: Any) -> list:
    result = []
    for slide in presentation.slides:
        text = [(shape.shape_id, shape.text) for shape in slide.shapes if shape.has_text_frame]
        tables = [
            (shape.shape_id, [[cell.text for cell in row.cells] for row in shape.table.rows])
            for shape in slide.shapes if shape.has_table
        ]
        pictures = []
        for shape in slide.shapes:
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                pictures.append((shape.shape_id, hashlib.sha256(shape.image.blob).hexdigest()))
        result.append({"text": text, "tables": tables, "pictures": pictures})
    return result


def _json_bytes(value: Mapping[str, Any]) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _native_match(before: list, after: list, target_index: int, shape_id: int, new_title: str) -> dict:
    if len(before) != len(after):
        return {"ok": False, "reason": "slide count changed"}
    for index, (left, right) in enumerate(zip(before, after)):
        if left["tables"] != right["tables"] or left["pictures"] != right["pictures"]:
            return {"ok": False, "reason": "native table or picture payload changed on slide {}".format(index + 1)}
        expected = left["text"]
        actual = right["text"]
        if index == target_index:
            expected = [(item_id, new_title if item_id == shape_id else text) for item_id, text in expected]
        if expected != actual:
            differences = [(item_id, repr(before_text), repr(after_text)) for (item_id, before_text), (_, after_text) in zip(expected, actual) if before_text != after_text]
            return {"ok": False, "reason": "unexpected visible text change on slide {}: lengths {}/{}; differences {}".format(index + 1, len(expected), len(actual), differences[:3])}
    return {"ok": True}


def edit_delivery_title(
    *,
    plan_path: Path, snapshot_path: Path, map_path: Path, notes_path: Path, deck_path: Path,
    backup_dir: Path, plan: dict, snapshot: dict, evidence_map: dict, notes_text: str,
    slide_id: str, old_title: str, new_title: str, utc_now: Callable[[], str],
) -> dict:
    """Synchronize a delivered title edit, refusing incoherent or ambiguous inputs."""
    old_title = _text(old_title, "old_title")
    new_title = _text(new_title, "new_title")
    if old_title == new_title:
        raise ValueError("new_title must differ from old_title")
    if plan != snapshot:
        raise ValueError("The supplied plan and current deck_plan_snapshot.json must agree before delivery editing")
    slides = plan.get("slides")
    if not isinstance(slides, list) or len([item for item in slides if isinstance(item, dict) and item.get("slide_id") == slide_id]) != 1:
        raise ValueError("slide_id must resolve to exactly one planned slide")
    index = next(i for i, item in enumerate(slides) if item.get("slide_id") == slide_id)
    spec = copy.deepcopy(slides[index])
    if str(spec.get("claim", "")).strip() != old_title:
        raise ValueError("The target must be a non-cover claim matching old_title exactly")
    records = evidence_map.get("slides")
    if not isinstance(records, list) or len(records) != len(slides) or [r.get("slide_id") for r in records] != [s.get("slide_id") for s in slides]:
        raise ValueError("This narrow editor requires the current one-to-one plan/evidence-map order; use a plan rebuild for other edits")
    if records[index].get("title") != old_title or records[index].get("claim") != old_title:
        raise ValueError("Evidence-map title/claim does not match the coherent old build")

    import deck_builder
    original = Presentation(str(deck_path))
    if len(original.slides) != len(records):
        raise ValueError("Current PPTX and evidence-map slide counts differ")
    previous_notes = []
    notes_records = []
    for position, (record, spec, slide) in enumerate(zip(records, slides, original.slides), start=1):
        current_notes = slide.notes_slide.notes_text_frame.text
        expected = deck_builder.result_notes(spec) if spec else current_notes
        if current_notes != expected:
            raise ValueError("Existing native notes are not the current generated notes on slide {}; rebuild before editing".format(position))
        notes_records.append({"position": position, "slide_id": record.get("slide_id", ""), "title": record.get("title", ""), "notes": expected})
        previous_notes.append(expected)
    if deck_builder.speaker_notes_markdown(plan.get("case_id", ""), notes_records) != notes_text:
        raise ValueError("speaker_notes.md is not the current generated notes; refusing to create a partial export")

    shape, run, run_style = _title_shape(original.slides[index], old_title)
    before_snapshot = _visible_snapshot(original)
    old_hashes = {path: _hash(path) for path in (plan_path, snapshot_path, map_path, notes_path, deck_path)}
    if backup_dir.exists():
        raise ValueError("backup_dir must be new; preserve each delivery edit independently")

    updated_plan = copy.deepcopy(plan)
    updated_plan["slides"][index]["claim"] = new_title
    metadata = updated_plan.setdefault("result_metadata", {})
    if not isinstance(metadata, dict) or not isinstance(metadata.get("change_records", []), list):
        raise ValueError("result_metadata and its change_records must be objects/lists already present in the plan")
    metadata.setdefault("change_records", []).append({
        "type": "actual_delivery_title_edit", "slide_id": slide_id,
        "old_title": old_title, "new_title": new_title, "recorded_at_utc": utc_now(),
        "scope": "One exact native title; no quantitative/source-field changes.",
        "automatic_semantic_validation": False,
    })
    updated_map = copy.deepcopy(evidence_map)
    updated_map["slides"][index]["title"] = new_title
    updated_map["slides"][index]["claim"] = new_title
    run.text = new_title
    new_notes = []
    for position, (record, spec, slide) in enumerate(zip(updated_map["slides"], updated_plan["slides"], original.slides), start=1):
        text = deck_builder.result_notes(spec)
        if slide.notes_slide.notes_text_frame.text != text:
            slide.notes_slide.notes_text_frame.text = text
        new_notes.append({"position": position, "slide_id": record.get("slide_id", ""), "title": record.get("title", ""), "notes": text})
    updated_markdown = deck_builder.speaker_notes_markdown(updated_plan["case_id"], new_notes)

    backup_dir.mkdir(parents=True, exist_ok=False)
    staged = backup_dir / "staged"
    staged.mkdir()
    targets = [plan_path, snapshot_path, map_path, notes_path, deck_path]
    backups = {}
    for target in targets:
        backup = backup_dir / (target.stem + ".before" + target.suffix)
        shutil.copy2(target, backup)
        if _hash(backup) != old_hashes[target]:
            raise RuntimeError("Backup hash differs for {}".format(target.name))
        backups[target] = backup
    temporary = {
        plan_path: staged / plan_path.name,
        snapshot_path: staged / snapshot_path.name,
        map_path: staged / map_path.name,
        notes_path: staged / notes_path.name,
        deck_path: staged / deck_path.name,
    }
    temporary[plan_path].write_bytes(_json_bytes(updated_plan))
    temporary[snapshot_path].write_bytes(_json_bytes(updated_plan))
    temporary[map_path].write_bytes(_json_bytes(updated_map))
    temporary[notes_path].write_bytes(updated_markdown.encode("utf-8"))
    original.save(str(temporary[deck_path]))
    after = Presentation(str(temporary[deck_path]))
    if _title_shape(after.slides[index], new_title)[2] != run_style:
        raise RuntimeError("Native reopened title formatting changed; refusing delivery edit")
    comparison = _native_match(before_snapshot, _visible_snapshot(after), index, shape.shape_id, new_title)
    if not comparison["ok"]:
        raise RuntimeError(comparison["reason"])
    if after.slides[index].notes_slide.notes_text_frame.text != new_notes[index]["notes"]:
        raise RuntimeError("Native reopened notes do not match the synchronized notes")
    for position, (slide, expected) in enumerate(zip(after.slides, new_notes), start=1):
        if slide.notes_slide.notes_text_frame.text != expected["notes"]:
            raise RuntimeError("Native reopened notes changed unexpectedly on slide {}".format(position))
    new_hashes = {path: _hash(temporary[path]) for path in targets}
    if new_hashes[deck_path] == old_hashes[deck_path]:
        raise RuntimeError("The delivery PPTX did not change; refusing a no-op edit claim")

    replaced = []
    try:
        for target in targets:
            os.replace(temporary[target], target)
            replaced.append(target)
            if _hash(target) != new_hashes[target]:
                raise RuntimeError("On-disk edited hash differs for {}".format(target.name))
    except Exception:
        for target in targets:
            shutil.copy2(backups[target], target)
            if _hash(target) != old_hashes[target]:
                raise RuntimeError("Rollback could not restore {}".format(target))
        raise

    return {
        "schema_version": "actual-delivery-title-edit/v1",
        "status": "edited_and_native_reopened",
        "slide_id": slide_id,
        "slide_position": index + 1,
        "old_title": old_title,
        "new_title": new_title,
        "changed_title_count": 1,
        "delivery_pptx": deck_path.name,
        "delivery_sha256_before": old_hashes[deck_path],
        "delivery_sha256_after": new_hashes[deck_path],
        "synchronized_files": [path.name for path in targets],
        "native_pptx_reopened": True,
        "title_formatting_preserved": True,
        "native_tables_unchanged": True,
        "picture_payload_hashes_unchanged": True,
        "other_visible_text_unchanged": True,
        "other_native_notes_unchanged": previous_notes == [previous_notes[i] if i == index else item["notes"] for i, item in enumerate(new_notes)],
        "backup_dir": str(backup_dir),
        "backup_files": [str(backups[path]) for path in targets],
        "backup_sha256_before": {path.name: old_hashes[path] for path in targets},
        "automatic_semantic_validation": False,
        "requires_real_application_render_and_current_visual_review": True,
    }
