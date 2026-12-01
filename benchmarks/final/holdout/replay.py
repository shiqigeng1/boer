"""Replay held-out reading questions from published page evidence using a specified Skill."""
import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

HERE=Path(__file__).resolve().parent
def read(path): return json.loads(path.read_text(encoding="utf8"))
def put(path,data): path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
def key(s): return "".join(unicodedata.normalize("NFKC",s or "").casefold().split())
def cli(*args,portable=False):
    result=subprocess.run([sys.executable,"-B","-X","utf8",*(["-S"] if portable else []),*map(str,args)],
                          encoding="utf8",capture_output=True,timeout=150)
    if result.returncode: raise ValueError(result.stderr[-1200:])
    return result.stdout
def box(pg,shape,rect):
    from region_grid import transcribe
    sx,sy=[v/w for v,w in zip(pg["size_pt"],shape)]
    x,y,r,b=rect
    c=transcribe(pg,[x*sx,r*sx],[y*sy,b*sy])[0][0]
    return {"literal":" ".join((c["text"] or "").split()),"area_pt":c["bbox"],"words":c["sources"]}
def slice_row(pg,p,y,x):
    return [box(pg,p["px"],[l,y[0],r,y[1]]) for l,r in zip(x,x[1:])]
def lookup(skill,index,n,row,path,where=()):
    args=[skill/"scripts/find_evidence.py",index,"--table",n,"--row",row,"--limit","60"]
    for term in path:args+=["--column",term]
    for term in where:args+=["--where",term]
    return [json.loads(line) for line in cli(*args).splitlines() if line.strip()]
def base_result(parts):
    return {"value":parts[-1]["literal"] or None,"parts":parts}
def auto_value(h):
    cells=[h["row_label"],*h["column_labels"],h["cell"]]
    if any(not c.get("sources") for c in cells if c["text"]):return None
    return {"value":h["cell"]["text"] or None,"hit":h}

def solve_a(skill,index,pg,p,tables):
    cuts=p["xs"]
    leaves=slice_row(pg,p,p["headers"]["leaf_y"],cuts)
    caption=box(pg,p["px"],p["caption"])
    visual=[];automatic=[];expected=[];conditions=[]
    for band in p["strata"]:
        context=box(pg,p["px"],[cuts[0],band["y"][0],cuts[-1],band["y"][1]])
        conditions.append(context)
        line=slice_row(pg,p,band["row"],cuts)
        for i,(parent,leaf) in enumerate(p["fields"],1):
            x0,x1=p["headers"]["parent_x"][parent]
            y0,y1=p["headers"]["parent_y"]
            heading=box(pg,p["px"],[x0,y0,x1,y1])
            parts=[context,line[0],heading,leaves[i],line[i]]
            visible=base_result(parts) if (key(context["literal"]).startswith(key(band["label_prefix"]))
                and key(line[0]["literal"])==key(p["row_name"]) and key(heading["literal"])==key(parent)
                and key(leaves[i]["literal"])==key(leaf)) else None
            visual.append(visible);expected.append(band["values"][i-1])
            hits=lookup(skill,index,"6",p["row_name"],[parent,leaf]);candidates=[]
            for hit in hits:
                t=next((t for t in tables if t["id"]==hit["table"]),None)
                if not t:continue
                prev=t["rows"][t["header_rows"]:hit["cell"]["row"]-1]
                labels=[c for row in prev for c in row if c.get("sources") and
                        key(c.get("text")).startswith(key("Single models on "))]
                if labels and key(labels[-1]["text"]).startswith(key(band["label_prefix"])):
                    observed=auto_value(hit)
                    if observed:
                        observed["split_source"]=labels[-1]
                        candidates.append(observed)
            automatic.append(candidates[0] if len(candidates)==1 else None)
    # Bind the produced answer to the recovered raw fields, not to stored expectations.
    vals=[v["value"] if v else None for v in visual]
    diff=[str(Decimal(vals[i+4])-Decimal(vals[i])) if vals[i] and vals[i+4] else None for i in (2,3)]
    words=key(caption["literal"]).replace("-","")
    extern=all(key(part) in words for part in p["caption_facts"]) and "†" in caption["literal"]
    date=p["test_date"] if key(p["test_date"]) in key(conditions[-1]["literal"]) else None
    answer={"fields":visual,"date":date,"change_points":diff,"caption_evidence":caption,
            "limits":"† 表示依赖额外外部训练数据；RoBERTa 在开发集和测试集均只用了给定 SQuAD 数据。" if extern else None,
            "blank_policy":"在已确认表头、行及所在分区后将印刷空白表示为 null。"}
    return answer,automatic,visual,expected,{"difference_correct":diff==p["change_2_0"],"caption_facts":extern,"date":bool(date)}

