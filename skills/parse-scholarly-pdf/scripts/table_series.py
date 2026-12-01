"""Build auditable table views from cell rectangles or numbered, aligned records."""
import bisect
import html
import re
import statistics
from collections import defaultdict

from layout import join_words, middle_y, union


LABEL = re.compile(r"^\s*(?:Table|Tab\.?|续表|表)\s*([A-Z]?\d+(?:[.\-]\d+)*|[A-Z](?:\.\d+)+|[IVXLCDM]+)(?![\w])", re.I)
CONTINUED = re.compile(r"(?:\bcont(?:inued|['’]?d|\.)\b|\(\s*cont\.?\s*\)|续表|[（(]\s*续\s*[）)])", re.I)
INTEGER = re.compile(r"[1-9][0-9]{0,5}$")


def cell(r, c, text, refs, rs=1, cs=1):
    return {"row": r, "col": c, "rowspan": rs, "colspan": cs, "text": text or None,
            "status": "observed" if text else "no_observed_text", "sources": refs}


def ref(page, block, box):
    return {"physical_page": page, "block_id": block, "bbox": box}


def captions(page):
    found = []
    for b in page["blocks"]:
        for line in b.get("lines") or ([b] if b["kind"] == "table_caption" else []):
            m = LABEL.match(line["text"])
            if not m:
                continue
            # A sentence beginning "Table 2 shows..." is an in-text reference.
            tail = line["text"][m.end():]
            if tail.strip() and not (re.match(r"^\s*([.:：、–—\-（(]|续)", tail) or
                                     CONTINUED.search(tail) or b["kind"] == "table_caption"):
                continue
            # The caption can run for several lines before the top rule.
            whole = b["kind"]=="table_caption" and (b.get("lines") or [b])[0] is line
            extent = b["bbox"][3] if whole else line["bbox"][3]
            found.append({"label": m[1].upper(), "continued": bool(CONTINUED.search(line["text"])),
                          "text": line["text"], "block_id": b["id"], "bbox": line["bbox"],
                          "caption_bottom":extent,
                          "target": b.get("target_candidate"), "candidate": b.get("unruled_rows_candidate")})
    return sorted(found, key=lambda cap: cap["bbox"][1])


def word_bands(page):
    words, seen = [], set()
    for b in page["blocks"]:
        if b["kind"] in {"table", "header", "footer", "running_header", "running_footer", "page_number"}:
            continue
        for line in b.get("lines", []):
            for w in line.get("words", []):
                key = tuple(w["bbox"]), w["text"]
                if key not in seen:
                    seen.add(key)
                    words.append({**w, "block_id": b["id"]})
    if not words:
        return [], 8.0
    h = max(2, statistics.median(w["bbox"][3]-w["bbox"][1] for w in words))
    bands = []
    for w in sorted(words, key=middle_y):
        if not bands or middle_y(w) - middle_y(bands[-1][0]) > .44*h:
            bands.append([])
        bands[-1].append(w)
    for band in bands:
        band.sort(key=lambda w: w["bbox"][0])
    return bands, h


def split_heading(band, gap):
    groups = []
    for w in band:
        if not groups or w["bbox"][0]-groups[-1][-1]["bbox"][2] > gap:
            groups.append([])
        groups[-1].append(w)
    return groups


def observe(group, page):
    by_block = defaultdict(list)
    for w in group:
        by_block[w["block_id"]].append(w)
    refs = {k:ref(page,k,union(v)) for k,v in by_block.items()}
    raw = join_words(group)
    for i,(base,w) in enumerate(zip(group,group[1:]),1):
        b, s = base["bbox"], w["bbox"]
        h = b[3]-b[1]
        if h<3 or s[3]-s[1]>.82*h or not -.1*h<=s[0]-b[2]<=.12*h:
            continue
        shift = (s[1]+s[3]-b[1]-b[3])*.5
        if abs(shift)<.23*h:
            continue
        end = len(join_words(group[:i+1]))
        source = refs[w["block_id"]]
        source["observed_line"] = raw
        source.setdefault("script_candidates",[]).append({
            "position":"super" if shift<0 else "sub","text":w["text"],
            "start":end-len(w["text"]),"end":end,"bbox":s,"base_bbox":b})
    return raw, list(refs.values())


