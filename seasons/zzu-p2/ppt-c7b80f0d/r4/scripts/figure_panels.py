#!/usr/bin/env python3
"""Optional source-panel views and retrieval bindings for deck_builder.

This module performs cropping and geometry bookkeeping only.  It does not OCR a
panel, digitize a plotted value, detect a legend, or infer uncertainty.  Authors
must inspect the original page and the actual rendered slide.  The generated
notes are explicitly an author-declared retrieval map, not independent source
verification.  No installed paths or paper-specific values are embedded here.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Mapping

from PIL import Image


READOUT_ROLES = (
    "series",
    "axes",
    "direction",
    "uncertainty",
    "comparison_scope",
    "source_context",
)
VIEW_ROLES = {"overview", "detail", "legend"}
VIEW_FIELDS = {
    "view_id", "role", "bbox_normalized", "x", "y", "w", "h", "caption",
    "caption_font_size", "locator", "source_id", "pdf_page", "render_dpi",
}


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(label + " must be a non-empty string")
    value.encode("utf-8")
    for char in value:
        if ord(char) < 32 and char not in {"\t", "\n", "\r"}:
            raise ValueError(label + " contains an XML-incompatible control character")
    return value


def _dpi(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not (120 <= value <= 360):
        raise ValueError(label + " must be an integer from 120 to 360")
    return value


def _inside(value: Mapping[str, Any], builder: Any, label: str) -> tuple:
    box = builder._box(value, label)
    x, y, w, h = box
    if x + w > builder.slide_width + 1e-6 or y + h > builder.slide_height + 1e-6:
        raise ValueError(label + " exceeds the actual slide canvas")
    return box


def validate_panel_element(builder: Any, slide: Mapping[str, Any], element: Mapping[str, Any], evidence: Any, label: str) -> None:
    """Validate strict panel-mode and its real native-text readout bindings."""
    views = element.get("panel_views")
    if not isinstance(views, list) or len(views) < 2:
        raise ValueError(label + ".panel_views needs at least an overview and one detail view")
    if "bbox_normalized" in element or "direct_path" in element:
        raise ValueError(label + " cannot mix panel_views with an ordinary source bbox or direct_path")
    if "caption" in element:
        raise ValueError(label + ".caption belongs on each panel view, not on the panel-view container")
    _dpi(element.get("render_dpi", 240), label + ".render_dpi")
    ids = set()
    role_counts = {"overview": 0, "detail": 0, "legend": 0}
    for index, view in enumerate(views):
        view_label = "{}.panel_views[{}]".format(label, index)
        if not isinstance(view, dict):
            raise ValueError(view_label + " must be an object")
        unknown = set(view) - VIEW_FIELDS
        if unknown:
            raise ValueError(view_label + " contains unsupported fields: " + ", ".join(sorted(unknown)))
        view_id = _text(view.get("view_id"), view_label + ".view_id")
        if view_id in ids:
            raise ValueError(view_label + " repeats view_id " + view_id)
        ids.add(view_id)
        role = view.get("role")
        if role not in VIEW_ROLES:
            raise ValueError(view_label + ".role must be overview, detail, or legend")
        role_counts[role] += 1
        source_id = view.get("source_id", element.get("source_id"))
        source, _ = builder._resolve_source(source_id)
        page = view.get("pdf_page", element.get("pdf_page"))
        builder._validate_bbox(view.get("bbox_normalized"), view_label + ".bbox_normalized")
        _dpi(view.get("render_dpi", element.get("render_dpi", 240)), view_label + ".render_dpi")
        if source.get("kind") != "pdf":
            raise ValueError(view_label + " panel cropping needs a PDF source")
        # The same physical-page limits as ordinary source images apply.
        from deck_builder import _pdf_page
        _pdf_page(page, source, view_label + ".pdf_page")
        _inside(view, builder, view_label)
        caption = _text(view.get("caption"), view_label + ".caption")
        caption_element = {
            "h": view["h"],
            "caption": caption,
            "caption_font_size": view.get("caption_font_size", builder.design["caption_font_size"]),
        }
        builder._content_and_caption_height(caption_element, view["h"], view_label)
    if role_counts["overview"] < 1 or role_counts["detail"] < 1:
        raise ValueError(label + " needs at least one overview and one detail view; magnification alone is not full context")

    evidence_ids = {item.get("evidence_id") for item in evidence}
    context_ids = element.get("context_evidence_ids")
    if not isinstance(context_ids, list) or not context_ids:
        raise ValueError(label + ".context_evidence_ids must name the local figure/caption/condition evidence")
    parent_refs = element.get("evidence_ids", [])
    for position, evidence_id in enumerate(context_ids):
        item = _text(evidence_id, "{}.context_evidence_ids[{}]".format(label, position))
        if item not in evidence_ids or item not in parent_refs:
            raise ValueError(label + ".context_evidence_ids must be registered slide evidence and included in evidence_ids")

    bindings = element.get("readout_bindings")
    if not isinstance(bindings, dict) or set(bindings) != set(READOUT_ROLES):
        raise ValueError(label + ".readout_bindings must bind exactly: " + ", ".join(READOUT_ROLES))
    text_elements = {
        item.get("element_id"): item for item in slide.get("elements", []) if isinstance(item, dict) and item.get("kind") == "text"
    }
    bound_ids = set()
    for role in READOUT_ROLES:
        element_id = _text(bindings.get(role), label + ".readout_bindings." + role)
        target = text_elements.get(element_id)
        if target is None or not str(target.get("text", "")).strip():
            raise ValueError(label + ".readout_bindings." + role + " must identify a native non-empty text element, not an image or hidden note")
        if element_id in bound_ids:
            raise ValueError(label + " must use separate native text elements for each readout role")
        bound_ids.add(element_id)

    readback = element.get("panel_readback")
    if not isinstance(readback, dict) or set(readback) != set(READOUT_ROLES):
        raise ValueError(label + ".panel_readback must state exactly: " + ", ".join(READOUT_ROLES))
    for role in READOUT_ROLES:
        _text(readback.get(role), label + ".panel_readback." + role)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def add_panel_views(builder: Any, slide: Any, spec: Mapping[str, Any], element: Mapping[str, Any], evidence_index: Mapping[str, Any]) -> dict:
    """Render declared source crops without compositing or redrawing their values."""
    records = []
    root_locator = builder._image_locator(element, spec.get("evidence", []), "panel figure")
    for view in element["panel_views"]:
        view_label = "slide {} panel {}".format(spec["slide_id"], view["view_id"])
        source_id = view.get("source_id", element["source_id"])
        page = view.get("pdf_page", element["pdf_page"])
        source, source_path = builder._resolve_source(source_id)
        dpi = view.get("render_dpi", element.get("render_dpi", 240))
        asset_element = {"element_id": element["element_id"] + "__" + view["view_id"], "bbox_normalized": view["bbox_normalized"]}
        image_path, pixel_bbox, pixel_size = builder._crop_pdf_asset(
            source_path, source, spec["slide_id"], asset_element, page, dpi=dpi
        )
        x, y, w, h = _inside(view, builder, view_label)
        content_height, _, _ = builder._content_and_caption_height(view, h, view_label)
        builder._register_box(spec["slide_id"], view_label, (x, y, w, h))
        picture = builder._add_picture_contain(slide, image_path, x, y, w, content_height)
        locator = view.get("locator") or (root_locator + " | " + view["view_id"])
        alt_text = "Source: {}; PDF page: {}; Locator: {}".format(source_id, page, locator)
        picture._element.nvPicPr.cNvPr.set("descr", alt_text)
        builder._add_caption(slide, view, x, y, w, h, view_label)
        records.append({
            "view_id": view["view_id"],
            "role": view["role"],
            "source_id": source_id,
            "pdf_page": page,
            "source_sha256": source["sha256"].lower(),
            "locator": locator,
            "bbox_normalized": list(view["bbox_normalized"]),
            "pixel_bbox": list(pixel_bbox),
            "pixel_size": list(pixel_size),
            "render_dpi": dpi,
            "path": image_path.relative_to(builder.work_dir).as_posix(),
            "path_relative_to": "work_dir",
            "crop_sha256": _sha256(image_path),
            "caption": view["caption"],
            "requested_box_inches": [x, y, w, h],
            "actual_picture_box_inches": [
                round(picture.left / 914400, 5), round(picture.top / 914400, 5),
                round(picture.width / 914400, 5), round(picture.height / 914400, 5),
            ],
        })
    overview = next(item for item in records if item["role"] == "overview")
    parent_dpi = element.get("render_dpi", 240)
    return {
        "slide_id": spec["slide_id"],
        "element_id": element["element_id"],
        "kind": "image",
        "mode": "pdf_panel_views",
        "path": overview["path"],
        "path_relative_to": "work_dir",
        "source_id": element["source_id"],
        "pdf_page": element["pdf_page"],
        "source_sha256": element_source_sha(builder, element["source_id"]),
        "locator": overview["locator"],
        "render_dpi": parent_dpi,
        "bbox_normalized": overview["bbox_normalized"],
        "pixel_bbox": overview["pixel_bbox"],
        "pixel_size": overview["pixel_size"],
        "panel_views": records,
        "readout_bindings": dict(element["readout_bindings"]),
        "panel_readback": dict(element["panel_readback"]),
        "context_evidence_ids": list(element["context_evidence_ids"]),
        "visual_review_required": True,
        "not_inferred_or_redrawn": "No graph point or uncertainty is estimated from pixels. Original crops remain raster images.",
    }


def element_source_sha(builder: Any, source_id: str) -> str:
    return str(builder.sources[source_id]["sha256"]).lower()


def _declared_root_locator(element: Mapping[str, Any], evidence: Any) -> str:
    if element.get("locator"):
        return str(element["locator"])
    linked = [item for item in evidence if item.get("evidence_id") in element.get("evidence_ids", [])]
    matching = [item for item in linked if item.get("source_id") == element.get("source_id") and item.get("pdf_page") == element.get("pdf_page")]
    if not (matching or linked):
        raise ValueError("Panel figure needs an explicit locator or linked evidence for exact source recovery")
    return str((matching or linked)[0]["locator"])


def panel_notes(spec: Mapping[str, Any]) -> str:
    """Append retrieval context without changing legacy notes when absent."""
    panel_elements = [
        element for element in spec.get("elements", [])
        if isinstance(element, dict) and element.get("panel_views") is not None
    ]
    if not panel_elements:
        return ""
    lines = [
        "Figure-panel retrieval (author-declared map; not independent verification or text to read aloud in full)",
        "The complete source overview defines context. Detail views enlarge the identified source panel only; they do not redraw data or prove readability. Compare the actual rendered slide with the original page. Source figures remain raster; native explanatory text is editable.",
    ]
    for element in panel_elements:
        root_locator = _declared_root_locator(element, spec.get("evidence", []))
        lines.append("Panel element {}: {}".format(spec.get("slide_id", ""), element["element_id"]))
        for view in element["panel_views"]:
            lines.append(
                "- {role} {view_id}: {locator}; physical PDF page {page}; {caption}".format(
                    role=view["role"], view_id=view["view_id"], locator=view.get("locator") or (root_locator + " | " + view["view_id"]),
                    page=view.get("pdf_page", element["pdf_page"]), caption=view["caption"],
                )
            )
        for role in READOUT_ROLES:
            lines.append("- {} [{}]: {}".format(role, element["readout_bindings"][role], element["panel_readback"][role]))
        lines.append("- source context evidence IDs on this slide: " + ", ".join(element["context_evidence_ids"]))
    return "\n".join(lines)


def verify_panel_assets(spec: Mapping[str, Any], record: Mapping[str, Any], work_dir: Path, slide_shapes: Any, sources: Mapping[str, Any]) -> list:
    """Recheck declared panel mappings and their actual PNG files, not semantics."""
    errors = []
    declarations = spec.get("elements", [])
    mappings = record.get("elements", [])
    texts = [shape.text for shape in slide_shapes if getattr(shape, "has_text_frame", False)]
    alt_descriptions = []
    for shape in slide_shapes:
        try:
            if getattr(shape._element, "nvPicPr", None) is not None:
                value = shape._element.nvPicPr.cNvPr.get("descr", "")
                if value:
                    alt_descriptions.append(value)
        except Exception:
            pass
    for original, mapped in zip(declarations, mappings):
        if original.get("kind") != "image" or "panel_views" not in original:
            continue
        asset = mapped.get("asset", {})
        views = original["panel_views"]
        produced = asset.get("panel_views", [])
        if asset.get("mode") != "pdf_panel_views" or not isinstance(produced, list):
            errors.append({"code": "panel_asset_mode_missing", "message": "Panel image lacks its actual pdf_panel_views asset record", "category": "structure"})
            continue
        if len(produced) != len(views):
            errors.append({"code": "panel_view_count_mismatch", "message": "Declared and generated panel-view counts differ", "category": "structure"})
            continue
        if len({view.get("view_id") for view in views}) != len(views):
            errors.append({"code": "panel_view_id_duplicate", "message": "Panel view identifiers must be unique", "category": "structure"})
        locator_root = _declared_root_locator(original, record.get("evidence", []))
        for declaration, generated in zip(views, produced):
            prefix = "Panel " + str(declaration.get("view_id"))
            source_id = declaration.get("source_id", original["source_id"])
            page = declaration.get("pdf_page", original["pdf_page"])
            dpi = declaration.get("render_dpi", original.get("render_dpi", 240))
            expected_locator = declaration.get("locator") or (locator_root + " | " + declaration["view_id"])
            expected_pairs = {
                "view_id": declaration["view_id"], "role": declaration["role"],
                "bbox_normalized": declaration["bbox_normalized"], "caption": declaration["caption"],
                "source_id": source_id, "pdf_page": page, "render_dpi": dpi, "locator": expected_locator,
            }
            for field, value in expected_pairs.items():
                if generated.get(field) != value:
                    errors.append({"code": "panel_declared_mapping_mismatch", "message": prefix + " differs on " + field, "category": "structure"})
            source = sources.get(source_id)
            if source is None or generated.get("source_sha256") != str(source.get("sha256", "")).lower():
                errors.append({"code": "panel_source_hash_mismatch", "message": prefix + " does not match the actual registered PDF source hash", "category": "scientific"})
            elif not (1 <= page <= source.get("pdf_pages", 0)):
                errors.append({"code": "panel_source_page_mismatch", "message": prefix + " has an invalid physical page", "category": "scientific"})
            expected_alt = "Source: {}; PDF page: {}; Locator: {}".format(source_id, page, expected_locator)
            if expected_alt not in alt_descriptions:
                errors.append({"code": "panel_source_alt_mismatch", "message": prefix + " lacks its expected visible-object source description", "category": "structure"})
            try:
                path = Path(generated["path"])
                if generated.get("path_relative_to") != "work_dir" or path.is_absolute():
                    raise ValueError("Panel asset must be a relative work_dir path")
                path = (work_dir / path).resolve()
                path.relative_to(work_dir.resolve())
                if _sha256(path) != generated["crop_sha256"]:
                    raise ValueError("Actual panel crop SHA-256 differs from the build record")
                with Image.open(path) as image:
                    if image.format != "PNG" or list(image.size) != generated["pixel_size"]:
                        raise ValueError("Actual panel crop format or dimensions differ from its record")
                    image.verify()
            except (KeyError, TypeError, ValueError, OSError) as exc:
                errors.append({"code": "panel_crop_asset_invalid", "message": prefix + ": " + str(exc), "category": "structure"})
            if declaration["caption"] not in texts:
                errors.append({"code": "panel_caption_not_visible", "message": prefix + " caption is not present in real visible slide text", "category": "structure"})
        bindings = original.get("readout_bindings", {})
        by_id = {item.get("element_id"): item for item in declarations}
        if not isinstance(bindings, dict) or set(bindings) != set(READOUT_ROLES) or set(original.get("panel_readback", {})) != set(READOUT_ROLES):
            errors.append({"code": "panel_readout_schema_invalid", "message": "Panel readout must contain all six declared retrieval roles", "category": "structure"})
        else:
            used_ids = set()
            for role in READOUT_ROLES:
                target = by_id.get(bindings.get(role))
                if target is None or target.get("kind") != "text" or target.get("text") not in texts:
                    errors.append({"code": "panel_readout_native_binding_missing", "message": role + " is not bound to actual visible native text", "category": "structure"})
                if bindings.get(role) in used_ids:
                    errors.append({"code": "panel_readout_role_reused", "message": role + " must have a separate visible-text binding", "category": "structure"})
                used_ids.add(bindings.get(role))
                if not isinstance(original["panel_readback"].get(role), str) or not original["panel_readback"].get(role, "").strip():
                    errors.append({"code": "panel_readback_missing", "message": "Missing source-context readback for " + role, "category": "scientific"})
    return errors
