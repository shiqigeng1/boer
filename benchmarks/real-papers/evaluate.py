"""Offline audit of a paper extraction directory against attributed source anchors."""
import argparse
import csv
import hashlib
import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKC", s).casefold() if c.isalnum())


def read(name):
    return json.loads(Path(name).read_text(encoding="utf-8-sig"))


def page_text(block):
    if block.get("kind") == "table":
        return " ".join(c["text"] for c in block.get("cells", []))
    return block.get("text", "")


def source_strings(inputs):
    return {
        "mckinney": (inputs / "pandas_scipy.rst").read_text(encoding="utf8"),
        "seabold": (inputs / "my_paper.rst").read_text(encoding="utf8"),
        "wilson": " ".join(ET.parse(inputs / "wilson.xml").getroot().itertext())
    }


def whole_paragraphs(inputs):
    sources = source_strings(inputs)
    catalogue = {k: [norm(p) for p in re.split(r"\n\s*\n", sources[k])]
                 for k in ("mckinney", "seabold")}
    catalogue["wilson"] = [norm("".join(p.itertext())) for p in ET.parse(inputs / "wilson.xml").findall(".//body//p")]
    groups = defaultdict(list)
    with (ROOT / "fulltext.tsv").open(encoding="utf8") as f:
        for paper, page, prefix in list(csv.reader(f, delimiter="\t"))[1:]:
            matches = [p for p in catalogue[paper] if p.startswith(norm(prefix))]
            assert len(matches) == 1, (paper, prefix)
            groups[(paper, int(page))].append((prefix, matches[0]))
    return groups


def window_recall(page, named_paragraphs):
    observed = norm(" ".join(page_text(b) for b in page["blocks"]))
    out = []
    for name, target in named_paragraphs:
        starts = sorted(set(range(0, max(1, len(target)-23), 16)) | {max(0, len(target)-24)})
        hits = sum(target[j:j+24] in observed for j in starts)
        out.append({"prefix": name, "normalized_length": len(target), "hits": hits, "windows": len(starts)})
    return out


def on_side(box, width, side):
    if not box or len(box) != 4:
        return False
    # Allow protruding glyphs near the gutter while excluding full-width blocks.
    return box[2] > box[0] and box[3] > box[1] and (
        box[2] <= .52 * width if side == "L" else box[0] >= .48 * width)


def section_precision(paper, n, page, rows):
    # The six page images have 14 selected in-text headings plus References.
    expected = [(norm(row[4]), row[2]) for row in rows if row[3] == "heading"]
    if (paper, n) == ("seabold", 4):
        expected.append(("references", "R"))
    # Outside the section-heading scope: the article title and the boxed-list
    # title are separately valid display titles if typed as heading.
    accepted_other = {("mckinney", 1): {norm("Data Structures for Statistical Computing in Python")},
                      ("wilson", 2): {norm("Box 1. Summary of Best Practices")}}.get((paper, n), set())
    found, unassigned, other = set(), [], []
    for b in (b for b in page["blocks"] if b["kind"] == "heading"):
        key = norm(page_text(b))
        matches = [i for i, (text, side) in enumerate(expected) if key == text and
                   on_side(b["bbox"], page["size_pt"][0], side) and i not in found]
        if matches:
            found.add(matches[0])
        elif key in accepted_other:
            other.append(b["id"])
        else:
            unassigned.append(b["id"])
    return {"matched": len(found), "expected": len(expected), "extra_block_ids": unassigned,
            "other_valid_display_titles": other}


def check_anchors(page, rows):
    blocks = page["blocks"]
    width = page["size_pt"][0]
    segments = [norm(page_text(b)) for b in blocks]
    stream = "".join(segments)
    starts, n = [], 0
    for segment in segments:
        starts.append(n)
        n += len(segment)
    out = []
    for row in rows:
        phrase, side, role = row[4], row[2], row[3]
        key = norm(phrase)
        candidates = []
        for m in re.finditer(re.escape(key), stream):
            touched = [i for i, (s, seg) in enumerate(zip(starts, segments))
                       if seg and m.start() < s + len(seg) and m.end() > s]
            nearby = all(on_side(blocks[i].get("bbox"), width, side) and blocks[i].get("id") for i in touched)
            sole = len(touched) == 1 and segments[touched[0]] == key
            # When a heading also appears in a sidebar or prose, resolve by the
            # independently labelled physical column, then exact block content.
            candidates.append((not nearby, not sole, m.start(), touched))
        item = {"key": phrase, "side": side, "role": role, "readable": bool(candidates),
                "located": False, "typed_heading": False, "offset": None, "evidence": []}
        if candidates:
            wrong_side, _, pos, touched = min(candidates)
            item.update(located=not wrong_side, offset=pos,
                        typed_heading=role == "heading" and len(touched) == 1 and
                        blocks[touched[0]]["kind"] == "heading" and segments[touched[0]] == key,
                        evidence=[{"id": blocks[i]["id"], "bbox": blocks[i].get("bbox"),
                                   "kind": blocks[i]["kind"]} for i in touched])
        out.append(item)
    return out


