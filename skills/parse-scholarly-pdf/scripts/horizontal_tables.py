"""Recover performance tables whose body uses horizontal rules and aligned metrics."""
from collections import Counter, defaultdict
from bisect import bisect_right
import re
import statistics

from layout import join_words, middle_y, union


VALUE = re.compile(r"(?:[+−-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:[%*†‡])?|[-−–—]+|N/?A)", re.I)


def cx(word):
    return (word["bbox"][0] + word["bbox"][2]) / 2


def overlaps_x(cap, x0, x1):
    a, _, b, _ = cap["bbox"]
    return min(x1,b) - max(x0,a) > .45 * min(b-a,x1-x0)


def regions(page, caps):
    groups = []
    for y, x0, x1 in page.get("horizontal_rules_y_x0_x1", []):
        match = next((g for g in groups if max(abs(g[0]-x0),abs(g[1]-x1)) <= 1.6), None)
        if match is None:
            match = [x0,x1,[]]
            groups.append(match)
        match[2].append(y)
    for x0,x1,ys in groups:
        captions = [c for c in caps if overlaps_x(c, x0, x1)]
        if not captions:
            continue
        runs = [[]]
        for y in sorted(set(ys)):
            run = runs[-1]
            if run and (y-run[-1]>145 or any(run[-1] < c["bbox"][1] < y for c in captions)):
                runs.append([])
            if not runs[-1] or y-runs[-1][-1]>1.4:
                runs[-1].append(y)
        for run in runs:
            if len(run)<3:
                continue
            nearest, extended = [], []
            for cap in captions:
                top,bottom = cap["bbox"][1],cap["bbox"][3]
                distance = max(top-run[-1],run[0]-bottom)
                if -.5 <= distance <= 52:
                    nearest.append((distance,cap))
                elif -.5 <= run[0]-cap.get("caption_bottom",bottom) <= 52:
                    extended.append((run[0]-cap.get("caption_bottom",bottom),cap))
            # A long leading caption may start well away from the rule. Preserve
            # clear nearby label matches when the preceding table also has a caption.
            nearest = nearest or extended
            nearest.sort(key=lambda it:it[0])
            if nearest and (len(nearest)==1 or nearest[1][0]-nearest[0][0]>4):
                yield (x0,run[0],x1,run[-1]),run[1],nearest[0][1]


def band_words(page, box):
    x0,y0,x1,y1 = box
    words, seen = [], set()
    for b in page["blocks"]:
        for ln in b.get("lines") or b.get("source_lines", []):
            for w in ln["words"]:
                key = tuple(w["bbox"]), w["text"]
                if key not in seen and x0-.7 <= cx(w) <= x1+.7 and y0 < middle_y(w) < y1:
                    seen.add(key)
                    words.append(dict(w, block_id=b["id"]))
    if not words:
        return []
    height = statistics.median(w["bbox"][3]-w["bbox"][1] for w in words)
    bands = []
    for w in sorted(words,key=middle_y):
        if not bands or middle_y(w)-middle_y(bands[-1][0])>max(2.2,.44*height):
            bands.append([])
        bands[-1].append(w)
    return [sorted(row,key=cx) for row in bands]


def metric_suffix(row):
    start = len(row)
    while start and VALUE.fullmatch(row[start-1]["text"]):
        start -= 1
    return row[start:] if start and start < len(row) else []


def make_cell(page,r,c,words,span=1):
    refs = defaultdict(list)
    for w in words:
        refs[w["block_id"]].append(w)
    return {"row":r,"col":c,"rowspan":1,"colspan":span,"text":join_words(words) or None,
            "status":"observed" if words else "no_observed_text",
            "sources":[{"physical_page":page,"block_id":bid,"bbox":union(group)}
                       for bid,group in refs.items()]}


MEASURE = r"[+−-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:[Ee][+−-]?\d+)?(?:[%*†‡])?"
UNCERTAINTY = re.compile(r"("+MEASURE+r")\s*(±|\+/-)\s*("+MEASURE+r"|N/?A)", re.I)


def split_fields(line, height):
    fields = []
    for word in line:
        if not fields or word["bbox"][0]-fields[-1][-1]["bbox"][2] > max(4,.65*height):
            fields.append([])
        fields[-1].append(word)
    return fields


