"""Locate source lines or individual table cells for an Agent's question."""
import argparse
from collections import defaultdict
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


def condition_pairs(specs):
    pairs=[]
    for spec in specs:
        if not isinstance(spec,str) or "=" not in spec:
            raise ValueError("each row condition must be a column=value string")
        column,value=spec.split("=",1)
        path=[search_form(s) for s in column.split(">")]
        if not all(path) or not search_form(value):
            raise ValueError("row condition needs a nonempty column and printed value")
        pairs.append((path,search_form(value)))
    return pairs


def matches_path(headers,requested):
    names = [search_form(h["text"]) for h in headers]
    return any(names[start:start+len(requested)]==requested for start in range(len(names)))


def lookup_cells(tables, row_label, col_label, table_id, where=()):
    requested = [col_label] if isinstance(col_label,str) else col_label
    for table in tables:
        if table_id and table_id not in (table["id"], table.get("label")):
            continue
        rows = table["rows"]
        header_rows = table["header_rows"]
        headers = [c for row in rows[:header_rows] for c in row if c.get("text")]
        per_col = {col:[h for h in headers if h["col"] <= col < h["col"]+h["colspan"]]
                   for col in range(1, table["ncols"]+1)}
        cond_columns = [[col for col,hs in per_col.items() if matches_path(hs,path)] for path,_ in where]
        if any(len(cols)!=1 for cols in cond_columns):
            continue
        body_cells = [c for row in rows[header_rows:] for c in row]
        conditional = []
        for cols,(_,value) in zip(cond_columns,where):
            col=cols[0]
            by_row={}
            for c in body_cells:
                if (c["status"]=="observed" and c.get("sources") and c["col"]<=col<c["col"]+c["colspan"] and
                        search_form(c["text"] or "")==value):
                    for r in range(c["row"], c["row"]+c["rowspan"]):
                        by_row[r]=c
            # Retain each condition separately, including different constraints on the same column.
            conditional.append((col,by_row))
        labels_by_row = defaultdict(list)
        for label in body_cells:
            if search_form(label["text"] or "")==row_label:
                for r in range(label["row"],min(len(rows)+1,label["row"]+label["rowspan"])):
                    labels_by_row[r].append(label)
        for r,labels in sorted(labels_by_row.items()):
            if any(r not in by_row for _,by_row in conditional):
                continue
            for v in rows[r-1]:
                parents = per_col[v["col"]]
                row_sources = [c for c in labels if c is not v]
                if not row_sources or not matches_path(parents,requested):
                    continue
                item = {"table":table["id"],"label":table["label"],"row_label":row_sources[0],
                        "column_labels":parents,"cell":v}
                if len(row_sources)>1:
                    item["row_label_candidates"] = row_sources
                if conditional:
                    item["conditions"] = [{"column_labels":per_col[col],"cell":by_row[r]}
                                          for col,by_row in conditional]
                yield item


def body_runs(index_path, index):
    """Stream prose blocks with physical lineage; stop at interruptions or unselected pages."""
    last = None
    seams = set()
    if index.get("structure"):
        structure = json.loads((index_path.parent / index["structure"]).read_text(encoding="utf8"))
        seams = {(s["from"]["id"],s["to"]["id"]) for s in structure.get("continuations", [])}
    for entry in index["pages"]:
        page = json.loads((index_path.parent / entry["path"]).read_text(encoding="utf8"))
        for block in page["blocks"]:
            kind = block["kind"]
            if kind in {"running_header","running_footer","page_number","footnote"}:
                continue
            if not block.get("lines"):
                last = None
                continue
            adjacent = False
            if last and kind == "paragraph" and last[1]["kind"] == kind:
                prev_page, prev = last
                ends_open = re.search(r"[\w,\-‐\u00ad]$",prev["text"].rstrip()) is not None
                starts_within = re.match(r"[a-z\u3400-\u9fff]",block["text"].lstrip()) is not None
                same_section = prev.get("section_path") == block.get("section_path")
                cross_page = (prev_page+1 == entry["page"] and
                              (prev["id"],block["id"]) in seams)
                cross_column = prev_page == entry["page"] and prev.get("column") != block.get("column")
                adjacent = ends_open and starts_within and same_section and (cross_page or cross_column)
            lines = [(entry["page"],block["id"],i+1,line) for i,line in enumerate(block["lines"])]
            yield adjacent,lines
            last = (entry["page"],block)