def annotations(page, spec, index_path):
    table, eq = spec["table"], spec["equation"]
    blocks = page["blocks"]
    by_id = {b["id"]: b for b in blocks}
    tuples, proof = [], []
    candidates = [b for b in blocks if b["kind"] == "table"]
    if index_path.is_file():
        for obj in read(index_path)["tables"]:
            for part in obj["parts"]:
                if part["page"] != page["physical_page"]:
                    continue
                cells = []
                for row in obj["rows"]:
                    for c in row:
                        refs = [ref for ref in c["sources"] if ref["physical_page"] == part["page"]
                                and ref["block_id"] in by_id and on_side(ref["bbox"], page["size_pt"][0], "L")
                                and part["bbox"][1]-2 <= (ref["bbox"][1]+ref["bbox"][3])/2 <= part["bbox"][3]+2]
                        if refs:
                            cells.append({**c, "bbox": refs[0]["bbox"], "source_id": refs[0]["block_id"]})
                candidates.append({"id": obj["id"], "cells": cells,
                                   "bbox": part["bbox"], "index": "tables/index.json"})
    for b in candidates:
        if not on_side(b["bbox"], page["size_pt"][0], "L"):
            continue
        cells = b.get("cells", [])
        for rid, row in enumerate(table["body"]):
            for cid, value in enumerate(row):
                for d in [c for c in cells if (c["text"] or "").strip() == value]:
                    labels = [c for c in cells if c["row"] == d["row"] and c["col"] < d["col"]]
                    headers = [c for c in cells if c["col"] == d["col"] and c["row"] < d["row"]]
                    if any(norm(c["text"] or "") == norm(table["row_headers"][rid]) for c in labels) and any(
                            norm(c["text"] or "") == norm(table["column_headers"][cid]) for c in headers):
                        tuples.append(value)
                        proof.append({"value": value, "row": d["row"], "col": d["col"],
                                      "id": d.get("source_id", b["id"]),
                                      "bbox": d.get("bbox"), "view": b.get("index","page JSON")})
    best = None
    for b in blocks:
        if b["kind"] != "equation" or not on_side(b["bbox"], page["size_pt"][0], eq["side"]):
            continue
        body = page_text(b)
        markup = " ".join(l.get("math_markup_candidate", "") for l in b.get("lines", []))
        if eq["printed_label"] not in re.sub(r"\s", "", body + markup):
            continue
        symbol_order = bool(re.search(".*?".join("(?:" + s + ")" for s in eq["symbols_in_order"]), body, re.S))
        scripts = re.findall(r"<sub>(.*?)</sub>", markup, re.I | re.S)
        best = {"id": b["id"], "bbox": b["bbox"], "symbol_sequence": symbol_order,
                "subscript_sequence": scripts == eq["subscripts_in_order"], "observed_subscripts": scripts,
                "observed_text": body, "observed_markup": markup}
        if symbol_order:
            break
    return {"table_values_with_both_labels": sorted(set(tuples)), "table_evidence": proof,
            "equation_numbered_block": best}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("result_root", type=Path)
    ap.add_argument("report", type=Path)
    ap.add_argument("--inputs", type=Path, default=ROOT)
    args = ap.parse_args()
    for obj in read(ROOT / "sources.json"):
        actual = hashlib.sha256((args.inputs / obj["file"]).read_bytes()).hexdigest()
        assert actual == obj["sha256"], obj["file"]
    source = {k: norm(v) for k, v in source_strings(args.inputs).items()}
    groups = defaultdict(list)
    with (ROOT / "gold.tsv").open(encoding="utf8") as f:
        for row in list(csv.reader(f, delimiter="\t"))[1:]:
            assert len(row) == 5 and norm(row[4]) in source[row[0]], row
            groups[(row[0], int(row[1]))].append(row)
    paragraphs = whole_paragraphs(args.inputs)
    summary, detail = {}, {}
    for (paper, n), rows in groups.items():
        page = read(args.result_root / paper / "pages" / f"p{n:04d}.json")
        assert page["physical_page"] == n
        anchors = check_anchors(page, rows)
        transitions = [bool(x["readable"] and y["readable"] and x["offset"] < y["offset"])
                       for x, y in zip(anchors, anchors[1:])]
        headers = [x for x in anchors if x["role"] == "heading"]
        windows = window_recall(page, paragraphs[(paper, n)])
        outline = section_precision(paper, n, page, rows)
        stats = Counter(anchors=len(anchors), readable=sum(x["readable"] for x in anchors),
                        located=sum(x["located"] for x in anchors), adjacent=len(transitions),
                        ordered=sum(transitions), headings=len(headers), typed=sum(x["typed_heading"] for x in headers),
                        paragraphs=len(windows), windows=sum(w["windows"] for w in windows),
                        hits=sum(w["hits"] for w in windows), section_matches=outline["matched"],
                        section_expected=outline["expected"], section_extra=len(outline["extra_block_ids"]),
                        other_display_titles=len(outline["other_valid_display_titles"]))
        summary.setdefault(paper, Counter()).update(stats)
        detail[f"{paper}:{n}"] = {"anchors": anchors, "adjacent_transitions": transitions,
                                   "fulltext": windows, "outline": outline}
        if (paper, n) == ("seabold", 4):
            detail["structures"] = annotations(page, read(ROOT / "structures.json"),
                                               args.result_root / paper / "tables" / "index.json")
    result = {"summary": summary, "total": sum(summary.values(), Counter()), "detail": detail}
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    print(json.dumps(summary), json.dumps(result["total"]), json.dumps(detail["structures"], ensure_ascii=False))


if __name__ == "__main__":
    main()
