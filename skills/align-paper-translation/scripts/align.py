"""Prepare a source ledger and render an evidence-linked bilingual manuscript."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata


class Pairs(list):
    """Keep repeated JSON object keys visible until validation."""


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field {key!r}")
        result[key] = value
    return result


def decode(path):
    return path.read_text(encoding="utf-8-sig")


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
        except BaseException:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def require_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def identifier(value):
    require_text(value, "id")
    if value.strip() != value or "\n" in value or "\r" in value:
        raise ValueError(f"invalid id {value!r}")
    return value


def check_rows(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty array of {id, loc, source} rows")
    seen = set()
    result = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"source row {i} must be an object")
        key = identifier(row.get("id"))
        if key in seen:
            raise ValueError(f"duplicate source id {key!r} at row {i}")
        seen.add(key)
        result.append({"id": key, "loc": require_text(row.get("loc"), f"{key}.loc"),
                       "source": require_text(row.get("source"), f"{key}.source")})
    return result


HEADING = re.compile(r"^ {0,3}#{1,6}(?:\s|$)|^(?:abstract|introduction|methods|results|discussion|conclusions?|references|摘要|引言|方法|结果|讨论|结论|参考文献)\s*$", re.I)
CAPTION = re.compile(r"^(?:(?:supplementary\s+)?(?:fig(?:ure)?\.?|table)|[图表])\s*[Ss]?\d+\w*\s*(?:[.:：、]|\s|$)", re.I)
LIST_ITEM = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s)")


def text_rows(path, raw):
    if raw.startswith(("%PDF-", "PK\x03\x04")) or any(ord(c) < 32 and c not in "\t\r\n\f" for c in raw):
        raise ValueError("input appears binary; extract and verify source rows first")
    rows = []
    for page, page_text in enumerate(raw.split("\f"), 1):
        lines = page_text.split("\n")
        start = None

        def emit(first, end):
            rows.append({"id": f"P{len(rows) + 1:04d}",
                         "loc": f"{path.name}:p{page}:L{first + 1}-L{end}",
                         "source": "\n".join(lines[first:end])})

        for index, line in enumerate(lines):
            stripped = line.strip()
            table_row = stripped.startswith("|") or stripped.count("|") >= 2 or " | " in stripped or "\t" in stripped
            heading = bool(HEADING.match(line))
            starts = heading or table_row or CAPTION.match(stripped) or LIST_ITEM.match(line)
            if (not stripped or starts) and start is not None:
                emit(start, index)
                start = None
            if not stripped:
                continue
            if heading or table_row:
                emit(index, index + 1)
            elif start is None:
                start = index
        if start is not None:
            emit(start, len(lines))
    return rows


def prepare(args):
    path = args.source
    suffix = path.suffix.lower()
    if suffix not in (".txt", ".md", ".json", ".jsonl"):
        raise ValueError("supported source types: .txt .md .json .jsonl; for PDFs/scans verify reading order and transcribe {id, loc, source} rows")
    if path.resolve() == args.out.resolve():
        raise ValueError("output would overwrite the source")
    raw = decode(path)
    if suffix == ".json":
        rows = json.loads(raw, object_pairs_hook=unique_object)
    elif suffix == ".jsonl":
        rows = [json.loads(s, object_pairs_hook=unique_object) for s in raw.splitlines() if s.strip()]
    else:
        rows = text_rows(path, raw)
    ledger = {"input_id": path.name, "segments": check_rows(rows)}
    atomic_write(args.out, json_bytes(ledger))
    print(f"prepared {len(rows)} segments")


def draft_rows(path):
    raw = json.loads(decode(path), object_pairs_hook=Pairs)
    if isinstance(raw, Pairs):
        entries = [(key, unique_object(value) if isinstance(value, Pairs) else value)
                   for key, value in raw]
    elif isinstance(raw, list):
        entries = []
        for row in raw:
            if not isinstance(row, Pairs):
                raise ValueError("draft array entries must be objects")
            item = unique_object(row)
            entries.append((item.pop("id", None), item))
    else:
        raise ValueError("draft must be an object keyed by id, or an array of objects with id")
    result = {}
    counts = Counter()
    for key, value in entries:
        identifier(key)
        if isinstance(value, str):
            value = {"target": value}
        if not isinstance(value, dict) or not isinstance(value.get("target"), str):
            raise ValueError(f"{key}.target must be a string")
        if not isinstance(value.get("reviewed", False), bool):
            raise ValueError(f"{key}.reviewed must be true or false")
        for field in ("note", "uncertainty"):
            if not isinstance(value.get(field, ""), str):
                raise ValueError(f"{key}.{field} must be a string")
        resolutions = value.get("resolutions", {})
        if isinstance(resolutions, Pairs):
            resolutions = unique_object(resolutions)
        if not isinstance(resolutions, dict):
            raise ValueError(f"{key}.resolutions must map check names to explanations")
        for check, explanation in resolutions.items():
            require_text(check, f"{key}.resolutions check")
            require_text(explanation, f"{key}.resolutions.{check}")
        value["resolutions"] = resolutions
        counts[key] += 1
        result[key] = value
    return result, [key for key, count in counts.items() if count > 1]


NUMBER = re.compile(r"(?:[+−±-][ \t]*)?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?(?:\s*[%‰])?")
CITATION = re.compile(r"\[\s*\d+(?:\s*[,;–—−-]\s*\d+)*\s*\]|\\cite\w*\{[^}]+\}")
FORMULA = re.compile(r"\$\$[\s\S]*?\$\$|(?<![\\$])\$(?!\$)[^$\n]+?\$|\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]|\\begin\{(equation\*?|align\*?)\}[\s\S]*?\\end\{\1\}")
# Recognize plain-text equations occupying a whole line. Prose and complex layout require review.
EQUATION_LINE = re.compile(r"\s*(?=[^\n]*[=≈≡])[\wΑ-Ωα-ω \t.,:()\[\]+*/×÷^_−±=≈≡≤≥<>-]+\s*", re.ASCII)
BOUND = re.compile(r"(?:<=|>=|<|>|≤|≥)\s*(?:[+−-]\s*)?(?:\d+(?:\.\d+)?|\.\d+)")
# Scope unit recognition to a number followed by a common scientific unit.
UNIT = re.compile(r"(?P<num>\d)\s*(?P<unit>°[CF]|(?:[fpnumkMGTµμ]?)(?:mol|g|m|L|l|s|V|A|Hz|Pa|W|J|K|M)(?:[²³]|\^?[23])?(?:\s*/\s*(?:[numkMµμ]?(?:mol|g|m|L|l|s)|min|h)(?:[²³]|\^?[23])?)?|min|h|d[Bb]|eV|ppm)(?![a-zA-Z])")
FIGURE = re.compile(r"(?:\b(?P<en>Fig(?:ure)?\.?|Table|Eq(?:uation)?\.?)\s*|(?P<zh>[图表式])\s*)\(?\s*(?P<label>[Ss]?\d+(?:[.\-]\d+)*[A-Za-z]?)\)?", re.I)
CUE = re.compile(r"\b(?:no|never|not|only|unless|except|without|may|might|could|although|however|whereas|respectively|associated|correlated|caused|suggests?)\b|未能|仅当|除非|相关|不能|可能|然而|分别", re.I)
PENDING = re.compile(r"^\s*[\[【(（]?\s*(?:待译|未译|无法辨认|原文不清|TODO|TBD|untranslated|illegible|translation pending)\s*[\]】)）.!。]?\s*$", re.I)


def canonical(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).replace("−", "-")


def markers(text):
    nfkc = unicodedata.normalize("NFKC", text)
    math_text = [re.sub(r"\s+", "", m.group()) for m in FORMULA.finditer(text)]
    for line in FORMULA.sub("", text).splitlines():
        if EQUATION_LINE.fullmatch(line) and len(line.split()) <= 12 and not re.search(r"[a-zA-Z]{5,}", line):
            math_text.append(re.sub(r"\s+", "", line))
    result = {"numbers": [canonical(m.group()) for m in NUMBER.finditer(nfkc)],
              "citations": [canonical(m.group()).replace("–", "-").replace("—", "-")
                            for m in CITATION.finditer(nfkc)],
              "formulas": math_text,
              "comparisons": [canonical(m.group()).replace("<=", "≤").replace(">=", "≥") for m in BOUND.finditer(nfkc)],
              "units": [canonical(m["unit"]).replace("μ", "µ") for m in UNIT.finditer(nfkc)],
              "figure_table_equation_labels": []}
    for match in FIGURE.finditer(nfkc):
        kind = (match["en"] or match["zh"]).lower()
        label = "Fig" if kind.startswith(("f", "图")) else "Table" if kind.startswith(("t", "表")) else "Eq"
        result["figure_table_equation_labels"].append(label + " " + match["label"])
    return result


def literal_term(term):
    start = r"(?<![a-zA-Z0-9_])" if term[0].isascii() and term[0].isalnum() else ""
    end = r"(?![a-zA-Z0-9_])" if term[-1].isascii() and term[-1].isalnum() else ""
    body = r"\s+".join(re.escape(piece) for piece in term.split())
    return start + body + end


def source_term(term, explicit):
    # Expand a singular final English word forward; never infer a singular from a plural.
    match = re.search(r"(?<![A-Za-z])([A-Za-z]{3,})$", term)
    alternatives = [literal_term(term)]
    if match and not match[1].isupper():
        word = match[1].lower()
        if re.search(r"[^aeiou]y$", word):
            plural = word[:-1] + "ies"
        elif word.endswith(("ss", "sh", "ch", "x", "z")):
            plural = word + "es"
        elif word.endswith("s"):
            plural = None
        else:
            plural = word + "s"
        if plural:
            variant = term[:match.start(1)] + plural
            if variant.casefold() not in explicit:
                alternatives.append(literal_term(variant))
    return re.compile("|".join(alternatives), 0 if term.isupper() else re.I)


def glossary(path):
    if path is None:
        return []
    terms = json.loads(decode(path), object_pairs_hook=unique_object)
    if not isinstance(terms, dict):
        raise ValueError("glossary must map source terms to required target text")
    result = []
    explicit = {source.casefold() for source in terms}
    for source, target in terms.items():
        require_text(source, "glossary source")
        require_text(target, "glossary target")
        result.append((source, source_term(source, explicit), target, re.compile(literal_term(target))))
    return result


def inspect_pair(source, target, terms):
    warnings = []
    before, after = markers(source), markers(target)
    for kind, tokens in before.items():
        left, right = Counter(tokens), Counter(after[kind])
        if left != right:
            warnings.append({"check": kind, "missing": list((left - right).elements()),
                             "added": list((right - left).elements())})
        elif len(set(tokens)) > 1 and tokens != after[kind]:
            warnings.append({"check": kind + "_order", "source": tokens, "target": after[kind]})
    for name, pattern, locked, target_pattern in terms:
        occurrences = len(pattern.findall(source))
        found = len(target_pattern.findall(target))
        if found < occurrences:
            warnings.append({"check": "glossary", "source_term": name, "expected": locked,
                             "source_count": occurrences, "target_count": found})
    if source.strip() == target.strip() and re.search(r"[A-Za-z]{3,}\s+[A-Za-z]{3,}|[\u3400-\u9fff]{4}", source):
        warnings.append({"check": "source_copy", "detail": "verify that leaving this text unchanged is intentional"})
    return warnings


def quoted(text):
    return "\n".join("> " + line for line in text.split("\n"))


def render(args):
    inputs = [args.ledger, args.draft] + ([args.glossary] if args.glossary else [])
    outputs = [args.out_dir / name for name in ("bilingual.md", "alignment.json", "qa.json")]
    if {p.resolve() for p in inputs} & {p.resolve() for p in outputs}:
        raise ValueError("a rendered output would overwrite an input")
    ledger = json.loads(decode(args.ledger), object_pairs_hook=unique_object)
    if not isinstance(ledger, dict):
        raise ValueError("ledger must be the output of prepare")
    input_id = require_text(ledger.get("input_id"), "input_id")
    segments = check_rows(ledger.get("segments"))
    draft, duplicates = draft_rows(args.draft)
    terms = glossary(args.glossary)
    ids = [row["id"] for row in segments]
    known = set(ids)
    present = [key for key in draft if key in known]
    expected_order = [key for key in ids if key in draft]
    structure = {"missing_ids": [key for key in ids if key not in draft],
                 "extra_ids": [key for key in draft if key not in known], "duplicate_ids": duplicates,
                 "out_of_order": [] if present == expected_order else
                 [{"expected": a, "observed": b} for a, b in zip(expected_order, present) if a != b]}
    report = {"input_id": input_id, **structure, "untranslated_ids": [], "unreviewed_ids": [],
              "checks": [], "unresolved": [], "uncertainties": [],
              "scope": "Literal checks and source cues support manual review of translation, reading order, sentence coverage, references, condition scope and quantities. A reviewed flag records the draft author's assertion."}
    aligned = []
    human = ["# Bilingual alignment", "", f"Source inventory: {input_id}", ""]
    partial = any(structure.values())
    for row in segments:
        key, source = row["id"], row["source"]
        value = draft.get(key, {})
        if key in duplicates:
            value = {}
        target = value.get("target", "")
        note = value.get("note", "").strip()
        uncertainty = value.get("uncertainty", "").strip()
        resolutions = value.get("resolutions", {})
        reviewed = value.get("reviewed", False)
        available = bool(target.strip()) and not PENDING.fullmatch(target)
        if not available:
            report["untranslated_ids"].append(key)
        if not reviewed:
            report["unreviewed_ids"].append(key)
        warnings = inspect_pair(source, target, terms) if available else []
        unresolved = sorted({item["check"] for item in warnings} - resolutions.keys())
        if unresolved:
            report["unresolved"].append({"id": key, "loc": row["loc"], "checks": unresolved})
        cues = list(dict.fromkeys(m.group() for m in CUE.finditer(source)))
        if warnings or cues:
            report["checks"].append({"id": key, "loc": row["loc"], "warnings": warnings,
                                     "source_cues": cues, "resolutions": resolutions, "unresolved": unresolved})
        if uncertainty:
            report["uncertainties"].append({"id": key, "loc": row["loc"], "text": uncertainty})
        partial |= not available or not reviewed or bool(uncertainty) or bool(unresolved)
        status = "untranslated" if not available else ("reviewed" if reviewed else "draft")
        aligned.append({**row, "target": target, "note": note, "uncertainty": uncertainty,
                        "reviewed": reviewed, "resolutions": resolutions, "status": status})
        human.extend([f"## {key} · {row['loc']}", "", "**原文 / Source**", "", quoted(source), "",
                      "**译文 / Translation**", "", quoted(target or "[待译 / untranslated]"), ""])
        if note:
            human.extend(["**复核说明 / Note**", "", quoted(note), ""])
        if uncertainty:
            human.extend(["**待确认 / Uncertainty**", "", quoted(uncertainty), ""])
    status = "partial" if partial else "success"
    human.insert(4, f"Status: {status}\n")
    report["status"] = status
    data = json_bytes({"input_id": input_id, "status": status, "segments": aligned})
    markdown = ("\n".join(human) + "\n").encode("utf-8")
    # Publish QA last. Its hashes allow the reader to detect a partial or concurrent rerender.
    report["artifact_sha256"] = {outputs[0].name: hashlib.sha256(markdown).hexdigest(),
                                 outputs[1].name: hashlib.sha256(data).hexdigest()}
    for filename, content in zip(outputs, [markdown, data, json_bytes(report)]):
        atomic_write(filename, content)
    print(f"rendered {len(aligned)} segments; status={status}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    pre = sub.add_parser("prepare", help="make a ledger from UTF-8 text, Markdown, JSON or JSONL")
    pre.add_argument("source", type=Path)
    pre.add_argument("--out", required=True, type=Path)
    build = sub.add_parser("render", help="render a cumulative JSON draft and check against its source ledger")
    build.add_argument("ledger", type=Path)
    build.add_argument("draft", type=Path)
    build.add_argument("--out-dir", required=True, type=Path)
    build.add_argument("--glossary", type=Path)
    args = parser.parse_args()
    try:
        (prepare if args.command == "prepare" else render)(args)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"align: {exc}\n")


if __name__ == "__main__":
    main()
