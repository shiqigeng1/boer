"""Exercise one-command case discovery, targeted pages, retained answers and failed searches."""
import argparse
import json
from pathlib import Path
import subprocess
import sys


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--skill",type=Path,required=True)
    ap.add_argument("--out",type=Path,required=True)
    a=ap.parse_args()
    inp=a.out/"materials"; inp.mkdir(exist_ok=True,parents=True)
    case=inp/"case.json"
    def save(p,x): p.write_text(json.dumps(x,ensure_ascii=False),encoding="utf8")
    def load(p): return json.loads(p.read_text(encoding="utf8"))
    def run(cmd,expected=0):
        p=subprocess.run([sys.executable,"-B",*map(str,cmd)],capture_output=True)
        assert p.returncode==expected,(p.returncode,p.stderr.decode("utf8","replace"))
        return p.stdout.decode("utf8")
    run([a.skill/"examples/make_sample.py",inp/"two columns.pdf"])
    save(case,{"case_id":"entry-example","question":"What is printed in the right-hand column on the second page?",
               "output_contract":{"required_fields":["answer"]}})
    cli=[a.skill/"scripts/run_case.py","--case",case,"--work",a.out/"work","--out",a.out/"output"]
    run([*cli,"--inventory-only","--term","R2.1"])
    plan=a.out/"work/case-run.json"; res=a.out/"output/result.json"
    first=load(plan); doc,=first["documents"]
    assert doc["pages_with_terms"]==[2] and load(res)["case_id"]==first["case_id"]
    run([*cli,"--term","R2.1","--near","0","--ocr","off","--preview","all"])
    doc,=load(plan)["documents"]; idx=Path(doc["index"])
    assert doc["completed_pages"]==[2] and (idx.parent/"previews/p0002.png").is_file()
    hits=run([a.skill/"scripts/find_evidence.py",idx,"Right passage R2.1","--limit","1"])
    hit=json.loads(hits); assert hit["physical_page"]==2
    draft=a.out/"answer.json"; save(draft,{"case_id":"entry-example","answer":hit["quote"],"status":"success"})
    run([a.skill/"scripts/case_result.py","publish","--case",case,"--draft",draft,"--document",idx,"--result",res])
    before=res.read_bytes()
    run([*cli,"--term","UNOBSERVED-PHRASE"],2)
    assert before==res.read_bytes() and "No native-text match" in load(plan)["documents"][0]["issue"]
    # A replaced PDF at the same mount path must receive its own evidence links.
    with (inp/"two columns.pdf").open("ab") as pdf:
        pdf.write(b"\n% revised attachment\n")
    run([*cli,"--term","R2.1","--near","0","--ocr","off","--preview","all"])
    revised,=load(plan)["documents"]
    assert revised["index"]!=str(idx) and revised["source_sha256"]==load(Path(revised["index"]))["sha256"]
    assert load(idx)["sha256"]!=revised["source_sha256"]
    print(json.dumps({"discovery":True,"correct_page":[2],"real_preview":True,"verified_answer":hit["quote"],
                      "empty_match_retains_existing_answer":True,"replaced_attachment_uses_new_index":True}))


if __name__=="__main__":
    main()
