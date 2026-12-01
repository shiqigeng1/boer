"""Publish responses using only the questions and the Skill's returned values and physical references."""
import argparse
import json
from pathlib import Path
import subprocess
import sys


def main():
    p=argparse.ArgumentParser()
    p.add_argument("skill",type=Path)
    p.add_argument("run",type=Path)
    a=p.parse_args()
    run=a.run.resolve()
    gold=json.loads((Path(__file__).with_name("gold.json")).read_text(encoding="utf8"))
    query=[dict(table=t,row=r,column=c) for t,r,c,_ in gold["table_queries"]]
    case={"case_id":"public-table-lookup","queries":query,
          "output_contract":{"type":"object","required":["case_id","status","items"],"properties":{
              "case_id":{"type":"string"},"status":{"enum":["success","partial"]},"items":{"type":"array"}}}}
    def put(name,value):
        (run/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    put("case.json",case)
    cmd=[sys.executable,"-B","-X","utf8",str(a.skill/"scripts/case_result.py")]
    case_args=["--case",str(run/"case.json")]
    subprocess.run(cmd+["inspect"]+case_args,capture_output=True,check=True)
    subprocess.run(cmd+["start"]+case_args+["--result",str(run/"result.json")],capture_output=True,check=True)
    observations=json.loads((run/"report.json").read_text(encoding="utf8"))["tables"]
    rows=[]
    for q,ob in zip(query,observations):
        rows.append(dict(q,observed=ob["returned"],evidence=ob["evidence"],
                         uncertainty="" if len(ob["returned"])==1 and ob["evidence"] else "Needs original-page review"))
    success=all(not r["uncertainty"] for r in rows)
    put("draft.json",{"case_id":case["case_id"],"status":"success" if success else "partial","items":rows})
    subprocess.run(cmd+["publish"]+case_args+["--draft",str(run/"draft.json"),"--document",
                   str(run/"residual/document.json"),"--result",str(run/"result.json")],check=True,capture_output=True)
    print(json.loads((run/"result.json").read_text(encoding="utf8"))["status"])

if __name__=="__main__":
    main()
