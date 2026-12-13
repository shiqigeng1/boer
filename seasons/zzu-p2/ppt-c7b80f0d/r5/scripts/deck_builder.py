#!/usr/bin/env python3
"""Reusable, evidence-oriented PPTX builder for paper-deck-plan/v1.

The public API is ``build(plan, manifest, work_dir, out_dir)``.  The module
never discovers papers by filename: every source must be declared in the
manifest, and a used source must match its declared SHA-256.

Relative source paths are resolved only against the manifest's input_root,
the manifest's parent directory, work/input, and work.  The CLI knows the
manifest parent from --manifest.  A direct API caller can provide the same
information with an optional manifest["manifest_path"] value; otherwise an
existing work/input_manifest.json is treated as the manifest location.

Only the four documented deliverables are written directly to out_dir.
Rasterization and cropped image assets are kept in work/assets.  No slide
rendering or human visual verification is claimed.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import PIL
from PIL import Image
import pptx
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from result_reconstruction import result_notes as _base_result_notes, validate_result_claims, validate_result_sources
from figure_panels import (
    _dpi as validate_crop_dpi,
    add_panel_views,
    panel_notes,
    validate_panel_element,
)

def result_notes(spec: Mapping[str, Any]) -> str:
    """Keep legacy notes byte-identical without panel or result fields."""
    notes = _base_result_notes(spec)
    extra = panel_notes(spec)
    if not extra:
        return notes
    return notes.rstrip() + "\n\n" + extra + "\n"


PLAN_SCHEMA = "paper-deck-plan/v1"
OUTPUT_NAMES = {
    "presentation": "presentation.pptx",
    "evidence_map": "evidence_map.json",
    "speaker_notes": "speaker_notes.md",
    "plan_snapshot": "deck_plan_snapshot.json",
}
BASE_MODES = {"template", "edit", "plain"}
LOCATOR_KINDS = {"figure", "table", "section", "page", "equation", "dataset"}
EVIDENCE_ROLES = {"method", "result", "prior_work", "limitation", "metadata"}
VERIFICATION_MODES = {"text", "visual", "mixed"}
EMU_PER_INCH = 914400
_IDENTIFIER_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")
_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")
_COLOR = re.compile(r"^#?[0-9a-fA-F]{6}$")


def _json_load(path: Path) -> dict:
    """Load one UTF-8 JSON object with useful input errors."""
    try:
        with path.open("r", encoding="utf-8") as handle:
            value = json.load(handle, parse_constant=_reject_json_constant)
    except json.JSONDecodeError as exc:
        raise ValueError("Invalid JSON in {}: {}".format(path, exc)) from exc
    except OSError as exc:
        raise RuntimeError("Cannot read JSON file {}: {}".format(path, exc)) from exc
    if not isinstance(value, dict):
        raise ValueError("JSON root must be an object: {}".format(path))
    return value


def _reject_json_constant(value: str) -> None:
    raise ValueError("Non-finite JSON number is not allowed: {}".format(value))


def _json_write(path: Path, value: Any) -> None:
    try:
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
    except (OSError, UnicodeError) as exc:
        raise RuntimeError("Cannot write UTF-8 JSON {}: {}".format(path, exc)) from exc
    except ValueError as exc:
        raise ValueError("Value is not valid finite JSON for {}: {}".format(path, exc)) from exc


def _text(value: Any, label: str, *, allow_empty: bool = True) -> str:
    """Validate XML/UTF-8 safe text without interpreting or rewriting it."""
    if not isinstance(value, str):
        raise ValueError("{} must be a string".format(label))
    if not allow_empty and not value.strip():
        raise ValueError("{} must not be empty".format(label))
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("{} contains an invalid Unicode surrogate".format(label)) from exc
    for char in value:
        codepoint = ord(char)
        if codepoint < 32 and char not in "\t\n\r":
            raise ValueError("{} contains an XML-incompatible control character".format(label))
    return value


def _finite_number(value: Any, label: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("{} must be a finite number".format(label))
    number = float(value)
    if not math.isfinite(number) or (positive and number <= 0):
        qualifier = "positive and " if positive else ""
        raise ValueError("{} must be {}finite".format(label, qualifier))
    return number


def _integer(value: Any, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError("{} must be an integer >= {}".format(label, minimum))
    return value


def _string_list(value: Any, label: str) -> List[str]:
    if not isinstance(value, list):
        raise ValueError("{} must be a list".format(label))
    result = []
    for index, item in enumerate(value):
        result.append(_text(item, "{}[{}]".format(label, index), allow_empty=False))
    return result


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _relative_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _pdf_page(page: Any, source: Mapping[str, Any], label: str) -> int:
    page_number = _integer(page, label, minimum=1)
    page_count = source.get("pdf_pages")
    if isinstance(page_count, bool) or not isinstance(page_count, int) or page_count < 1:
        if source.get("kind") == "pdf":
            raise ValueError("PDF source {!r} needs a positive integer pdf_pages".format(source.get("source_id")))
    elif page_number > page_count:
        raise ValueError(
            "{} is page {}, outside source {!r} page range 1..{}".format(
                label, page_number, source.get("source_id"), page_count
            )
        )
    return page_number


def _safe_notes_heading(value: str) -> str:
    return value.replace("\r", " ").replace("\n", " ").strip()


class _DeckBuilder:
    def __init__(
        self,
        plan: dict,
        manifest: dict,
        work_dir: Path,
        out_dir: Path,
        manifest_path: Optional[Path] = None,
    ) -> None:
        if not isinstance(plan, dict) or not isinstance(manifest, dict):
            raise ValueError("plan and manifest must both be dictionaries")
        self.plan = plan
        self.manifest = manifest
        self.work_dir = Path(work_dir).expanduser().resolve()
        self.out_dir = Path(out_dir).expanduser().resolve()
        self.assets_dir = self.work_dir / "assets"
        self.warnings: List[dict] = []
        self.assets: List[dict] = []
        self._source_cache: Dict[str, Path] = {}
        self._explicit_boxes: Dict[str, List[Tuple[str, Tuple[float, float, float, float]]]] = {}
        self._slide_records: Dict[int, dict] = {}
        self._pdftoppm_path: Optional[str] = None

        if plan.get("schema_version") != PLAN_SCHEMA:
            raise ValueError("plan.schema_version must be {!r}".format(PLAN_SCHEMA))
        self.case_id = _text(plan.get("case_id"), "plan.case_id", allow_empty=False)
        self.base_mode = plan.get("base_mode")
        if self.base_mode not in BASE_MODES:
            raise ValueError("plan.base_mode must be one of template, edit, plain")

        self.slides = plan.get("slides")
        if not isinstance(self.slides, list) or not self.slides:
            raise ValueError("plan.slides must be a non-empty list")
        self.slide_count_limit = _integer(plan.get("slide_count_limit"), "plan.slide_count_limit", minimum=1)
        if len(self.slides) > self.slide_count_limit:
            raise ValueError("Plan contains {} slides, above slide_count_limit {}".format(len(self.slides), self.slide_count_limit))

        outputs = plan.get("outputs", {})
        if not isinstance(outputs, dict):
            raise ValueError("plan.outputs must be an object")
        for key, expected in OUTPUT_NAMES.items():
            supplied = outputs.get(key, expected)
            if supplied != expected:
                raise ValueError("plan.outputs.{} must be exactly {!r}".format(key, expected))

        sources = manifest.get("sources")
        if not isinstance(sources, list):
            raise ValueError("manifest.sources must be a list")
        self.sources: Dict[str, dict] = {}
        for index, source in enumerate(sources):
            if not isinstance(source, dict):
                raise ValueError("manifest.sources[{}] must be an object".format(index))
            source_id = _text(source.get("source_id"), "manifest.sources[{}].source_id".format(index), allow_empty=False)
            if source_id in self.sources:
                raise ValueError("Duplicate source_id in manifest: {}".format(source_id))
            self.sources[source_id] = source

        explicit_manifest_path = manifest_path
        if explicit_manifest_path is None:
            embedded = manifest.get("manifest_path", manifest.get("__manifest_path__"))
            if embedded is not None:
                embedded_text = _text(embedded, "manifest.manifest_path", allow_empty=False)
                explicit_manifest_path = Path(embedded_text)
        if explicit_manifest_path is None and (self.work_dir / "input_manifest.json").is_file():
            explicit_manifest_path = self.work_dir / "input_manifest.json"
        self.manifest_path = explicit_manifest_path.expanduser().resolve() if explicit_manifest_path is not None else None
        self.manifest_parent = self.manifest_path.parent if self.manifest_path is not None else self.work_dir
        self.input_root = self._resolve_input_root()

        self.base_source_id = plan.get("base_source_id")
        if self.base_mode in {"template", "edit"}:
            self.base_source_id = _text(self.base_source_id, "plan.base_source_id", allow_empty=False)
        elif self.base_source_id is not None and self.base_source_id != "":
            raise ValueError("plain mode must not name a base_source_id; use template or edit mode")

        self.design = self._read_design(plan.get("design", {}))
        geometry_base = self._open_base()
        self.slide_width = geometry_base.slide_width / 914400
        self.slide_height = geometry_base.slide_height / 914400
        self._prevalidate_slides()

    def _resolve_input_root(self) -> Path:
        raw = self.manifest.get("input_root")
        if raw is None or raw == "":
            return (self.work_dir / "input").resolve()
        raw_text = _text(raw, "manifest.input_root", allow_empty=False)
        path = Path(raw_text).expanduser()
        if path.is_absolute():
            return path.resolve()
        candidates = [self.manifest_parent / path, self.work_dir / path, self.work_dir / "input" / path]
        for candidate in candidates:
            if candidate.exists():
                return candidate.resolve()
        return candidates[0].resolve()

    def _read_design(self, design: Any) -> dict:
        if design is None:
            design = {}
        if not isinstance(design, dict):
            raise ValueError("plan.design must be an object")
        font_family = design.get("font_family")
        if font_family is not None:
            font_family = _text(font_family, "plan.design.font_family", allow_empty=False)

        title_size = _finite_number(design.get("title_font_size", 28), "plan.design.title_font_size", positive=True)
        body_size = _finite_number(design.get("body_font_size", 20), "plan.design.body_font_size", positive=True)
        caption_size = _finite_number(
            design.get("caption_font_size", design.get("visual_caption_font_size", 12)),
            "plan.design.caption_font_size",
            positive=True,
        )
        citation_size = _finite_number(design.get("citation_font_size", 9.5), "plan.design.citation_font_size", positive=True)
        if title_size < 24:
            raise ValueError("plan.design.title_font_size below 24 pt is not readable")
        if body_size < 18:
            raise ValueError("plan.design.body_font_size below 18 pt is not readable")
        return {
            "font_family": font_family,
            "title_font_size": title_size,
            "body_font_size": body_size,
            "caption_font_size": caption_size,
            "citation_font_size": citation_size,
        }

    def _source_candidates(self, source: Mapping[str, Any]) -> List[Path]:
        references = []
        for field in ("path", "relative_path"):
            value = source.get(field)
            if value is not None and value != "":
                references.append(_text(value, "source.{}".format(field), allow_empty=False))
        if not references:
            raise ValueError("Source {!r} needs path or relative_path".format(source.get("source_id")))

        bases = [self.input_root, self.manifest_parent, self.work_dir / "input", self.work_dir]
        candidates: List[Path] = []
        for reference in references:
            path = Path(reference).expanduser()
            possibilities = [path] if path.is_absolute() else [base / path for base in bases]
            for possibility in possibilities:
                resolved = possibility.resolve()
                if resolved not in candidates:
                    candidates.append(resolved)
        return candidates

    def _resolve_source(self, source_id: Any) -> Tuple[dict, Path]:
        source_id = _text(source_id, "source_id", allow_empty=False)
        if source_id not in self.sources:
            raise ValueError("Source {!r} is not declared in manifest.sources".format(source_id))
        source = self.sources[source_id]
        if source_id in self._source_cache:
            return source, self._source_cache[source_id]
        if source.get("path_exists") is not True:
            raise ValueError("Used source {!r} must have path_exists=true".format(source_id))
        kind = source.get("kind")
        if kind not in {"pdf", "pptx", "potx", "other"}:
            raise ValueError("Source {!r} has invalid kind {!r}".format(source_id, kind))
        expected_sha = source.get("sha256")
        if not isinstance(expected_sha, str) or not _SHA256.fullmatch(expected_sha):
            raise ValueError("Source {!r} needs a 64-character hexadecimal sha256".format(source_id))
        expected_sha = expected_sha.lower()

        candidates = self._source_candidates(source)
        existing = []
        for candidate in candidates:
            try:
                if candidate.is_file():
                    existing.append(candidate)
            except OSError as exc:
                raise RuntimeError("Cannot inspect source path {}: {}".format(candidate, exc)) from exc
        if not existing:
            raise ValueError(
                "No file exists for source {!r} at its declared path(s), relative to manifest/input/work roots".format(source_id)
            )

        selected = None
        selected_digest = None
        for candidate in existing:
            digest = self._sha256(candidate)
            if digest == expected_sha:
                selected = candidate
                selected_digest = digest
                break
            if selected_digest is None:
                selected = candidate
                selected_digest = digest
        if selected is None or selected_digest != expected_sha:
            raise ValueError("SHA-256 mismatch for source {!r}: {}".format(source_id, selected))
        self._source_cache[source_id] = selected
        return source, selected

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        try:
            with path.open("rb") as handle:
                while True:
                    block = handle.read(1024 * 1024)
                    if not block:
                        break
                    digest.update(block)
        except OSError as exc:
            raise RuntimeError("Cannot hash source {}: {}".format(path, exc)) from exc
        return digest.hexdigest()

    def _prevalidate_slides(self) -> None:
        slide_ids = set()
        base_slides = set()
        for slide_index, slide in enumerate(self.slides):
            label = "plan.slides[{}]".format(slide_index)
            if not isinstance(slide, dict):
                raise ValueError("{} must be an object".format(label))
            slide_id = _text(slide.get("slide_id"), label + ".slide_id", allow_empty=False)
            if slide_id in slide_ids:
                raise ValueError("Duplicate slide_id: {}".format(slide_id))
            slide_ids.add(slide_id)
            _text(slide.get("title"), label + ".title")
            _text(slide.get("claim", ""), label + ".claim")
            if "claim_id" in slide:
                _text(slide.get("claim_id"), label + ".claim_id")
            _text(slide.get("notes"), label + ".notes", allow_empty=False)
            _string_list(slide.get("citations", []), label + ".citations")

            if self.base_mode == "edit":
                base_slide = _integer(slide.get("base_slide"), label + ".base_slide", minimum=1)
                if base_slide in base_slides:
                    raise ValueError("Duplicate edit base_slide: {}".format(base_slide))
                base_slides.add(base_slide)
            if self.base_mode != "edit" and not ("layout_index" in slide or "layout_name" in slide):
                raise ValueError("{} needs layout_index or exact layout_name".format(label))
            if "layout_index" in slide and slide.get("layout_index") is not None:
                _integer(slide.get("layout_index"), label + ".layout_index", minimum=0)
            if "layout_name" in slide and slide.get("layout_name") is not None:
                _text(slide.get("layout_name"), label + ".layout_name", allow_empty=False)

            evidence = slide.get("evidence", [])
            if not isinstance(evidence, list):
                raise ValueError(label + ".evidence must be a list")
            evidence_ids = set()
            for evidence_index, item in enumerate(evidence):
                item_label = "{}.evidence[{}]".format(label, evidence_index)
                if not isinstance(item, dict):
                    raise ValueError(item_label + " must be an object")
                evidence_id = _text(item.get("evidence_id"), item_label + ".evidence_id", allow_empty=False)
                if evidence_id in evidence_ids:
                    raise ValueError("Duplicate evidence_id {} on {}".format(evidence_id, slide_id))
                evidence_ids.add(evidence_id)
                source, _ = self._resolve_source(item.get("source_id"))
                _text(item.get("quote"), item_label + ".quote", allow_empty=False)
                _text(item.get("locator"), item_label + ".locator", allow_empty=False)
                if item.get("locator_kind", "page") not in LOCATOR_KINDS:
                    raise ValueError(item_label + ".locator_kind is invalid")
                if item.get("role", "metadata") not in EVIDENCE_ROLES:
                    raise ValueError(item_label + ".role is invalid")
                if item.get("verification_mode", "mixed") not in VERIFICATION_MODES:
                    raise ValueError(item_label + ".verification_mode is invalid")
                if "pdf_page" in item and item.get("pdf_page") is not None:
                    _pdf_page(item.get("pdf_page"), source, item_label + ".pdf_page")
                elif source.get("kind") == "pdf":
                    raise ValueError(item_label + ".pdf_page is required for PDF evidence")

            bullets = self._bullets(slide, label)
            self._check_evidence_ids(bullets, evidence_ids, label + ".bullets")
            if len(bullets) > 6:
                self._warning("too_many_bullets", slide_id, "Page has {} bullets; recommended maximum is 6".format(len(bullets)), count=len(bullets))
            for bullet_index, bullet in enumerate(bullets):
                if len(bullet["text"]) > 240:
                    self._warning(
                        "bullet_too_long",
                        slide_id,
                        "Bullet {} exceeds 240 characters".format(bullet_index + 1),
                        bullet_index=bullet_index,
                        length=len(bullet["text"]),
                    )

            elements = slide.get("elements", [])
            if not isinstance(elements, list):
                raise ValueError(label + ".elements must be a list")
            element_ids = set()
            for element_index, element in enumerate(elements):
                element_label = "{}.elements[{}]".format(label, element_index)
                if not isinstance(element, dict):
                    raise ValueError(element_label + " must be an object")
                element_id = _text(element.get("element_id"), element_label + ".element_id", allow_empty=False)
                if element_id in element_ids:
                    raise ValueError("Duplicate element_id {} on {}".format(element_id, slide_id))
                element_ids.add(element_id)
                kind = element.get("kind")
                if kind not in {"text", "image", "table"}:
                    raise ValueError(element_label + ".kind must be text, image, or table")
                self._check_evidence_ids([element], evidence_ids, element_label)
                self._box(element, element_label)
                if kind == "text":
                    self._validate_text_element(element, element_label)
                elif kind == "image":
                    self._validate_image_element(element, element_label, evidence)
                else:
                    self._validate_table_element(element, element_label)

            for element in elements:
                if element.get("kind") == "image" and "panel_views" in element:
                    validate_panel_element(self, slide, element, evidence, label + ".elements[" + element["element_id"] + "]")
                elif any(key in element for key in ("panel_views", "readout_bindings", "panel_readback", "context_evidence_ids")):
                    raise ValueError(label + " uses panel-only fields on a non-panel element")

            result_errors = validate_result_claims(slide)
            if result_errors:
                raise ValueError("{} result evidence validation failed:\n{}".format(label, "\n".join(result_errors)))

    @staticmethod
    def _check_evidence_ids(items: Iterable[Mapping[str, Any]], evidence_ids: set, label: str) -> None:
        for index, item in enumerate(items):
            references = item.get("evidence_ids", [])
            if not isinstance(references, list):
                raise ValueError("{}[{}].evidence_ids must be a list".format(label, index))
            for reference in references:
                reference = _text(reference, "{}[{}].evidence_ids entry".format(label, index), allow_empty=False)
                if reference not in evidence_ids:
                    raise ValueError("{} references unknown slide evidence_id {!r}".format(label, reference))

    def _bullets(self, slide: Mapping[str, Any], label: str) -> List[dict]:
        raw_bullets = slide.get("bullets", [])
        if not isinstance(raw_bullets, list):
            raise ValueError(label + ".bullets must be a list")
        bullets = []
        for index, raw in enumerate(raw_bullets):
            item_label = "{}.bullets[{}]".format(label, index)
            if isinstance(raw, str):
                bullets.append({"text": _text(raw, item_label), "evidence_ids": [], "level": 0})
            elif isinstance(raw, dict):
                text = _text(raw.get("text"), item_label + ".text")
                level = _integer(raw.get("level", 0), item_label + ".level", minimum=0)
                if level > 8:
                    raise ValueError(item_label + ".level must be <= 8")
                references = raw.get("evidence_ids", [])
                if not isinstance(references, list):
                    raise ValueError(item_label + ".evidence_ids must be a list")
                bullets.append({"text": text, "evidence_ids": list(references), "level": level})
            else:
                raise ValueError(item_label + " must be a string or object")
        return bullets

    def _validate_text_element(self, element: Mapping[str, Any], label: str) -> None:
        _text(element.get("text"), label + ".text")
        if element.get("role", "text") not in {"text", "label", "citation"}:
            raise ValueError(label + ".role must be text, label, or citation")
        if "font_size" in element:
            _finite_number(element.get("font_size"), label + ".font_size", positive=True)
        if "bold" in element and not isinstance(element.get("bold"), bool):
            raise ValueError(label + ".bold must be a boolean")
        color = element.get("color")
        if color is not None:
            color = _text(color, label + ".color", allow_empty=False)
            if not _COLOR.fullmatch(color):
                raise ValueError(label + ".color must be RRGGBB or #RRGGBB")

    def _validate_image_element(self, element: Mapping[str, Any], label: str, evidence: Sequence[Mapping[str, Any]]) -> None:
        source, _ = self._resolve_source(element.get("source_id"))
        _pdf_page(element.get("pdf_page"), source, label + ".pdf_page")
        if "caption" in element:
            _text(element.get("caption"), label + ".caption", allow_empty=False)
        if "caption_font_size" in element:
            _finite_number(element.get("caption_font_size"), label + ".caption_font_size", positive=True)
        direct_path = element.get("direct_path")
        if "panel_views" in element:
            if source.get("kind") != "pdf":
                raise ValueError(label + " panel cropping needs a PDF source, not direct_path")
        elif direct_path not in {None, ""}:
            self._resolve_direct_image(direct_path, label + ".direct_path")
        else:
            if source.get("kind") != "pdf":
                raise ValueError(label + " needs a PDF source for bbox_normalized cropping, or direct_path")
            bbox = element.get("bbox_normalized")
            self._validate_bbox(bbox, label + ".bbox_normalized")
        validate_crop_dpi(element.get("render_dpi", 240 if "panel_views" in element else 180), label + ".render_dpi")
        self._image_locator(element, evidence, label)

    @staticmethod
    def _validate_bbox(bbox: Any, label: str) -> Tuple[float, float, float, float]:
        if not isinstance(bbox, list) or len(bbox) != 4:
            raise ValueError(label + " must contain four numbers [x0,y0,x1,y1]")
        values = tuple(_finite_number(value, "{}[{}]".format(label, index)) for index, value in enumerate(bbox))
        x0, y0, x1, y1 = values
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise ValueError(label + " must satisfy 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1")
        return values

    def _resolve_direct_image(self, value: Any, label: str) -> Path:
        reference = _text(value, label, allow_empty=False)
        path = Path(reference).expanduser()
        candidates = [path] if path.is_absolute() else [self.work_dir / path, self.input_root / path, self.manifest_parent / path]
        resolved_candidates = []
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved not in resolved_candidates:
                resolved_candidates.append(resolved)
        for candidate in resolved_candidates:
            if candidate.is_file():
                if candidate.suffix.lower() != ".png":
                    raise ValueError(label + " must identify a PNG file")
                if not (_inside(candidate, self.work_dir) or _inside(candidate, self.input_root)):
                    raise ValueError(label + " must remain inside work_dir or manifest input_root")
                return candidate
        raise ValueError(label + " does not resolve to an existing file under work/input")

    @staticmethod
    def _image_locator(element: Mapping[str, Any], evidence: Sequence[Mapping[str, Any]], label: str) -> str:
        explicit = element.get("locator")
        if explicit is not None and explicit != "":
            return _text(explicit, label + ".locator", allow_empty=False)
        references = element.get("evidence_ids", [])
        linked = [item for item in evidence if item.get("evidence_id") in references]
        matching = [
            item
            for item in linked
            if item.get("source_id") == element.get("source_id") and item.get("pdf_page") == element.get("pdf_page")
        ]
        candidates = matching or linked
        if not candidates:
            raise ValueError(label + " needs locator or at least one linked evidence item for image alt text")
        return _text(candidates[0].get("locator"), label + " linked evidence.locator", allow_empty=False)

    def _validate_table_element(self, element: Mapping[str, Any], label: str) -> None:
        rows = element.get("rows")
        if not isinstance(rows, list) or not rows:
            raise ValueError(label + ".rows must be a non-empty rectangular list")
        column_count = None
        for row_index, row in enumerate(rows):
            if not isinstance(row, list) or not row:
                raise ValueError("{}.rows[{}] must be a non-empty list".format(label, row_index))
            if column_count is None:
                column_count = len(row)
            elif len(row) != column_count:
                raise ValueError(label + ".rows must be rectangular")
            for col_index, cell in enumerate(row):
                if isinstance(cell, str):
                    _text(cell, "{}.rows[{}][{}]".format(label, row_index, col_index))
                elif isinstance(cell, bool) or cell is None or isinstance(cell, (dict, list)):
                    raise ValueError("{}.rows[{}][{}] must be text or a finite number".format(label, row_index, col_index))
                elif isinstance(cell, (int, float)):
                    _finite_number(cell, "{}.rows[{}][{}]".format(label, row_index, col_index))
                else:
                    raise ValueError("{}.rows[{}][{}] has unsupported content".format(label, row_index, col_index))
        if "font_size" in element:
            _finite_number(element.get("font_size"), label + ".font_size", positive=True)
        if "caption" in element:
            _text(element.get("caption"), label + ".caption", allow_empty=False)
        if "caption_font_size" in element:
            _finite_number(element.get("caption_font_size"), label + ".caption_font_size", positive=True)
        widths = element.get("col_widths")
        if widths is not None:
            if not isinstance(widths, list) or len(widths) != column_count:
                raise ValueError(label + ".col_widths must have one entry per column")
            for index, width in enumerate(widths):
                _finite_number(width, "{}.col_widths[{}]".format(label, index), positive=True)

    @staticmethod
    def _box(element: Mapping[str, Any], label: str) -> Tuple[float, float, float, float]:
        values = []
        for field in ("x", "y", "w", "h"):
            values.append(_finite_number(element.get(field), label + "." + field, positive=field in {"w", "h"}))
        x, y, w, h = values
        if x < 0 or y < 0:
            raise ValueError(label + ".x and .y must be non-negative")
        return x, y, w, h

    def _warning(self, code: str, slide_id: str, message: str, **details: Any) -> None:
        item = {"code": code, "slide_id": slide_id, "message": message}
        item.update(details)
        self.warnings.append(item)

    def run(self) -> dict:
        try:
            self.work_dir.mkdir(parents=True, exist_ok=True)
            self.assets_dir.mkdir(parents=True, exist_ok=True)
            self.out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise RuntimeError("Cannot create work/output directories: {}".format(exc)) from exc

        prs = self._open_base()
        self.slide_width = float(prs.slide_width) / EMU_PER_INCH
        self.slide_height = float(prs.slide_height) / EMU_PER_INCH
        if self.slide_width <= 0 or self.slide_height <= 0:
            raise RuntimeError("Base presentation has invalid slide dimensions")

        if self.base_mode == "template":
            existing_template_slides = len(prs.slides)
            self._remove_template_slides(prs)
            if existing_template_slides:
                self.warnings.append(
                    {
                        "code": "template_existing_slides_not_reused",
                        "scope": "base_template",
                        "message": "Base source is used only as a template; its {} existing slide(s) are not reused as content".format(existing_template_slides),
                        "removed_template_slide_count": existing_template_slides,
                    }
                )
            original_count = 0
        elif self.base_mode == "edit":
            original_count = len(prs.slides)
            new_count = sum(1 for slide in self.slides if slide["base_slide"] > original_count)
            if original_count + new_count > self.slide_count_limit:
                raise ValueError("Edited deck would contain {} slides, above slide_count_limit {}".format(original_count + new_count, self.slide_count_limit))
            self._prepare_unplanned_edit_records(prs)
        else:
            original_count = 0

        for slide_index, spec in enumerate(self.slides):
            slide = self._select_or_add_slide(prs, spec, slide_index, original_count)
            self._build_slide(prs, slide, spec, slide_index)

        if len(prs.slides) > self.slide_count_limit:
            raise ValueError("Output slide count exceeds slide_count_limit {}".format(self.slide_count_limit))

        ordered_records = []
        for position, slide in enumerate(prs.slides, start=1):
            record = self._slide_records.get(slide.slide_id)
            if record is None:
                raise RuntimeError("Internal error: missing record for output slide {}".format(position))
            if "unmodified_base_slide" in record:
                self._warning(
                    "unplanned_base_slide_preserved",
                    record["slide_id"],
                    "Original edit slide {} is preserved without content changes".format(record["unmodified_base_slide"]),
                    base_slide=record["unmodified_base_slide"],
                )
            notes_frame = slide.notes_slide.notes_text_frame
            notes = notes_frame.text
            if not notes.strip():
                self._warning(
                    "preserved_base_slide_notes_missing",
                    record["slide_id"],
                    "A preserved base slide has no planned or original speaker notes; review this page explicitly",
                )
            record["notes"] = notes
            record["position"] = position
            ordered_records.append(record)

        evidence_document = {
            "schema_version": "paper-deck-evidence-map/v1",
            "case_id": self.case_id,
            "base_mode": self.base_mode,
            "slide_count": len(ordered_records),
            "slides": [
                {key: value for key, value in record.items() if key not in {"position", "notes"}}
                for record in ordered_records
            ],
            "warnings": copy.deepcopy(self.warnings),
        }
        notes_markdown = speaker_notes_markdown(self.case_id, ordered_records)

        output_paths = {key: self.out_dir / filename for key, filename in OUTPUT_NAMES.items()}
        try:
            prs.save(str(output_paths["presentation"]))
        except (OSError, ValueError, pptx.exceptions.PythonPptxError) as exc:
            raise RuntimeError("Cannot save presentation: {}".format(exc)) from exc
        _json_write(output_paths["evidence_map"], evidence_document)
        _json_write(output_paths["plan_snapshot"], self.plan)
        try:
            with output_paths["speaker_notes"].open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(notes_markdown)
        except (OSError, UnicodeError) as exc:
            raise RuntimeError("Cannot write speaker notes: {}".format(exc)) from exc

        if any(asset.get("mode") == "pdf_panel_views" for asset in self.assets):
            _json_write(self.work_dir / "panel_view_audit.json", {
                "schema_version": "figure-panel-view-audit/v1",
                "case_id": self.case_id,
                "status": "source_and_geometry_recorded_not_visual_approval",
                "visual_review_required": True,
                "elements": [copy.deepcopy(asset) for asset in self.assets if asset.get("mode") == "pdf_panel_views"],
                "limits": [
                    "Cropping and higher DPI do not make small source text readable on the projected slide.",
                    "Panel meaning, group styles, uncertainty and control scope are author readouts until checked against the original page and actual rendered slide.",
                    "No graphical point values are inferred from pixels or made vector-editable by cropping.",
                ],
            })

        # Package-level verification only: reopen and check page/notes alignment.
        try:
            reopened = Presentation(str(output_paths["presentation"]))
        except Exception as exc:
            raise RuntimeError("Saved PPTX could not be reopened: {}".format(exc)) from exc
        if len(reopened.slides) != len(ordered_records):
            raise RuntimeError("Saved PPTX slide count differs from evidence map")
        for position, slide in enumerate(reopened.slides, start=1):
            if not slide.notes_slide.notes_text_frame.text.strip():
                raise RuntimeError("Saved PPTX slide {} has empty speaker notes".format(position))

        try:
            deck_bytes = output_paths["presentation"].stat().st_size
        except OSError as exc:
            raise RuntimeError("Cannot inspect saved PPTX: {}".format(exc)) from exc
        return {
            "deck": {
                "path": OUTPUT_NAMES["presentation"],
                "path_relative_to": "out_dir",
                "size_bytes": deck_bytes,
                "slide_count": len(reopened.slides),
                "width_inches": round(self.slide_width, 6),
                "height_inches": round(self.slide_height, 6),
            },
            "outputs": dict(OUTPUT_NAMES),
            "assets": copy.deepcopy(self.assets),
            "warnings": copy.deepcopy(self.warnings),
            "panel_view_count": sum(len(asset.get("panel_views", [])) for asset in self.assets if asset.get("mode") == "pdf_panel_views"),
            "panel_visual_review_required": any(asset.get("mode") == "pdf_panel_views" for asset in self.assets),
            "software": self._software_versions(),
            "verification": {
                "pptx_reopened": True,
                "notes_aligned": True,
                "rendered": False,
                "human_visual_review": False,
            },
        }

    def _open_base(self):
        if self.base_mode == "plain":
            try:
                return Presentation()
            except Exception as exc:
                raise RuntimeError("Cannot create a plain presentation: {}".format(exc)) from exc
        source, path = self._resolve_source(self.base_source_id)
        if self.base_mode == "template" and source.get("kind") not in {"pptx", "potx"}:
            raise ValueError("template base source must have kind pptx or potx")
        if self.base_mode == "edit" and source.get("kind") != "pptx":
            raise ValueError("edit base source must have kind pptx")
        try:
            return Presentation(str(path))
        except Exception as exc:
            raise RuntimeError("Cannot open base presentation for source {!r}: {}".format(self.base_source_id, exc)) from exc

    @staticmethod
    def _remove_template_slides(prs: Any) -> None:
        # Remove only slide relationships/IDs. Masters, layouts, themes and
        # layout-level footer/logo artwork stay in the package and are reused.
        slide_id_list = prs.slides._sldIdLst
        for slide_id in list(slide_id_list):
            relationship_id = slide_id.rId
            prs.part.drop_rel(relationship_id)
            slide_id_list.remove(slide_id)
        if len(prs.slides) != 0:
            raise RuntimeError("Template slides could not be removed cleanly")

    def _prepare_unplanned_edit_records(self, prs: Any) -> None:
        for index, slide in enumerate(prs.slides, start=1):
            title_shape = slide.shapes.title
            title = title_shape.text if title_shape is not None and title_shape.has_text_frame else ""
            slide_id = "base_s{:02d}".format(index)
            self._slide_records[slide.slide_id] = {
                "slide_id": slide_id,
                "title": title,
                "claim_id": "",
                "claim": "",
                "bullets": [],
                "evidence": [],
                "citations": [],
                "elements": [],
                "unmodified_base_slide": index,
                "notes": "",
            }

    def _select_or_add_slide(self, prs: Any, spec: Mapping[str, Any], slide_index: int, original_count: int):
        if self.base_mode == "edit" and spec["base_slide"] <= original_count:
            return prs.slides[spec["base_slide"] - 1]
        layout = self._layout(prs, spec)
        slide = prs.slides.add_slide(layout)
        if self.base_mode == "edit" and spec["base_slide"] != len(prs.slides):
            self._warning(
                "base_slide_appended_at_next_position",
                spec["slide_id"],
                "Requested base_slide {} is beyond the original deck; added at output position {}".format(spec["base_slide"], len(prs.slides)),
                base_slide=spec["base_slide"],
                output_position=len(prs.slides),
            )
        return slide

    def _layout(self, prs: Any, spec: Mapping[str, Any]):
        layout_name = spec.get("layout_name")
        layout_index = spec.get("layout_index")
        if layout_name is not None:
            all_layouts = [layout for master in prs.slide_masters for layout in master.slide_layouts]
            for layout in all_layouts:
                if layout.name == layout_name:
                    return layout
            available = [layout.name for layout in all_layouts]
            raise ValueError("layout_name {!r} is not an exact template layout name; available: {!r}".format(layout_name, available))
        if layout_index is None:
            raise ValueError("New slide {} needs layout_index or exact layout_name".format(spec.get("slide_id")))
        if layout_index >= len(prs.slide_layouts):
            raise ValueError("layout_index {} is outside 0..{}".format(layout_index, len(prs.slide_layouts) - 1))
        return prs.slide_layouts[layout_index]

    def _is_cover_slide(self, slide: Any, spec: Mapping[str, Any], slide_index: int) -> bool:
        if self.base_mode == "edit":
            return spec.get("base_slide") == 1
        if slide_index != 0:
            return False
        if spec.get("layout_name") is None and spec.get("layout_index") == 0:
            return True
        layout_name = slide.slide_layout.name.strip().casefold()
        return layout_name in {"title slide", "title", "cover", "cover slide", "封面", "封面页", "标题幻灯片"} or "cover" in layout_name

    def _build_slide(self, prs: Any, slide: Any, spec: Mapping[str, Any], slide_index: int) -> None:
        slide_id = spec["slide_id"]
        self._explicit_boxes[slide_id] = []
        for element_index, element in enumerate(spec.get("elements", [])):
            box = self._box(element, "slide {} element {}".format(slide_id, element.get("element_id")))
            x, y, w, h = box
            if x + w > self.slide_width + 1e-6 or y + h > self.slide_height + 1e-6:
                raise ValueError(
                    "Slide {} element {} exceeds slide bounds {:.3f} x {:.3f} inches".format(
                        slide_id, element.get("element_id"), self.slide_width, self.slide_height
                    )
                )
            if element.get("kind") == "image" and "panel_views" in element:
                # Sub-views, not this metadata container, register their actual
                # geometry during rendering to avoid a false whole-group overlap.
                continue
            self._register_box(slide_id, element["element_id"], box)

        is_cover = self._is_cover_slide(slide, spec, slide_index)
        claim = spec.get("claim", "")
        title = spec["title"] if is_cover or not claim.strip() else claim
        if len(title) > 120:
            self._warning("title_too_long", slide_id, "Title exceeds 120 characters", length=len(title))
        old_title = slide.shapes.title
        if self.base_mode != "edit" or old_title is None or old_title.text != title:
            self._set_title(slide, title)
        self._set_body(slide, spec, slide_id, "plan.slides[{}]".format(slide_index))

        evidence_index = {item["evidence_id"]: item for item in spec.get("evidence", [])}
        mapped_elements = []
        for element in spec.get("elements", []):
            mapped = copy.deepcopy(element)
            kind = element["kind"]
            if kind == "text":
                self._add_text_element(prs, slide, element)
            elif kind == "image":
                asset = self._add_image_element(slide, spec, element, evidence_index)
                mapped["locator"] = asset["locator"]
                mapped["asset"] = {key: value for key, value in asset.items() if key not in {"slide_id", "element_id"}}
            elif kind == "table":
                self._add_table_element(slide, element)
            else:
                raise RuntimeError("Internal error: unsupported element kind")
            mapped_elements.append(mapped)
        self._add_citations(prs, slide, spec, slide_id)

        notes = result_notes(spec)
        # This property targets only the notes body placeholder; slide image,
        # slide number and other notes placeholders are not cleared.
        slide.notes_slide.notes_text_frame.text = notes
        record = {
            "slide_id": slide_id,
            "title": title,
            "claim_id": spec.get("claim_id", ""),
            "claim": claim,
            "bullets": self._bullets(spec, "slide {}".format(slide_id)),
            "evidence": copy.deepcopy(spec.get("evidence", [])),
            "citations": list(spec.get("citations", [])),
            "elements": mapped_elements,
            "notes": notes,
        }
        if "result_claims" in spec:
            record["result_claims"] = copy.deepcopy(spec["result_claims"])
        if self.base_mode == "edit":
            record["base_slide"] = spec["base_slide"]
            record.pop("unmodified_base_slide", None)
        self._slide_records[slide.slide_id] = record

    def _register_box(self, slide_id: str, element_id: str, box: Tuple[float, float, float, float]) -> None:
        x, y, w, h = box
        for other_id, other in self._explicit_boxes.setdefault(slide_id, []):
            ox, oy, ow, oh = other
            overlap_w = min(x + w, ox + ow) - max(x, ox)
            overlap_h = min(y + h, oy + oh) - max(y, oy)
            if overlap_w > 0.01 and overlap_h > 0.01 and overlap_w * overlap_h > 0.002:
                self._warning(
                    "element_overlap",
                    slide_id,
                    "Elements {} and {} overlap; review visual intent".format(other_id, element_id),
                    elements=[other_id, element_id],
                    overlap_square_inches=round(overlap_w * overlap_h, 4),
                )
        self._explicit_boxes[slide_id].append((element_id, box))

    def _style_text_frame(self, text_frame: Any, size: float, bold: Optional[bool] = None, color: Optional[str] = None) -> None:
        text_frame.word_wrap = True
        text_frame.auto_size = MSO_AUTO_SIZE.NONE
        for paragraph in text_frame.paragraphs:
            paragraph.space_before = Pt(0)
            paragraph.space_after = Pt(0)
            for run in paragraph.runs:
                run.font.size = Pt(size)
                if self.design["font_family"] is not None:
                    run.font.name = self.design["font_family"]
                if bold is not None:
                    run.font.bold = bold
                if color is not None:
                    run.font.color.rgb = RGBColor.from_string(color.lstrip("#"))

    def _set_title(self, slide: Any, title: str) -> None:
        shape = slide.shapes.title
        if shape is not None and not shape.has_text_frame:
            shape = None
        if shape is None:
            width = max(0.5, self.slide_width - 1.2)
            shape = slide.shapes.add_textbox(Inches(0.6), Inches(0.35), Inches(width), Inches(0.85))
        text_frame = shape.text_frame
        text_frame.clear()
        text_frame.text = title
        self._style_text_frame(text_frame, self.design["title_font_size"])
        if self.plan.get("align_title_left"):
            from pptx.enum.text import PP_ALIGN
            for par in text_frame.paragraphs:
                par.alignment = PP_ALIGN.LEFT

    def _find_body_placeholder(self, slide: Any):
        placeholders = sorted(slide.placeholders, key=lambda shape: shape.placeholder_format.idx)
        for shape in placeholders:
            if shape.placeholder_format.type in {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT} and shape.has_text_frame:
                return shape
        return None

    def _set_body(self, slide: Any, spec: Mapping[str, Any], slide_id: str, label: str) -> None:
        if "bullets" not in spec:
            return
        bullets = self._bullets(spec, label)
        shape = self._find_body_placeholder(slide)
        if self.base_mode=="edit" and shape is not None:
            if not bullets and not spec.get("clear_body"):
                return
            if shape.text.splitlines()==[b["text"] for b in bullets]:
                return
        if shape is None and bullets:
            x, y = 0.65, 1.4
            w, h = self.slide_width - 1.3, self.slide_height - 2.1
            if w <= 0 or h <= 0:
                raise ValueError("Slide {} has insufficient room for a body content box".format(slide_id))
            shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
            self._register_box(slide_id, "auto_body", (x, y, w, h))
        if shape is None:
            return
        text_frame = shape.text_frame
        text_frame.clear()
        using_placeholder = shape.is_placeholder
        for index, bullet in enumerate(bullets):
            paragraph = text_frame.paragraphs[0] if index == 0 else text_frame.add_paragraph()
            paragraph.text = bullet["text"]
            paragraph.level = bullet["level"]
            if not using_placeholder:
                self._set_explicit_bullet(paragraph, bullet["level"])
        self._style_text_frame(text_frame, self.design["body_font_size"])

    @staticmethod
    def _set_explicit_bullet(paragraph: Any, level: int) -> None:
        p_pr = paragraph._p.get_or_add_pPr()
        for child in list(p_pr):
            if child.tag.rsplit("}", 1)[-1] in {"buNone", "buChar", "buAutoNum", "buBlip"}:
                p_pr.remove(child)
        p_pr.set("marL", str(228600 + level * 228600))
        p_pr.set("indent", str(-171450))
        bullet = OxmlElement("a:buChar")
        bullet.set("char", "•" if level % 2 == 0 else "–")
        p_pr.append(bullet)

    def _content_and_caption_height(self, element: Mapping[str, Any], h: float, label: str) -> Tuple[float, Optional[float], float]:
        if "caption" not in element:
            return h, None, 0.0
        caption_size = _finite_number(
            element.get("caption_font_size", self.design["caption_font_size"]), label + ".caption_font_size", positive=True
        )
        caption_height = max(0.26, caption_size * 1.35 / 72.0)
        gap = 0.04
        content_height = h - caption_height - gap
        if content_height <= 0.1:
            raise ValueError(label + " has insufficient height for content and visible caption")
        return content_height, caption_height, gap

    def _add_caption(self, slide: Any, element: Mapping[str, Any], x: float, y: float, w: float, h: float, label: str) -> None:
        if "caption" not in element:
            return
        content_height, caption_height, gap = self._content_and_caption_height(element, h, label)
        caption_size = element.get("caption_font_size", self.design["caption_font_size"])
        shape = slide.shapes.add_textbox(
            Inches(x), Inches(y + content_height + gap), Inches(w), Inches(caption_height)
        )
        shape.text_frame.text = element["caption"]
        self._style_text_frame(shape.text_frame, float(caption_size))

    def _add_text_element(self, prs: Any, slide: Any, element: Mapping[str, Any]) -> None:
        x, y, w, h = self._box(element, "text element")
        shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        shape.text_frame.text = element["text"]
        role = element.get("role", "text")
        default_size = self.design["citation_font_size"] if role == "citation" else self.design["body_font_size"]
        size = _finite_number(element.get("font_size", default_size), "text element font_size", positive=True)
        self._style_text_frame(
            shape.text_frame,
            size,
            bold=element.get("bold"),
            color=element.get("color"),
        )

    def _add_table_element(self, slide: Any, element: Mapping[str, Any]) -> None:
        label = "table element {}".format(element["element_id"])
        x, y, w, h = self._box(element, label)
        content_height, _, _ = self._content_and_caption_height(element, h, label)
        rows = element["rows"]
        row_count = len(rows)
        col_count = len(rows[0])
        graphic_frame = slide.shapes.add_table(
            row_count, col_count, Inches(x), Inches(y), Inches(w), Inches(content_height)
        )
        table = graphic_frame.table
        widths = element.get("col_widths")
        if widths is None:
            widths = [1.0] * col_count
        total_width = int(Inches(w))
        width_sum = float(sum(widths))
        emus = [max(1, int(total_width * float(width) / width_sum)) for width in widths]
        difference = total_width - sum(emus)
        emus[-1] += difference
        if emus[-1] <= 0:
            raise ValueError(label + " is too narrow for its requested columns")
        for column, width_emu in zip(table.columns, emus):
            column.width = width_emu
        font_size = _finite_number(element.get("font_size", self.design["body_font_size"]), label + ".font_size", positive=True)
        for row_index, row in enumerate(rows):
            for col_index, raw_cell in enumerate(row):
                cell_text = raw_cell if isinstance(raw_cell, str) else ("" if raw_cell is None else str(raw_cell))
                cell = table.cell(row_index, col_index)
                cell.text = cell_text
                from pptx.enum.text import MSO_ANCHOR
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                self._style_text_frame(cell.text_frame, font_size)
        self._add_caption(slide, element, x, y, w, h, label)

    def _add_image_element(self, slide: Any, spec: Mapping[str, Any], element: Mapping[str, Any], evidence_index: Mapping[str, Any]) -> dict:
        if "panel_views" in element:
            asset = add_panel_views(self, slide, spec, element, evidence_index)
            self.assets.append(asset)
            return asset
        label = "slide {} image {}".format(spec["slide_id"], element["element_id"])
        x, y, w, h = self._box(element, label)
        content_height, _, _ = self._content_and_caption_height(element, h, label)
        source, source_path = self._resolve_source(element["source_id"])
        page = _pdf_page(element["pdf_page"], source, label + ".pdf_page")
        locator = self._image_locator(element, spec.get("evidence", []), label)
        if element.get("direct_path") is not None and element.get("direct_path") != "":
            image_path = self._resolve_direct_image(element["direct_path"], label + ".direct_path")
            asset = self._direct_asset_details(image_path, spec["slide_id"], element, page, locator)
            if "bbox_normalized" in element:
                self._warning(
                    "direct_path_ignores_bbox",
                    spec["slide_id"],
                    "Image {} uses direct_path; bbox_normalized is not used for cropping".format(element["element_id"]),
                    element_id=element["element_id"],
                )
        else:
            image_path, pixel_bbox, pixel_size = self._crop_pdf_asset(
                source_path, source, spec["slide_id"], element, page, dpi=element.get("render_dpi", 180)
            )
            asset = {
                "slide_id": spec["slide_id"],
                "element_id": element["element_id"],
                "kind": "image",
                "mode": "pdf_crop",
                "path": _relative_posix(image_path, self.work_dir),
                "path_relative_to": "work_dir",
                "source_id": element["source_id"],
                "pdf_page": page,
                "locator": locator,
                "bbox_normalized": list(element["bbox_normalized"]),
                "pixel_bbox": list(pixel_bbox),
                "pixel_size": list(pixel_size),
                "render_dpi": element.get("render_dpi", 180),
            }
        picture = self._add_picture_contain(slide, image_path, x, y, w, content_height)
        alt_text = "Source: {}; PDF page: {}; Locator: {}".format(element["source_id"], page, locator)
        picture._element.nvPicPr.cNvPr.set("descr", _text(alt_text, label + " alt description", allow_empty=False))
        self._add_caption(slide, element, x, y, w, h, label)
        self.assets.append(asset)
        return asset

    def _direct_asset_details(
        self, image_path: Path, slide_id: str, element: Mapping[str, Any], page: int, locator: str
    ) -> dict:
        try:
            with Image.open(image_path) as image:
                image.load()
                if image.format != "PNG":
                    raise ValueError("direct_path must contain a PNG image: {}".format(image_path))
                pixel_size = image.size
        except ValueError:
            raise
        except (OSError, Image.UnidentifiedImageError) as exc:
            raise RuntimeError("Cannot read direct PNG {}: {}".format(image_path, exc)) from exc
        if _inside(image_path, self.work_dir):
            path = _relative_posix(image_path, self.work_dir)
            relative_to = "work_dir"
        else:
            path = _relative_posix(image_path, self.input_root)
            relative_to = "input_root"
        return {
            "slide_id": slide_id,
            "element_id": element["element_id"],
            "kind": "image",
            "mode": "direct_png",
            "path": path,
            "path_relative_to": relative_to,
            "source_id": element["source_id"],
            "pdf_page": page,
            "locator": locator,
            "pixel_size": [int(pixel_size[0]), int(pixel_size[1])],
            "cropped": False,
        }

    @staticmethod
    def _add_picture_contain(slide: Any, path: Path, x: float, y: float, w: float, h: float):
        try:
            with Image.open(path) as image:
                pixel_width, pixel_height = image.size
        except (OSError, Image.UnidentifiedImageError) as exc:
            raise RuntimeError("Cannot inspect image dimensions for {}: {}".format(path, exc)) from exc
        if pixel_width <= 0 or pixel_height <= 0:
            raise ValueError("Image has invalid pixel dimensions: {}".format(path))
        scale = min(w / float(pixel_width), h / float(pixel_height))
        draw_w = pixel_width * scale
        draw_h = pixel_height * scale
        draw_x = x + (w - draw_w) / 2.0
        draw_y = y + (h - draw_h) / 2.0
        try:
            return slide.shapes.add_picture(
                str(path), Inches(draw_x), Inches(draw_y), width=Inches(draw_w), height=Inches(draw_h)
            )
        except (OSError, ValueError, pptx.exceptions.PythonPptxError) as exc:
            raise RuntimeError("Cannot insert image {}: {}".format(path, exc)) from exc

    def _crop_pdf_asset(
        self, source_path: Path, source: Mapping[str, Any], slide_id: str, element: Mapping[str, Any], page: int,
        dpi: Optional[int] = None,
    ) -> Tuple[Path, Tuple[int, int, int, int], Tuple[int, int]]:
        bbox = self._validate_bbox(element["bbox_normalized"], "image bbox_normalized")
        dpi = validate_crop_dpi(180 if dpi is None else dpi, "source crop render_dpi")
        executable = self._pdftoppm()
        identity = {
            "source_sha256": source["sha256"].lower(),
            "page": page,
            "bbox": bbox,
            "slide_id": slide_id,
            "element_id": element["element_id"],
            "render_dpi": dpi,
        }
        token = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]
        safe_slide = _IDENTIFIER_SAFE.sub("_", slide_id).strip("._") or "slide"
        safe_element = _IDENTIFIER_SAFE.sub("_", element["element_id"]).strip("._") or "image"
        stem = "{}_{}_{}".format(safe_slide[:60], safe_element[:60], token)
        render_prefix = self.assets_dir / (".full_" + token)
        rendered_path = self.assets_dir / (".full_" + token + ".png")
        cropped_path = self.assets_dir / (stem + ".png")
        command = [
            executable,
            "-f",
            str(page),
            "-l",
            str(page),
            "-singlefile",
            "-png",
            "-r",
            str(dpi),
            str(source_path),
            str(render_prefix),
        ]
        try:
            completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError("pdftoppm failed to start or timed out for {} page {}: {}".format(source_path, page, exc)) from exc
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "unknown pdftoppm error").strip()
            raise RuntimeError("pdftoppm returned {} for {} page {}: {}".format(completed.returncode, source_path, page, detail))
        if not rendered_path.is_file():
            raise RuntimeError("pdftoppm did not create expected PNG {}".format(rendered_path))

        try:
            with Image.open(rendered_path) as rendered:
                rendered.load()
                width, height = rendered.size
                left = max(0, min(width, int(math.floor(bbox[0] * width))))
                top = max(0, min(height, int(math.floor(bbox[1] * height))))
                right = max(0, min(width, int(math.ceil(bbox[2] * width))))
                bottom = max(0, min(height, int(math.ceil(bbox[3] * height))))
                if right <= left or bottom <= top:
                    raise ValueError("Normalized crop has no actual pixel boundary on rendered PDF page")
                cropped = rendered.crop((left, top, right, bottom))
                cropped.save(cropped_path, format="PNG")
                pixel_size = cropped.size
        except ValueError:
            raise
        except (OSError, Image.UnidentifiedImageError) as exc:
            raise RuntimeError("Cannot crop rendered PDF page {}: {}".format(rendered_path, exc)) from exc
        finally:
            try:
                rendered_path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise RuntimeError("Cannot remove intermediate full-page render {}: {}".format(rendered_path, exc)) from exc
        return cropped_path, (left, top, right, bottom), pixel_size

    def _pdftoppm(self) -> str:
        if self._pdftoppm_path is None:
            executable = shutil.which("pdftoppm")
            if executable is None:
                raise RuntimeError("pdftoppm is required for PDF image cropping but was not found on PATH")
            self._pdftoppm_path = executable
        return self._pdftoppm_path

    def _add_citations(self, prs: Any, slide: Any, spec: Mapping[str, Any], slide_id: str) -> None:
        citations = spec.get("citations", [])
        if not citations:
            return
        line_count = sum(max(1, citation.count("\n") + 1) for citation in citations)
        line_height = self.design["citation_font_size"] * 1.3 / 72.0
        height = max(0.3, 0.1 + line_count * line_height)
        x = 0.55
        w = self.slide_width - 1.1
        y = min(self.slide_height-.15,float(spec.get("source_bottom",self.slide_height)))-height
        if w <= 0 or y < 0:
            raise ValueError("Slide {} citations do not fit visibly within slide bounds".format(slide_id))
        box = (x, y, w, height)
        self._register_box(slide_id, "auto_citations", box)
        shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(height))
        text_frame = shape.text_frame
        text_frame.clear()
        for index, citation in enumerate(citations):
            paragraph = text_frame.paragraphs[0] if index == 0 else text_frame.add_paragraph()
            paragraph.text = citation
        self._style_text_frame(text_frame, self.design["citation_font_size"])

    def _software_versions(self) -> dict:
        pdftoppm_version = "unavailable"
        executable = shutil.which("pdftoppm")
        if executable is not None:
            try:
                completed = subprocess.run([executable, "-v"], capture_output=True, text=True, timeout=15, check=False)
                if completed.returncode == 0:
                    output = (completed.stderr or completed.stdout).strip()
                    pdftoppm_version = output.splitlines()[0] if output else "available (version not reported)"
            except (OSError, subprocess.SubprocessError):
                pdftoppm_version = "available (version query failed)"
        return {
            "python": platform.python_version(),
            "python-pptx": pptx.__version__,
            "Pillow": PIL.__version__,
            "pdftoppm": pdftoppm_version,
        }


def speaker_notes_markdown(case_id: str, ordered_records: Sequence[Mapping[str, Any]]) -> str:
    """Shared real-notes serializer for a faithful delivery-title edit."""
    lines = ["# Speaker notes", "", "case_id: {}".format(case_id), ""]
    for position, record in enumerate(ordered_records, start=1):
        title = _safe_notes_heading(str(record.get("title", ""))) or "(untitled)"
        lines.extend(["## Slide {} — {}".format(record.get("position", position), title), "", "slide_id: {}".format(record.get("slide_id", "")), "", record.get("notes", ""), ""])
    return "\n".join(lines)


def build(plan: dict, manifest: dict, work_dir: Path, out_dir: Path) -> dict:
    """Build a PPTX and its audit files, returning paths, assets and warnings.

    Input/schema problems raise ValueError.  File, package, or external
    rasterizer failures raise RuntimeError.  Returned deck and generated asset
    paths are relative to out_dir and work_dir respectively (direct assets may
    instead identify input_root in path_relative_to).
    """
    return _DeckBuilder(plan, manifest, Path(work_dir), Path(out_dir)).run()


def _build_with_manifest_path(plan: dict, manifest: dict, work_dir: Path, out_dir: Path, manifest_path: Path) -> dict:
    return _DeckBuilder(plan, manifest, Path(work_dir), Path(out_dir), manifest_path=manifest_path).run()


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build an evidence-mapped academic PPTX from JSON plans.")
    parser.add_argument("--plan", required=True, type=Path, help="UTF-8 paper-deck-plan/v1 JSON")
    parser.add_argument("--manifest", required=True, type=Path, help="UTF-8 input manifest JSON")
    parser.add_argument("--work", required=True, type=Path, help="Work directory for rasterized assets")
    parser.add_argument("--out", required=True, type=Path, help="Output directory for the four deliverables")
    args = parser.parse_args(argv)
    plan_path = args.plan.expanduser().resolve()
    manifest_path = args.manifest.expanduser().resolve()
    plan = _json_load(plan_path)
    manifest = _json_load(manifest_path)
    result = _build_with_manifest_path(plan, manifest, args.work, args.out, manifest_path)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError) as exc:
        print("deck_builder error: {}".format(exc), file=sys.stderr)
        raise SystemExit(2)
