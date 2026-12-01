"""Recover adjacent captioned matrices with multiple printed record keys."""
from statistics import median

from horizontal_tables import VALUE, band_words, make_cell, split_fields
from layout import join_words, middle_y, union


def fields(row):
    height = median(w["bbox"][3]-w["bbox"][1] for w in row)
    return split_fields(row, height)


def positions(group):
    left, right = group[0]["bbox"][0], group[-1]["bbox"][2]
    return left, (left+right)/2, right


def schema(data):
    """At least two independently printed keys followed by numeric/marker cells."""
    texts = [join_words(group) for group in data]
    first = next((i for i,t in enumerate(texts) if VALUE.fullmatch(t)), len(texts))
    if (first >= 2 and len(texts)-first >= 2 and
        all(any(c.isalpha() for c in t) for t in texts[:first]) and
        all(VALUE.fullmatch(t) for t in texts[first:])):
        return first


def fit(header, records, height):
    n = len(header)
    if not 4 <= n <= 32 or len(records) < 3:
        return
    titles = [join_words(g) for g in header]
    if len(set(titles)) != n or any(not any(c.isalpha() for c in t) for t in titles):
        return
    full = [row for row in records if len(row) == n]
    if len(full) < 3 or any(len(row) > n for row in records):
        return
    keys = schema(full[0])
    if keys is None or any(schema(row) != keys for row in records):
        return

    # Centered, flush-left and flush-right columns can coexist in one table.
    # Select each column's most stable alignment from complete observed rows.
    axes = []
    for j in range(n):
        triples = [positions(row[j]) for row in full]
        choices = []
        for axis in (1, 0, 2):
            points = [v[axis] for v in triples]
            anchor = median(points)
            choices.append((max(abs(v-anchor) for v in points), axis, anchor))
        spread, axis, anchor = min(choices,key=lambda choice:choice[0])
        if spread > .62*height:
            return
        # Require horizontal agreement with the named header and the data.
        hl, _, hr = positions(header[j])
        if not hl-height <= median(v[1] for v in triples) <= hr+height:
            if not min(abs(positions(header[j])[k]-median(v[k] for v in triples))
                       for k in (0,2)) <= height:
                return
        axes.append((axis, anchor))
    aligned = []
    for row in records:
        slots = {}
        for group in row:
            pos = positions(group)
            matches = [j for j,(axis,anchor) in enumerate(axes) if abs(pos[axis]-anchor)<=.62*height]
            if len(matches)!=1 or matches[0] in slots or (slots and matches[0]<max(slots)):
                return
            slots[matches[0]] = group
        if any(j not in slots for j in range(keys)):
            return
        aligned.append(slots)
    return aligned


def recover(page, cap, caps):
    width, page_height = page["size_pt"]
    left, top, right, bottom = cap["bbox"]
    bottom = cap.get("caption_bottom",bottom)
    spans = [(0,width)]
    if right <= .55*width:
        spans.append((0,.51*width))
    elif left >= .45*width:
        spans.append((.49*width,width))
    pg = page["physical_page"]
    for x0,x1 in spans:
        other = [c for c in caps if c is not cap and c["bbox"][0]<x1 and c["bbox"][2]>x0]
        prev = max((c.get("caption_bottom",c["bbox"][3]) for c in other if c["bbox"][3]<top),default=0)
        nxt = min((c["bbox"][1] for c in other if c["bbox"][1]>bottom),default=page_height)
        for before in (True,False):
            low,high = (prev,top) if before else (bottom,nxt)
            rows = band_words(page,(x0,low,x1,high))
            if len(rows)<4:
                continue
            groups = [fields(row) for row in rows]
            if before:
                first = len(rows)
                while first and schema(groups[first-1]) is not None:
                    first -= 1
                starts = [first-1] if first and first<len(rows) else []
            else:
                starts = range(min(4,len(rows)-3))
            for start in starts:
                stop = start+1
                while stop<len(rows) and schema(groups[stop]) is not None:
                    stop += 1
                if stop-start<4:
                    continue
                words = [w for row in rows[start:stop] for w in row]
                height = median(w["bbox"][3]-w["bbox"][1] for w in words)
                box = union(words)
                overlap = min(right,box[2])-max(left,box[0])
                if overlap < .5*min(right-left,box[2]-box[0]):
                    continue
                if (x0>0 and box[0]-x0<height) or (x1<width and x1-box[2]<height):
                    continue
                if (top-box[3] if before else box[1]-bottom)>4*height:
                    continue
                # A wrapped or sparsely printed body line may break the schema.
                # If aligned records resume immediately, declining is safer than
                # returning a prefix as the whole table.
                if not before and any(schema(g) is not None for g in groups[stop+1:stop+3]):
                    continue
                if any(middle_y(b[0])-middle_y(a[0])>2.5*height
                       for a,b in zip(rows[start:stop],rows[start+1:stop])):
                    continue
                data = fit(groups[start],groups[start+1:stop],height)
                if not data:
                    continue
                heads = groups[start]
                cells = [make_cell(pg,1,j+1,g) for j,g in enumerate(heads)]
                for r,slots in enumerate(data,2):
                    cells.extend(make_cell(pg,r,j+1,slots.get(j,[])) for j in range(len(heads)))
                return {"page":pg,"block_id":cap["block_id"],"bbox":box,
                        "method":"caption_aligned_matrix","header_rows":1,
                        "nrows":len(data)+1,"ncols":len(heads),"cells":cells}