def numbered_table(page, cap, bands, h, stop):
    y = cap["bbox"][3]
    region = [band for band in bands if y < middle_y(band[0]) < stop]
    # Require a repeated integer key at a fixed left margin and a second field.
    starts = [(i, int(b[0]["text"]), b[0]["bbox"][0]) for i,b in enumerate(region)
              if len(b) > 1 and INTEGER.fullmatch(b[0]["text"])]
    if len(starts) < 3:
        return
    first, second, third = starts[:3]
    if (first[1]+1, second[1]+1) != (second[1], third[1]) or max(abs(t[2]-first[2]) for t in (second, third)) > 3:
        return
    if middle_y(region[first[0]][0])-y > max(95, h*9):
        return
    head = None
    for i, band in enumerate(region[:first[0]]):
        groups = split_heading(band, max(4.5, .65*h))
        if len(groups) < 3 or abs(groups[0][0]["bbox"][0] - first[2]) > 4:
            continue
        anchors = [g[0]["bbox"][0] for g in groups]
        tested = [region[t[0]] for t in starts[:10]]
        if all(any(abs(w["bbox"][0]-a) < 4 for b in tested for w in b) for a in anchors):
            head = i, groups, anchors
            break
    if not head:
        return
    head_i, groups, anchors = head
    pg = page["physical_page"]
    cells = [cell(1, c, *observe(g, pg)) for c,g in enumerate(groups, 1)]
    first_key = first[1]
    key = first_key-1
    row = 1
    trailing, prior_y = {}, middle_y(region[head_i][0])
    buckets = defaultdict(list)
    for band in region[head_i+1:]:
        by = middle_y(band[0])
        if by-prior_y > max(24, h*2.7):
            break
        prior_y = by
        left = band[0]
        if abs(left["bbox"][0]-anchors[0]) < 3:
            if not INTEGER.fullmatch(left["text"]) or int(left["text"]) != key+1:
                break
            key += 1
            row += 1
        elif left["bbox"][0] < anchors[1]-3:
            break
        line_cols = defaultdict(list)
        for w in band:
            col = max(1, bisect.bisect_right(anchors, w["bbox"][0]+2))
            line_cols[col].append(w)
        for c, words in line_cols.items():
            snippet, refs = observe(words, pg)
            if row == 1:
                trailing.setdefault(c, []).append((snippet, refs))
            else:
                buckets[(row,c)].append((snippet,refs))
    if row < 4:
        return
    def fold(lines):
        return "\n".join(txt for txt,_ in lines), [r for _,refs in lines for r in refs]
    for r in range(2, row+1):
        for c in range(1, len(anchors)+1):
            cells.append(cell(r, c, *fold(buckets[r,c])))
    observed = [s for c in cells for s in c["sources"]]
    return {"page": pg, "block_id": cap["block_id"], "bbox": union(observed), "method": "numbered_aligned_words",
            "nrows": row, "ncols": len(anchors), "header_rows": 1, "cells": cells,
            "first_key": first_key, "last_key": key,
            "leading_fragments": [cell(0,c,*fold(lines)) for c,lines in trailing.items()]}


def header_depth(cells, nrows):
    # Infer multi-row headers only when a parent spans columns and a sibling
    # reaches into the following visual rows, or its child splits below it.
    first = [c for c in cells if c["row"] == 1 and c["text"]]
    if len(first)<2 or not all(any(ch.isalpha() for ch in c["text"]) for c in first):
        return 0
    depth = 1
    rows = defaultdict(list)
    for c in cells:
        rows[c["row"]].append(c)
    for r in range(1, min(nrows-1, 6)+1):
        if r > depth:
            break
        for c in rows[r]:
            if c["colspan"] > 1:
                below = c["row"] + c["rowspan"]
                children = [v for v in rows[below] if c["col"] <= v["col"] and
                            v["col"]+v["colspan"] <= c["col"]+c["colspan"]]
                if len(children) >= 2 and all(v["text"] and
                     not re.fullmatch(r"[\d\s.,+%−-]+", v["text"]) for v in children):
                    depth = max(depth, below)
        if r < depth:
            depth = max([depth]+[c["row"]+c["rowspan"]-1 for c in rows[r]])
    return min(depth, nrows-1) if nrows > 1 else 0