def solve_b(skill,index,pg,p,tables):
    cuts=p["xs"];header=slice_row(pg,p,p["ys"],cuts)
    automatic=[];visual=[];expected=[]
    for q in p["queries"]:
        row=slice_row(pg,p,q["y"],cuts);j=q["col"]-1
        fields=[row[0],row[1],header[j],row[j]]
        ok=all(key(a["literal"])==key(b) for a,b in zip(fields,[q["row"],q["model"],p["columns"][j]]))
        visual.append(base_result(fields) if ok else None)
        candidates=lookup(skill,index,"1",q["row"],[p["columns"][j]],["Model="+q["model"]])
        automatic.append(auto_value(candidates[0]) if len(candidates)==1 else None)
        expected.append(q["value"])
    facts={k:box(pg,p["px"],area) for k,area in p["fact_regions"].items()}
    phrase=lambda k:key(facts[k]["literal"]).replace("−","-")
    checks={"parameter":all(v in phrase("parameter") for v in ("singlescalarparameter","t>0","allclasses")),
            "fit":all(v in phrase("fit") for v in ("nll","validationset")),
            "invariance":all(v in phrase("invariance") for v in ("prediction","remainsunchanged","doesnotaffectthemodel")),
            "unit_temperature":all(v in phrase("unit_temperature") for v in ("t=1","recovertheoriginal","probability"))}
    explanation={"parameter":"所有类别共享一个正的标量温度 T。","fit":"在验证集上优化负对数似然。",
                 "invariance":"温度调节保持最大概率类别不变，所以分类准确率不变。","unit_temperature":"T 为 1 时恢复原始概率。"}
    vals=[v["value"] if v else None for v in visual]
    difference=str(Decimal(vals[0].strip("%"))-Decimal(vals[1].strip("%"))) if vals[0] and vals[1] else None
    sect=next((s for s in read(index.parent/"structure.json")["sections"] if key(s["title"])==key(p["section"])),None)
    answer={"fields":visual,"decrease_percentage_points":difference,"section":sect,
            "missing_meaning":"印刷短横线，此表未给出数值和原因，无法据此读为零。" if vals[2]=="-" else None,
            "explanation":{k:explanation[k] if v else None for k,v in checks.items()},"prose_sources":facts,
            "caption":box(pg,p["px"],p["caption"])}
    return answer,automatic,visual,expected,{"fact_count":sum(checks.values()),"facts":checks,"section":bool(sect),
                                             "decrease":difference==p["difference"],"dash":bool(answer["missing_meaning"])}

def gather(obj):
    if isinstance(obj,dict):
        if "words" in obj:
            for w in obj["words"]:
                yield {"physical_page":w["physical_page"],"block":w["block_id"],"quote":w["text"]}
        else:
            for value in obj.values():yield from gather(value)
    if isinstance(obj,list):
        for value in obj:yield from gather(value)

def check(skill,out,parse,portable):
    spec=read(HERE/"protocol.json")
    for name,sha in read(HERE/"freeze.json")["sha256"].items():
        assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==sha,name
    sys.path.insert(0,str(skill/"scripts"))
    output={}
    for doc in ("a","b"):
        folder=out/doc
        if parse:cli(skill/"scripts/parse_pdf.py",HERE/(doc+".pdf"),"--id",doc,"--pages","9" if doc=="a" else "5,6",
                      "--ocr","off","--preview","all","--out",folder,portable=portable)
        index=folder/"document.json";pg=read(folder/("pages/p0009.json" if doc=="a" else "pages/p0006.json"))
        tables=read(folder/"tables/index.json")["tables"]
        ans,automatic,visual,gold,flags=(solve_a if doc=="a" else solve_b)(skill,index,pg,spec[doc],tables)
        verdict=lambda values:{"correct":sum(v is not None and v["value"]==y for v,y in zip(values,gold)),
            "wrong":sum(v is not None and v["value"]!=y for v,y in zip(values,gold)),"fields":len(gold)}
        vc=verdict(visual)
        complete=vc["correct"]==len(gold) and all(bool(v) for v in flags.values()) and (doc=="a" or flags["fact_count"]==4)
        result={"case_id":doc,"status":"success" if complete else "partial","answers":ans,"assistance":"预先根据印刷原页标定区域，保留原词坐标。"}
        case=out/(doc+"-case.json");draft=out/(doc+"-draft.json");resultfile=out/(doc+"-result.json");quotes=out/(doc+"-quotes.json")
        put(case,{"case_id":doc,"question":spec[doc]["question"],"output_contract":{"type":"object","required":list(result),
             "properties":{k:{"type":"object" if k=="answers" else "string"} for k in result}}})
        put(draft,result);refs=list(gather(ans));put(quotes,refs)
        script=skill/"scripts/case_result.py"
        cli(script,"inspect","--case",case,portable=portable)
        cli(script,"start","--case",case,"--result",resultfile,portable=portable)
        cli(script,"publish","--case",case,"--document",index,"--draft",draft,"--quotes",quotes,"--result",resultfile,portable=portable)
        output[doc]={"auto":verdict(automatic),"guided":vc,"qualitative":flags,"published":read(resultfile)["status"],"quote_count":len(refs)}
    put(out/"report.json",output);print(json.dumps(output,ensure_ascii=False))

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("skill",type=Path);ap.add_argument("out",type=Path)
    ap.add_argument("--parse",action="store_true");ap.add_argument("--portable",action="store_true")
    a=ap.parse_args();a.out.mkdir(parents=True,exist_ok=True);check(a.skill.resolve(),a.out.resolve(),a.parse,a.portable)
