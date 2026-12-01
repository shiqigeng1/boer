"""Check physical page 7 of Devlin et al., NAACL 2019, and exercise case publication."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


PDF_SHA = "987545ffb087f1ece898142c403a516baeabeb70ce19089397fac6f7db12c3d4"
# Transcribed from printed Table 2, Table 3 and Table 4 on physical page 7.
FIELDS = [
    ("2","Human",["Test","EM"],"82.3"), ("2","Human",["Test","F1"],"91.2"),
    ("3","Human",["Test","EM"],"86.9"), ("3","Human",["Test","F1"],"89.5"),
    ("4","ESIM+GloVe",["Dev"],"51.9"), ("4","ESIM+GloVe",["Test"],"52.7"),
    ("4","OpenAI GPT",["Dev"],"-"), ("4","OpenAI GPT",["Test"],"78.0"),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf",required=True,type=Path)
    parser.add_argument("--skill",required=True,type=Path)
    parser.add_argument("--compare",type=Path)
    parser.add_argument("--work",required=True,type=Path)
    a=parser.parse_args()
    assert hashlib.sha256(a.pdf.read_bytes()).hexdigest()==PDF_SHA
    a.work.mkdir(parents=True,exist_ok=True)
    sys.path.insert(0,str((a.skill/"scripts").resolve()))
    from find_evidence import lookup_cells, search_form
    def cli(*args,ok=True):
        run = subprocess.run([sys.executable,"-B","-X","utf8",*map(str,args)],capture_output=True,text=True,
                             encoding="utf8",timeout=120)
        assert (run.returncode==0)==ok,(args,run.stdout,run.stderr)
        return run.stderr.strip()
    def put(p,val):
        p.write_text(json.dumps(val,ensure_ascii=False,indent=2),encoding="utf8")
    def check(skill,tag):
        out=a.work/tag
        cli(skill/"scripts/parse_pdf.py",a.pdf,"--out",out,"--id","bert","--pages","7","--preview","all","--ocr","off")
        tables=json.loads((out/"tables/index.json").read_text(encoding="utf8"))["tables"]
        evidence=[]
        for n,row,path,wanted in FIELDS:
            observed=list(lookup_cells(tables,search_form(row),list(map(search_form,path)),n))
            matches = [x for x in observed if x["cell"]["text"]==wanted and
                       all(s["physical_page"]==7 and len(s["bbox"])==4 for s in x["cell"]["sources"])]
            evidence.append({"number":n,"row":row,"column_path":path,"correct":len(matches)==len(observed)==1,
                             "source":matches[0]["cell"]["sources"] if matches else []})
        return evidence
    report = {"paper":"https://aclanthology.org/N19-1423/","pdf_sha256":PDF_SHA,"physical_page":7}
    if a.compare:
        report["previous"] = check(a.compare,"previous")
    report["candidate"] = check(a.skill,"candidate")
    assert all(x["correct"] for x in report["candidate"])
    case=a.work/"local-case.json"; draft=a.work/"draft.json"; claims=a.work/"claims.json"; result=a.work/"result.json"
    put(case,{"case_id":"public-table-check","output_contract":{"type":"object","required":["case_id","score"],
              "properties":{"case_id":{"type":"string"},"score":{"type":"number"}},"additionalProperties":False}})
    answer={"case_id":"public-table-check","score":91.2}
    proof={"field":"/score","table":"2","row":"Human","columns":["Test","F1"],"physical_page":7}
    callback=[a.skill/"scripts/case_result.py","publish","--case",case,"--draft",draft,"--result",result,
              "--claims",claims,"--document",a.work/"candidate/document.json"]
    put(draft,answer);put(claims,[proof]);cli(*callback)
    assert json.loads(result.read_text(encoding="utf8"))==answer
    failures = {}
    for label,obj,claim in [("wrong value",{**answer,"score":82.3},proof),
                            ("wrong physical page",answer,{**proof,"physical_page":8}),
                            ("ambiguous inner column",answer,{**proof,"columns":["F1"]}),
                            ("wrong table",answer,{**proof,"table":"3"})]:
        put(draft,obj);put(claims,[claim]);failures[label]=cli(*callback,ok=False)
        assert json.loads(result.read_text(encoding="utf8"))==answer
    put(draft,answer);put(claims,[proof])
    report["rejected"]=failures
    put(a.work/"report.json",report)
    print({k:sum(x["correct"] for x in report[k]) for k in ("previous","candidate") if k in report},failures)


if __name__=="__main__":
    main()