def part_from_block(page, b):
    n = page["physical_page"]
    cells, occupied, conflicts = [], set(), []
    for c in b["cells"]:
        entry = cell(c["row"], c["col"], c.get("text"), [ref(n,b["id"],c["bbox"])],
                     c.get("rowspan",1), c.get("colspan",1))
        footprint = {(r,j) for r in range(entry["row"],entry["row"]+entry["rowspan"])
                     for j in range(entry["col"],entry["col"]+entry["colspan"])}
        if footprint & occupied:
            conflicts.append(entry)
            continue
        occupied |= footprint
        cells.append(entry)
    for r in range(1,b["nrows"]+1):
        for j in range(1,b["ncols"]+1):
            if (r,j) not in occupied:
                cells.append({**cell(r,j,None,[]),"status":"unresolved_geometry"})
    cells.sort(key=lambda c:(c["row"],c["col"]))
    return {"page": n, "block_id": b["id"], "bbox": b["bbox"], "method": b.get("method","ruled"),
            "nrows": b["nrows"], "ncols": b["ncols"], "cells": cells,
            "unplaced_conflicting_cells": conflicts, "header_rows": header_depth(cells,b["nrows"])}


RULE = re.compile(r"([=\-─━])\1{7,}")
NUMBER = re.compile(r"(?:[+−-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:[eE][+−-]?\d+)?%?)$")


def printed_statistics(page):
    """Printed console tables use repeated character rules and aligned numeric fields."""
    rules, words = [], []
    for block in page["blocks"]:
        for line in block.get("lines",[]):
            if RULE.fullmatch(line["text"].strip()):
                rules.append((line,block["id"]))
            words.extend({**w,"block_id":block["id"]} for w in line.get("words",[]))
    pg = page["physical_page"]
    for top, bid in sorted(rules,key=lambda pair: pair[0]["bbox"][1]):
        x0,y0,x1,y1 = top["bbox"]
        h = max(2,y1-y0)
        next_rules = sorted([ln for ln,_ in rules if ln["bbox"][1]>y1 and
                             abs(ln["bbox"][0]-x0)<3 and abs(ln["bbox"][2]-x1)<3],
                            key=lambda ln:ln["bbox"][1])
        if len(next_rules)<2:
            continue
        mid, bottom = next_rules[:2]
        if mid["bbox"][1]-y1>h*4.5:
            continue
        scoped = [w for w in words if y0-2.1*h < middle_y(w) < bottom["bbox"][1] and
                  x0-1<=w["bbox"][0] and w["bbox"][2]<=x1+1]
        bands = []
        for w in sorted(scoped,key=middle_y):
            if not bands or middle_y(w)-middle_y(bands[-1][0])>h*.42:
                bands.append([])
            bands[-1].append(w)
        for band in bands:
            band.sort(key=lambda w:w["bbox"][0])
        header = [b for b in bands if y1 < middle_y(b[0]) < mid["bbox"][1]]
        body = [b for b in bands if mid["bbox"][3]<middle_y(b[0])<bottom["bbox"][1]]
        if len(header)!=1 or len(body)<2:
            continue
        values = [[w for w in b if NUMBER.fullmatch(w["text"])] for b in body]
        nvalues = len(values[0])
        if nvalues<2 or any(len(v)!=nvalues or v!=b[-nvalues:] for b,v in zip(body,values)):
            continue
        if any(len(b)==nvalues or abs(b[0]["bbox"][0]-x0)>h for b in body):
            continue
        if any(max(col)-min(col)>h*1.5 for col in zip(*[[w["bbox"][2] for w in row] for row in values])):
            continue
        centers = [statistics.median((w["bbox"][0]+w["bbox"][2])/2 for w in col)
                   for col in zip(*values)]
        stub_max = max(b[-nvalues-1]["bbox"][2] for b in body)
        data_start = min(row[0]["bbox"][0] for row in values)
        edges = [(stub_max+data_start)/2]+[(a+b)/2 for a,b in zip(centers,centers[1:])]
        head = [[] for _ in range(nvalues+1)]
        for w in header[0]:
            head[bisect.bisect_right(edges,(w["bbox"][0]+w["bbox"][2])/2)].append(w)
        if any(not g for g in head[1:]):
            continue
        cells = [cell(1,j,*observe(g,pg)) for j,g in enumerate(head,1)]
        for r,b in enumerate(body,2):
            for j,g in enumerate([b[:-nvalues]]+[[w] for w in b[-nvalues:]],1):
                cells.append(cell(r,j,*observe(g,pg)))
        prior = [b for b in bands if middle_y(b[0])<y0]
        cap = None
        if prior:
            line = prior[-1]
            title = join_words(line)
            box = union(line)
            if (abs(box[0]+box[2]-x0-x1) < (x1-x0)*.20 and not re.search(r"[=;>{}\[\]]",title)):
                cap = {"text":title,"label":None,"continued":False,"block_id":line[0]["block_id"],"bbox":box}
        yield {"page":pg,"block_id":bid,"bbox":[x0,y0,x1,bottom["bbox"][3]],
               "method":"character_ruled_statistics","nrows":len(body)+1,"ncols":nvalues+1,
               "header_rows":1,"cells":cells},cap


