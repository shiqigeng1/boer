"""Run a locked three-page paper check. Visual grid coordinates came from source-page renders."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

HERE = Path(__file__).resolve().parent


def read(f):
    return json.loads(f.read_text(encoding="utf-8"))


def put(f, obj):
    f.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n",encoding="utf8")


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def norm(s):
    return " ".join(unicodedata.normalize("NFKC",s or "").split()).casefold()


def cli(*args,portable=False):
    p = subprocess.run([sys.executable,"-B","-X","utf8",*(["-S"] if portable else []),*map(str,args)],
                       capture_output=True,text=True,encoding="utf8",env=dict(os.environ,PYTHONUTF8="1"),timeout=150)
    if p.returncode:
        raise RuntimeError(p.stderr[-2500:])
    return p.stdout


def select(rows, query):
    header = {norm(c["text"]):c for c in rows[0]}
    criteria=query.get("selectors",{})
    if not all(norm(col) in header for col in [*criteria,query["column"]]):
        return []
    results=[]
    for row in rows[1:]:
        cells={c["col"]:c for c in row}
        if not row or norm(row[0]["text"])!=norm(query["row"]):
            continue
        keep=[row[0]]
        for col,value in criteria.items():
            h=header[norm(col)]
            c=cells.get(h["col"])
            if c is None or norm(c["text"])!=norm(value):
                break
            keep.extend((h,c))
        else:
            h=header[norm(query["column"])]
            c=cells.get(h["col"])
            if c is not None:
                results.append((c,keep+[h,c]))
    return results


def pageinfo(out,n,p):
    return read(out/n/"pages"/f"p{p:04d}.json")


def cells_with_sources(matches,query,page):
    if len(matches)!=1:
        return None
    value,support=matches[0]
    ids={b["id"] for b in page["blocks"]}
    sources=[c.get("sources",[]) for c in support]
    valid=all(t and all(s["physical_page"]==query["page"] and s["block_id"] in ids and len(s["bbox"])==4 for s in t)
              for t in sources)
    if not valid:
        return None
    return {"value":value["text"],"support":[s for chunk in sources for s in chunk]}


def check(skill,out,do_parse,portable=False):
    out.mkdir(exist_ok=True,parents=True)
    fix=read(HERE/"freeze.json")["sha256"];gold=read(HERE/"gold.json")
    for f in ("gold.json","paper-a.pdf","paper-b.pdf"):
        assert sha(HERE/f)==fix[f],f
    sc=skill/"scripts"
    grids={};tables={}
    for n,pages in gold["pages"].items():
        index=out/n/"document.json"
        if do_parse:
            cli(sc/"parse_pdf.py",HERE/f"paper-{n}.pdf","--out",out/n,"--pages",",".join(map(str,pages)),
                "--id",n,"--preview","all",portable=portable)
        tables[n]=read(out/n/read(index)["tables"]["json"])["tables"]
        spec=gold["visual_grid_from_publisher_render"][n]
        p=pages[-1]
        pg=pageinfo(out,n,p); cuts=[]
        for i,k in enumerate(("xs","ys")):
            cuts.append(",".join(str(v*pg["size_pt"][i]/spec["pixels"][i]) for v in spec[k]))
        cli(sc/"region_grid.py",index,"--page",p,"--xs",cuts[0],"--ys",cuts[1],"--out",out/f"{n}-visual.json")
        grids[n]=read(out/f"{n}-visual.json")["rows"]
    cells=[]
    for q in gold["queries"]:
        n=q["doc"];pg=pageinfo(out,n,q["page"])
        normal=[hit for t in tables[n] if t.get("label")==q["table"] and t["parts"][0]["page"]==q["page"]
                for hit in select(t["rows"],q)]
        auto=cells_with_sources(normal,q,pg)
        visual=cells_with_sources(select(grids[n],q),q,pg)
        def correct(h):
            return bool(h and (h["value"]==q["expect"] or (q["expect"]=="⋆" and h["value"] in ("★","*","∗"))))
        cells.append({"query":q,"auto":auto,"guided":visual,"auto_correct":correct(auto),"guided_correct":correct(visual)})
    contexts={}
    pg=pageinfo(out,"b",4)
    for c in gold["context"]:
        for b in pg["blocks"]:
            text = " ".join(b.get("text","").split())
            m=re.search(c["pattern"],text,flags=re.I)
            if m:
                contexts[c["key"]]={"block":b["id"],"physical_page":4,"bbox":b["bbox"],"quote":m[0]};break
    headings=[]
    for n,p,title in gold["headings"]:
        hit=[b["id"] for b in pageinfo(out,n,p)["blocks"] if b["kind"]=="heading" and norm(b["text"])==norm(title) and len(b["bbox"])==4]
        headings.append({"doc":n,"page":p,"title":title,"matched":hit})
    summary={"auto":sum(c["auto_correct"] for c in cells),"guided":sum(c["guided_correct"] for c in cells),
             "grounded_either":sum(c["guided_correct"] or c["auto_correct"] for c in cells),
             "wrong_auto":sum(c["auto"] is not None and not c["auto_correct"] for c in cells),
             "wrong_guided":sum(c["guided"] is not None and not c["guided_correct"] for c in cells),
             "context":len(contexts),"headings":sum(bool(h["matched"]) for h in headings)}
    summary["passed"]=summary["grounded_either"]==6 and summary["wrong_auto"]==summary["wrong_guided"]==0 and summary["context"]==4 and summary["headings"]>=3
    report={"summary":summary,"cells":cells,"context":contexts,"headings":headings,"source_sha256":{p.name:sha(p) for p in sorted(sc.glob("*.py"))}}
    put(out/"report.json",report)
    print(json.dumps(summary))
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("skill",type=Path);p.add_argument("out",type=Path)
    p.add_argument("--parse",action="store_true");p.add_argument("--portable",action="store_true")
    a=p.parse_args();check(a.skill.resolve(),a.out.resolve(),a.parse,a.portable)
