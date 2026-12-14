"""Recover a native table from aligned physical PDF lines, never from retyped values."""
import re
from decimal import Decimal
import subprocess


def split(line):
    return [s for s in re.split(r"\s{2,}",line.strip()) if s]


def project(page, ref, grid):
    """Physical line numbers start at one. columns count the row label as field 1."""
    def need(ok, message):
        if not ok:
            raise ValueError("grid: " + message)
    raw=[s for s in page.splitlines() if s.strip()]
    left,right=grid.get("span",[0,None])
    need(type(left) is int and left>=0 and (right is None or type(right) is int and left<right),"span is [start,end) in characters")
    def get(n):
        need(type(n) is int and 1<=n<=len(raw),"bad line "+str(n))
        s=raw[n-1]
        for i in (left,right):
            if i and i<len(s):
                need(s[i].isspace() or s[i-1].isspace(),"span cuts through text at line "+str(n))
        return s[left:right].expandtabs()
    marker=re.match(r"(?i)(?:table|tab\.?|表)\s*([A-Z]?\d+(?:\.\d+)*)",ref["locator"])
    need(marker and ref.get("locator_kind")=="table","use the table caption as ref")
    caption=ref.get("line")
    label=r"(?i)^\s*(?:table|tab\.?|表)\s*"+re.escape(marker.group(1))+r"(?!\w|\.\d)"
    need(caption and re.search(label,get(caption)) and raw[caption-1].strip()==ref["quote"],"caption line must match table number and page")
    heads=grid["header"]
    if type(heads) is int:
        heads=[heads]
    lines=grid["lines"]
    need(heads and lines and len(set(lines))==len(lines) and heads==sorted(set(heads)) and
         max(heads)<min(lines),"select unambiguous header and body lines")
    start,end=min(heads+[caption]),max(lines+[caption])
    need(not any(re.search(r"(?i)^\s*(?:table|tab\.?|表)\s*[A-Z]?\d+\s*[:.：]",get(n))
                 for n in range(start,end+1) if n!=caption),"another table intervenes; isolate with span or use full mode")
    hdr=[get(n).split() if grid.get("header_words") else split(get(n)) for n in heads]
    decimal=re.compile(r"^[≈~+\-−]?\d*\.\d+")
    def numeric(row):
        return bool(row) and sum(bool(decimal.search(t)) for t in row)*2>=len(row)
    need(not any(numeric(v) for v in hdr),"apparent data as header, inspect source")
    if caption<min(heads) and caption>1 and numeric(split(get(caption-1))):
        need(False,"caption follows another data block; check table number")
    need(caption>max(lines) or caption<min(heads),"caption inside data")
    need(not any(re.search(r"(?i)^\s*(?:table|tab\.?|表)\s*[A-Z]?\d+\s*[:.：]",get(n))
                 for n in range(min(heads),max(lines)+1)),"table boundary crossed")
    keys=grid.get("groups",[])
    def fields(n):
        values=split(get(n))
        if keys:
            group=max((k for k in keys if k<=n and k>max(heads)),default=0)
            need(group,"no group for line "+str(n))
            tag=split(get(group))[0]
            if n==group:
                values=values[1:]
            # A new left stub in a stacked table must be declared, even on an unselected line.
            x=len(get(group))-len(get(group).lstrip())
            need(not any(get(j).strip() and len(get(j))-len(get(j).lstrip())<=x+1
                         for j in range(group+1,n+1)),"group boundary missing before line "+str(n))
            need(values,"missing row in group")
            values[0]=tag+" / "+values[0]
        return values
    body=[fields(n) for n in lines]
    width=len(body[0])
    need(width>=2 and all(len(v)==width for v in body),"ragged rows, check merged cells or choose another excerpt")
    if not keys:
        for n in lines:
            x=len(get(n))-len(get(n).lstrip())
            for j in range(max(heads)+1,n):
                t=get(j)
                if len(split(t))==width+1 and len(t)-len(t.lstrip())+2<x:
                    need(False,"possible spanning group above row. Supply groups or inspect merged cells")
    if grid.get("sparse"):
        # Recover staggered labels by physical alignment to selected data columns.
        need(not keys and not grid.get("header_words"),"use a single extraction mode")
        def mids(n):
            return [(m.start()+m.end())/2 for m in re.finditer(r"\S+(?: \S+)*",get(n))]
        body_positions=[mids(n) for n in lines]
        headers=[[""]*width for _ in heads]
        for row,n in enumerate(heads):
            for word,x in zip(hdr[row],mids(n)):
                votes=set()
                for positions in body_positions:
                    ranked=sorted((abs(x-v),c) for c,v in enumerate(positions))
                    need(ranked[0][0]+1<ranked[1][0],"ambiguous label "+word)
                    votes.add(ranked[0][1])
                need(len(votes)==1,"unstable alignment for "+word)
                col=votes.pop()
                need(not headers[row][col],"two labels align to the same field")
                headers[row][col]=word
        need(all(any(v) for v in list(zip(*headers))[grid.get("key_fields",1):]),"column without a label")
    else:
        need(all(len(v) in (width-1,width) for v in hdr),"header count disagrees with rows")
        headers=[v if len(v)==width else [""]+v for v in hdr]
    names=[" ".join(dict.fromkeys(v for v in stack if v)) for stack in zip(*headers)]
    names[0]=names[0] or grid.get("stub","Group")
    key_count=grid.get("key_fields",1)
    need(type(key_count) is int and 1<=key_count<width,"invalid number of leading key fields")
    if key_count>1:
        names[0]=" / ".join(dict.fromkeys(h for row in headers for h in row[:key_count] if h)) or grid.get("stub","Group")
        for values in body:
            values[0]=" / ".join(values[:key_count])
    cols=grid.get("cols",list(range(key_count+1,width+1)))
    need(cols and all(type(c) is int and key_count<c<=width for c in cols) and len(set(cols))==len(cols),"columns start at 2, after row label")
    need(len(set(names[1:]))==width-1 and len(set(v[0] for v in body))==len(lines),"duplicate source labels, add group/header lines")
    rows=[[v[0]]+[v[c-1] for c in cols] for v in [names]+body]
    cells=[]
    for i,(n,v) in enumerate(zip(lines,body),2):
        for j,c in enumerate(cols,2):
            r,k=(j,i) if grid.get("transpose") else (i,j)
            cells.append(dict(row=r,col=k,value=v[c-1],row_label=v[0],header=names[c-1],
                              evidence_id=ref["evidence_id"],source=ref["source_id"],page=ref["pdf_page"],
                              locator=ref["locator"],line=n,header_lines=heads,field=c,span=[left,right]))
    if grid.get("transpose"):
        rows=[list(r) for r in zip(*rows)]
    if grid.get("difference"):
        need(len(rows[0])==3,"difference requires two displayed arms")
        rows[0].append("Δ (3 − 2) · "+str(grid["difference"]))
        for r,row in enumerate(rows[1:],2):
            need(all(re.fullmatch(r"[-+−]?\d+(?:\.\d+)?%?",x) for x in row[1:]) and
                 row[1].endswith("%")==row[2].endswith("%"),"difference requires two scalar values with matching units")
            a,b=(Decimal(x.rstrip("%").replace("−","-")) for x in row[1:])
            row.append(format(b-a,"+f"))
            cells.append(dict(row=r,col=4,value=row[-1],derived="column 3 minus column 2",
                              inputs=row[1:3],row_label=row[0],unit=grid["difference"],evidence_id=ref["evidence_id"]))
    return rows,cells


