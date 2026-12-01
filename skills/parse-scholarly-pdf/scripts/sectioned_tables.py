"""Reconstruct metric tables divided into printed row groups and column groups."""
import re
import statistics

from layout import middle_y, union


def merge_scripts(bands,height):
    """Small caps and raised footnote marks can split a printed row into two bands."""
    merged=[]
    for band in bands:
        if merged:
            prev=merged[-1]
            y=statistics.median(map(middle_y,prev))
            close=abs(statistics.median(map(middle_y,band))-y)<.48*height
            disjoint=all(w["bbox"][0]>=v["bbox"][2]-.4 or v["bbox"][0]>=w["bbox"][2]-.4
                         for w in band for v in prev)
            if close and disjoint:
                merged[-1]=sorted(prev+band,key=lambda w:w["bbox"][0])
                continue
        merged.append(band)
    return merged


def metric_fields(row,value):
    """Peel off observed numerical fields, preserving attached print markers."""
    groups=[]
    j=len(row)
    while j>0:
        end=j
        if re.fullmatch(r"[†‡*⁎]+",row[j-1]["text"]):
            if j<2 or row[j-1]["bbox"][0]-row[j-2]["bbox"][2]>2:
                break
            j-=1
        if not value.fullmatch(row[j-1]["text"]):
            j=end
            break
        j-=1
        groups.append(row[j:end])
    return row[:j],list(reversed(groups))


def sectioned_matrix(page,box,divider,cap,bands):
    from horizontal_tables import VALUE, cx, grouped_parents, make_cell, split_fields
    if len(bands)<7:
        return
    x0,top,x1,bottom=box
    rules=sorted({y for y,a,b in page.get("horizontal_rules_y_x0_x1",[])
                  if divider-.1<=y<bottom-1.4 and max(abs(a-x0),abs(b-x1))<1.8})
    if len(rules)<2:
        return
    height=statistics.median(w["bbox"][3]-w["bbox"][1] for row in bands for w in row)
    bands=merge_scripts(bands,height)
    heads=[r for r in bands if middle_y(r[0])<divider]
    if not 2<=len(heads)<=3:
        return
    body=[r for r in bands if middle_y(r[0])>=divider]
    fields=[metric_fields(r,VALUE) for r in body]
    n=max((len(g) for _,g in fields),default=0)
    full=[g for stub,g in fields if len(g)==n and stub]
    if not 2<=n<=24 or len(full)<2:
        return
    def center(words):
        return cx({"bbox":union(words)})
    centers=[statistics.median(center(g[j]) for g in full) for j in range(n)]
    gap=min(b-a for a,b in zip(centers,centers[1:]))
    tolerance=min(9,.31*gap)
    if gap<height*1.3:
        return
    # Leaf labels must confirm every observed numerical column independently.
    leaf=split_fields(heads[-1],height)
    if len(leaf) not in (n,n+1):
        return
    labels=leaf[-n:]
    if any(abs(center(g)-x)>tolerance for g,x in zip(labels,centers)):
        return
    upper=split_fields(heads[0],height)
    threshold=centers[0]-.6*gap
    stub=[w for g in upper if center(g)<threshold for w in g]
    parents=grouped_parents([g for g in upper if center(g)>=threshold],centers,page["physical_page"])
    if not parents or not any(c["colspan"]>1 for c in parents):
        return
    for line in heads[1:-1]:
        if any(w["bbox"][2]>=threshold for w in line):
            return
        stub.extend(line)
    if len(leaf)>n:
        stub.extend(leaf[0])
    pg=page["physical_page"]
    stub_cell=make_cell(pg,1,1,stub)
    stub_cell["rowspan"]=2
    cells=[stub_cell,*parents[1:],*[make_cell(pg,2,j,g) for j,g in enumerate(labels,2)]]
    group=None; groups=0; records=0; previous=divider
    for i,(line,(key,data)) in enumerate(zip(body,fields)):
        r=i+3
        row_y=statistics.median(map(middle_y,line))
        split=any(previous-.1<=y<row_y for y in rules)
        previous=row_y
        if split:
            if (data or (group and not records) or not any(w["text"].isalpha() for w in line)
                    or line[0]["bbox"][0]>centers[0]-gap*.6 or line[-1]["bbox"][2]<centers[0]):
                return
            label=make_cell(pg,r,1,line,n+1)
            group={"text":label["text"],"sources":label["sources"]}
            label["role"]="row_group_heading"
            cells.append(label)
            groups+=1;records=0
            continue
        if not group or not key or not data:
            return
        slots={}
        for ws in data:
            x=center(ws)
            j=min(range(n),key=lambda k:abs(x-centers[k]))
            if j in slots or abs(x-centers[j])>tolerance:
                return
            slots[j]=ws
        # The label may extend into an unused leading column. Never let it
        # overlap an observed metric or certify an empty rectangle over text.
        label=make_cell(pg,r,1,key)
        label["row_group"]=group
        cells.append(label)
        if key[-1]["bbox"][2]>min(ws[0]["bbox"][0] for ws in slots.values())-.3:
            return
        y0=min(w["bbox"][1] for w in line)
        y1=max(w["bbox"][3] for w in line)
        for j,x in enumerate(centers):
            c=make_cell(pg,r,j+2,slots.get(j,[]))
            if j not in slots:
                left=(centers[j-1]+x)/2 if j else x-(centers[1]-x)/2
                right=(centers[j+1]+x)/2 if j+1<n else min(x1,x+(x-centers[j-1])/2)
                # Locate the unprinted metric slot separately from observed glyphs.
                c["region"]={"physical_page":pg,"bbox":[round(left,2),y0,round(right,2),y1],
                             "basis":"aligned column centers and printed row height"}
                if any(w["bbox"][2]>left+.25 and w["bbox"][0]<right-.25 for w in key):
                    c["status"]="label_overhang_review"
            c["row_group"]=group
            cells.append(c)
        records+=1
    if groups>=2 and records and groups==len(rules):
        return {"page":pg,"block_id":cap["block_id"],"bbox":list(box),"method":"sectioned_metric_matrix",
                "header_rows":2,"nrows":2+len(body),"ncols":n+1,"cells":cells}
