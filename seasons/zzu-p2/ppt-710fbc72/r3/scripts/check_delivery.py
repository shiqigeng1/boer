#!/usr/bin/env python3
"""Validate the final Harbor presentation delivery without claiming visual inspection."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

TOOL_VERSION = "3.0.0"
COMPLETE = {"complete", "completed"}
PARTIAL = {"partial", "failed"}
PATH_SUFFIXES = {".pptx", ".pdf", ".png", ".json", ".md", ".jsonl", ".txt"}


class DeliveryError(RuntimeError):
    pass


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise DeliveryError(f"Expected JSON object: {path}")
    return value


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def required_contract_fields(contract: Any) -> list[str]:
    if contract is None:
        return []
    if isinstance(contract, list):
        return [str(item) for item in contract if isinstance(item, (str, int))]
    if not isinstance(contract, dict):
        return []
    for key in ("fields", "properties"):
        fields = contract.get(key)
        if isinstance(fields, list):
            return [str(item.get("name")) if isinstance(item, dict) else str(item) for item in fields]
        if isinstance(fields, dict):
            required = contract.get("required")
            if isinstance(required, list):
                return [str(item) for item in required]
            return [name for name, rule in fields.items() if not isinstance(rule, dict) or rule.get("required", True)]
    if isinstance(contract.get("required"), list):
        return [str(item) for item in contract["required"]]
    controls = {"description", "type", "schema", "schema_version", "notes", "version"}
    return [str(key) for key in contract if key not in controls]


def nested_value(value: dict[str, Any], dotted: str) -> Any:
    current: Any = value
    for component in dotted.split("."):
        if not isinstance(current, dict) or component not in current:
            raise KeyError(dotted)
        current = current[component]
    return current


def artifact_strings(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, str) and Path(value).suffix.lower() in PATH_SUFFIXES:
        found.append(value)
    elif isinstance(value, list):
        for item in value:
            found.extend(artifact_strings(item))
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(artifact_strings(item))
    return found


def resolve_artifact(output_dir: Path, value: str) -> tuple[Path | None, str | None]:
    candidate = Path(value).expanduser()
    candidate = candidate.resolve() if candidate.is_absolute() else (output_dir / candidate).resolve()
    try:
        candidate.relative_to(output_dir)
    except ValueError:
        return None, f"Artifact path escapes output directory: {value}"
    if not candidate.is_file():
        return None, f"Artifact does not exist: {value}"
    return candidate, None


def add_error(errors: list[dict[str, Any]], code: str, detail: Any) -> None:
    errors.append({"code": code, "detail": detail})


def check_grayscale_manifest(
    manifest: dict[str, Any],
    output_dir: Path,
    primary_deck: Path | None,
    expected_numbers: list[int],
    status: str,
    errors: list[dict[str, Any]],
) -> None:
    gray = manifest.get("grayscale")
    if gray is None or not isinstance(gray, dict) or not gray.get("enabled") or status not in COMPLETE:
        return
    if manifest.get("deck_sha256") and gray.get("source_deck_sha256") != manifest["deck_sha256"]:
        add_error(errors, "grayscale_source_deck_hash_mismatch", gray.get("source_deck_sha256"))
    if primary_deck and gray.get("source_deck_sha256") != sha256_file(primary_deck):
        add_error(errors, "grayscale_not_bound_to_final_deck", str(primary_deck))
    if gray.get("source_deck_unchanged") is not True:
        add_error(errors, "grayscale_source_unchanged_not_verified", gray.get("source_deck_unchanged"))
    if gray.get("review_status") != "complete" or sorted(set(gray.get("reviewed_pages", []))) != expected_numbers:
        add_error(errors, "grayscale_visual_review_incomplete", {"review_status": gray.get("review_status"), "reviewed_pages": gray.get("reviewed_pages"), "expected": expected_numbers})
    pdf_path, error = resolve_artifact(output_dir, str(gray.get("pdf", "")))
    if error:
        add_error(errors, "grayscale_pdf_missing", error)
    elif not gray.get("pdf_sha256"):
        add_error(errors, "grayscale_pdf_hash_missing", gray.get("pdf"))
    elif gray["pdf_sha256"] != sha256_file(pdf_path):
        add_error(errors, "grayscale_pdf_hash_mismatch", gray.get("pdf"))
    pages = gray.get("pages")
    if not isinstance(pages, list) or len(pages) != len(expected_numbers):
        add_error(errors, "grayscale_page_records_mismatch", {"expected": len(expected_numbers), "actual": len(pages) if isinstance(pages, list) else None})
        return
    try:
        from PIL import Image
    except ImportError:
        add_error(errors, "grayscale_pixel_verifier_unavailable", "Pillow is required when claiming a checked native-grayscale delivery")
        return
    for index, page in enumerate(pages, start=1):
        if not isinstance(page, dict):
            add_error(errors, "grayscale_page_record_invalid", page)
            continue
        page_path, error = resolve_artifact(output_dir, str(page.get("png", "")))
        if error:
            add_error(errors, "grayscale_page_missing", error)
            continue
        if not page.get("sha256"):
            add_error(errors, "grayscale_page_hash_missing", page.get("png"))
        elif page["sha256"] != sha256_file(page_path):
            add_error(errors, "grayscale_page_hash_mismatch", page.get("png"))
        with Image.open(page_path) as image:
            nonmono = sum(1 for red, green, blue in image.convert("RGB").get_flattened_data() if red != green or green != blue)
        if nonmono or page.get("nonmonochromatic_pixels") != 0 or gray.get("all_pages_monochromatic") is not True:
            add_error(errors, "grayscale_page_not_monochromatic", {"page": index, "actual_nonmonochromatic_pixels": nonmono})
    commands = gray.get("commands")
    if not isinstance(commands, list):
        add_error(errors, "grayscale_print_settings_missing", "Expected actual Office export commands")
        return
    office_call = next((item for item in commands if isinstance(item, dict) and item.get("grayscale_settings")), None)
    if office_call is None:
        add_error(errors, "grayscale_print_settings_missing", "No readback of Office PrintColorType=2")
    else:
        if office_call["grayscale_settings"].get("requested_and_readback") != 2:
            add_error(errors, "grayscale_print_setting_mismatch", office_call["grayscale_settings"])
        if office_call.get("print_copy_sha256") != gray.get("source_deck_sha256") or office_call.get("source_unchanged") is not True:
            add_error(errors, "grayscale_print_copy_identity_failed", {"print_copy_sha256": office_call.get("print_copy_sha256"), "source_deck_sha256": gray.get("source_deck_sha256")})
    review_path, error = resolve_artifact(output_dir, str(gray.get("review_file", "")))
    if error:
        add_error(errors, "grayscale_review_file_missing", error)
    else:
        text = review_path.read_text(encoding="utf-8").lower()
        pending = ("# render review — pending", "| pending |", "visual_status: pending", "## cross-slide consistency — pending")
        if any(marker in text for marker in pending) or "visual_status: pass" not in text:
            add_error(errors, "grayscale_render_review_not_approved", str(review_path))


def check(case_path: Path, output_dir: Path) -> dict[str, Any]:
    case = load_json(case_path)
    output_dir = output_dir.resolve()
    result_path = output_dir / "result.json"
    result = load_json(result_path)
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    status = str(result.get("status", "")).lower()
    if status not in COMPLETE | PARTIAL:
        add_error(errors, "invalid_status", status)
    expected_case_id = case.get("case_id", case.get("id"))
    if expected_case_id is not None and result.get("case_id") != expected_case_id:
        add_error(errors, "case_id_mismatch", {"actual": result.get("case_id"), "expected": expected_case_id})
    for field in required_contract_fields(case.get("output_contract")):
        try:
            nested_value(result, field)
        except KeyError:
            add_error(errors, "missing_output_contract_field", field)
    for field in ("sources", "uncertainty", "changes"):
        if field not in result or not isinstance(result[field], list):
            add_error(errors, "missing_or_invalid_record_list", field)
    if status in PARTIAL and not result.get("uncertainty"):
        add_error(errors, "partial_without_limitations", "partial/failed results must explain unresolved limitations")

    resolved_files: dict[str, Path] = {}
    for value in artifact_strings(result.get("artifacts", {})):
        artifact, error = resolve_artifact(output_dir, value)
        if error:
            add_error(errors, "artifact_path", error)
        elif artifact:
            resolved_files[value] = artifact

    def baseline(name: str) -> dict[str, Any] | None:
        path = output_dir / name
        if not path.is_file():
            add_error(errors, "missing_required_file", name)
            return None
        try:
            return load_json(path)
        except Exception as exc:
            add_error(errors, "invalid_json", f"{name}: {exc}")
            return None

    audit = baseline("layout-audit.json")
    manifest = baseline("render-manifest.json")
    evidence = baseline("evidence-map.json")
    source_manifest = baseline("source-manifest.json")
    review_path = output_dir / "render-review.md"
    notes_path = output_dir / "speaker-notes.md"
    change_path = output_dir / "change-log.json"
    for path in (review_path, notes_path, change_path, output_dir / "template-report.json"):
        if not path.is_file():
            add_error(errors, "missing_required_file", path.name)

    primary_deck = next((path for path in resolved_files.values() if path.suffix.lower() == ".pptx"), None)
    primary_pdf = next((path for path in resolved_files.values() if path.suffix.lower() == ".pdf"), None)
    if primary_deck is None:
        candidates = sorted(output_dir.rglob("*.pptx"))
        primary_deck = candidates[0] if candidates else None
    if primary_pdf is None:
        candidates = sorted(output_dir.rglob("*.pdf"))
        primary_pdf = candidates[0] if candidates else None

    if status in COMPLETE:
        if primary_deck is None:
            add_error(errors, "missing_editable_pptx", "No .pptx under output directory")
        if primary_pdf is None:
            add_error(errors, "missing_pdf", "No .pdf under output directory")
    for label, path, magic in (("pptx", primary_deck, b"PK"), ("pdf", primary_pdf, b"%PDF")):
        if path is not None and path.is_file():
            with path.open("rb") as handle:
                if not handle.read(len(magic)).startswith(magic):
                    add_error(errors, f"invalid_{label}_signature", str(path))

    if audit:
        if audit.get("status") != "pass":
            add_error(errors, "layout_audit_not_passed", audit.get("status"))
        if audit.get("errors"):
            add_error(errors, "layout_audit_errors", audit["errors"])
        if status in COMPLETE and not audit.get("deck_sha256"):
            add_error(errors, "missing_audit_deck_hash", "Deck SHA-256 is required for a complete delivery")
        if primary_deck and audit.get("deck_sha256") and audit["deck_sha256"] != sha256_file(primary_deck):
            add_error(errors, "audit_deck_hash_mismatch", {"audit": audit.get("deck"), "primary": str(primary_deck)})
        for warning in audit.get("warnings", []):
            warnings.append({"source": "layout-audit.json", **warning} if isinstance(warning, dict) else {"source": "layout-audit.json", "warning": warning})

    slide_count = int(audit.get("slide_count", 0)) if audit else 0
    expected_numbers = list(range(1, slide_count + 1))
    if manifest:
        if manifest.get("render_status") != "pass":
            add_error(errors, "render_not_passed", manifest.get("render_status"))
        page_count = int(manifest.get("page_count", 0))
        if slide_count and page_count != slide_count:
            add_error(errors, "render_page_count_mismatch", {"render": page_count, "pptx": slide_count})
        if status in COMPLETE and not manifest.get("deck_sha256"):
            add_error(errors, "missing_render_deck_hash", "Deck SHA-256 is required for a complete render")
        if status in COMPLETE and not manifest.get("pdf_sha256"):
            add_error(errors, "missing_render_pdf_hash", "PDF SHA-256 is required for a complete render")
        if primary_deck and manifest.get("deck_sha256") and manifest["deck_sha256"] != sha256_file(primary_deck):
            add_error(errors, "render_deck_hash_mismatch", "Render hash does not match final PPTX; rerender after the last edit")
        if primary_pdf and manifest.get("pdf_sha256") and manifest["pdf_sha256"] != sha256_file(primary_pdf):
            add_error(errors, "render_pdf_hash_mismatch", "Manifest does not match final PDF")
        pages = manifest.get("pages")
        if not isinstance(pages, list):
            add_error(errors, "invalid_render_pages", "pages must be a list")
            pages = []
        if len(pages) != page_count:
            add_error(errors, "render_page_records_mismatch", {"records": len(pages), "page_count": page_count})
        page_numbers = sorted(int(page.get("slide_number", -1)) for page in pages if isinstance(page, dict))
        expected_numbers = list(range(1, page_count + 1))
        if page_numbers != expected_numbers:
            add_error(errors, "render_page_number_sequence", {"actual": page_numbers, "expected": expected_numbers})
        for page in pages:
            if not isinstance(page, dict):
                add_error(errors, "invalid_render_page_record", page)
                continue
            page_path, error = resolve_artifact(output_dir, str(page.get("png", "")))
            if error:
                add_error(errors, "render_page_missing", error)
                continue
            if status in COMPLETE and not page.get("sha256"):
                add_error(errors, "missing_render_page_hash", page.get("slide_number"))
            if page_path and page.get("sha256") and page["sha256"] != sha256_file(page_path):
                add_error(errors, "render_page_hash_mismatch", str(page_path))
        if status in COMPLETE:
            reviewed = sorted(set(int(value) for value in manifest.get("reviewed_pages", [])))
            if manifest.get("review_status") != "complete" or reviewed != expected_numbers:
                add_error(errors, "visual_review_incomplete", {"review_status": manifest.get("review_status"), "reviewed_pages": reviewed, "expected": expected_numbers})
        check_grayscale_manifest(manifest, output_dir, primary_deck, expected_numbers, status, errors)

    if review_path.is_file():
        review_text = review_path.read_text(encoding="utf-8")
        lowered_review = review_text.lower()
        pending_markers = ("# render review — pending", "| pending |", "visual_status: pending", "## cross-slide consistency — pending")
        if status in COMPLETE and (any(marker in lowered_review for marker in pending_markers) or "visual_status: pass" not in lowered_review):
            add_error(errors, "render_review_not_approved", "Replace the generated PENDING status/table markers and set visual_status: pass only after page inspection")

    if evidence and slide_count:
        slides = evidence.get("slides")
        if not isinstance(slides, list):
            add_error(errors, "invalid_evidence_map", "slides must be a list")
        else:
            mapped_numbers = {int(item.get("slide_number", -1)) for item in slides if isinstance(item, dict)}
            if mapped_numbers != set(range(1, slide_count + 1)):
                add_error(errors, "evidence_slide_coverage", sorted(mapped_numbers))
            for item in slides:
                if isinstance(item, dict) and not item.get("evidence") and not item.get("logistical_reason"):
                    add_error(errors, "slide_without_evidence", item.get("slide_id", item.get("slide_number")))
    if source_manifest and expected_case_id is not None and source_manifest.get("case_id") not in (None, expected_case_id):
        add_error(errors, "source_manifest_case_mismatch", source_manifest.get("case_id"))

    return {
        "schema_version": "academic-slide-delivery-check/v1",
        "tool_version": TOOL_VERSION,
        "case_id": expected_case_id,
        "output_dir": str(output_dir),
        "result_status": status,
        "status": "pass" if not errors else "fail",
        "complete_artifact_claim": status in COMPLETE,
        "errors": errors,
        "warnings": warnings,
        "warning": "This validator checks presence and internal records; scientific claims and visual judgments still require source and image review.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--version", action="version", version=f"%(prog)s {TOOL_VERSION}")
    args = parser.parse_args(argv)
    try:
        result = check(args.case.resolve(), args.output_dir.resolve())
        args.report.resolve().parent.mkdir(parents=True, exist_ok=True)
        args.report.resolve().write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": result["status"], "report": str(args.report.resolve()), "errors": len(result["errors"]), "warnings": len(result["warnings"])}, ensure_ascii=False))
        return 0 if result["status"] == "pass" else 2
    except (OSError, json.JSONDecodeError, DeliveryError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