def grouped_parents(groups, centers, page_no):
    """A printed group must center over its actual, contiguous children."""
    if not groups or len(groups)>=len(centers):
        return
    boxes = [union(g) for g in groups]
    boundaries = [(a[2]+b[0])/2 for a,b in zip(boxes,boxes[1:])]
    assigned = [[] for _ in groups]
    for j,x in enumerate(centers):
        assigned[bisect_right(boundaries,x)].append(j)
    cells = [make_cell(page_no,1,1,[])]
    for g,box,children in zip(groups,boxes,assigned):
        if not children:
            return
        lo,hi = children[0],children[-1]
        span_center = (centers[lo]+centers[hi])/2
        step = min(b-a for a,b in zip(centers,centers[1:]))
        if abs((box[0]+box[2])/2-span_center) > max(6,.24*step):
            return
        cells.append(make_cell(page_no,1,lo+2,g,hi-lo+1))
    return cells


def measurement_rows(page,cap,box,divider,body,above):
    if len(body)<2 or not above:
        return
    leaf = above[-1]
    height = statistics.median(w["bbox"][3]-w["bbox"][1] for w in leaf)
    if divider-max(w["bbox"][3] for w in leaf)>1.5*height:
        return
    groups = split_fields(leaf,height)
    if not 2<=len(groups)<=24 or not all(any(ch.isalpha() for w in g for ch in w["text"]) for g in groups):
        return
    # A blank stub is legitimate. Distinguish it from a printed stub by
    # requiring that every record begins to the left of the first leaf.
    implicit = all(row[0]["bbox"][2] < groups[0][0]["bbox"][0]-height for row in body)
    metrics = groups if implicit else groups[1:]
    if len(metrics)<2:
        return
    centers = [cx({"bbox":union(g)}) for g in metrics]
    gap = min(b-a for a,b in zip(centers,centers[1:]))
    if gap < 1.25*height:
        return
    pg = page["physical_page"]
    cells = []
    # The immediately preceding baseline may carry the spanning headings.
    parent_above = len(above)>1 and middle_y(leaf[0])-middle_y(above[-2][0]) <= 1.9*height
    if parent_above and any(middle_y(above[-2][0]) < y < middle_y(leaf[0]) and
                            abs(a-box[0])<=1.8 and abs(b-box[2])<=1.8
                            for y,a,b in page.get("horizontal_rules_y_x0_x1",[])):
        parent_above = False
    if parent_above:
        top_groups = split_fields(above[-2],height)
        parents = grouped_parents(top_groups,centers,pg)
        if not parents:
            return
        cells.extend(parents)
    heads = 2 if cells else 1
    labels = [join_words(g).casefold() for g in metrics]
    if heads==1 and len(set(labels))<len(labels):
        return
    cells.append(make_cell(pg,heads,1,[] if implicit else groups[0]))
    cells.extend(make_cell(pg,heads,j,g) for j,g in enumerate(metrics,2))
    measured = [0]*len(metrics)
    for r,row in enumerate(body,heads+1):
        # Consume a complete printed number or estimate ± spread from the right.
        # The number of leaf headers is independent evidence for the field count.
        end = len(row)
        values = []
        for x in reversed(centers):
            selected = []
            notation = None
            for length in (3,2,1):
                if end-length<1:
                    continue
                group = row[end-length:end]
                token = " ".join(w["text"] for w in group)
                parsed = UNCERTAINTY.fullmatch(token)
                if not parsed and not (length==1 and VALUE.fullmatch(token)):
                    continue
                if abs(cx({"bbox":union(group)})-x)>min(.39*gap,max(8,height*1.6)):
                    continue
                selected,notation,end = group,parsed,end-length
                break
            if not selected:
                return
            values.append((selected,notation))
        stub = row[:end]
        if not stub or stub[-1]["bbox"][2] >= values[-1][0][0]["bbox"][0]-.6:
            return
        cells.append(make_cell(pg,r,1,stub))
        for j,(group,notation) in enumerate(reversed(values)):
            c = make_cell(pg,r,j+2,group)
            measured[j] += any(ch.isdigit() for ch in c["text"])
            if notation:
                # The heading/caption defines SD, SE or another interval.
                # Preserve NA as printed. Do not assign a statistical meaning here.
                c["measurement"] = dict(zip(("estimate","separator","spread"),notation.groups()))
            cells.append(c)
    if min(measured)<2:
        return
    first = above[-heads]
    return {"page":pg,"block_id":cap["block_id"],
            "bbox":[box[0],min(w["bbox"][1] for w in first),box[2],box[3]],
            "method":"grouped_measurement_columns","header_rows":heads,
            "nrows":heads+len(body),"ncols":len(metrics)+1,"cells":cells}


