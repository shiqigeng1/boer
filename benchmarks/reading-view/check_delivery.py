"""Replay a two-source public-paper reading task and test incorrect source references."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def main():
    ap=argparse.ArgumentParser()
    for name in ("skill","bert","wilson","out"):
        ap.add_argument("--"+name,type=Path,required=True)
    ap.add_argument("--baseline",type=Path)
    a=ap.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    scripts=a.skill/"scripts"
    def cli(script,*args,ok=True):
        proc=subprocess.run([sys.executable,"-B","-X","utf8",str(script),*map(str,args)],capture_output=True,
                            text=True,encoding="utf8",timeout=100)
        assert (proc.returncode==0)==ok,(proc.returncode,proc.stderr)
        return proc.stdout if ok else proc.stderr.strip()
    def put(path,o):
        path.write_text(json.dumps(o,ensure_ascii=False,indent=2),encoding="utf8")
    def read(p):
        return json.loads(p.read_text(encoding="utf8"))
    for pdf,digest,name,pages in [
            (a.bert,"987545ffb087f1ece898142c403a516baeabeb70ce19089397fac6f7db12c3d4","bert","8,9"),
            (a.wilson,"8e85cf1b7bc9738f152e16709105b8951cecbe8621b55933d17ecdf63f75ea47","wilson","2")]:
        assert hashlib.sha256(pdf.read_bytes()).hexdigest()==digest
        cli(scripts/"parse_pdf.py",pdf,"--id",name,"--pages",pages,"--out",a.out/name,"--ocr","off","--preview","all")
    b,w=[a.out/n/"document.json" for n in ("bert","wilson")]
    phrase="Peters et al. (2018b) presented mixed results"
    def look(*terms):
        data=cli(scripts/"find_evidence.py",b,*terms,"--also",w,"--passages","--limit","1")
        return [json.loads(s) for s in data.splitlines() if s.strip()]
    h1,=look(phrase,"to four layers")
    h2=next(h for h in look("A program should not require","handful of facts") if h["document_id"]=="wilson")
    assert h1["document_id"]=="bert" and [p["physical_page"] for p in h1["parts"]]==[8,9]
    assert h2["parts"][0]["physical_page"]==2
    # Test prompt is local. The Chinese paraphrases are produced by the reviewer.
    schema={"type":"object","additionalProperties":False,"required":["case_id","status","answer","references"],
            "properties":{"case_id":{"type":"string"},"status":{"enum":["partial","success"]},
                          "answer":{"type":"array","minItems":2,"items":{"type":"string"}},
                          "references":{"type":"array","minItems":2,"items":{"type":"object"}}}}
    task="分别用中文回答：BERT 对 Peters 等人将预训练 bi-LM 由两层增至四层的下游结果如何描述？Wilson 等人对读者同时记忆的信息量有什么要求？分别引用原文。"
    case=a.out/"case.json";draft=a.out/"draft.json";refs=a.out/"quotes.jsonl";result=a.out/"result.json"
    put(case,{"case_id":"two-paper-reading","task":task,"output_contract":schema})
    casecli=scripts/"case_result.py"
    assert json.loads(cli(casecli,"inspect","--case",case))["case_fields"]["task"]==task
    cli(casecli,"start","--case",case,"--result",result)
    answer={"case_id":"two-paper-reading","status":"success","references":[h1,h2],"answer":[
        "Peters 等人报告，预训练双向语言模型由两层增至四层对下游任务的影响好坏不一。",
        "程序应使读者一次只需记住少量事实。"]}
    def store_quotes(items):
        refs.write_text("\n".join(json.dumps(h,ensure_ascii=False) for h in items)+"\n",encoding="utf8")
    put(draft,answer);store_quotes([h1,h2])
    flags=["publish","--case",case,"--draft",draft,"--document",b,"--document",w,"--quotes",refs,"--result",result]
    cli(casecli,*flags)
    assert read(result)==answer
    errors={}
    for mode in ("wrong page","wrong line","wrong box","wrong document","reversed parts","wrong quote"):
        broken=deepcopy(h1)
        ref=broken["parts"][0]
        if mode=="wrong page":ref["physical_page"]=9
        if mode=="wrong line":ref["line_first"]=0
        if mode=="wrong box":ref["bbox"][0]+=25
        if mode=="wrong document":broken["document_id"]="wilson"
        if mode=="reversed parts":broken["parts"].reverse()
        if mode=="wrong quote":ref["quote"]+=" always"
        store_quotes([broken,h2])
        errors[mode]=cli(casecli,*flags,ok=False)
        assert read(result)==answer
    store_quotes([h1,h2])
    broken_answer=deepcopy(answer)
    broken_answer["references"][0]["parts"][0]["physical_page"]=9
    put(draft,broken_answer)
    errors["wrong field in final document despite correct sidecar"]=cli(casecli,*flags,ok=False)
    assert read(result)==answer
    put(draft,answer)
    stats={"cross_page_source_parts":2,"independent_documents":2,"publish_status":read(result)["status"],
           "boundaries_checked":errors,"notes":"Local workflow check. The tool audits literal sources, not the scientific accuracy of translations."}
    if a.baseline:
        old=cli(a.baseline/"scripts/find_evidence.py",b,phrase,"to four layers")
        stats["prior_exact_match_count"]=len(old.splitlines())
        stats["prior_inspect_included_prompt"]=task in cli(a.baseline/"scripts/case_result.py","inspect","--case",case)
    put(a.out/"checks.json",stats)
    print(json.dumps(stats,ensure_ascii=False))


if __name__=="__main__":
    main()
