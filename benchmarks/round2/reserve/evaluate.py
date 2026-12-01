"""Evaluate pre-registered table-specific queries and a held-out two-column seam."""
import argparse
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

ROOT=Path(__file__).resolve().parent
def load(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))
def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKC",s).casefold() if c.isalnum())
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def cli(script,*args):
    return subprocess.run([sys.executable,"-B","-X","utf8",str(script),*map(str,args)],check=True,capture_output=True,
                          text=True,encoding="utf-8",timeout=180).stdout.strip()

def run(skill,out,portable=False):
    for file,digest in load(ROOT/"freeze.json")["sha256"].items():
        if not file.endswith(".png"):
            assert sha(ROOT/file)==digest,file
    gold=load(ROOT/"gold.json")
    out.mkdir(parents=True,exist_ok=True)
    pages={}
    for section in ("numerical_paper","reading_paper"):
        p=gold[section]
        args=[str(skill/"scripts/parse_pdf.py"),str(ROOT/(p["id"]+".pdf")),"--pages",str(p["page"]),"--id",p["id"],
              "--ocr","off","--preview","all","--out",str(out/p["id"])]
        subprocess.run([sys.executable,"-B","-X","utf8",*(["-S"] if portable else []),*args],check=True,capture_output=True,timeout=180)
        index=load(out/p["id"]/"document.json")
        pages[p["id"]]=load(out/p["id"]/index["pages"][0]["path"])
        assert (out/p["id"]/index["pages"][0]["preview"]).is_file()
    index=out/"residual/document.json"
    tables=load(out/"residual"/load(index)["tables"]["json"])["tables"]
    results=[]
    source_page={b["id"]:b for b in pages["residual"]["blocks"]}
    for label,row,col,expected in gold["table_queries"]:
        matching=[t for t in tables if re.fullmatch(r"(?:table\s*)?"+label,str(t.get("label","")).strip(),re.I)]
        hits=[]
        for tab in matching:
            lines=cli(skill/"scripts/find_evidence.py",index,"--table",tab["id"],"--row",row,"--column",col)
            hits.extend(json.loads(line) for line in lines.splitlines() if line)
        refs=[r for hit in hits for c in [hit["row_label"],*hit["column_labels"],hit["cell"]] for r in c["sources"]]
        valid_refs=bool(refs) and len(refs)>=3 and all(r["block_id"] in source_page and len(r["bbox"])==4 and r["physical_page"]==6 for r in refs)
        ok=len(hits)==1 and valid_refs
        if ok:
            v=hits[0]["cell"]["text"]
            ok=v==expected or (expected=="-" and v in ("–","—"))
        results.append({"table":label,"row":row,"column":col,"expected":expected,
                        "matched_table_ids":[t["id"] for t in matching],
                        "returned":[hit["cell"]["text"] for hit in hits],"correct_with_sources":ok,
                        "evidence":refs})
    heads=[b for b in pages["article"]["blocks"] if b["kind"]=="heading" and len(b["bbox"])==4]
    titles={s:[b["id"] for b in heads if norm(s)==norm(b["text"])] for s in gold["titles"]}
    md=(out/"article/document.md").read_text(encoding="utf-8")
    stream=norm(html.unescape(re.sub(r"<!--.*?-->|<[^>]+>","",md,flags=re.S)))
    l,r=norm(gold["seam_left"]),norm(gold["seam_right"])
    result={"gold_sha256":sha(ROOT/"gold.json"),"source_sha256":{p.name:sha(p) for p in sorted((skill/"scripts").glob("*.py"))},
            "tables":results,"total_table_correct":sum(x["correct_with_sources"] for x in results),
            "sections":titles,"total_heading_correct":sum(bool(v) for v in titles.values()),
            "other_predicted_headings":[b["text"] for b in heads if norm(b["text"]) not in {norm(s) for s in titles}],
            "seam_fragments_present":l in stream and r in stream,"seam_contiguous":l+r in stream}
    (out/"report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    cli(ROOT/"publish.py",skill,out)
    print({k:result[k] for k in ("total_table_correct","total_heading_correct","seam_contiguous")})

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("skill",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--portable",action="store_true",help="use python -S for PDF parsing")
    args=p.parse_args()
    run(args.skill.resolve(),args.out.resolve(),args.portable)