def caption_measurements(page,cap,caps):
    """A captioned table may print both header tiers above its first rule."""
    rules = page.get("horizontal_rules_y_x0_x1",[])
    candidates = []
    for bottom,left,right in rules:
        after_distance = cap["bbox"][1]-bottom
        if not overlaps_x(cap,left,right):
            continue
        # Exclude the edge of a different table in the same column.
        dividers = [y for y,a,b in rules if y+9<bottom and abs(a-left)<1.8 and abs(b-right)<1.8]
        for divider in dividers:
            before_distance = divider-cap.get("caption_bottom",cap["bbox"][3])
            if not (-.5<=after_distance<=44 or 0<before_distance<=68):
                continue
            if any(c is not cap and overlaps_x(c,left,right) and divider<c["bbox"][1]<bottom for c in caps):
                continue
            if any(c is not cap and overlaps_x(c,left,right) and bottom-.5<=c["bbox"][1]<cap["bbox"][1] for c in caps) and after_distance>=0:
                continue
            box = (left,divider,right,bottom)
            data = band_words(page,box)
            if len(data)<2:
                continue
            above = band_words(page,(left,max(0,divider-43),right,divider))
            part = measurement_rows(page,cap,box,divider,data,above)
            if not part:
                continue
            distance = max(0,cap["bbox"][1]-bottom,part["bbox"][1]-cap.get("caption_bottom",cap["bbox"][3]))
            candidates.append((part,distance))
    if candidates:
        # When body rows have intermediate rules, prefer the complete body.
        candidates.sort(key=lambda item: (item[1],-item[0]["nrows"]))
        return candidates[0][0]

    # Without rules, require repeated paired uncertainty fields in every row,
    # a two-tier header, a nearby caption, and no intervening body text. This
    # branch cannot turn a few numbers in ordinary prose into a table.
    left,top,right,bottom = cap["bbox"]
    bottom = cap.get("caption_bottom",bottom)
    if right-left < .24*page["size_pt"][0]:
        return
    def uncertain(line):
        return sum(w["text"].count("±")+w["text"].count("+/-") for w in line)>=2
    last_cap = max((c["bbox"][3] for c in caps if c["bbox"][3]<top and overlaps_x(c,left,right)),default=0)
    next_cap = min((c["bbox"][1] for c in caps if c["bbox"][1]>bottom and overlaps_x(c,left,right)),
                   default=page["size_pt"][1])
    for before in (True,False):
        y0,y1 = (max(last_cap,top-360),top) if before else (bottom,min(next_cap,bottom+360))
        bands = band_words(page,(left,y0,right,y1))
        if len(bands)<5:
            continue
        if before:
            stop,start = len(bands),len(bands)
            while start and uncertain(bands[start-1]):
                start -= 1
        else:
            start = next((i for i,row in enumerate(bands[:4]) if uncertain(row)),len(bands))
            stop = start
            while stop<len(bands) and uncertain(bands[stop]):
                stop += 1
        if stop-start<3 or start<2:
            continue
        area = bands[start-2:stop]
        height = statistics.median(w["bbox"][3]-w["bbox"][1] for row in area for w in row)
        if not before and stop==len(bands) and y1<next_cap and y1-middle_y(area[-1][0])<2.2*height:
            continue
        if any(middle_y(b[0])-middle_y(a[0])>2.2*height for a,b in zip(area,area[1:])):
            continue
        box = union([w for row in area for w in row])
        if (top-box[3] if before else box[1]-bottom)>3*height:
            continue
        divider = (middle_y(bands[start-1][0])+middle_y(bands[start][0]))/2
        part = measurement_rows(page,cap,box,divider,bands[start:stop],bands[start-2:start])
        if part and part["header_rows"]==2:
            part["boundary_evidence"] = "adjacent_caption_repeated_uncertainty_fields_and_header_alignment"
            return part