def parts_from_page(page):
    from horizontal_tables import captioned_fields, caption_measurements, regions, recover, refine_partial_grid
    from open_tables import recover as recover_open_matrix
    caps = captions(page)
    ruled = [b for b in page["blocks"] if b["kind"] == "table" and b.get("cells")]
    used, parts = set(), []
    for b in ruled:
        def distance(cap):
            if not (cap["bbox"][0] < b["bbox"][2]+4 and cap["bbox"][2] > b["bbox"][0]-4):
                return 10000
            return max(0, cap["bbox"][1]-b["bbox"][3], b["bbox"][1]-cap["bbox"][3])
        direct = [cap for cap in caps if cap["target"] == b["id"]]
        neighboring = sorted((cap for cap in caps if cap["target"] is None and
                              id(cap) not in used and distance(cap)<32), key=distance)
        cap = (direct or neighboring or [None])[0]
        if cap:
            used.add(id(cap))
        refined = refine_partial_grid(page,b,cap) if cap else None
        parts.append((refined or part_from_block(page,b), cap))
    for box,divider,cap in regions(page, [c for c in caps if id(c) not in used]):
        if id(cap) in used or any(max(box[0],p["bbox"][0])<min(box[2],p["bbox"][2]) and
                                  max(box[1],p["bbox"][1])<min(box[3],p["bbox"][3]) for p,_ in parts):
            continue
        part = recover(page,box,divider,cap)
        if part:
            parts.append((part,cap))
            used.add(id(cap))
    remaining = [cap for cap in caps if id(cap) not in used]
    bands, h = word_bands(page) if remaining else ([],0)
    for cap in remaining:
        stop = min([v["bbox"][1] for v in caps+ruled if v["bbox"][1] > cap["bbox"][3]]
                   or [page["size_pt"][1]])
        part = captioned_fields(page,cap,caps) or numbered_table(page,cap,bands,h,stop)
        if not part:
            measured = caption_measurements(page,cap,caps) or recover_open_matrix(page,cap,caps)
            if measured and not any(max(p["bbox"][0],measured["bbox"][0])<min(p["bbox"][2],measured["bbox"][2]) and
                                    max(p["bbox"][1],measured["bbox"][1])<min(p["bbox"][3],measured["bbox"][3])
                                    for p,_ in parts):
                part = measured
        rows = cap.get("candidate")
        if not part and rows:
            cells = [cell(v["row"],v["col"],v["text"],
                          [ref(page["physical_page"],v["source_block"],v["bbox"])] if v.get("bbox") else [])
                     for row in rows for v in row]
            boxes = [s for c in cells for s in c["sources"]]
            if boxes:
                part = {"page": page["physical_page"], "block_id": cap["block_id"], "bbox": union(boxes),
                        "method": "unruled_alignment_candidate", "nrows": len(rows),"ncols": len(rows[0]),
                        "header_rows": header_depth(cells,len(rows)), "cells": cells}
        if part:
            parts.append((part,cap))
    for extra,cap in printed_statistics(page):
        if not any(max(p["bbox"][0],extra["bbox"][0]) < min(p["bbox"][2],extra["bbox"][2])
                   and max(p["bbox"][1],extra["bbox"][1]) < min(p["bbox"][3],extra["bbox"][3])
                   for p,_ in parts):
            parts.append((extra,cap))
    for part,cap in sorted(parts,key=lambda pair: pair[0]["bbox"][1]):
        part["caption"] = {k:v for k,v in cap.items() if k in {"label","continued","text","block_id","bbox"}} if cap else None
        symbols = {c["text"] for c in part["cells"] if c["text"] in {"-","–","—","−","†","‡","*","∗","⋆","★"}}
        if symbols:
            x0,_,x1,bottom = part["bbox"]
            notes = []
            for b in page["blocks"]:
                for ln in b.get("lines",[]):
                    left,top,right,end = ln["bbox"]
                    if not (-1<=top-bottom<=1.5*(end-top) and left<x1 and right>x0):
                        continue
                    m=re.fullmatch(r"\s*(\S)\s*[:：]\s*(\S.*)",ln["text"])
                    if m and m[1] in symbols:
                        notes.append({"marker":m[1],"quote":ln["text"],"sources":[ref(part["page"],b["id"],ln["bbox"])]})
            if notes:
                part["marker_notes"] = notes
        yield part


