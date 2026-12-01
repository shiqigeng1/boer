"""Locate source lines or individual table cells for an Agent's question."""
import argparse
from collections import defaultdict
import json
import math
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
                    bounds=[x["bbox"] for x in span]
                    yield dict(base, quote=quote,line_first=i+1,line_last=j+1,
                               bbox=[min(b[0] for b in bounds),min(b[1] for b in bounds),
                                     max(b[2] for b in bounds),max(b[3] for b in bounds)],
                               lines=[{"index": i+k+1, "bbox": x["bbox"]}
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


def lookup_cells(tables, row_label, col_label, table_id, where=(), row_group=None):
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
        selected_group=None
        if row_group is not None:
            name=search_form(row_group)
            groups={search_form(c["row_group"]["text"]) for c in body_cells if c.get("row_group")}
            matches=[g for g in groups if name and g.startswith(name)]
            if name in groups:
                selected_group=name
            elif len(matches)==1:
                selected_group=matches[0]
            else:
                continue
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
                group=v.get("row_group")
                if selected_group is not None and (not group or search_form(group["text"])!=selected_group):
                    continue
                parents = per_col[v["col"]]
                row_sources = [c for c in labels if c is not v]
                if not row_sources or not matches_path(parents,requested):
                    continue
                item = {"table":table["id"],"label":table["label"],"row_label":row_sources[0],
                        "column_labels":parents,"cell":v}
                if group:
                    item["row_group"]=group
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


def question_tokens(text):
    """Retrieval only: original strings and printed coordinates are kept for citations."""
    stop = {"a","an","of","the","as","at","to","is","in","and","or","it","by","be","can","from",
            "for","what","which","why","how","many","was","were","are","with","on","does","did",
            "their","this","that","these","reported","paper"}
    tokens = re.findall(r"[\u3400-\u9fff]+|[^\W_]+",search_form(text))
    out = set()
    for token in tokens:
        if re.fullmatch(r"[\u3400-\u9fff]+",token):
            out.update(token[i:i+2] for i in range(max(1,len(token)-1)))
        elif token not in stop:
            # Conservative plural normalization also matches "core" against "cores".
            if len(token)>4 and token.endswith("s") and not token.endswith(("ss","is","us")):
                token=token[:-1]
            out.add(token)
    return out


def ranked(indexes, terms, limit):
    """Rank source blocks by a short window of matching original-language terms."""
    query = question_tokens(" ".join(terms))
    if not query:
        raise ValueError("provide content words from the document language")
    candidates = []
    docs_seen = set()
    frequencies = defaultdict(int)
    total = 0
    for index_path in indexes:
        index=json.loads(index_path.read_text(encoding="utf8"))
        doc=index["document_id"]
        if doc in docs_seen:
            raise ValueError("document indexes need distinct IDs")
        docs_seen.add(doc)
        for entry in index["pages"]:
            page=json.loads((index_path.parent/entry["path"]).read_text(encoding="utf8"))
            for b in page["blocks"]:
                if b["kind"] in {"page_number","running_header","running_footer"}:
                    continue
                lines=[{"text":l["text"],"bbox":l["bbox"]} for l in b.get("lines",[])]
                if not lines:
                    continue
                total+=1
                tags=[query & question_tokens(l["text"]) for l in lines]
                present=set().union(*tags)
                if present:
                    for term in present:
                        frequencies[term]+=1
                    candidates.append((doc,entry["page"],b["id"],b["kind"],lines,tags))
    weights={term:math.log1p((total+.5)/(count+.5)) for term,count in frequencies.items()}
    scored=[]
    for doc,pg,bid,kind,lines,tags in candidates:
        best=None
        for start,matched in enumerate(tags):
            if not matched:
                continue
            window=set()
            for end in range(start,min(start+4,len(tags))):
                window.update(tags[end])
                key=(sum(weights[w] for w in sorted(window)),len(window),start-end,-start)
                if best is None or key>best[0]:
                    best=(key,start,end,sorted(window))
        _,start,end,matched=best
        # Keep one line of context either side to expose conditions, units and negation.
        selected=[(pg,bid,i+1,lines[i]) for i in range(max(start-1,0),min(end+2,len(lines)))]
        packet={"kind":"passage","document_id":doc,"block_kind":kind,"parts":passage_parts(selected),
                "matched_terms":matched,"check_join_on_page_image":False}
        scored.append((best[0][:3],packet))
    for _,packet in sorted(scored,key=lambda x:x[0],reverse=True)[:limit]:
        yield packet


def table_inventory(table,limit):
    headers=[cell for row in table["rows"][:table["header_rows"]] for cell in row if cell.get("text")]
    columns=[[c["text"] for c in headers if c["col"]<=col<c["col"]+c["colspan"]]
             for col in range(1,table["ncols"]+1)]
    body=table["rows"][table["header_rows"]:]
    rows=[]
    for row in body[:limit]:
        rows.append([{k:c[k] for k in ("row","col","text","status","rowspan","colspan")} for c in row])
    return {"kind":"table_inventory","table":table["id"],"label":table["label"],
            "pages":[p["page"] for p in table["parts"]],"column_paths":columns,
            "body_rows_total":len(body),"all_body_rows_listed":len(body)<=limit,"body_rows":rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("terms", nargs="*", help="all literal terms must occur within a cell or at most three lines")
    parser.add_argument("--row", help="exact row label for structural lookup")
    parser.add_argument("--column", action="append", help="column heading; repeat from outer to inner")
    parser.add_argument("--table", help="restrict lookup to block id or printed table number")
    parser.add_argument("--where", action="append", default=[], metavar="COLUMN=VALUE",
                        help="require observed row fields; repeat as needed; use > for nested headings")
    parser.add_argument("--row-group", help="printed row-group title, or its unique initial phrase")
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--passages", action="store_true", help="search up to twelve printed lines and retain literal source parts")
    parser.add_argument("--rank", action="store_true", help="rank source passages using partial question terms; returns separate verbatim evidence")
    parser.add_argument("--also", type=Path, action="append", default=[], help="additional document index, may repeat")
    args = parser.parse_args()
    terms = [search_form(t) for t in args.terms]
    if not all(terms) or args.limit < 1:
        parser.error("terms must contain text and --limit must be positive")
    structural = bool(args.row or args.column or args.table or args.where or args.row_group)
    inventory = bool(args.table and not (args.row or args.column or args.where or args.row_group))
    if args.rank:
        if not terms or args.passages or structural:
            parser.error("--rank needs question words without structural selectors or --passages")
        try:
            for hit in ranked([args.index,*args.also], terms, args.limit):
                print(json.dumps(hit,ensure_ascii=False))
        except ValueError as exc:
            parser.error(str(exc))
        return
    try:
        conditions = condition_pairs(args.where)
    except ValueError as exc:
        parser.error(str(exc))
    if structural:
        if terms or args.passages or not (inventory or (args.row and args.column)):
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
            if inventory:
                items=(table_inventory(t,args.limit) for t in tables["tables"] if args.table in (t["id"],t.get("label")))
            else:
                items = lookup_cells(tables["tables"],search_form(args.row),[search_form(c) for c in args.column],
                                     args.table,conditions,args.row_group)
        elif args.passages:
            items = passages(index_path,index,terms)
        else:
            items = (hit for entry in index["pages"] for hit in
                     hits(json.loads((index_path.parent / entry["path"]).read_text(encoding="utf8")),terms))
        for item in islice(items,args.limit):
            print(json.dumps(dict(document_id=doc_id,**item),ensure_ascii=False))


if __name__ == "__main__":
    main()
