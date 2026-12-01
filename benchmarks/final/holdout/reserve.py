"""Source-locked test for a previously unused paper. Gold values only enter the scorer."""
from pathlib import Path
import argparse
import hashlib
import re
import sys
from replay import HERE, box, cli, key, put, read, slice_row

def direct(query,group,tables,pg):
    # Table number, header and row label are all independently assigned; never select by value.
    picks=[]; source_ids={b["id"] for b in pg["blocks"]}
    def verified(c):
        return c and c.get("sources") and all(ref["block_id"] in source_ids and ref["physical_page"]==15 and len(ref["bbox"])==4 for ref in c["sources"])
    for tab in tables:
        if str(tab["label"])!="1" or not any(p["page"]==15 for p in tab["parts"]):continue
        head=[v for row in tab["rows"][:tab["header_rows"]] for v in row if key(v.get("text"))==key(query["header"]) and verified(v)]
        if len(head)!=1:continue
        col=head[0]["col"]
        for row in tab["rows"][tab["header_rows"]:]:
            name=next((c for c in row if c["col"]==1),None)
            if not verified(name) or not key(name["text"]).startswith(key(group["key"])):continue
            cell=next((c for c in row if c["col"]==col),None)
            if verified(cell):
                picks.append({"value":cell["text"],"row":name,"header":head[0],"cell":cell})
    return picks[0] if len(picks)==1 else None

def check(skill,out,portable,parse):
    gold=read(HERE/"reserve-gold.json");sizes=gold["pixels"];p={"px":sizes}
    for name,sig in read(HERE/"reserve-freeze.json")["sha256"].items():
        assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==sig,name
    if parse:
        cli(skill/"scripts/parse_pdf.py",HERE/"c.pdf","--id","reserve","--pages","15","--ocr","off","--preview","all","--out",out,portable=portable)
    sys.path.insert(0,str(skill/"scripts"))
    pg=read(out/"pages/p0015.json");tables=read(out/"tables/index.json")["tables"];xs=gold["xs"]
    headers=slice_row(pg,p,gold["headers_y"],xs);fields=[];info={}
    for group in gold["rows"]:
        cells=slice_row(pg,p,group["row_y"],xs)
        for q in group["fields"]:
            j=q["col"]-1
            guided=None
            if (key(cells[0]["literal"]).startswith(key(group["key"])) and key(headers[j]["literal"])==key(q["header"]) and cells[j]["words"]):
                guided={"value":cells[j]["literal"],"row":cells[0],"header":headers[j],"cell":cells[j]}
            fields.append({"expected":q["value"],"automatic":direct(q,group,tables,pg),"guided":guided})
    cap=box(pg,p["px"],gold["caption_area"])
    normalized=key(cap["literal"])
    notes={"data_combination":"tt,te,ee+lowe+lensing" in normalized,"interval":"68%" in normalized,
           "weight":"equalweight" in normalized and "plikandcamspec" in normalized}
    for kind in ("automatic","guided"):
        info[kind]={"correct":sum(v[kind] is not None and key(v[kind]["value"])==key(v["expected"]) for v in fields),
                    "wrong":sum(v[kind] is not None and key(v[kind]["value"])!=key(v["expected"]) for v in fields)}
    units={g["key"]:cells for g in gold["rows"] if (cells:=slice_row(pg,p,g["row_y"],xs)[0]["literal"])}
    info.update({"total":len(fields),"caption_facts":notes,"printed_row_labels_with_units":units})
    put(out/"reserve-report.json",{"summary":info,"fields":fields,"caption":cap});print(info)

if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("skill",type=Path);a.add_argument("out",type=Path)
    a.add_argument("--parse",action="store_true");a.add_argument("--portable",action="store_true")
    x=a.parse_args();check(x.skill.resolve(),x.out.resolve(),x.portable,x.parse)
