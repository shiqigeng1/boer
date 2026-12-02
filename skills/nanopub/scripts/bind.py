"""Bind expert-curated atomic claims to exact, bounded excerpts of local UTF-8 text."""
import argparse
from bisect import bisect_right
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit


RELATIONS = {"association", "comparison", "measurement", "no_detection", "limit",
             "causal_effect", "hypothesis", "prediction", "other"}
ANCHORS = {"subject", "finding", "scope", "comparator", "qualification"}
DOI = re.compile(r"10\.\d{4,9}/[^\s<>\x00-\x20]+", re.I)
HEADER_DOI = re.compile(r"\s*(?:(article|paper|journal|preprint|version of record)\s+)?"
                        r"DOI\s*[:：]\s*(?:(?:https?://(?:dx\.)?doi\.org/)|doi:\s*)?"
                        r"(10\.\d{4,9}/[^\s<>]+)\s*", re.I)
END_HEADER = re.compile(r"\s*(?:(?:\d+(?:\.\d+)*\.?|[IVX]+\.)\s+)?"
                        r"(?:references|bibliography|literature cited|works cited|参考文献|"
                        r"introduction|materials and methods|results|引言)\s*[:：]?\s*$", re.I)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def content_words(text):
    skip = {"the", "and", "that", "this", "with", "from", "were", "was", "are", "has",
            "had", "have", "reported", "its", "their", "for", "than", "more", "less"}
    return {w for w in re.findall(r"[a-z]{3,}", text.casefold()) if w not in skip}


def review_flags(claim, refs):
    """Non-exhaustive prompts for a source reader, never automatic verdicts."""
    support = " ".join(ref["quote"] for ref in refs).casefold()
    statement = claim["statement"].casefold()
    flags = []
    if re.search(r"correlat|associat|相关|关联", support) and (
        claim["relation"] == "causal_effect" or re.search(r"\bcaus(?:es?|ed)\b|导致|引起", statement)
    ):
        flags.append("Check whether the design supports a causal predicate.")
    hedge = r"\b(?:may|might|could|hypothesi[sz]e|speculate|tentative)\b|推测|或许|可能"
    if re.search(hedge, support) and claim["force"] == "reported" and not re.search(hedge, statement):
        flags.append("Check attribution and modality against the evidence.")
    if re.search(r"consistent with|compatible with|no significant|未检出|无显著", support) and re.search(
        r"\b(?:prove[sd]?|exclude[sd]?|impossible|absent)\b|排除|不存在|证明", statement
    ):
        flags.append("Check whether the assertion exceeds compatibility or non-detection.")
    context_only = {"condition", "scope", "context", "method", "background", "qualifier",
                    "qualification", "comparator", "条件", "背景", "方法"}
    if all(isinstance(r.get("role"), str) and r["role"].strip().casefold() in context_only for r in refs):
        flags.append("Only context/condition roles are cited. Locate the result or qualify the claim as unsupported.")
    elif claim["force"] == "reported":
        terms = content_words(claim["object"] + " " + str(claim.get("predicate", "")))
        quoted = content_words(support)
        if len(terms) >= 2 and len(quoted) >= 2 and terms.isdisjoint(quoted):
            flags.append("No matching English content word for the object/predicate in the evidence. "
                         "Identify the result-bearing text and check synonyms, translation or a missing result.")
    if any(r.get("anchors") for r in refs) and not any("finding" in r.get("anchors", {}) for r in refs):
        flags.append("No finding anchor. Identify the result-bearing clause or table cell.")
    for i, ref in enumerate(refs, 1):
        flags.extend(f"Evidence {i}: {msg}" for msg in ref.get("span_review", []))
    # A copied clause with only polarity words removed deserves a side-by-side comparison.
    tokens = lambda s: re.findall(r"[^\W_]+", s.casefold())
    statement_words = tokens(statement)
    negators = {"not", "never", "no"}
    for ref in refs:
        for sentence in re.split(r"[.!?。！？](?:\s+|$)", ref["quote"]):
            words = tokens(sentence)
            if (len(words) >= 4 and words != statement_words
                    and [w for w in words if w not in negators] ==
                        [w for w in statement_words if w not in negators]):
                flags.append("Polarity differs in otherwise matching text. Check the negation and its object.")
                return flags
    return flags