def statement(grid, cells, tag):
    """Keep exact headers and missing marks next to their values in the figure margin."""
    if tag not in ("table_only","unreported") or len(grid["lines"])!=1 or grid.get("transpose"):
        raise ValueError("select a single comparison row in original orientation")
    missing=[v["value"].strip().lower() in {"-", "–", "—", "−", "n/a", "nr", "…", "na"} for v in cells]
    if tag=="unreported" and not all(missing) or tag=="table_only" and any(missing):
        raise ValueError("separate missing entries from reported values, check the footnote")
    prefix=grid.get("label",{"table_only":"Table only","unreported":"Not reported"}[tag])
    if re.search(r"\d+\.\d+",prefix):
        raise ValueError("Do not put data in the label")
    pairs=" · ".join(c["header"]+" "+c["value"] for c in cells)
    return prefix+"  |  "+cells[0]["row_label"]+"  ·  "+pairs


def recheck(element, refs, sources, table, cache):
    key=element["grid"]["evidence_id"]
    ref=refs[key]
    if key not in element["evidence_ids"]:
        raise ValueError("source is not attached to this table")
    p=ref["pdf_page"]
    loc=(ref["source_id"],p)
    if loc not in cache:
        result=subprocess.run(["pdftotext","-layout","-enc","UTF-8","-f",str(p),"-l",str(p),
                               str(sources[loc[0]]["path"]),"-"],check=True,capture_output=True,timeout=40)
        cache[loc]=result.stdout.decode("utf-8")
    rows,cells=project(cache[loc],ref,element["grid"])
    if table is None:
        if statement(element["grid"],cells,element["evidence_status"])!=element["text"] or cells!=element.get("source_cells"):
            raise ValueError("data readout differs from the linked row and headers")
    elif rows!=table or rows!=element["rows"] or cells!=element.get("source_cells"):
        raise ValueError("PDF header, row, group, values or provenance differ from the editable table")
    return cells

