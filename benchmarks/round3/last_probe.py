"""Evaluate the untouched single-page test registered after the final code freeze."""
from pathlib import Path
from decimal import Decimal
import argparse
import re
from evaluate import HERE, cli, put, read, sha
from final_probe import evidence, extract, key


def normalized(v):
    return key(v).replace("−","-")


def run(skill,out,do_parse,portable):
    sp=read(HERE/"last-gold.json");fr=read(HERE/"last-freeze.json")
    for f in ("last-gold.json","paper-d.pdf"):assert sha(HERE/f)==fr["sha256"][f]
    sc=skill/"scripts";out.mkdir(exist_ok=True,parents=True)
    if do_parse:cli(sc/"parse_pdf.py",HERE/"paper-d.pdf","--id","d","--pages","7","--out",out/"d","--preview","all",portable=portable)
    idx=out/"d/document.json";pg=read(out/"d/pages/p0007.json")
    def grid(tag):
        cuts=[",".join(str(v*pg["size_pt"][i]/sp["pixels"][i]) for v in sp[tag+f]) for i,f in enumerate(("_xs","_ys"))]
        dst=out/(tag+".json")
        cli(sc/"region_grid.py",idx,"--page",7,"--xs",cuts[0],"--ys",cuts[1],"--out",dst)
        return read(dst)["rows"]
    tab=[t for t in read(idx.parent/read(idx)["tables"]["json"])["tables"]
         if t.get("label")==sp["table"] and any(p["page"]==7 for p in t["parts"])]
    body=grid("body");parents=grid("parent")[0];measure=[]
    for q in sp["queries"]:
        automatic=[h for t in tab for h in extract(t["rows"],q,pg) if h["qualified"]]
        guided=[]
        for group in parents:
            if key(group["text"])!=key(q["group"]) or not evidence(group,pg):continue
            cols={2:(2,3,4),3:(5,6,7)}[group["col"]]
            heads=[c for c in body[0] if c["col"] in cols and key(c["text"])==key(q["column"])]
            for row in body[1:]:
                if key(row[0]["text"])!=key(q["row"]):continue
                for c in row:
                    for h in heads:
                        if c["col"]!=h["col"]:continue
                        refs=[evidence(k,pg) for k in [row[0],group,h,c]]
                        if all(refs):guided.append({"value":c["text"],"support":[s for batch in refs for s in batch]})
        line={"query":{k:v for k,v in q.items() if k!="value"}}
        for tag,matches in (("auto",automatic),("guided",guided)):
            h=matches[0] if len(matches)==1 else {}
            line[tag]={"value":h.get("value"),"correct":normalized(h.get("value"))==normalized(q["value"]),"support":h.get("support",[])}
        measure.append(line)
    clauses=[]
    for b in pg["blocks"]:
        m=re.search(r"Year for which one split was used"," ".join(b["text"].split()))
        if m:clauses.append({"physical_page":7,"block":b["id"],"bbox":b["bbox"],"quote":m[0]})
    questions=[];qrefs=[];chosen=[]
    for row in measure:
        method=next((k for k in ("auto","guided") if row[k]["value"] is not None),None)
        if not method:
            questions.append(None);chosen.append(None);continue
        h=row[method];chosen.append(h["value"]);questions.append({"query":row["query"],"value":h["value"],"method":method})
        qrefs.extend(h["support"])
    qrefs.extend(clauses)
    lower=None
    if all(chosen[:2]):
        m=[re.search(r"[0-9]+(?:\.[0-9]+)?",s) for s in chosen[:2]]
        if all(m):lower="PBP" if Decimal(m[0][0])<Decimal(m[1][0]) else "Dropout" if m[0][0]!=m[1][0] else "tie"
    case={"case_id":"single-page-uncertainty","questions":sp["questions"],"output_contract":{"type":"object","required":["case_id","status","answers","lower_rmse","number_of_year_splits","evidence","uncertainty","changes"]}}
    answer={"case_id":case["case_id"],"status":"success" if all(chosen) and clauses else "partial","answers":questions,
            "lower_rmse":lower,"number_of_year_splits":1 if clauses else None,"evidence":qrefs,
            "uncertainty":[] if all(chosen) and clauses else ["unresolved fields"],"changes":[]}
    put(out/"case.json",case);put(out/"draft.json",answer);put(out/"quotes.json",qrefs)
    cmd=sc/"case_result.py"
    cli(cmd,"inspect","--case",out/"case.json");cli(cmd,"start","--case",out/"case.json","--result",out/"result.json")
    cli(cmd,"publish","--case",out/"case.json","--draft",out/"draft.json","--document",idx,"--quotes",out/"quotes.json","--result",out/"result.json")
    info={"cells":measure,"summary":{"auto":sum(c["auto"]["correct"] for c in measure),"guided":sum(c["guided"]["correct"] for c in measure),
           "values":chosen,"lower_rmse":lower,"number_of_year_splits":1 if clauses else None,"quotes":len(qrefs),"published":read(out/"result.json")["status"]},
           "scripts":{p.name:sha(p) for p in sc.glob("*.py")}}
    put(out/"last-report.json",info);print(info["summary"])


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("skill",type=Path);p.add_argument("out",type=Path)
    p.add_argument("--parse",action="store_true");p.add_argument("--portable",action="store_true")
    a=p.parse_args();run(a.skill.resolve(),a.out.resolve(),a.parse,a.portable)
