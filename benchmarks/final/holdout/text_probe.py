"""Evaluate retrieval of the source lines needed for the reserved Chinese reading task."""
import argparse
import json
from pathlib import Path
from replay import HERE, cli, key, put, read

TERMS={"parameter":["single scalar","all classes"],"fit":["NLL","validation set","parameter T"],
       "invariance":["accuracy","remains unchanged"],"unit_temperature":["original","T = 1"]}

def test(skill,out):
    spec=read(HERE/"protocol.json")["b"]
    index=out/"b/document.json"
    source=read(out/"b/pages/p0006.json")
    sx,sy=[v/w for v,w in zip(source["size_pt"],spec["px"])]
    results={}
    for name,terms in TERMS.items():
        x0,y0,x1,y1=spec["fact_regions"][name]
        candidates=[json.loads(s) for s in cli(skill/"scripts/find_evidence.py",index,*terms,"--passages","--limit","12").splitlines()]
        matches=[]
        for hit in candidates:
            overlap=[]
            for part in hit.get("parts",[]):
                if part.get("physical_page")!=6:continue
                block=next((b for b in source["blocks"] if b["id"]==part["block"]),None)
                if block is None:continue
                for line in block.get("lines",[])[part["line_first"]-1:part["line_last"]]:
                    l,t,r,b=line["bbox"]
                    if x0*sx<=(l+r)/2<=x1*sx and y0*sy<=(t+b)/2<=y1*sy:
                        overlap.append(line["text"])
            text=key(" ".join(overlap))
            if all(key(k) in text for k in terms):
                matches.append(hit)
        results[name]={"candidates":len(candidates),"source_matched":bool(matches),"query":terms}
    put(out/"text-report.json",results);print(results)

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("skill",type=Path);ap.add_argument("out",type=Path)
    args=ap.parse_args();test(args.skill.resolve(),args.out.resolve())