def passage_parts(span):
    parts = []
    for page, bid, line_no, line in span:
        if not parts or parts[-1]["block"] != bid:
            parts.append({"physical_page":page,"block":bid,"line_first":line_no,
                          "line_last":line_no,"quote":line["text"],"bbox":list(line["bbox"])})
            continue
        part = parts[-1]
        part["line_last"] = line_no
        part["quote"] += "\n"+line["text"]
        a,b,c,d = part["bbox"]
        x,y,z,w = line["bbox"]
        part["bbox"] = [min(a,x),min(b,y),max(c,z),max(d,w)]
    return parts


def passages(index_path, index, terms):
    # Widen only until the query matches and discard redundant leading lines.
    # Keep neighboring blocks as separate literal quotations for source review.
    window = []
    for adjacent, lines in body_runs(index_path,index):
        if not adjacent:
            window.clear()
        for line in lines:
            window.append(line)
            window = window[-12:]
            def matches(items):
                return match_terms("\n".join(item[3]["text"] for item in items),terms)
            if matches(window):
                while len(window)>1 and matches(window[1:]):
                    window.pop(0)
                parts = passage_parts(window)
                yield {"kind":"passage","parts":parts,"check_join_on_page_image":len(parts)>1}
                window.clear()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("terms", nargs="*", help="all literal terms must occur within a cell or at most three lines")
    parser.add_argument("--row", help="exact row label for structural lookup")
    parser.add_argument("--column", action="append", help="column heading; repeat from outer to inner")
    parser.add_argument("--table", help="restrict lookup to block id or printed table number")
    parser.add_argument("--where", action="append", default=[], metavar="COLUMN=VALUE",
                        help="require observed row fields; repeat as needed; use > for nested headings")
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--passages", action="store_true", help="search up to twelve printed lines and retain literal source parts")
    parser.add_argument("--also", type=Path, action="append", default=[], help="additional document index, may repeat")
    args = parser.parse_args()
    terms = [search_form(t) for t in args.terms]
    if not all(terms) or args.limit < 1:
        parser.error("terms must contain text and --limit must be positive")
    structural = bool(args.row or args.column or args.table or args.where)
    try:
        conditions = condition_pairs(args.where)
    except ValueError as exc:
        parser.error(str(exc))
    if structural:
        if terms or args.passages or not (args.row and args.column):
            parser.error("use --row with --column and no positional search terms")
    elif not terms:
        parser.error("supply literal terms, or --row and --column")
    from itertools import islice
    ids = set()
    for index_path in [args.index,*args.also]:
        index = json.loads(index_path.read_text(encoding="utf-8"))
        doc_id = index["document_id"]
        if doc_id in ids:
            parser.error("indexes reuse a document ID; parse each input with a distinct --id")
        ids.add(doc_id)
        if structural:
            tables = json.loads((index_path.parent / index["tables"]["json"]).read_text(encoding="utf-8"))
            items = lookup_cells(tables["tables"],search_form(args.row),[search_form(c) for c in args.column],
                                 args.table,conditions)
        elif args.passages:
            items = passages(index_path,index,terms)
        else:
            items = (hit for entry in index["pages"] for hit in
                     hits(json.loads((index_path.parent / entry["path"]).read_text(encoding="utf8")),terms))
        for item in islice(items,args.limit):
            print(json.dumps(dict(document_id=doc_id,**item),ensure_ascii=False))


if __name__ == "__main__":
    main()