def header_signature(part):
    return [(c["row"],c["col"],c["rowspan"],c["colspan"]," ".join((c["text"] or "").split()))
            for c in part["cells"] if c["row"] <= part["header_rows"]]


def compatible(prev, current):
    if prev["page"]+1 != current["page"]:
        return "non_adjacent_physical_pages"
    sig = header_signature(prev)
    if prev.get("unplaced_conflicting_cells") or current.get("unplaced_conflicting_cells"):
        return "ambiguous_cell_geometry"
    if (not sig or any(not h[-1] for h in sig) or prev["ncols"] != current["ncols"]
            or sig != header_signature(current)):
        return "header_text_or_span_mismatch"
    if ("first_key" in prev) != ("first_key" in current):
        return "different_record_structure"
    if "first_key" in current and prev["last_key"]+1 != current["first_key"]:
        return "nonconsecutive_row_keys"
    return None


def logical_table(parts):
    rows, metadata, unresolved = [], [], []
    for i,p in enumerate(parts):
        cut = p["header_rows"] if i else 0
        offset = len(rows)
        for c in p.get("leading_fragments",[]):
            last = next((v for v in rows[-1] if v["col"]==c["col"]),None) if rows else None
            if (i and "first_key" in p and c["col"]==p["ncols"] and last and last["text"] and
                    last["text"][-1] not in ".?!。！？" and c["text"][:1].islower()):
                last["text"] += "\n" + c["text"]
                last["sources"] += c["sources"]
                last["continuation"] = "consecutive_keys_and_open_text"
            else:
                unresolved.append(c)
        for _ in range(cut,p["nrows"]):
            rows.append([])
        for c in p["cells"]:
            if c["row"] > cut:
                r = offset+c["row"]-cut
                rows[r-1].append({**c,"row":r,"sources":list(c["sources"])})
        metadata.append({**{k:v for k,v in p.items() if k not in {"cells","leading_fragments"}},
                         "omitted_repeated_header_rows":cut,
                         "repeated_header_cells":[c for c in p["cells"] if c["row"]<=cut]})
    return {"id":parts[0]["block_id"],"label":(parts[0]["caption"] or {}).get("label"),
            "ncols":parts[0]["ncols"],"nrows":len(rows),"header_rows":parts[0]["header_rows"],
            "parts":metadata,"rows":rows,"unresolved_leading_fragments":unresolved}