def quote_pattern(quote):
    pattern = r"\s+".join(re.escape(word) for word in quote.split())
    if quote[0].isascii() and quote[0].isalnum():
        pattern = r"(?<![A-Za-z0-9_])" + pattern
    if quote[-1].isascii() and quote[-1].isalnum():
        pattern += r"(?![A-Za-z0-9_])"
    return re.compile(pattern)


def occurrences(quote, text, start, end):
    pattern = quote_pattern(quote)
    while start < end:
        match = pattern.search(text, start, end)
        if match is None:
            break
        yield match
        start = match.start() + 1  # Overlapping occurrences are ambiguous too.


def doi_value(value):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    url = urlsplit(value)
    if url.scheme.casefold() in {"http", "https"} and url.netloc.casefold() in {"doi.org", "dx.doi.org"}:
        value = unquote(url.path.lstrip("/"))
    elif value.lower().startswith("doi:"):
        value = value[4:].strip()
    return value.casefold() if DOI.fullmatch(value) else ""


def source_identity(source, lines):
    """Compare declared DOIs only with labelled front matter in the supplied text."""
    declarations = {value for field in ("doi", "uri") if (value := doi_value(source.get(field)))}
    found = []
    for n, line in enumerate(lines[:600], 1):
        if END_HEADER.fullmatch(line.strip()) or re.match(r"^\s*(?:\[1\]\s+|1[.)]\s+[A-Z][a-z]+,)", line):
            break
        match = HEADER_DOI.fullmatch(line.strip())
        if match:
            kind, identifier = match.groups()
            found.append({"doi": identifier.casefold(), "label": (kind or "DOI").casefold(), "line": n})
    result = {"declared": sorted(declarations), "material": found, "status": "no_declared_doi"}
    if (source.get("doi") and not doi_value(source["doi"])) or (
            isinstance(source.get("uri"), str) and re.match(r"^https?://(?:dx\.)?doi\.org/", source["uri"], re.I)
            and not doi_value(source["uri"])):
        result.update(status="review", detail="Declared DOI is malformed. Inspect the identifier in the original.")
        return result
    if not declarations:
        return result
    observed = {m["doi"] for m in found}
    if len(declarations) > 1:
        result.update(status="review", detail="Source DOI fields differ. Check their versions and roles.")
    elif len(observed) > 1:
        result.update(status="review", detail="Multiple labelled DOIs in the material. Identify the cited edition.")
    elif declarations <= observed:
        result["status"] = "matched_in_material"
    elif len(observed) == 1 and all(m["label"] in {"doi", "paper", "article"} for m in found):
        version = str(source.get("version") or "")
        if (re.search(r"preprint|arxiv|manuscript|accepted version|\bv\d+\b|\bversion\s+\d+|预印|手稿", version, re.I)
                or any(d.startswith(("10.48550/arxiv.", "10.1101/")) for d in declarations | observed)
                or any(re.search(r"[./_-]v\d+$", d) for d in declarations | observed)
                or next(iter(observed)).endswith((".", ",", ";"))):
            result.update(status="review", detail="Check identifier punctuation and the preprint/published version.")
        else:
            m = found[0]
            result.update(status="conflict", detail=f"Declared DOI {next(iter(declarations))} differs from "
                          f"the material's labelled DOI {m['doi']} at line {m['line']}. "
                          "Inspect the original and register each version separately.")
    else:
        result.update(status="review", detail="No unique matching article DOI in labelled front matter. "
                      "Check the original version or retain an unresolved source identifier.")
    return result


def read_material(source, root):
    data = (root / source["text_file"]).read_bytes()
    text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    require(text.strip(), "source has no readable text; inspect extraction or OCR")
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    return text, offsets, hashlib.sha256(data).hexdigest(), source_identity(source, lines)


