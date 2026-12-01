"""Build auditable document-level views of positioned PDF text."""
from collections import Counter
import re


FURNITURE = {"running_header", "running_footer", "page_number"}


def word_inventory(lines):
    """Keep multiplicity: overprinted identical words are distinct source observations."""
    return Counter((word["text"], tuple(word["bbox"])) for line in lines for word in line["words"])


def check_words(before, blocks):
    after = word_inventory(line for b in blocks for line in b.get("lines", b.get("source_lines", [])))
    def locations(counter):
        return [{"text": text, "bbox": list(box), "occurrences": count}
                for (text, box), count in counter.items()]
    return {"input_words": sum(before.values()), "indexed_words": sum(after.values()),
            "missing": locations(before - after), "additional": locations(after - before)}


def reference(page, block):
    return {"id": block["id"], "physical_page": page["physical_page"], "bbox": block["bbox"]}


def seam(prev, curr):
    """Suggest a boundary for inspection. Leave the source spelling and blocks unchanged."""
    p, a = prev
    q, b = curr
    if q["physical_page"] != p["physical_page"] + 1 or a["kind"] != "paragraph" or b["kind"] != "paragraph":
        return
    if a.get("section_path") != b.get("section_path") or not a["lines"] or not b["lines"]:
        return
    tail, head = a["lines"][-1], b["lines"][0]
    if tail["bbox"][3] < .68 * p["size_pt"][1] or head["bbox"][1] > .32 * q["size_pt"][1]:
        return
    left, right = tail["text"].rstrip(), head["text"].lstrip()
    if not (left and right) or not re.search(r"[a-zA-Z,\-‐\u00ad]$", left) or not re.match(r"[a-z]", right):
        return
    return {"from": reference(p, a), "to": reference(q, b), "tail": left, "head": right,
            "status": "candidate", "reason": "adjacent page edges, same section, open ending and lowercase start"}


def document_structure(pages):
    result = {"sections": [], "bibliography_sections": [], "pages": [], "continuations": [],
              "note": "Reading order and continuity are layout hypotheses."}
    previous = None
    for page in pages:
        row = {"physical_page": page["physical_page"], "reading_order": [], "furniture": [], "footnotes": [],
               "bibliography_blocks": []}
        body = []
        for b in page["blocks"]:
            kind = b["kind"]
            if kind in FURNITURE or kind == "footnote":
                row["footnotes" if kind == "footnote" else "furniture"].append(
                    dict(reference(page, b), kind=kind, text=b["text"]))
                continue
            row["reading_order"].append(b["id"])
            body.append(b)
            if kind == "heading":
                path = b["section_path"]
                result["sections"].append(dict(reference(page, b), title=b["text"], level=b["level"],
                                               parent=path[-2] if len(path) > 1 else None))
                title = re.sub(r"^[\d.\s]+", "", b["text"]).strip().casefold()
                if re.sub(r"\s+", "", title).rstrip(".:：") in {
                    "references", "bibliography", "literaturecited", "参考文献", "參考文獻"}:
                    result["bibliography_sections"].append(b["id"])
            elif any(s in result["bibliography_sections"] for s in b.get("section_path", [])):
                row["bibliography_blocks"].append(b["id"])
        if previous and body:
            candidate = seam(previous, (page, body[0]))
            if candidate:
                result["continuations"].append(candidate)
        previous = (page, body[-1]) if body else None
        result["pages"].append(row)
    return result
