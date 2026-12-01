"""Audit the published logistic equation by operand, retaining the source-coordinate checks."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys


def inspect(document, src):
    page = json.loads((document/"pages/p0002.json").read_text(encoding="utf8"))
    anchor, = [b for b in page["blocks"] if b["kind"] == "equation" and b["text"].endswith("(1)")]
    source = Path(src).read_text(encoding="utf8")
    formula = re.search(r"\\begin\{equation\}\s*(P\(Y.*?)\s*\\end\{equation\}",source,re.S).group(1)
    assert formula.count("^{(i)}")==4 and "\\frac" in formula
    review = anchor.get("equation_review", {})
    fractions = review.get("fractions", [])
    expected = ["P(Y=1|x<sup>(i)</sup>)=p<sup>(i)</sup>=", "e<sup>Wx<sup>(i)</sup>+b</sup>",
                "1+e<sup>Wx<sup>(i)</sup>+b</sup>"]
    if len(fractions) != 1:
        return {"block":anchor["id"],"physical_page":2,"observed_fraction_count":len(fractions)}
    f = fractions[0]
    parts = [review["prefix"],f["numerator"],f["denominator"]]
    observed = [p.get("html_candidate","") for p in parts]
    blocks = {b["id"]:b for b in page["blocks"]}
    def resolvable(w):
        return any(srcword["text"]==w["text"] and srcword["bbox"]==w["bbox"] for line in
                   blocks[w["block_id"]]["lines"] for srcword in line["words"])
    return {"block":anchor["id"],"physical_page":2,"observed_fraction_count":1,
            "prefix_numerator_denominator_match":[a==b for a,b in zip(observed,expected)],
            "nested_exponents_on_correct_operand":sum(t.count("<sup>(i)</sup>") for t in observed),
            "source_word_boxes_resolvable":all(resolvable(w) for p in parts for w in p["words"]),
            "bbox":review["bbox"],"source_blocks":review["block_ids"],"bar_y_x0_x1":f["rule_y_x0_x1"]}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--skill",type=Path, required=True)
    p.add_argument("--pdf",type=Path, required=True)
    p.add_argument("--rst",type=Path, required=True)
    p.add_argument("--out",type=Path, required=True)
    p.add_argument("--with-site",action="store_true")
    a=p.parse_args()
    assert sha256(a.pdf.read_bytes()).hexdigest()=="40d5b97cf0300b443a8748eb78c3455aadcd67520d3189c89dac8cefc6cbeec8"
    assert sha256(a.rst.read_bytes()).hexdigest()=="8117292844fcb8352a2cd8e216ceecf2e0853836a03e535212f21ddbfcd4dcb1"
    mode = [] if a.with_site else ["-S"]
    run=[sys.executable,"-B",*mode,"-X","utf8",str(a.skill/"scripts/parse_pdf.py"),str(a.pdf),"--id","compiler",
         "--pages","2","--out",str(a.out),"--preview","all","--ocr","off","--seconds","120"]
    subprocess.run(run,check=True)
    result=inspect(a.out,a.rst)
    (a.out/"fraction-check.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps(result,ensure_ascii=False))
    assert result["prefix_numerator_denominator_match"]==[True]*3 and result["source_word_boxes_resolvable"]
