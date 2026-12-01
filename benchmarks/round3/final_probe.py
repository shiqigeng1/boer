"""Run a pre-registered study of a narrow table and a spanning grouped table."""
import argparse
from decimal import Decimal
from pathlib import Path
import re
import unicodedata

from evaluate import HERE, cli, put, read, sha


def key(s):
    return "".join(unicodedata.normalize("NFKC", s or "").casefold().split())


def evidence(cell, pg):
    blocks = {b["id"]: b for b in pg["blocks"]}
    refs = cell.get("sources", [])
    if not refs or not cell["text"]:
        return []
    hit = []
    for s in refs:
        b = blocks.get(s.get("block_id"))
        if not b or s.get("physical_page") != pg["physical_page"] or len(s.get("bbox",[])) != 4:
            return []
        # Grid output may store one source per token. Line-rule output can
        # store a rectangle around the text, without echoing the literal.
        l,t,r,bot = s["bbox"]
        words = [w["text"] for line in b.get("source_lines",b.get("lines",[])) for w in line["words"]
                 if l-.7 <= (w["bbox"][0]+w["bbox"][2])/2 <= r+.7
                 and t-.7 <= (w["bbox"][1]+w["bbox"][3])/2 <= bot+.7]
        if s.get("text"):
            literal = s["text"]
            if key(literal) not in key(" ".join(words)):
                return []
        else:
            literal = " ".join(words)
        if literal:
            hit.append({"block": b["id"], "physical_page": pg["physical_page"],
                        "bbox": s["bbox"], "quote": literal})
    return hit if key(cell["text"]) in key(" ".join(h["quote"] for h in hit)) else []


def extract(rows, q, pg):
    # Search cells by the declared labels only. Do not see expected values.
    answer = []
    for i, row in enumerate(rows):
        for label in row:
            if key(label["text"]) != key(q["row"]):
                continue
            heads = [c for head in rows[:i] for c in head if c["col"] > label["col"]]
            for leaf in heads:
                lv = key(leaf["text"])
                parent_text = key(q.get("group",""))
                if lv not in [key(q["column"]), parent_text + key(q["column"])]:
                    continue
                cell = next((c for c in row if c["col"] == leaf["col"]), None)
                if not cell or not (cell["text"] and evidence(cell,pg)):
                    continue
                if not evidence(label,pg) or not evidence(leaf,pg):
                    continue
                parent = None
                if parent_text:
                    if lv == parent_text + key(q["column"]):
                        parent = leaf
                    else:
                        for c in heads:
                            if key(c["text"]) == parent_text and c["row"] < leaf["row"]:
                                if c["col"] <= leaf["col"] < c["col"] + c.get("colspan",1):
                                    parent=c;break
                qualified = not parent_text or (parent is not None and bool(evidence(parent,pg)))
                support = [*evidence(label,pg), *evidence(leaf,pg), *evidence(cell,pg)]
                if parent is not None and parent != leaf:
                    support += evidence(parent,pg)
                answer.append({"value":cell["text"],"qualified":qualified,"support":support})
    return answer


def missing_beam(rows,pg):
    rows_for_gpu = []
    for row in rows:
        for c in row:
            m = re.fullmatch(r"convs2sgpu\(gtx-1080ti\)b=(\d+)",key(c["text"]))
            if m:
                rows_for_gpu.append({"beam":m[1], "support":evidence(c,pg)})
    # The published speed table has 11 body rows. A body silently truncated
    # before/after the two matching rows cannot prove that a third is absent.
    body_count = sum(any(re.match(r"(gnmt|convs2s)",key(c["text"])) for c in row) for row in rows)
    return {"beams":[r["beam"] for r in rows_for_gpu],"body_rows":body_count,
            "support":[s for r in rows_for_gpu for s in r["support"]],
            "absence_established":body_count==11 and sorted(r["beam"] for r in rows_for_gpu)==["1","5"]
            and all(r["support"] for r in rows_for_gpu)}


