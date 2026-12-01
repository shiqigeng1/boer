"""Local public-paper QA control, with deliberate counterchecks kept outside the Skill."""
import argparse
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--pdf",type=Path,required=True)
    p.add_argument("--skill",type=Path,required=True)
    p.add_argument("--old",type=Path)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--portable",action="store_true")
    args=p.parse_args()
    started=time.monotonic()
    work=args.out.resolve()
    work.mkdir(parents=True,exist_ok=True)
    skill=args.skill.resolve()/"scripts"
    assert hashlib.sha256(args.pdf.read_bytes()).hexdigest()=="3b511482fa3379d0a675d4a0c2f7ab0a3bd7726700b6b5e1474243b3ae7d7290"
    def run(script,*flags,good=True,location=skill):
        proc=subprocess.run([sys.executable,"-B","-X","utf8",*(["-S"] if args.portable else []),str(location/script),
                             *map(str,flags)],cwd=work,encoding="utf8",capture_output=True,timeout=90)
        assert (proc.returncode==0) == good,(script,proc.stderr)
        return proc.stdout if good else proc.stderr.strip()
    def write(name,obj):
        (work/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    def read(name):
        return json.loads((work/name).read_text(encoding="utf8"))
    run("parse_pdf.py",args.pdf.resolve(),"--id","paper","--out","evidence","--pages","7,8","--ocr","off","--preview","all")
    index="evidence/document.json"
    def retrieve(*args):
        lines=run("find_evidence.py",index,*args)
        return [json.loads(s) for s in lines.splitlines()]
    prompt="据表3核对 M40 上 ConvS2S 的两项用时、相差秒数及相对增幅；GTX-1080ti 是否给了 beam=3？将 CPU 对照的限制译为中文，附原文及相应证据。"
    required=["case_id","status","time_s","difference_s","increase_pct","listed_configurations","missing_configuration","missing_time_s","cpu_comparison_zh","evidence","files"]
    props={k:{} for k in required}
    props.update({"case_id":{"const":"research-reading"},"cpu_comparison_zh":{"type":"string","minLength":8},
                  "time_s":{"type":"array","minItems":2,"maxItems":2,"items":{"type":"number","minimum":0}}})
    write("case.json",{"case_id":"research-reading","question":prompt,"output_contract":{
        "json_schema":{"type":"object","required":required,"properties":props,"additionalProperties":False}}})
    assert json.loads(run("case_result.py","inspect","--case","case.json"))["case_fields"]["question"]==prompt
    run("case_result.py","start","--case","case.json","--result","result.json")
    literal_question="Why can CPU speeds for methods not be compared? cores systems"
    cpu,=retrieve(literal_question,"--rank","--limit","1")
    source=cpu["parts"][0]
    assert source["physical_page"]==7 and "88 core" in source["quote"] and "48 core" in source["quote"]
    inventory,=retrieve("--table","3","--limit","60")
    assert inventory["all_body_rows_listed"]
    truncated,=retrieve("--table","3","--limit","3")
    assert not truncated["all_body_rows_listed"]
    labels=[r[0]["text"] for r in inventory["body_rows"] if "GTX-1080ti" in r[0]["text"]]
    params=[];vals=[];refs=[cpu]
    for beam in (1,5):
        row=f"ConvS2S GPU (M40) b={beam}"
        sel={"document_id":"paper","physical_page":7,"table":"3","row":row,"columns":["Time (s)"]}
        one,=retrieve("--table","3","--row",row,"--column","Time (s)")
        vals.append(int(one["cell"]["text"]))
        params.append(sel)
        for c in [one["row_label"],*one["column_labels"],one["cell"]]:
            s=c["sources"][0]
            refs.append({"physical_page":s["physical_page"],"block":s["block_id"],"bbox":s["bbox"],"quote":c["text"]})
    assert vals==[221,406] and labels==[f"ConvS2S GPU (GTX-1080ti) b={beam}" for beam in (1,5)]
    obj={"case_id":"research-reading","status":"success","time_s":vals,"difference_s":vals[1]-vals[0],
         "increase_pct":float(round(Decimal(vals[1]-vals[0])*100/Decimal(vals[0]),2)),
         "listed_configurations":labels,"missing_configuration":"表3仅列同款显卡的 beam=1 与 5，beam=3 的运行时间未报告。",
         "missing_time_s":None,
         "cpu_comparison_zh":"GNMT 使用 88 核，本文的 ConvS2S 使用 48 核，两者的 CPU 速度不能直接比较。","evidence":refs,
         "files":["evidence/document.md","evidence/previews/p0007.png"]}
    assert obj["difference_s"]==185 and obj["increase_pct"]==83.71
    checks=[dict(field=f"/time_s/{i}",**s) for i,s in enumerate(params)]
    checks.extend([dict(field="/difference_s",operation="difference",left=params[1],right=params[0]),
                   dict(field="/increase_pct",operation="relative_change_pct",left=params[1],right=params[0],decimals=2),
                   dict(field="/listed_configurations",operation="row_labels",table="3",label_column=1,
                        physical_page=7,contains="GTX-1080ti"),
                   dict(field="/missing_time_s",operation="missing_row",table="3",label_column=1,
                        physical_page=7,contains="GTX-1080ti",target_label="ConvS2S GPU (GTX-1080ti) b=3",
                        observed_field="/listed_configurations")])
    write("draft.json",obj);write("checks.json",checks)
    flags=["publish","--case","case.json","--draft","draft.json","--document",index,"--result","result.json"]
    run("case_result.py",*flags,"--claims","checks.json","--artifact","/files")
    original=(work/"result.json").read_bytes()
    bads={}
    for bad in ["sign","percent vs percentage points","missing printed configuration","invented configuration",
                "wrong page in final answer","wrong bbox in final answer","unauthorized digit substring","empty translation",
                "missing file in final answer","fake preview file in final answer","invented zero for missing row"]:
        wrong=deepcopy(obj)
        if bad=="sign":wrong["difference_s"]=-185
        if bad.startswith("percent"):wrong["increase_pct"]=185
        if bad=="missing printed configuration":wrong["listed_configurations"].pop()
        if bad=="invented configuration":wrong["listed_configurations"].append("ConvS2S GPU (GTX-1080ti) b=3")
        if bad.startswith("wrong page"):wrong["evidence"][1]["physical_page"]=8
        if bad.startswith("wrong bbox"):wrong["evidence"][1]["bbox"]=[20,20,30,30]
        if bad.startswith("unauthorized digit"):wrong["evidence"][3]["quote"]="21"
        if bad=="empty translation":wrong["cpu_comparison_zh"]=""
        if bad.startswith("invented zero"):wrong["missing_time_s"]=0
        if bad.startswith("missing file"):wrong["files"][1]="absent.png"
        if bad.startswith("fake preview"):
            (work/"bad-preview.png").write_text("This is a local countercheck.",encoding="utf8")
            wrong["files"][1]="bad-preview.png"
        write("draft.json",wrong)
        bads[bad]=run("case_result.py",*flags,"--claims","checks.json","--artifact","/files",good=False)[:245]
        assert (work/"result.json").read_bytes()==original
    old_results={}
    if args.old:
        baseline=args.old.resolve()/"scripts"
        old_results["unmodified_literal_query_hits"]=len(run("find_evidence.py",index,literal_question,location=baseline).splitlines())
        old=deepcopy(obj);old["evidence"][1]["physical_page"]=8
        write("draft.json",old)
        run("case_result.py",*flags[:-1],"legacy.json",location=baseline)
        old_results["accepted_wrong_page_inside_draft"]=read("legacy.json")["evidence"][1]["physical_page"]==8
    write("draft.json",obj)
    stats={"paper":"https://proceedings.mlr.press/v70/gehring17a.html","mode":"portable" if args.portable else "standard",
           "ranked_top1":"physical page 7 table caption with 88/48 core limitation","table_rows_examined":inventory["body_rows_total"],
           "m40_s":vals,"difference_s":obj["difference_s"],"relative_change_percent":obj["increase_pct"],
           "verified_gtx1080ti_rows":labels,"final_status":read("result.json")["status"],
           "counterchecks":bads,"kept_prior_result":True,"previous_interface":old_results,
           "elapsed_s":round(time.monotonic()-started,2),"note":"Public development example; Chinese translation and scope interpreted by the reviewer."}
    write("report.json",stats)
    print(json.dumps({k:v for k,v in stats.items() if k not in {"counterchecks","note"}},ensure_ascii=False))


if __name__=="__main__":
    main()