def cell_html(c):
    marks = defaultdict(list)
    for source in c["sources"]:
        if source.get("script_candidates"):
            marks[source["observed_line"]].extend(source["script_candidates"])
    result = []
    for line in (c["text"] or "").split("\n"):
        pos = 0
        runs = []
        for mark in sorted(marks.get(line,[]),key=lambda m:m["start"]):
            start,end = mark["start"],mark["end"]
            if pos<=start<end and line[start:end]==mark["text"]:
                tag = "sup" if mark["position"]=="super" else "sub"
                runs.extend([html.escape(line[pos:start]).rstrip(" "),"<"+tag+">",
                             html.escape(mark["text"]),"</"+tag+">"])
                pos = end
        result.append("".join(runs)+html.escape(line[pos:]))
    return "<br>".join(result)


def render_table(t, index, include_caption=True):
    title = (t["parts"][0]["caption"] or {}).get("text",t["id"])
    out = [f'<table id="table-{html.escape(t["id"], quote=True)}">']
    if include_caption:
        out.append("<caption>"+html.escape(title)+"</caption>")
    headers = []
    for r, cells in enumerate(t["rows"],1):
        if r==1 and t["header_rows"]:
            out.append("<thead>")
        if r==t["header_rows"]+1:
            out.append("<tbody>")
        out.append("<tr>")
        for c in cells:
            span = f' rowspan="{c["rowspan"]}" colspan="{c["colspan"]}"'
            col = c["col"]
            tag = "th" if r<=t["header_rows"] else "td"
            anc = [key for hr,left,right,key in headers if hr < r and
                   col < right and col+c["colspan"] > left]
            if anc:
                span += ' headers="' + ' '.join(anc) + '"'
            if tag=="th":
                key = f"t{index}-r{r}c{col}"
                span += f' id="{key}"'
                headers.append((r,col,col+c["colspan"],key))
            pages = sorted({s["physical_page"] for s in c["sources"]})
            if pages:
                span += ' data-pages="' + ' '.join(map(str,pages)) + '"'
            value = cell_html(c)
            out.append(f'<{tag}{span} data-status="{c["status"]}">{value}</{tag}>')
        out.append("</tr>")
        if r==t["header_rows"]:
            out.append("</thead>")
    return "".join(out+["</tbody></table>"])


def export_tables(pages, out, write_json, write, on_page=None):
    groups, issues = [], []
    for page in pages:
        parts = list(parts_from_page(page))
        if on_page:
            on_page(page, parts)
        for part in parts:
            cap = part["caption"] or {}
            if cap.get("continued"):
                candidates = [g for g in groups if (g[-1]["caption"] or {}).get("label")==cap["label"]
                              and g[-1]["page"]==part["page"]-1]
                reason = "no_unique_previous_part"
                if len(candidates)==1:
                    reason = compatible(candidates[0][-1],part)
                    if not reason:
                        candidates[0].append(part)
                        continue
                issues.append({"page":part["page"],"block_id":part["block_id"],"reason":reason})
            groups.append([part])
    tables = [logical_table(g) for g in groups]
    write_json(out/"tables/index.json", {"coordinate_system":"physical page, top-left origin, PDF points",
                                         "tables":tables,"unlinked_continuations":issues})
    write(out/"tables/tables.html",'<!doctype html><html lang="en"><meta charset="utf-8"><title>Extracted tables</title>'
          '<style>table{border-collapse:collapse;margin:1.5em 0}td,th{border:1px solid #aaa;padding:.3em;vertical-align:top}</style>'
          +"\n".join(render_table(t,i) for i,t in enumerate(tables,1))+"</html>")
    return {"count":len(tables),"linked_continuations":sum(len(g)-1 for g in groups),
            "unlinked_continuations":len(issues),"json":"tables/index.json","html":"tables/tables.html"}
