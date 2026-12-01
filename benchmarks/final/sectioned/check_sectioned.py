"""Check parent columns, printed row groups, empty positions and footnote markers."""
import argparse
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET


def main():
    p=argparse.ArgumentParser()
    for name in ("pdf","skill","out"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--portable",action="store_true")
    args=p.parse_args()
    assert hashlib.sha256(args.pdf.read_bytes()).hexdigest()=="76a3872d244793563a5b000b818cbaf0ca8972ab1145d32be474c05b2a8f3070"
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    sc=args.skill.resolve()/"scripts"
    sys.path.insert(0,str(sc))
    from ruled_grid import segments
    def cli(script,*args_,ok=True):
        proc=subprocess.run([sys.executable,"-B","-X","utf8",*(["-S"] if args.portable else []),
                             str(sc/script),*map(str,args_)],cwd=out,capture_output=True,text=True,encoding="utf8",timeout=90)
        assert (proc.returncode==0)==ok,(args_,proc.stderr)
        return proc.stdout if ok else proc.stderr.strip()
    def put(name,obj):
        (out/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    def read(name):
        return json.loads((out/name).read_text(encoding="utf8"))
    cli("parse_pdf.py",args.pdf.resolve(),"--id","paper","--pages","9","--ocr","off","--preview","all","--out","paper")
    index="paper/document.json"
    ordered=read("paper/tables/index.json")["tables"]
    six,= [t for t in ordered if t["label"]=="6"]
    assert [t["label"] for t in ordered]==["6","7"]
    assert six["nrows"]==10 and six["ncols"]==5 and six["header_rows"]==2
    assert six["parts"][0]["method"]=="sectioned_metric_matrix"
    def lookup(row,parent,leaf,group=None):
        flags=["--table","6","--row",row,"--column",parent,"--column",leaf]
        if group is not None:flags.extend(["--row-group",group])
        return [json.loads(s) for s in cli("find_evidence.py",index,*flags).splitlines()]
    assert len(lookup("RoBERTa","SQuAD 1.1","EM"))==2
    assert not lookup("RoBERTa","SQuAD 1.1","EM","Single models on")
    assert not lookup("RoBERTa","SQuAD 1.1","EM","Missing group")
    answers={};checks=[];sources=[];values={}
    parents=["SQuAD 1.1","SQuAD 2.0"]; leaves=["EM","F1"]
    for split,expected in [("dev",["88.9","94.6","86.5","89.4"]),("test",[None,None,"86.8","89.8"])]:
        group="Single models on "+split
        observed=[]
        for j,parent in enumerate(parents):
            for k,leaf in enumerate(leaves):
                i=2*j+k
                hit,=lookup("RoBERTa",parent,leaf,group)
                c=hit["cell"]
                assert c["text"]==expected[i] and hit["row_group"]["text"].startswith(group)
                assert all(ref["physical_page"]==9 and len(ref["bbox"])==4 for info in
                           [hit["row_label"],*hit["column_labels"],hit["row_group"]] for ref in info["sources"])
                assert [s["text"] for s in hit["column_labels"]]==[parent,leaf]
                if c["text"] is None:
                    assert c["status"]=="no_observed_text" and c["region"]["physical_page"]==9 and not c["sources"]
                    # Physical slot excludes the row label. Check against all positioned words.
                    a,b,x,y=c["region"]["bbox"]
                    assert x>a and y>b
                    page=read("paper/pages/p0009.json")
                    assert not [w for block in page["blocks"] for line in block.get("lines",block.get("source_lines",[]))
                                for w in line["words"] if a<(w["bbox"][0]+w["bbox"][2])/2<x and b<(w["bbox"][1]+w["bbox"][3])/2<y]
                else:
                    assert c["status"]=="observed" and c["sources"]
                spec={"table":"6","row":"RoBERTa","document_id":"paper","row_group":group,
                      "columns":[parent,leaf],"physical_page":9}
                values[(split,parent,leaf)]=spec
                checks.append({**spec,"field":f"/{split}/{i}","operation":"empty_cell" if c["text"] is None else "printed"})
                sources.append(hit)
                observed.append(c["text"])
        answers[split]=observed
    answers["test_minus_dev"]=[str(Decimal(answers["test"][i])-Decimal(answers["dev"][i])) for i in [2,3]]
    assert answers["test_minus_dev"]==["0.3","0.4"]
    for i,leaf in enumerate(leaves):
        checks.append({"field":f"/test_minus_dev/{i}","operation":"difference","left":values["test",parents[1],leaf],
                       "right":values["dev",parents[1],leaf]})
    marks=[c["text"] for row in six["rows"] for c in row if c["text"] and "†" in c["text"]]
    assert marks==["86.3†","89.1†","87.0†","89.9†"]
    assert [c["status"] for c in six["rows"][-1][1:3]]==["label_overhang_review","label_overhang_review"]
    report={"table_6_printed_result":answers,"qualified_fields":8,"marker_bearing_cells":marks,"ambiguous_unqualified":2,
            "ambiguous_group_prefix":0,"no_word_at_both_blank_slots":True,"note":"Public disclosed paper. No official cases."}
    put("case.json",{"case_id":"row-groups","question":"Compare printed scores between row groups.","output_contract":{"required_fields":["dev","test","test_minus_dev","evidence"]}})
    draft={"case_id":"row-groups","status":"success","evidence":sources,**answers}
    put("draft.json",draft);put("claims.json",checks)
    cli("case_result.py","start","--case","case.json","--result","result.json")
    flags=["publish","--case","case.json","--draft","draft.json","--document",index,"--claims","claims.json","--result","result.json"]
    cli("case_result.py",*flags)
    saved=(out/"result.json").read_bytes()
    guards={}
    for tag in ("zero_in_blank","overlap_in_blank_region","wrong_group","marker_dropped","no_group","ambiguous_prefix"):
        broken=deepcopy(draft); claims=deepcopy(checks)
        if tag=="zero_in_blank":broken["test"][0]=0
        if tag=="overlap_in_blank_region":claims[4]["row"]="XLNet + SG-Net Verifier"
        if tag=="wrong_group":claims[4]["row_group"]="Single models on dev"
        if tag=="no_group":del claims[4]["row_group"]
        if tag=="ambiguous_prefix":claims[4]["row_group"]="Single models"
        if tag=="marker_dropped":
            claims[6]["row"]="XLNet LARGE"
            broken["test"][2]="86.3"
        put("draft.json",broken);put("claims.json",claims)
        guards[tag]=cli("case_result.py",*flags,ok=False)
        assert (out/"result.json").read_bytes()==saved
    put("draft.json",draft);put("claims.json",checks)
    path="M 10 12 L 90 12 L 90 13 L 10 13 Z M 10 12"
    bar_results={}
    for name,color,d,visible in [("black","#000",path,True),("white","#fff",path,False),
                                 ("line with opacity zero","black;opacity:0",path,False),
                                 ("thick box","black",path.replace("13","43"),False),
                                 ("triangle","black","M 10 12 L 90 12 L 10 13 Z",False)]:
        node=ET.fromstring(f'<svg><g transform="matrix(1,0,0,1,2,3)"><path style="stroke:none;fill:{color};" d="{d}"/></g></svg>')
        sink=[]
        old=segments(node,sink)
        assert not any(old) and bool(sink)==visible
        if visible: assert sink==[(15.5,12.,92.)]
        bar_results[name]=len(sink)
    report["bad_publications_rejected"]=guards
    report["svg_ink_controls"]=bar_results
    put("report.json",report)
    print(json.dumps(report,ensure_ascii=False))


if __name__=="__main__":
    main()