def run(skill,out,do_parse,portable):
    spec=read(HERE/"final-gold.json")
    hashes=read(HERE/"final-freeze.json")["sha256"]
    for f in ["paper-c.pdf","final-gold.json"]:
        assert sha(HERE/f)==hashes[f]
    out.mkdir(parents=True,exist_ok=True)
    scripts=skill/"scripts"
    if do_parse:
        cli(scripts/"parse_pdf.py",HERE/"paper-c.pdf","--id","c","--pages","7,8","--preview","all","--out",out/"c",portable=portable)
    idx=out/"c/document.json"
    tables=read(out/"c"/read(idx)["tables"]["json"])["tables"]
    per_page={}
    for num in (7,8):
        p=spec[f"page_{num}"];pg=read(idx.parent/"pages"/f"p{num:04d}.json")
        cuts=[",".join(str(v*pg["size_pt"][i]/p["pixels"][i]) for v in p[field]) for i,field in enumerate(("xs","ys"))]
        geo=out/f"grid{num}.json"
        cli(scripts/"region_grid.py",idx,"--page",num,"--xs",cuts[0],"--ys",cuts[1],"--out",geo)
        matching=[t for t in tables if t.get("label")==p["table"] and any(b["page"]==num for b in t["parts"])]
        guided=read(geo)["rows"]
        rows=[]
        for q in p["queries"]:
            def resolve(matches):
                if len(matches)!=1:
                    return {"value":None,"qualified":False,"leaf_correct":False,"source_count":0}
                a=matches[0]
                return {"value":a["value"],"qualified":bool(a["qualified"]),"leaf_correct":a["value"]==q["value"],
                        "source_count":len(a["support"]),"support":a["support"]}
            auto=resolve([v for table in matching for v in extract(table["rows"],q,pg)])
            manual=resolve(extract(guided,q,pg))
            rows.append({"query":{k:v for k,v in q.items() if k!="value"},"auto":auto,"guided":manual,"expected":q["value"]})
        per_page[str(num)]={"cells":rows,"identified_tables":len(matching)}
        if num==7:
            per_page["7"]["absence"]={"auto":[missing_beam(t["rows"],pg) for t in matching],"guided":missing_beam(guided,pg)}
            caveats=[]
            for b in pg["blocks"]:
                flat=" ".join(b["text"].split())
                m=re.search(r"CPU speeds are not directly comparable because.*?88 core machine versus our 48 core setup",flat,re.I)
                if m:caveats.append({"physical_page":num,"block":b["id"],"bbox":b["bbox"],"quote":m[0]})
            per_page["7"]["cpu_caveat"]=caveats
    info={"pages":per_page,"script_sha256":{f.name:sha(f) for f in scripts.glob("*.py")}}
    result={}
    for mode in ("auto","guided"):
        hits=[v[mode] for p in per_page.values() for v in p["cells"]]
        n7,n8=[sum(c[mode]["leaf_correct"] and c[mode]["qualified"] for c in per_page[str(i)]["cells"]) for i in (7,8)]
        vals=[h["value"] for h in hits]
        ds=[]
        for a,b in ((1,0),(2,3),(4,5)):
            ds.append(str(Decimal(vals[a])-Decimal(vals[b])) if vals[a] and vals[b] and hits[a]["qualified"] and hits[b]["qualified"] else None)
        result[mode]={"qualified":n7+n8,"qualified_page_7":n7,"qualified_page_8":n8,"leaf_without_group":sum(h["leaf_correct"] and not h["qualified"] for h in hits),
                      "wrong_values":sum(h["value"] is not None and not h["leaf_correct"] for h in hits),"deltas":ds}
    result["cpu_caveat"]=bool(per_page["7"]["cpu_caveat"])
    missing=per_page["7"]["absence"]
    result["absence_auto"]=sum(v["absence_established"] for v in missing["auto"])==1
    result["absence_guided"]=missing["guided"]["absence_established"]
    info["summary"]=result;put(out/"third-report.json",info)
    print(result)


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("skill",type=Path);p.add_argument("out",type=Path)
    p.add_argument("--parse",action="store_true");p.add_argument("--portable",action="store_true")
    a=p.parse_args();run(a.skill.resolve(),a.out.resolve(),a.parse,a.portable)
