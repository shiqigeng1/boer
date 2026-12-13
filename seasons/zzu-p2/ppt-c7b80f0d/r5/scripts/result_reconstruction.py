#!/usr/bin/env python3
"""Bind quantitative result claims to slide elements and physical PDF evidence.

The input is an ordinary Python mapping; this module does not load or execute
serialized input.  ``value_text`` deliberately remains text throughout.  Source
checks prove literal presence on an extracted physical page, not scientific
truth, human image review, or independent confirmation of an author's readback.

Canonical condition identity is ``condition_id`` (``id`` is accepted).  A
readback ``answer_must_include`` is preferably ``{field_pointer: [token, ...]}``;
a flat token list is also accepted and matched against its supporting fields.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple


_DIRECT_FIELDS = {
    "result_id", "claim_id", "claim", "experiment_id", "model", "dataset",
    "split", "metric", "unit",
}
_REQUIRED_DIRECT = ("experiment_id", "model", "dataset", "split", "metric", "unit")
_ARM_FIELDS = {
    "arm_id", "role", "entity", "value_text", "parameter_budget", "configuration",
    "configuration_note", "unit", "table_anchor_fields",
}
_CONDITION_FIELDS = {
    "condition_id", "id", "phase", "name", "value_text", "unit", "scope_arm_ids", "dataset",
    "source_note", "table_anchor_required",
}
_NUMBER = re.compile(r"[0-9]")
# A slash separates explicitly supported result components (73.4/91.7); the
# second component must remain matchable without weakening digit boundaries.
_NOTATION_CHARS = set("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_+-")
_DASHES = str.maketrans({char: "-" for char in "‐‑‒–—―−"})
_MISSING_WORDS = {"", "N/A", "NA", "NONE", "NULL", "NOT REPORTED", "UNKNOWN", "?", "-"}


def _norm(value: Any) -> str:
    """Normalize typesetting whitespace, without changing numerical values."""
    text = str(value).translate(_DASHES)
    # ``87.4 ± 2.5`` and ``87.4±2.5`` are the same printed cell. Likewise,
    # PDF extraction may separate ``rq = rv = 8`` from ``rq=rv=8``.
    text = re.sub(r"\s*([=/])\s*", r"\1", text)
    # Normalize the space *within* an uncertainty such as 87.4 ± 2.5, but
    # preserve the linguistic boundary in ``fluctuation around ±0.5%``.
    text = re.sub(r"(?<=\d)\s*±\s*", "±", text)
    return " ".join(text.split())


def _error(errors: List[str], code: str, path: str, detail: str = "") -> None:
    errors.append("{}: {}{}".format(code, path, " — " + detail if detail else ""))


def _required_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _item_id(item: Mapping[str, Any], group: str) -> Any:
    return item.get("condition_id", item.get("id")) if group == "conditions" else item.get("arm_id")


def _collection(claim: Mapping[str, Any], group: str) -> Dict[str, Mapping[str, Any]]:
    result = {}
    raw = claim.get(group, [])
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, Mapping):
                identity = _item_id(item, group)
                if isinstance(identity, str) and identity not in result:
                    result[identity] = item
    return result


def _resolve(claim: Mapping[str, Any], pointer: Any) -> Optional[Tuple[Any, str, str]]:
    """Return (value, collection, field); page/locator pointers are not fields."""
    if not isinstance(pointer, str):
        return None
    if pointer in _DIRECT_FIELDS and pointer in claim:
        return claim[pointer], "claim", pointer
    for group, allowed in (("arms", _ARM_FIELDS), ("conditions", _CONDITION_FIELDS)):
        prefix = group + "."
        if not pointer.startswith(prefix):
            continue
        identity, separator, field = pointer[len(prefix):].rpartition(".")
        if not separator or field not in allowed:
            return None
        item = _collection(claim, group).get(identity)
        if item is not None and field in item:
            return item[field], group, field
    return None


def _field_text(value: Any) -> str:
    if isinstance(value, Mapping):
        if "value_text" not in value:
            return ""
        text = str(value.get("value_text", ""))
        if "unit" in value:
            text += " " + str(value.get("unit", ""))
        return text
    if isinstance(value, list):
        return " ".join(str(item) for item in value)
    return "" if value is None else str(value)


def _tokens(value: Any) -> Optional[List[str]]:
    if isinstance(value, str):
        return [value]
    return list(value) if _strings(value) else None


def _numeric_or_notation(value: Any) -> bool:
    return isinstance(value, str) and value.strip().upper() not in _MISSING_WORDS and bool(_NUMBER.search(value))


def _contains(haystack: Any, needle: Any) -> bool:
    """Match text literally, with boundaries preventing 10 matching 110 or 1e10."""
    text, token = _norm(haystack), _norm(needle)
    if not token:
        return False
    if not _NUMBER.search(token):
        return token in text
    start = 0
    while True:
        start = text.find(token, start)
        if start < 0:
            return False
        end = start + len(token)
        before = text[start - 1] if start else ""
        after = text[end] if end < len(text) else ""
        decimal_after = after == "." and end + 1 < len(text) and text[end + 1].isdigit()
        thousands_after = after == "," and end + 1 < len(text) and text[end + 1].isdigit()
        thousands_before = before == "," and start > 1 and text[start - 2].isdigit()
        if (before not in _NOTATION_CHARS and after not in _NOTATION_CHARS and before != "." and
                not decimal_after and not thousands_after and not thousands_before):
            return True
        start += 1


def _index(items: Any, key: str, group: str, errors: List[str]) -> Dict[str, Mapping[str, Any]]:
    result = {}
    if items is None:
        return result
    if not isinstance(items, list):
        _error(errors, "result_{}_not_list".format(group), group)
        return result
    for position, item in enumerate(items):
        path = "{}[{}]".format(group, position)
        if not isinstance(item, Mapping):
            _error(errors, "result_{}_item_not_object".format(group), path)
            continue
        identity = item.get(key)
        if not _required_text(identity):
            _error(errors, "result_{}_id_missing".format(group), path + "." + key)
        elif identity in result:
            _error(errors, "result_{}_id_duplicate".format(group), path + "." + key, identity)
        else:
            result[identity] = item
    return result


def result_notes(spec: Mapping[str, Any]) -> str:
    """Return legacy notes unchanged, or append readable reconstruction text."""
    notes = spec["notes"]
    if "result_claims" not in spec or not isinstance(spec.get("result_claims"), list):
        return notes
    evidence = {item.get("evidence_id"): item for item in spec.get("evidence", [])
                if isinstance(item, Mapping)} if isinstance(spec.get("evidence", []), list) else {}
    blocks = []
    for claim in spec.get("result_claims", []):
        if not isinstance(claim, Mapping):
            continue
        lines = ["Evidence reconstruction (retrieval reference, not text to be read aloud in full)"]
        for field in ("result_id", "claim_id", "claim", "experiment_id", "model",
                      "dataset", "split", "metric", "unit"):
            if field in claim:
                lines.append("{}: {}".format(field, claim[field]))
            elif field == "claim" and field in spec:
                lines.append("claim: {}".format(spec[field]))
        for arm in claim.get("arms", []) if isinstance(claim.get("arms", []), list) else []:
            if not isinstance(arm, Mapping):
                continue
            lines.append("{} arm {}".format(arm.get("role", "arm"), arm.get("arm_id", "")))
            for field in ("arm_id", "entity", "value_text", "unit", "configuration", "configuration_note"):
                if field in arm:
                    lines.append("  {}: {}".format(field, arm[field]))
            budget = arm.get("parameter_budget")
            if isinstance(budget, Mapping):
                for field in ("value_text", "unit"):
                    if field in budget:
                        lines.append("  parameter_budget.{}: {}".format(field, budget[field]))
            elif budget is not None:
                lines.append("  parameter_budget: {}".format(budget))
        raw_conditions = claim.get("conditions", [])
        for condition in raw_conditions if isinstance(raw_conditions, list) else []:
            if not isinstance(condition, Mapping):
                continue
            lines.append("condition")
            for field in ("condition_id", "id", "phase", "name", "value_text", "unit",
                          "scope_arm_ids", "dataset", "source_note", "table_anchor_required"):
                if field in condition:
                    value = condition[field]
                    lines.append("  {}: {}".format(field, ", ".join(value) if field == "scope_arm_ids"
                                                   and _strings(value) else value))
        raw_sources = claim.get("sources", [])
        for source in raw_sources if isinstance(raw_sources, list) else []:
            if not isinstance(source, Mapping):
                continue
            fields = source.get("fields", [])
            lines.append("source fields: {}".format(", ".join(fields) if _strings(fields) else fields))
            item = evidence.get(source.get("evidence_id"), {})
            for owner, field, label in ((source, "evidence_id", "evidence_id"),
                                        (item, "source_id", "source_id"),
                                        (item, "pdf_page", "PDF physical page"),
                                        (item, "locator", "locator"),
                                        (item, "printed_page", "printed_page")):
                if field in owner:
                    lines.append("  {}: {}".format(label, owner[field]))
            if "source_id" not in item and "source_id" in source:
                lines.append("  source_id: {}".format(source["source_id"]))
            if "pdf_page" not in item and "pdf_page" in source:
                lines.append("  PDF physical page: {}".format(source["pdf_page"]))
            anchor = source.get("table_anchor")
            if isinstance(anchor, Mapping):
                if "field" in anchor:
                    lines.append("  table_anchor field: {}".format(anchor["field"]))
                for key in ("row_label", "row_text"):
                    if key in anchor:
                        lines.append("  {}: {}".format(key, anchor[key]))
                columns = anchor.get("columns")
                index = anchor.get("column_index")
                if _strings(columns) and isinstance(index, int) and not isinstance(index, bool) and 0 <= index < len(columns):
                    lines.append("  table_anchor dataset/column: {}".format(columns[index]))
                cells = anchor.get("row_cells")
                if _strings(cells):
                    lines.append("  printed row cells: {}".format(" | ".join(cells)))
        questions = claim.get("readback_questions", [])
        for question in questions if isinstance(questions, list) else []:
            if not isinstance(question, Mapping):
                continue
            if "question_id" in question:
                lines.append("readback question_id: {}".format(question["question_id"]))
            if "question" in question:
                lines.append("  question: {}".format(question["question"]))
            if "answer" in question:
                lines.append("  answer (author readback, not independently verified): {}".format(question["answer"]))
        blocks.append("\n".join(lines))
    if not blocks:
        return notes
    padding = "" if not notes else ("\n" if notes.endswith("\n") and not notes.endswith("\n\n")
                                    else "" if notes.endswith("\n\n") else "\n\n")
    return notes + padding + "\n\n".join(blocks)


def _display(arm: Mapping[str, Any], claim: Mapping[str, Any], elements: Mapping[str, Mapping[str, Any]],
             path: str, errors: List[str]) -> None:
    if "display" not in arm:
        return
    display = arm["display"]
    if not isinstance(display, Mapping):
        _error(errors, "result_display_not_object", path + ".display")
        return
    element_id = display.get("element_id")
    element = elements.get(element_id) if isinstance(element_id, str) else None
    if element is None:
        _error(errors, "result_display_element_unknown", path + ".display.element_id")
        return
    if element.get("kind") == "table":
        cells = {}
        for key in ("entity_cell", "value_cell"):
            coordinate = display.get(key)
            if (not isinstance(coordinate, list) or len(coordinate) != 2 or
                    any(isinstance(part, bool) or not isinstance(part, int) or part < 0 for part in coordinate)):
                _error(errors, "result_display_cell_invalid", path + ".display." + key, "use zero-based [row, column]")
                continue
            try:
                cells[key] = _norm(element["rows"][coordinate[0]][coordinate[1]])
            except (KeyError, IndexError, TypeError):
                _error(errors, "result_display_cell_out_of_range", path + ".display." + key)
        if "entity_cell" in cells:
            labels = [display[key] for key in ("display_label", "row_label") if isinstance(display.get(key), str)]
            if labels:
                if cells["entity_cell"] not in {_norm(label) for label in labels}:
                    _error(errors, "result_display_label_mismatch", path + ".display.entity_cell")
            elif cells["entity_cell"] != _norm(arm.get("entity", "")):
                _error(errors, "result_display_entity_mismatch", path + ".display.entity_cell",
                       "different native row labels need display_label or row_label")
        if "value_cell" in cells:
            value = arm.get("value_text", "")
            unit = arm.get("unit", claim.get("unit", ""))
            expected = {_norm(value)}
            if unit:
                expected.update((_norm(str(value) + " " + str(unit)), _norm(str(value) + str(unit))))
            if cells["value_cell"] not in expected:
                _error(errors, "result_display_value_mismatch", path + ".display.value_cell")
    elif element.get("kind") == "text":
        actual = element.get("text")
        if not isinstance(actual, str):
            _error(errors, "result_display_text_invalid", path + ".display.element_id")
            return
        if "text" in display and _norm(display["text"]) != _norm(actual):
            _error(errors, "result_display_text_mismatch", path + ".display.text")
        identities = [arm.get("entity", "")] + [display[key] for key in ("display_label", "row_label")
                                                if isinstance(display.get(key), str)]
        if not any(_contains(actual, identity) for identity in identities):
            _error(errors, "result_display_entity_mismatch", path + ".display.element_id")
        if not _contains(actual, arm.get("value_text", "")):
            _error(errors, "result_display_value_mismatch", path + ".display.element_id")
    else:
        _error(errors, "result_display_element_not_native", path + ".display.element_id",
               "use a native table/text element; an image may instead be listed in element_ids")


def _check_claim(claim: Mapping[str, Any], slide: Mapping[str, Any], evidence: Mapping[str, Mapping[str, Any]],
                 elements: Mapping[str, Mapping[str, Any]], path: str, question_ids: Set[str],
                 errors: List[str]) -> None:
    if not _required_text(claim.get("result_id")):
        _error(errors, "result_id_missing", path + ".result_id")
    if "claim_id" in claim and "claim_id" in slide and claim.get("claim_id") != slide.get("claim_id"):
        _error(errors, "result_claim_id_mismatch", path + ".claim_id")
    if "experiment_id" in slide and claim.get("experiment_id") != slide.get("experiment_id"):
        _error(errors, "result_experiment_id_mismatch", path + ".experiment_id")
    for field in _REQUIRED_DIRECT:
        if not _required_text(claim.get(field)):
            _error(errors, "result_field_missing", path + "." + field)
    element_ids = claim.get("element_ids", [])
    if not isinstance(element_ids, list):
        _error(errors, "result_element_ids_not_list", path + ".element_ids")
        element_ids = []
    for element_id in element_ids:
        if not isinstance(element_id, str) or element_id not in elements:
            _error(errors, "result_element_unknown", path + ".element_ids", str(element_id))
    raw_arm_values = claim.get("arms", [])
    has_display = isinstance(raw_arm_values, list) and any(
        isinstance(arm, Mapping) and "display" in arm for arm in raw_arm_values
    )
    important = (claim.get("important") is True or claim.get("central") is True or
                 claim.get("importance") in ("central", "important"))
    if important and not element_ids and not has_display:
        _error(errors, "result_important_element_missing", path + ".element_ids")

    raw_arms = claim.get("arms")
    arms = _collection(claim, "arms")
    if not isinstance(raw_arms, list) or len(raw_arms) < 2:
        _error(errors, "result_arms_too_few", path + ".arms")
    seen_arm_ids = set()
    for position, arm in enumerate(raw_arms if isinstance(raw_arms, list) else []):
        arm_path = "{}.arms[{}]".format(path, position)
        if not isinstance(arm, Mapping):
            _error(errors, "result_arm_not_object", arm_path)
            continue
        for field in ("arm_id", "entity", "value_text"):
            if not _required_text(arm.get(field)):
                _error(errors, "result_arm_field_missing", arm_path + "." + field)
        arm_id = arm.get("arm_id")
        if isinstance(arm_id, str):
            if arm_id in seen_arm_ids:
                _error(errors, "result_arm_id_duplicate", arm_path + ".arm_id", arm_id)
            seen_arm_ids.add(arm_id)
        if arm.get("role") not in ("control", "comparator"):
            _error(errors, "result_arm_role_invalid", arm_path + ".role")
        budget = arm.get("parameter_budget")
        if budget is not None:
            if isinstance(budget, Mapping):
                if not _required_text(budget.get("value_text")):
                    _error(errors, "result_parameter_budget_invalid", arm_path + ".parameter_budget.value_text")
                if "unit" in budget and not _required_text(budget.get("unit")):
                    _error(errors, "result_parameter_budget_invalid", arm_path + ".parameter_budget.unit")
            elif not _required_text(budget):
                _error(errors, "result_parameter_budget_invalid", arm_path + ".parameter_budget")
        if "configuration" in arm and not _required_text(arm.get("configuration")):
            _error(errors, "result_configuration_invalid", arm_path + ".configuration")
        _display(arm, claim, elements, arm_path, errors)
    if not any(arm.get("role") == "control" for arm in arms.values()):
        _error(errors, "result_control_missing", path + ".arms")
    if not any(arm.get("role") == "comparator" for arm in arms.values()):
        _error(errors, "result_comparator_missing", path + ".arms")

    raw_conditions = claim.get("conditions")
    conditions = _collection(claim, "conditions")
    if not isinstance(raw_conditions, list) or not raw_conditions:
        _error(errors, "result_conditions_missing", path + ".conditions")
        raw_conditions = []
    seen_condition_ids = set()
    for position, condition in enumerate(raw_conditions):
        condition_path = "{}.conditions[{}]".format(path, position)
        if not isinstance(condition, Mapping):
            _error(errors, "result_condition_not_object", condition_path)
            continue
        for field in (("condition_id", "id"), "name", "value_text"):
            if isinstance(field, tuple):
                condition_id = _item_id(condition, "conditions")
                if not _required_text(condition_id):
                    _error(errors, "result_condition_id_missing", condition_path + ".condition_id")
                elif condition_id in seen_condition_ids:
                    _error(errors, "result_condition_id_duplicate", condition_path + ".condition_id", condition_id)
                else:
                    seen_condition_ids.add(condition_id)
            elif not _required_text(condition.get(field)):
                _error(errors, "result_condition_field_missing", condition_path + "." + field)
        if "dataset" in condition and condition.get("dataset") not in (claim.get("dataset"), "*"):
            _error(errors, "result_condition_dataset_mismatch", condition_path + ".dataset")
        if "scope_arm_ids" in condition:
            scope = condition.get("scope_arm_ids")
            if not _strings(scope) or not scope:
                _error(errors, "result_condition_scope_invalid", condition_path + ".scope_arm_ids")
            else:
                for arm_id in scope:
                    if arm_id not in arms:
                        _error(errors, "result_condition_scope_unknown", condition_path + ".scope_arm_ids", arm_id)

    required_bindings = {field for field in _REQUIRED_DIRECT}
    for identity, arm in arms.items():
        for field in ("entity", "value_text", "parameter_budget", "configuration"):
            if field in arm:
                required_bindings.add("arms.{}.{}".format(identity, field))
    for identity, condition in conditions.items():
        identity_field = "condition_id" if "condition_id" in condition else "id"
        for field in (identity_field, "name", "value_text"):
            if field in condition:
                required_bindings.add("conditions.{}.{}".format(identity, field))

    bound = set()
    raw_sources = claim.get("sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        _error(errors, "result_sources_missing", path + ".sources")
        raw_sources = []
    checked_evidence = set()
    for position, source in enumerate(raw_sources):
        source_path = "{}.sources[{}]".format(path, position)
        if not isinstance(source, Mapping):
            _error(errors, "result_source_not_object", source_path)
            continue
        evidence_id = source.get("evidence_id")
        item = evidence.get(evidence_id) if isinstance(evidence_id, str) else None
        if item is None:
            _error(errors, "result_source_evidence_unknown", source_path + ".evidence_id")
        elif evidence_id not in checked_evidence:
            checked_evidence.add(evidence_id)
            if not _required_text(item.get("source_id")):
                _error(errors, "result_evidence_source_missing", source_path + ".evidence_id")
            if isinstance(item.get("pdf_page"), bool) or not isinstance(item.get("pdf_page"), int) or item.get("pdf_page") <= 0:
                _error(errors, "result_evidence_pdf_page_invalid", source_path + ".evidence_id")
            if not _required_text(item.get("quote")):
                _error(errors, "result_evidence_quote_missing", source_path + ".evidence_id")
        if item is not None:
            if "source_id" in source and source.get("source_id") != item.get("source_id"):
                _error(errors, "result_source_id_mismatch", source_path + ".source_id")
            if "pdf_page" in source and source.get("pdf_page") != item.get("pdf_page"):
                _error(errors, "result_source_page_mismatch", source_path + ".pdf_page")
        fields = source.get("fields")
        if not _strings(fields) or not fields:
            _error(errors, "result_source_fields_invalid", source_path + ".fields")
            fields = []
        for pointer in fields:
            if _resolve(claim, pointer) is None:
                _error(errors, "result_source_field_unknown", source_path + ".fields", pointer)
            else:
                bound.add(pointer)
        if "quote_contains" in source and _tokens(source.get("quote_contains")) is None:
            _error(errors, "result_quote_contains_invalid", source_path + ".quote_contains")
        for token in _tokens(source.get("quote_contains")) or []:
            if not token:
                _error(errors, "result_quote_contains_empty", source_path + ".quote_contains")
    for pointer in sorted(required_bindings - bound):
        _error(errors, "result_source_coverage_missing", path + ".sources", pointer)

    questions = claim.get("readback_questions")
    if not isinstance(questions, list) or not questions:
        _error(errors, "result_readback_missing", path + ".readback_questions")
        questions = []
    for position, question in enumerate(questions):
        question_path = "{}.readback_questions[{}]".format(path, position)
        if not isinstance(question, Mapping):
            _error(errors, "result_readback_not_object", question_path)
            continue
        for field in ("question_id", "question", "answer"):
            if not _required_text(question.get(field)):
                _error(errors, "result_readback_field_missing", question_path + "." + field)
        question_id = question.get("question_id")
        if isinstance(question_id, str):
            if question_id in question_ids:
                _error(errors, "result_readback_id_duplicate", question_path + ".question_id", question_id)
            question_ids.add(question_id)
        supports = question.get("support_fields")
        if not _strings(supports) or not supports:
            _error(errors, "result_readback_support_empty", question_path + ".support_fields")
            supports = []
        for pointer in supports:
            if _resolve(claim, pointer) is None:
                _error(errors, "result_readback_support_unknown", question_path + ".support_fields", pointer)
            elif pointer not in bound:
                _error(errors, "result_readback_support_unbound", question_path + ".support_fields", pointer)
        include = question.get("answer_must_include")
        pairs = []
        if isinstance(include, Mapping):
            for pointer, raw_tokens in include.items():
                tokens = _tokens(raw_tokens)
                if tokens is None:
                    _error(errors, "result_readback_include_invalid", question_path + ".answer_must_include")
                    continue
                pairs.extend((pointer, token) for token in tokens)
        elif _strings(include):
            pairs = [(None, token) for token in include]
        else:
            _error(errors, "result_readback_include_invalid", question_path + ".answer_must_include")
        if not pairs:
            _error(errors, "result_readback_include_empty", question_path + ".answer_must_include")
        for pointer, token in pairs:
            candidates = supports if pointer is None else [pointer]
            if pointer is not None and pointer not in supports:
                _error(errors, "result_readback_include_unsupported", question_path + ".answer_must_include", pointer)
            if not any(_contains(_field_text((_resolve(claim, candidate) or (None, "", ""))[0]), token)
                       for candidate in candidates):
                _error(errors, "result_readback_include_not_in_field", question_path + ".answer_must_include", token)
            if not _contains(question.get("answer", ""), token):
                _error(errors, "result_readback_answer_omits_fact", question_path + ".answer", token)


def validate_result_structure(slide: Mapping[str, Any]) -> List[str]:
    """Validate claims, source bindings, native displays, and readback questions."""
    if not isinstance(slide, Mapping):
        return ["result_slide_not_object: slide"]
    if "result_claims" not in slide:
        return []
    errors: List[str] = []
    evidence = _index(slide.get("evidence", []), "evidence_id", "evidence", errors)
    elements = _index(slide.get("elements", []), "element_id", "elements", errors)
    claims = slide.get("result_claims")
    if not isinstance(claims, list):
        _error(errors, "result_claims_not_list", "result_claims")
        return errors
    result_ids, question_ids = set(), set()
    for position, claim in enumerate(claims):
        path = "result_claims[{}]".format(position)
        if not isinstance(claim, Mapping):
            _error(errors, "result_claim_not_object", path)
            continue
        result_id = claim.get("result_id")
        if isinstance(result_id, str):
            if result_id in result_ids:
                _error(errors, "result_id_duplicate", path + ".result_id", result_id)
            result_ids.add(result_id)
        _check_claim(claim, slide, evidence, elements, path, question_ids, errors)
    return errors


def validate_result_claims(slide: Mapping[str, Any]) -> List[str]:
    """Public full local validation; physical-page checks use the next function."""
    return validate_result_structure(slide)


def _literal_for_source(group: str, field: str, value: Any) -> Optional[str]:
    if group == "arms" and field == "value_text" and _numeric_or_notation(value):
        return value
    if group == "arms" and field == "configuration" and _required_text(value):
        return value
    if group == "arms" and field == "parameter_budget":
        if isinstance(value, Mapping):
            budget = value.get("value_text")
            return budget if _numeric_or_notation(budget) else None
        return value if _numeric_or_notation(value) else None
    if group == "conditions" and field in {"name", "value_text"}:
        if _required_text(value) and value.strip().upper() not in _MISSING_WORDS:
            return value
    return None


def _validate_table_anchor(
    claim: Mapping[str, Any], source: Mapping[str, Any], source_fields: Any,
    page_text: str, source_path: str, errors: List[str],
) -> set:
    """Validate one explicitly transcribed group/row/column binding.

    This is deliberately not a general table OCR parser. The author supplies a
    contiguous group excerpt and a printed row. Both must occur on the actual
    physical page. The selected cell must then equal the declared field value.
    """
    if "table_anchor" not in source:
        return set()
    anchor = source.get("table_anchor")
    anchor_path = source_path + ".table_anchor"
    if not isinstance(anchor, Mapping):
        _error(errors, "result_table_anchor_not_object", anchor_path)
        return set()
    pointer = anchor.get("field")
    if not _strings(source_fields) or pointer not in source_fields:
        _error(errors, "result_table_anchor_unbound_field", anchor_path + ".field", str(pointer))
        return set()
    resolved = _resolve(claim, pointer)
    if resolved is None:
        _error(errors, "result_table_anchor_unknown_field", anchor_path + ".field", str(pointer))
        return set()
    value, group, field = resolved
    block = _norm(anchor.get("block_text", ""))
    row = _norm(anchor.get("row_text", ""))
    if not block or not row:
        _error(errors, "result_table_anchor_excerpt_missing", anchor_path, "need block_text and row_text from the source")
        return set()
    if block not in _norm(page_text):
        _error(errors, "result_table_anchor_block_not_on_page", anchor_path + ".block_text")
    if row not in block:
        _error(errors, "result_table_anchor_row_outside_block", anchor_path + ".row_text")
    cells = anchor.get("row_cells")
    columns = anchor.get("columns")
    index = anchor.get("column_index")
    if not _strings(cells) or not cells:
        _error(errors, "result_table_anchor_cells_invalid", anchor_path + ".row_cells")
        return set()
    if not _strings(columns) or not columns:
        _error(errors, "result_table_anchor_columns_invalid", anchor_path + ".columns")
        return set()
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < min(len(cells), len(columns)):
        _error(errors, "result_table_anchor_index_invalid", anchor_path + ".column_index")
        return set()
    if "row_label" in anchor and not _contains(block, anchor.get("row_label")):
        _error(errors, "result_table_anchor_row_label_missing", anchor_path + ".row_label")
    literal = _literal_for_source(group, field, value)
    if literal is None and isinstance(value, Mapping) and "value_text" in value:
        literal = value.get("value_text")
    if not isinstance(literal, str) or not literal.strip():
        _error(errors, "result_table_anchor_value_unsupported", anchor_path + ".field", pointer)
        return set()
    if _norm(cells[index]) != _norm(literal):
        _error(
            errors, "result_table_anchor_value_mismatch", anchor_path + ".field",
            "{} at column {!r} is {!r}, while the field declares {!r}".format(
                pointer, columns[index], cells[index], literal,
            ),
        )
    return {pointer}


def validate_result_sources(slide: Mapping[str, Any], evidence_pages: Mapping[str, Mapping[str, Any]]) -> List[str]:
    """Check referenced evidence identity and required literals on physical pages."""
    errors: List[str] = []
    if not isinstance(slide, Mapping) or "result_claims" not in slide:
        return errors
    if not isinstance(evidence_pages, Mapping):
        return ["result_evidence_pages_not_object: evidence_pages"]
    evidence = _index(slide.get("evidence", []), "evidence_id", "evidence", errors)
    claims = slide.get("result_claims", [])
    for claim_position, claim in enumerate(claims if isinstance(claims, list) else []):
        if not isinstance(claim, Mapping):
            continue
        anchored_fields = set()
        sources = claim.get("sources", [])
        for source_position, source in enumerate(sources if isinstance(sources, list) else []):
            path = "result_claims[{}].sources[{}]".format(claim_position, source_position)
            if not isinstance(source, Mapping):
                continue
            evidence_id = source.get("evidence_id")
            item = evidence.get(evidence_id) if isinstance(evidence_id, str) else None
            if item is None:
                continue
            page = evidence_pages.get(evidence_id)
            if page is None:
                _error(errors, "result_evidence_page_missing", path + ".evidence_id", str(source.get("evidence_id")))
                continue
            if not isinstance(page, Mapping):
                _error(errors, "result_evidence_page_not_object", path + ".evidence_id")
                continue
            if page.get("source_id") != item.get("source_id"):
                _error(errors, "result_evidence_source_map_mismatch", path + ".evidence_id")
            if (isinstance(page.get("pdf_page"), bool) or not isinstance(page.get("pdf_page"), int) or
                    page.get("pdf_page") <= 0 or page.get("pdf_page") != item.get("pdf_page")):
                _error(errors, "result_evidence_page_map_mismatch", path + ".evidence_id")
            page_text = page.get("text")
            if not isinstance(page_text, str):
                _error(errors, "result_evidence_page_text_missing", path + ".evidence_id")
                continue
            for token in _tokens(source.get("quote_contains")) or []:
                if token and not _contains(page_text, token):
                    _error(errors, "result_quote_contains_not_on_page", path + ".quote_contains", token)
            fields = source.get("fields", [])
            for pointer in fields if _strings(fields) else []:
                resolved = _resolve(claim, pointer)
                if resolved is None:
                    continue
                value, group, field = resolved
                literal = _literal_for_source(group, field, value)
                if literal is not None and not _contains(page_text, literal):
                    _error(errors, "result_source_field_text_not_on_page", path + ".fields",
                           "{} requires literal {!r} on the physical page; use real domain localization".format(pointer, literal))
            anchored_fields.update(_validate_table_anchor(
                claim, source, fields, page_text, path, errors,
            ))
        required_anchors = set()
        for arm in claim.get("arms", []) if isinstance(claim.get("arms", []), list) else []:
            if not isinstance(arm, Mapping):
                continue
            fields = arm.get("table_anchor_fields", [])
            if not _strings(fields):
                _error(errors, "result_table_anchor_fields_invalid", "result_claims[{}].arms".format(claim_position))
                continue
            for field in fields:
                if field not in {"entity", "value_text", "parameter_budget", "configuration"}:
                    _error(errors, "result_table_anchor_field_unsupported", "result_claims[{}].arms".format(claim_position), field)
                elif field in arm:
                    required_anchors.add("arms.{}.{}".format(arm.get("arm_id"), field))
        for condition in claim.get("conditions", []) if isinstance(claim.get("conditions", []), list) else []:
            if not isinstance(condition, Mapping):
                continue
            required = condition.get("table_anchor_required", False)
            if not isinstance(required, bool):
                _error(errors, "result_table_anchor_flag_invalid", "result_claims[{}].conditions".format(claim_position))
            elif required:
                required_anchors.add("conditions.{}.value_text".format(_item_id(condition, "conditions")))
        for pointer in sorted(required_anchors - anchored_fields):
            _error(errors, "result_table_anchor_required", "result_claims[{}]".format(claim_position), pointer)
    return errors


__all__ = ["result_notes", "validate_result_claims", "validate_result_structure", "validate_result_sources"]
