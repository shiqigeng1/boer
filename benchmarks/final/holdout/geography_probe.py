"""Compare published PDF parser outputs against a preregistered PLOS JATS article."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import unicodedata
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET


HERE = Path(__file__).resolve().parent


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def clean(s):
    return re.sub(r"[\s\-\u00ad]+", "", unicodedata.normalize("NFKC", s).casefold())


def contents(node):
    return "".join(node.itertext())


def packets(records):
    return " ".join(p["quote"] for p in records)


def claims(text, gold):
    text = clean(text)
    return {key: all(clean(t) in text for t in terms) for key, terms in gold.items()}


def evaluate(out, gold, xml):
    objects_path = out / "paper-objects.json"
    objects = read(objects_path) if objects_path.exists() else {}
    fm = objects.get("front_matter", {})
    doc = read(out / "document.json")
    sections = read(out / "structure.json")["sections"]
    pages = {p["physical_page"]: p for p in (read(f) for f in (out / "pages").glob("*.json"))}
    page_blocks = pages[1]["blocks"]
    raw = " ".join(b["text"] for b in page_blocks)
    typed_abstract = packets(fm.get("abstract", []))
    typed_byline = packets(fm.get("byline", []))
    title_lines = " ".join(b["text"] for b in page_blocks if b["kind"] == "title_candidate")
    source_abstract = contents(xml.find(".//abstract"))
    source_title = contents(xml.find(".//article-title"))
    source_authors = [n.findtext("given-names") + " " + n.findtext("surname")
                      for n in xml.findall(".//contrib-group/contrib[@contrib-type='author']/name")]
    assert source_title == gold["title"] and source_authors == gold["authors"]
    assert all(claims(source_abstract, gold["abstract_claims"]).values())
    refs = objects.get("bibliography", [])
    source_refs = {r.findtext("label"): r.find("mixed-citation") for r in xml.findall(".//ref-list/ref")}
    assert len(source_refs) == gold["references"]["expected_total"]
    checkpoints = {}
    all_ids = {page: {b["id"] for b in p["blocks"]} for page, p in pages.items()}
    for number, expected in gold["references"].items():
        if number == "expected_total":
            continue
        assert clean(expected) in clean(contents(source_refs[number]))
        entry = next((r for r in refs if str(r.get("number")) == number), {})
        parts = entry.get("parts", [])
        quote = clean(packets(parts))
        # A packet containing most of a page cannot support an unambiguous association.
        other_titles = []
        for other_n, citation in source_refs.items():
            title = citation.find("article-title")
            if other_n != number and title is not None:
                target = clean(contents(title)).strip(".")
                if len(target) >= 18 and target in quote:
                    other_titles.append(other_n)
        grounded = bool(parts) and all(t["block"] in all_ids.get(t["physical_page"], set()) for t in parts)
        target_found = clean(expected) in quote
        checkpoints[number] = {"source_title_present": target_found, "other_numbered_titles_in_same_record": other_titles,
                               "valid_page_blocks": grounded, "n_parts": len(parts),
                               "pages": sorted({t["physical_page"] for t in parts}),
                               "bounded_match": grounded and target_found and not other_titles}
    abstract_claims = claims(typed_abstract, gold["abstract_claims"])
    raw_claims = claims(raw, gold["abstract_claims"])
    sidebar = [t for t in ("Funding:", "Correspondence", "Competing interests", "Copyright", "Citation:")
               if clean(t) in clean(typed_abstract)]
    names = doc.get("metadata", {}).get("author", "")
    metadata_authors = [s.strip() for s in names.split(",")]
    match_authors = all(clean(n) in clean(typed_byline) for n in source_authors)
    visible_names = [b["id"] for b in page_blocks if all(clean(n) in clean(b["text"]) for n in source_authors)
                     and clean(gold["editor_excluded"]) not in clean(b["text"])]
    return {
        "objects_exposed": bool(objects), "metadata_title": doc["metadata"]["title"] == source_title,
        "metadata_authors_exact_order": metadata_authors == source_authors,
        "page_title_candidates_jointly_correct": clean(title_lines) == clean(source_title),
        "typed_title": clean(packets(fm.get("title", []))) == clean(source_title),
        "byline_status": ("correct" if match_authors else "wrong_group" if typed_byline else "absent"),
        "true_byline_blocks_in_raw_page": visible_names, "byline_group_blocks": [t["block"] for t in fm.get("byline", [])],
        "abstract_claims_in_raw_page": raw_claims, "abstract_claims_in_role": abstract_claims,
        "abstract_contaminating_markers": sidebar,
        "bounded_abstract": all(abstract_claims.values()) and not sidebar,
        "sections": {t: any(s["physical_page"] == page and clean(s["title"]) == clean(t) for s in sections)
                     for t, page in gold["main_sections"].items()},
        "bibliography_count": len(refs),
        "sequential_all_71": [str(r.get("number")) for r in refs] == list(source_refs),
        "bibliography_checkpoints": checkpoints,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--parse", action="store_true")
    parser.add_argument("--portable", action="store_true")
    parser.add_argument("--fetch", action="store_true", help="download publisher PDF and JATS if missing")
    a = parser.parse_args()
    gold = read(HERE / "geography-gold.json")
    for name, wanted in read(HERE / "geography-freeze.json")["sha256"].items():
        path = HERE / name
        if a.fetch and not path.exists() and name in {"d.pdf", "d.xml"}:
            fmt = "printable" if name.endswith("pdf") else "manuscript"
            url = f"https://journals.plos.org/plosone/article/file?id={gold['doi']}&type={fmt}"
            with urlopen(Request(url, headers={"User-Agent": "Research PDF reproduction"}), timeout=90) as resp:
                data = resp.read()
            assert hashlib.sha256(data).hexdigest() == wanted
            path.write_bytes(data)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == wanted, name
    if a.parse:
        cmd = [sys.executable, "-B"] + (["-S"] if a.portable else [])
        subprocess.run(cmd + [str(a.skill / "scripts/parse_pdf.py"), str(HERE / "d.pdf"),
                              "--out", str(a.out), "--id", "geography", "--pages", gold["pages"],
                              "--ocr", "off", "--preview", "auto"], check=True)
    result = evaluate(a.out, gold, ET.parse(HERE / "d.xml"))
    print(json.dumps(result, ensure_ascii=False, indent=2))