def captioned_fields(page, cap, caps):
    """A ruled header over left-aligned fields; text fields can wrap for several lines."""
    rules = page.get("horizontal_rules_y_x0_x1", [])
    pg = page["physical_page"]
    for top,a,b in rules:
        if not (0 < top-cap["bbox"][3] < 38 and overlaps_x(cap,a,b)):
            continue
        limit = min((c["bbox"][1] for c in caps if c["bbox"][1]>top and overlaps_x(c,a,b)),
                    default=page["size_pt"][1])
        below = [y for y,x,z in rules if top+3<y<limit and abs(x-a)<1.8 and abs(z-b)<1.8]
        if len(below)<2 or below[0]-top>42:
            continue
        divider = below[0]
        header = band_words(page,(a,top,b,divider))
        if len(header)!=1:
            continue
        groups = []
        for w in header[0]:
            if not groups or w["bbox"][0]-groups[-1][-1]["bbox"][2] > max(9,(b-a)*.032):
                groups.append([])
            groups[-1].append(w)
        if not 3<=len(groups)<=20:
            continue
        anchors = [g[0]["bbox"][0] for g in groups]
        for bottom in reversed(below[1:]):
            body = band_words(page,(a,divider,b,bottom))
            assembled = []
            full = 0
            for row in body:
                slots = defaultdict(list)
                for w in row:
                    j = max(0,bisect_right(anchors,w["bbox"][0]+1.4)-1)
                    slots[j].append(w)
                aligned = all(abs(g[0]["bbox"][0]-anchors[j])<3.2 for j,g in slots.items())
                if not aligned:
                    break
                if 0 in slots and len(slots)>=len(groups)-1:
                    full += len(slots)==len(groups)
                    assembled.append(defaultdict(list))
                elif not assembled or 0 in slots or len(slots)>len(groups)//2:
                    break
                for j,g in slots.items():
                    assembled[-1][j].append(g)
            else:
                if full<2:
                    continue
                cells = [make_cell(pg,1,j,g) for j,g in enumerate(groups,1)]
                for r,data in enumerate(assembled,2):
                    for j in range(len(groups)):
                        lines = data[j]
                        c = make_cell(pg,r,j+1,[w for line in lines for w in line])
                        c["text"] = "\n".join(join_words(line) for line in lines) or None
                        cells.append(c)
                return {"page":pg,"block_id":cap["block_id"],"bbox":[a,top,b,bottom],
                        "method":"ruled_header_aligned_fields","header_rows":1,
                        "nrows":len(assembled)+1,"ncols":len(groups),"cells":cells}


def numeric_grid(page, box, cap, bands):
    """Recover a ruled table whose records have no textual stub column."""
    def numeric_row(row):
        return all(VALUE.fullmatch(w["text"]) for w in row)

    start = next((i for i,row in enumerate(bands) if numeric_row(row)), len(bands))
    heads, body = bands[:start], bands[start:]
    if not 1 <= len(heads) <= 2 or len(body) < 2:
        return
    n = len(body[0])
    if not 3 <= n <= 24 or any(len(row) != n or not numeric_row(row) for row in body):
        return
    if any(sum(any(c.isdigit() for c in w["text"]) for w in row) < n/2 for row in body):
        return
    # A physical separator must sit between the leaf headers and numeric rows.
    if not any(abs(a-box[0]) < 1.8 and abs(b-box[2]) < 1.8
               and middle_y(heads[-1][0]) < y < middle_y(body[0][0])
               for y,a,b in page.get("horizontal_rules_y_x0_x1", [])):
        return
    centers = [statistics.median(cx(w) for w in col) for col in zip(*body)]
    gap = min(b-a for a,b in zip(centers, centers[1:]))
    if gap < 7 or any(abs(cx(w)-x) > min(7,gap*.33) for row in body for w,x in zip(row,centers)):
        return
    edges = [box[0]] + [(a+b)/2 for a,b in zip(centers,centers[1:])] + [box[2]]
    leaves = [[] for _ in centers]
    for w in heads[-1]:
        j = bisect_right(edges[1:-1],cx(w))
        leaves[j].append(w)
    if any(not g or not any(c.isalpha() for w in g for c in w["text"]) for g in leaves):
        return
    leaf_boxes = [union(g) for g in leaves]
    if any(abs(cx({"bbox":bb})-x) > min(8,gap*.45) for bb,x in zip(leaf_boxes,centers)):
        return
    pg = page["physical_page"]
    cells = []
    if len(heads) == 2:
        groups = []
        for w in heads[0]:
            if not groups or w["bbox"][0]-groups[-1][-1]["bbox"][2] > max(3.2,gap*.22):
                groups.append([])
            groups[-1].append(w)
        covered = set()
        for g in groups:
            left,_,right,_ = union(g)
            center = (left+right)/2
            options = []
            for lo in range(n):
                for hi in range(lo,n):
                    if edges[lo]-1 <= left and right <= edges[hi+1]+1:
                        anchor = (leaf_boxes[lo][0]+leaf_boxes[hi][2])/2
                        options.append((abs(anchor-center),lo,hi))
            options.sort()
            if not options or options[0][0] > min(7,gap*.38):
                return
            error,lo,hi = options[0]
            if len(options)>1 and options[1][0]-error < 1.5:
                return
            indices = set(range(lo,hi+1))
            if indices & covered:
                return
            covered.update(indices)
            cells.append(make_cell(pg,1,lo+1,g,hi-lo+1))
        cells.extend(make_cell(pg,1,j+1,[]) for j in range(n) if j not in covered)
        cells.sort(key=lambda c:c["col"])
    cells.extend(make_cell(pg,len(heads),j,g) for j,g in enumerate(leaves,1))
    cells.extend(make_cell(pg,r,c,[w]) for r,row in enumerate(body,len(heads)+1)
                 for c,w in enumerate(row,1))
    return {"page":pg,"block_id":cap["block_id"],"bbox":list(box),"method":"horizontal_rules_numeric_grid",
            "header_rows":len(heads),"nrows":len(bands),"ncols":n,"cells":cells}


