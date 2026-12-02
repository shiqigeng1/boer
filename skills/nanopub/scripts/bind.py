"""Bind expert-curated atomic claims to exact, bounded excerpts of local UTF-8 text."""
import argparse
import hashlib
import json
import re
from pathlib import Path


RELATIONS = {"association", "comparison", "measurement", "no_detection", "limit",
             "causal_effect", "hypothesis", "prediction", "other"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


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
    return flags


def evidence(ref, sources, root):
    source = sources[ref["source_id"]]
    path = root / source["text_file"]
    data = path.read_bytes()
    text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.splitlines(keepends=True)
    first, last = ref["lines"]
    require(type(first) is int and type(last) is int and 1 <= first <= last <= len(lines),
            "invalid 1-based line window")
    for field in ("quote", "locator"):
        require(isinstance(ref.get(field), str) and ref[field].strip(), "missing " + field)
    require(ref["quote"] == ref["quote"].strip(), "trim evidence quote boundaries")
    window = "".join(lines[first-1:last])
    pattern = r"\s+".join(re.escape(word) for word in ref["quote"].split())
    if ref["quote"][0].isascii() and ref["quote"][0].isalnum():
        pattern = r"(?<![A-Za-z0-9_])" + pattern
    if ref["quote"][-1].isascii() and ref["quote"][-1].isalnum():
        pattern += r"(?![A-Za-z0-9_])"
    matches = list(re.finditer(pattern, window))
    require(len(matches) == 1, f"expected one match in lines {first}–{last}, found {len(matches)}")
    match, = matches
    start = sum(map(len, lines[:first-1])) + match.start()
    return {**ref, "quote": match.group(), "start": start, "end": start + len(match.group()),
            "text_sha256": hashlib.sha256(data).hexdigest()}


def bind(draft_path):
    draft = load(draft_path)
    sources = {s["id"]: s for s in draft["sources"]}
    require(len(sources) == len(draft["sources"]), "source ids must be unique")
    claims, issues, seen = [], [], set()
    for index, c in enumerate(draft["claims"], 1):
        try:
            for key in ("id", "statement", "subject", "relation", "object", "force", "basis"):
                require(isinstance(c.get(key), str) and c[key].strip(), "missing " + key)
            require(c["id"] not in seen, "duplicate claim id")
            seen.add(c["id"])
            require(c["relation"] in RELATIONS, "unknown relation class")
            require(c["force"] in {"reported", "inferred", "proposed"}, "unknown attribution")
            require(isinstance(c["evidence"], list) and c["evidence"], "missing evidence")
            refs = [evidence(ref, sources, draft_path.parent) for ref in c["evidence"]]
            claims.append({**c, "evidence": refs, "review_flags": review_flags(c, refs)})
        except (ValueError, KeyError, IndexError, TypeError, OSError) as err:
            issues.append({"input_index": index, "id": c.get("id") if isinstance(c, dict) else None,
                           "reason": str(err), "review": "Inspect claim and original material at this input index."})
    return {"case_id": draft["case_id"], "sources": list(sources.values()), "claims": claims,
            "issues": issues, "binding_status": "complete" if claims and not issues else "partial" if claims else "no_verified_claims"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    save(args.output, bind(args.draft))
