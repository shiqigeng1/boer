"""Score frozen, previously unseen pages and run a minimal contract-driven extraction."""
import argparse
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

ROOT = Path(__file__).resolve().parent
def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))
def put(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
def norm(s):
    return "".join(ch for ch in unicodedata.normalize("NFKC", s).casefold() if ch.isalnum())
def cmd(script, *args):
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(script), *map(str, args)],
                             check=True, capture_output=True, text=True, encoding="utf-8", timeout=180)
    return result.stdout.strip()
def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evaluate(skill, run, parse):
    gold = read(ROOT/"gold.json")
    for name, digest in read(ROOT/"freeze.json")["sha256"].items():
        if not name.endswith(".png"):
            assert checksum(ROOT/name) == digest, name
    run.mkdir(exist_ok=True, parents=True)
    scripts = skill/"scripts"
    pages = {}
    views = {}
    for paper, info in gold["inputs"].items():
        if parse:
            cmd(scripts/"parse_pdf.py", ROOT/f"{paper}.pdf", "--pages", info["page"], "--id", paper,
                "--ocr", "off", "--preview", "all", "--out", run/paper)
        index = read(run/paper/"document.json")
        pages[paper] = read(run/paper/index["pages"][0]["path"])
        assert pages[paper]["physical_page"] == info["page"] and (run/paper/index["pages"][0]["preview"]).is_file()
        md = (run/paper/"document.md").read_text(encoding="utf-8")
        views[paper] = norm(html.unescape(re.sub(r"<!--.*?-->|<[^>]+>", "", md, flags=re.S)))
    result = {"hashes":{p.name:checksum(p) for p in scripts.glob("*.py")}, "sections":[], "extra_sections":[],
              "seams":[], "table":[], "footnote":{}, "equation":{}}
    for key, page in pages.items():
        wanted = {norm(title) for paper,title in gold["headings"] if paper==key}
        headings = [b for b in page["blocks"] if b["kind"]=="heading" and len(b["bbox"])==4]
        for w in wanted:
            result["sections"].append({"paper":key,"title":w,"matched":[b["id"] for b in headings if norm(b["text"])==w]})
        result["extra_sections"].extend({"paper":key,"id":b["id"],"text":b["text"]} for b in headings if norm(b["text"]) not in wanted)
    for paper,left,right in gold["seams"]:
        md = views[paper]
        result["seams"].append({"paper":paper, "left":left,"right":right,"parts_present":all(norm(s) in md for s in [left,right]),
                                  "in_order_and_contiguous":norm(left+right) in md})
    f = gold["footnote"]
    notes = [b for b in pages[f["paper"]]["blocks"] if b["kind"]=="footnote" and norm(f["prefix"]) in norm(b["text"])]
    result["footnote"] = {"typed_source_block":[b["id"] for b in notes], "marked":any(b["text"].startswith(f["mark"]) for b in notes)}
    eqs = [b for b in pages["compiler"]["blocks"] if b["kind"]=="equation" and b["text"].strip().endswith("(1)")]
    for b in eqs:
        markup = " ".join(l.get("math_markup_candidate","") for l in b["lines"])
        review = b.get("equation_review",{})
        if review.get("fractions"):
            pieces = [review.get("prefix",{}).get("html_candidate","")]
            for frac in review["fractions"]:
                pieces.extend(frac.get(k,{}).get("html_candidate","") for k in ("numerator","denominator"))
            markup = " | ".join(pieces)
        serialized = json.dumps(b,ensure_ascii=False)
        result["equation"] = {"block":b["id"], "number_present":True, "observed_markup":markup,
                              "expected_literal_superscripts":4,
                              "literal_superscript_matches":len(re.findall(r"<sup>\s*\(i\)\s*</sup>",
                                  re.sub(r"</sup>\s*<sup>", "", markup))),
                              "explicit_fraction":any(s in serialized for s in (r"\\frac","<mfrac","\"numerator\"")),
                              "explicit_uncertainty":any(s in serialized.casefold() for s in (
                                  "unresolved","ambiguous","unknown","needs_visual_review","requires_visual_review"))}
    indexpath = run/"positive/document.json"
    blocks = {b["id"]:b for b in pages["positive"]["blocks"]}
    # A realistic case specifies the row and column labels but supplies no answer values.
    rows = [{"row":r,"column":c} for r,c,_ in gold["table"]]
    case = {"case_id":"local-structured-table-audit","physical_page":5,"table":"Table 4","queries":rows,
            "output_contract":{"type":"object","properties":{"case_id":{"type":"string"},
            "status":{"enum":["partial","success"]},"items":{"type":"array"}},"required":["case_id","status","items"]}}
    put(run/"case.json",case)
    casecli = scripts/"case_result.py"
    put(run/"inspect.json",json.loads(cmd(casecli,"inspect","--case",run/"case.json")))
    cmd(casecli,"start","--case",run/"case.json","--result",run/"result.json")
    draft = {"case_id":case["case_id"],"status":"success","items":[]}
    for query in case["queries"]:
        output = cmd(scripts/"find_evidence.py",indexpath,"--row",query["row"],"--column",query["column"])
        hits = [json.loads(line) for line in output.splitlines() if line]
        items = [{"value":h["cell"]["text"],"refs":[ref for cell in [h["row_label"], *h["column_labels"], h["cell"]]
                                                     for ref in cell["sources"]]} for h in hits]
        if len(items)!=1:
            draft["status"]="partial"
        draft["items"].append({**query,"matches":items,"uncertainty":"" if len(items)==1 else "Verify row and column visually on physical page 5."})
    put(run/"draft.json",draft)
    cmd(casecli,"publish","--case",run/"case.json","--document",indexpath,"--draft",run/"draft.json","--result",run/"result.json")
    published=read(run/"result.json")
    for actual,(_,_,expected) in zip(published["items"],gold["table"]):
        ms=actual["matches"]
        ok=len(ms)==1 and ms[0]["value"]==expected and len(ms[0]["refs"])>=3
        if ok:
            ok=all(ref["block_id"] in blocks and ref["physical_page"]==5 and len(ref["bbox"])==4 for ref in ms[0]["refs"])
        result["table"].append({"row":actual["row"],"expected":expected,"query_matches":ms,
                                "correct_and_grounded":ok,"number_in_page":any(expected in b.get("text","") for b in blocks.values())})
    result["contract_status"]=published["status"]
    put(run/"comparison.json",result)
    summary = {"sections_correct":sum(bool(s["matched"]) for s in result["sections"]), "sections_extra":len(result["extra_sections"]),
               "seams_ok":sum(s["in_order_and_contiguous"] for s in result["seams"]),
               "table":sum(s["correct_and_grounded"] for s in result["table"]),
               "footnote":result["footnote"]["marked"],"equation":result["equation"],"contract":published["status"]}
    print(json.dumps(summary,ensure_ascii=False))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("skill",type=Path)
    p.add_argument("run",type=Path)
    p.add_argument("--parse",action="store_true")
    args=p.parse_args()
    evaluate(args.skill.resolve(),args.run.resolve(),args.parse)
