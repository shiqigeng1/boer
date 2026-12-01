"""Build an aggregate comparison from local report.json files; omit paper text."""
import argparse
import json
from pathlib import Path


def bundle(directory):
    report = json.loads((directory / "report.json").read_text(encoding="utf8"))
    ident = json.loads((directory / "parser-sha256.json").read_text(encoding="utf8"))
    keys = ["anchors", "readable", "located", "adjacent", "ordered", "paragraphs", "windows", "hits",
            "section_matches", "section_expected", "section_extra"]
    slim = lambda s: {k: s.get(k, 0) for k in keys}
    item = {"total": slim(report["total"]), "by_paper": {k: slim(v) for k, v in report["summary"].items()},
            "parser_sha256": ident}
    struct = report["detail"]["structures"]
    eq = struct["equation_numbered_block"] or {}
    item["table_cells_with_both_headers"] = len(struct["table_values_with_both_labels"])
    item["table_cells_expected"] = 4
    item["example_cell_evidence"] = struct["table_evidence"][:1]
    item["equation"] = {k: eq.get(k) for k in ("id", "symbol_sequence", "subscript_sequence")}
    item["heading_false_positive_examples"] = {
        key: ent["outline"]["extra_block_ids"][:2] for key, ent in report["detail"].items()
        if "outline" in ent and ent["outline"]["extra_block_ids"]}
    return item


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("runs", nargs="+", help="LABEL=DIRECTORY")
    args = ap.parse_args()
    summary = {label: bundle(Path(directory)) for label, directory in (run.split("=", 1) for run in args.runs)}
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