def evidence(ref, material):
    text, offsets, digest, identity = material
    require(identity["status"] != "conflict", identity.get("detail", "source DOI conflict"))
    for field in ("quote", "locator"):
        require(isinstance(ref.get(field), str) and ref[field].strip(), "missing " + field)
    quote = ref["quote"]
    require(quote == quote.strip(), "trim evidence quote boundaries")
    first, last = ref.get("lines", (1, len(offsets) - 1))
    if "lines" in ref:
        require(type(first) is int and type(last) is int and 1 <= first <= last < len(offsets),
                "invalid 1-based line window")
    start_window, end_window = offsets[first-1], offsets[last]
    matches = occurrences(quote, text, start_window, end_window)
    match = next(matches, None)
    require(match is not None, f"quote not found in lines {first}–{last}")
    second = next(matches, None)
    if second is not None:
        positions = [match.start(), second.start()]
        for _ in range(3):
            extra = next(matches, None)
            if extra is None:
                break
            positions.append(extra.start())
        locs = ", ".join(str(bisect_right(offsets, pos)) for pos in positions)
        raise ValueError(f"ambiguous quote; candidate start lines (first five): {locs}. "
                         "Narrow lines or extend the quote.")
    start, end = match.span()
    out = {k: v for k, v in ref.items() if k not in {"span_review", "anchor_offsets"}}
    out.update(quote=match.group(), lines=ref.get("lines", [bisect_right(offsets, start),
               bisect_right(offsets, end-1)]), start=start, end=end, text_sha256=digest)
    notes, spans = [], {}
    if "anchors" in ref:
        require(isinstance(ref["anchors"], dict) and ref["anchors"], "anchors must be a nonempty object")
        for role, phrase in ref["anchors"].items():
            require(role in ANCHORS and isinstance(phrase, str) and phrase and phrase == phrase.strip(),
                    "invalid anchor role or phrase: " + role)
            inside = occurrences(phrase, match.group(), 0, end - start)
            part = next(inside, None)
            require(part is not None and next(inside, None) is None,
                    f"{role} anchor must occur exactly once in its quote")
            spans[role] = [start + part.start(), start + part.end()]
        out["anchor_offsets"] = spans
    sentences = [m.end() for m in re.finditer(r"[.!?](?=\s+[A-Z])|[。！？](?=\s*\S)", match.group())]
    if sentences:
        boundaries = [start, *(start + i for i in sentences), end]
        for left, right in zip(boundaries, boundaries[1:]):
            if not spans or not any(a < right and b > left for a, b in spans.values()):
                notes.append("Test removing the sentence at offsets " + str([left, right]) +
                             "; retain it if needed for subject, result or scope.")
    if re.search(r"(?:\b(?:not|never|without|may|might)|并未|没有|可能)\s*$",
                 text[max(0, start-24):start], re.I):
        notes.append("Inspect the immediately preceding negation or hedge before quoting this fragment.")
    if notes:
        out["span_review"] = notes
    return out


def bind(draft_path):
    draft = load(draft_path)
    sources = {s["id"]: s for s in draft["sources"]}
    require(len(sources) == len(draft["sources"]), "source ids must be unique")
    claims, issues, seen, materials = [], [], set(), {}
    for index, c in enumerate(draft["claims"], 1):
        try:
            require(isinstance(c, dict), "claim must be an object")
            for key in ("id", "statement", "subject", "relation", "object", "force", "basis"):
                require(isinstance(c.get(key), str) and c[key].strip(), "missing " + key)
            require(c["id"] not in seen, "duplicate claim id")
            seen.add(c["id"])
            require(c["relation"] in RELATIONS, "unknown relation class")
            require(c["force"] in {"reported", "inferred", "proposed"}, "unknown attribution")
            require(isinstance(c["evidence"], list) and c["evidence"], "missing evidence")
            refs = []
            for ref in c["evidence"]:
                require(isinstance(ref, dict), "evidence must be an object")
                sid = ref["source_id"]
                if sid not in materials:
                    materials[sid] = read_material(sources[sid], draft_path.parent)
                refs.append(evidence(ref, materials[sid]))
            flags = review_flags(c, refs)
            for sid in dict.fromkeys(r["source_id"] for r in refs):
                check = materials[sid][3]
                if check["status"] == "review":
                    flags.append(f"Source {sid}: " + check["detail"])
            claims.append({**c, "evidence": refs, "review_flags": flags})
        except (ValueError, KeyError, IndexError, TypeError, OSError) as err:
            issues.append({"input_index": index, "id": c.get("id") if isinstance(c, dict) else None,
                           "reason": str(err), "review": "Inspect claim and original material at this input index."})
    return {"case_id": draft["case_id"], "sources": list(sources.values()), "claims": claims,
            "source_checks": {sid: material[3] for sid, material in materials.items()},
            "issues": issues, "binding_status": "complete" if claims and not issues else "partial" if claims else "no_verified_claims"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    save(args.output, bind(args.draft))
