"""Locate source lines or individual table cells for an Agent's question."""
import argparse
import json
from pathlib import Path
import re
import unicodedata


def search_form(value):
    value = re.sub(r"(?<=[^\W\d_])[-‐\u00ad]\s*\n\s*(?=[^\W\d_])", "", value)
    value = unicodedata.normalize("NFKC", value).casefold()
    value = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", value)
    return " ".join(value.split())


def match_terms(value, terms):
    normalized = search_form(value)
    return all(term in normalized for term in terms)


def hits(page, terms):
    for b in page["blocks"]:
        base = {"physical_page": page["physical_page"], "block": b["id"], "kind": b["kind"]}
        rows = b.get("unruled_rows_candidate", [])
        cells = b.get("cells", []) or [c for row in rows for c in row]
        for cell in cells:
            if cell.get("text") and match_terms(cell["text"], terms):
                yield dict(base, kind="cell", row=cell["row"], col=cell["col"], quote=cell["text"],
                           bbox=cell["bbox"], source_block=cell.get("source_block", b["id"]))
        # Compare up to three contiguous printed lines, only within a single block.
        lines = b.get("lines", [])
        last_end = -1
        for i, line in enumerate(lines):
            if i <= last_end:
                continue
            for j in range(i, min(i + 3, len(lines))):
                span = lines[i:j + 1]
                quote = "\n".join(item["text"] for item in span)
                if match_terms(quote, terms):
                    # Return the tightest matching lines and their original spelling.
                    if j > i and match_terms("\n".join(x["text"] for x in span[1:]), terms):
                        continue
                    yield dict(base, quote=quote, lines=[{"index": i+k+1, "bbox": x["bbox"]}
                                                        for k, x in enumerate(span)])
                    last_end = j
                    break


def lookup_cells(tables, row_label, col_label, table_id):
    requested = [col_label] if isinstance(col_label,str) else col_label
    for table in tables:
        if table_id and table_id not in (table["id"], table.get("label")):
            continue
        rows = table["rows"]
        header_rows = table["header_rows"]
        headers = [c for row in rows[:header_rows] for c in row if c.get("text")]
        labels = [c for row in rows[header_rows:] for c in row
                  if search_form(c["text"] or "") == row_label]
        for label in labels:
            for row in rows[label["row"]-1:label["row"]-1+label["rowspan"]]:
                for v in row:
                    if v is label:
                        continue
                    parents = [h for h in headers if h["col"] <= v["col"] < h["col"]+h["colspan"]]
                    names = [search_form(h["text"]) for h in parents]
                    if any(names[start:start+len(requested)] == requested for start in range(len(names))):
                        yield {"table": table["id"], "label": table["label"], "row_label": label,
                               "column_labels": parents, "cell": v}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("terms", nargs="*", help="all literal terms must occur within a cell or at most three lines")
    parser.add_argument("--row", help="exact row label for structural lookup")
    parser.add_argument("--column", action="append", help="column heading; repeat from outer to inner")
    parser.add_argument("--table", help="restrict lookup to block id or printed table number")
    parser.add_argument("--limit", type=int, default=12)
    args = parser.parse_args()
    terms = [search_form(t) for t in args.terms]
    if not all(terms) or args.limit < 1:
        parser.error("terms must contain text and --limit must be positive")
    index = json.loads(args.index.read_text(encoding="utf-8"))
    if args.row or args.column or args.table:
        if terms or not (args.row and args.column):
            parser.error("use --row with --column and no positional search terms")
        tables = json.loads((args.index.parent / index["tables"]["json"]).read_text(encoding="utf-8"))
        from itertools import islice
        for item in islice(lookup_cells(tables["tables"], search_form(args.row),
                                        [search_form(c) for c in args.column], args.table), args.limit):
            print(json.dumps(item, ensure_ascii=False))
        return
    if not terms:
        parser.error("supply literal terms, or --row and --column")
    count = 0
    for entry in index["pages"]:
        page = json.loads((args.index.parent / entry["path"]).read_text(encoding="utf-8"))
        for hit in hits(page, terms):
            print(json.dumps(hit, ensure_ascii=False))
            count += 1
            if count == args.limit:
                return


if __name__ == "__main__":
    main()
