"""Repeat a previously disclosed public paper query and exercise explicit/absent rowspan."""
import argparse
import json
import subprocess
import sys
from pathlib import Path


def main():
    p=argparse.ArgumentParser()
    for k in ("skill","index","out"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    scripts=a.skill/"scripts";sys.path.insert(0,str(scripts.resolve()))
    from find_evidence import lookup_cells,condition_pairs
    def cli(name,*args,ok=True):
        run=subprocess.run([sys.executable,"-B","-X","utf8",str(scripts/name),*map(str,args)],capture_output=True,
                           encoding="utf8",timeout=30)
        assert (run.returncode==0)==ok,(args,run.stdout,run.stderr)
        return run.stdout if ok else run.stderr.strip()
    def put(name, data):
        (a.out/name).write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding="utf8")
    args=[a.index,"--table","4","--row","0.20","--column","PPV","--limit","100"]
    def rows(*extra):return [json.loads(x) for x in cli("find_evidence.py",*args,*extra).splitlines()]
    base=rows()
    assert len(base)>1
    hits=rows("--where","R=1:5","--where","u=0.80")
    assert len(hits)==1 and hits[0]["cell"]["text"]=="0.17" and len(hits[0]["conditions"])==2
    assert not rows("--where","R=1:5","--where","u=0.99")
    put("case.json",{"case_id":"compound-lookup","output_contract":{"required":["case_id","PPV"]}})
    put("draft.json",{"case_id":"compound-lookup","PPV":"0.17"})
    checks=[{"table":"4","row":"0.20","columns":["PPV"],"field":"/PPV","where":["R=1:5","u=0.80"]}]
    put("claims.json",checks)
    cmd=["publish","--case",a.out/"case.json","--draft",a.out/"draft.json","--claims",a.out/"claims.json",
         "--document",a.index,"--result",a.out/"result.json"]
    cli("case_result.py",*cmd)
    checks[0]["where"]=["R=1:5","u=0.20"]
    put("wrong-claims.json",checks)
    badcmd=[a.out/"wrong-claims.json" if x==a.out/"claims.json" else x for x in cmd]
    err=cli("case_result.py",*badcmd,ok=False)
    def cell(r,c,value,rs=1):
        return {"row":r,"col":c,"text":value,"rowspan":rs,"colspan":1,
                "status":"observed" if value else "no_observed_text",
                "sources":[{"physical_page":1} ] if value else []}
    table={"ncols":3,"id":"art","label":"A","header_rows":1,"rows":[[cell(1,i+1,h) for i,h in enumerate(["tier","batch","reading"])],
           [cell(2,1,"high",2),cell(2,2,"day1"),cell(2,3,"10")],
           [cell(3,2,"day2"),cell(3,3,"11")],[cell(4,1,None),cell(4,2,"day3"),cell(4,3,"12")]]}
    cond=condition_pairs(["tier=High"])
    match=list(lookup_cells([table],"day2","reading","A",cond))
    assert len(match)==1 and match[0]["cell"]["text"]=="11" and match[0]["conditions"][0]["cell"]["row"]==2
    assert not list(lookup_cells([table],"day3","reading","A",cond))
    put("checked.json",{"prior_unqualified_hits":len(base),"qualified_hits":len(hits),"printed_value":"0.17",
        "incorrect_condition_publish":err,"explicit_rowspan":"passed","missing_cell_not_carried_forward":"passed"})


if __name__=="__main__":
    main()
