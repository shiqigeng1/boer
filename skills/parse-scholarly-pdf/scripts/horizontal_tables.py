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
            nearest = []
            for cap in captions:
                top,bottom = cap["bbox"][1],cap["bbox"][3]
                distance = max(top-run[-1],run[0]-bottom)
                if -.5 <= distance <= 52:
                    nearest.append((distance,cap))
            nearest.sort(key=lambda it:it[0])
            if nearest and (len(nearest)==1 or nearest[1][0]-nearest[0][0]>4):
                yield (x0,run[0],x1,run[-1]),run[1],nearest[0][1]


def band_words(page, box):
    x0,y0,x1,y1 = box
    words = []
    for b in page["blocks"]:
        for ln in b.get("lines", []):
            for w in ln["words"]:
                if x0-.7 <= cx(w) <= x1+.7 and y0 < middle_y(w) < y1:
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


def recover(page, box, divider, cap):
    bands = band_words(page,box)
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