def mixed_records(page,box,cap,bands):
    """Reconstruct single-line records using printed column centers and repeated measurements."""
    if len(bands)<4:
        return
    header, body = bands[0], bands[1:]
    if not any(abs(a-box[0])<1.8 and abs(b-box[2])<1.8 and
               middle_y(header[0])<y<middle_y(body[0][0]) for y,a,b in page.get("horizontal_rules_y_x0_x1",[])):
        return
    height = statistics.median(w["bbox"][3]-w["bbox"][1] for w in header)
    groups = []
    for w in header:
        if not groups or w["bbox"][0]-groups[-1][-1]["bbox"][2]>max(4,.49*height):
            groups.append([])
        groups[-1].append(w)
    if not 3<=len(groups)<=24 or not all(any(ch.isalpha() for w in g for ch in w["text"]) for g in groups):
        return
    centers = [cx({"bbox":union(g)}) for g in groups]
    gaps = [b-a for a,b in zip(centers,centers[1:])]
    if min(gaps) < max(8,.8*height):
        return
    edges = [(a+b)/2 for a,b in zip(centers,centers[1:])]
    # An unlabelled stub needs both header whitespace and printed labels in every data row.
    start = header[0]["bbox"][0]
    implicit = start-box[0]>max(22,.16*(box[2]-box[0])) and all(row[0]["bbox"][2]<start-1 for row in body)
    pg = page["physical_page"]
    cells = [make_cell(pg,1,j,g) for j,g in enumerate(([[]] if implicit else [])+groups,1)]
    measured = 0
    mixed = False
    for r,row in enumerate(body,2):
        slots = [[] for _ in range(len(groups)+implicit)]
        for w in row:
            idx = 0 if implicit and w["bbox"][2]<start-1 else bisect_right(edges,cx(w))+implicit
            slots[idx].append(w)
        if any(not g for g in slots):
            return
        numeric = 0
        for j,g in enumerate(slots):
            if j:
                k = j-implicit
                delta = min(gaps[max(0,k-1)],gaps[min(k,len(gaps)-1)])
                if abs(cx({"bbox":union(g)})-centers[k])>min(9,.31*delta) or len(g)>3:
                    return
                token = join_words(g)
                is_value = bool(VALUE.fullmatch(token))
                numeric += is_value and any(ch.isdigit() for ch in token)
                mixed |= not is_value
            cells.append(make_cell(pg,r,j+1,g))
        measured += numeric >= max(2,(len(slots)-1)//2)
    if measured<2 or measured<len(body)/2 or not mixed:
        return
    return {"page":pg,"block_id":cap["block_id"],"bbox":list(box),"method":"ruled_header_mixed_records",
            "header_rows":1,"nrows":len(bands),"ncols":len(groups)+implicit,"cells":cells}


def refine_partial_grid(page,block,cap):
    """A ruled detector can group several printed fields/records into each large rectangle."""
    coarse = block["cells"]
    if not block.get("source_lines") or any(c.get("rowspan",1)!=1 or c.get("colspan",1)!=1 for c in coarse):
        return
    if sum("\n" in (c.get("text") or "") for c in coarse)<2:
        return
    for box,_,_ in regions(page,[cap]):
        if max(abs(a-b) for a,b in zip(box,block["bbox"]))>3:
            continue
        bands = band_words(page,box)
        part = mixed_records(page,box,cap,bands)
        if not part or part["ncols"]<=block["ncols"] or part["nrows"]<=block["nrows"]:
            continue
        # Every source word from the old partition must survive in the refined one.
        words = {(w["text"],tuple(w["bbox"])) for row in bands for w in row}
        if any((w["text"],tuple(w["bbox"])) not in words for ln in block["source_lines"] for w in ln["words"]):
            continue
        # A fine cell may not bridge a hard vertical boundary of its original row.
        for cell in part["cells"]:
            for source in cell["sources"]:
                l,t,r,b=source["bbox"]
                y=(t+b)/2
                if not any(z[0]-.8<=l and r<=z[2]+.8 and z[1]-.8<=y<=z[3]+.8
                           for z in (c["bbox"] for c in coarse)):
                    return
        part["coarse_partition"] = {"block_id":block["id"],"rows":block["nrows"],"columns":block["ncols"]}
        return part


def recover(page, box, divider, cap):
    bands = band_words(page,box)
    from sectioned_tables import sectioned_matrix
    sectioned=sectioned_matrix(page,box,divider,cap,bands)
    if sectioned:
        return sectioned
    mixed = mixed_records(page,box,cap,bands)
    if mixed:
        return mixed
    if bands and all(VALUE.fullmatch(w["text"]) for w in bands[-1]):
        numeric = numeric_grid(page,box,cap,bands)
        if numeric:
            return numeric
    head = [r for r in bands if middle_y(r[0])<divider]
    body = [r for r in bands if middle_y(r[0])>=divider]
    if not 1 <= len(head) <= 3:
        return
    suffixes = [metric_suffix(r) for r in body]
    counts = Counter(len(s) for s in suffixes if len(s)>=2)
    if not counts:
        return
    n, support = counts.most_common(1)[0]
    if support<2 or n>24:
        return
    complete = [s for s in suffixes if len(s)==n]
    centers = [statistics.median(cx(s[j]) for s in complete) for j in range(n)]
    gap = min(b-a for a,b in zip(centers,centers[1:]))
    tol = min(8, gap*.37)
    if gap < 6 or any(sum(abs(cx(s[j])-centers[j])<=tol for s in complete)<max(2,.66*support)
                      for j in range(n)):
        return
    pg = page["physical_page"]
    cells = []
    for i,row in enumerate(head,1):
        # Stub text may be left- or center-aligned. Remaining headings align
        # over one or several child metrics. Preserve explicit blank stubs.
        threshold = centers[0] - gap*.62
        stub = [w for w in row if cx(w)<threshold]
        labels = [w for w in row if w not in stub]
        if not labels:
            return
        groups = []
        for w in labels:
            if not groups or w["bbox"][0]-groups[-1][-1]["bbox"][2] > max(2.2,gap*.14):
                groups.append([])
            groups[-1].append(w)
        assigned = defaultdict(list)
        for j,x in enumerate(centers):
            k = min(range(len(groups)),key=lambda k: abs(cx({"bbox":union(groups[k])})-x))
            assigned[k].append(j+2)
        if len(assigned)!=len(groups) or (i==len(head) and len(assigned)!=n):
            return
        cells.append(make_cell(pg,i,1,stub))
        for k,cols in assigned.items():
            cells.append(make_cell(pg,i,min(cols),groups[k],len(cols)))
    accepted = 0
    for i,(row,suffix) in enumerate(zip(body,suffixes),len(head)+1):
        if not suffix:
            if len(row)>15 or not any(w["text"].isalpha() for w in row):
                return
            cells.append(make_cell(pg,i,1,row,n+1))
            continue
        if len(suffix)>n:
            return
        assigned = {}
        for w in suffix:
            idx = min(range(n),key=lambda j:abs(centers[j]-cx(w)))
            if idx in assigned or abs(centers[idx]-cx(w))>tol:
                return
            assigned[idx] = w
        cells.append(make_cell(pg,i,1,row[:-len(suffix)]))
        for j in range(n):
            cells.append(make_cell(pg,i,j+2,[assigned[j]] if j in assigned else []))
        accepted += 1
    if accepted >= 2:
        return {"page":pg,"block_id":cap["block_id"],"bbox":list(box),"method":"horizontal_rules_metric_alignment",
                "header_rows":len(head),"nrows":len(bands),"ncols":n+1,"cells":cells}
