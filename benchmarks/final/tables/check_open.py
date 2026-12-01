"""Recheck the disclosed Guo page and controlled geometry changes to its text layer."""
from copy import deepcopy
from pathlib import Path
import argparse
import hashlib
import json
import re
import subprocess
import sys


HERE = Path(__file__).resolve().parent
HOLDOUT = HERE.parent/"holdout"


def read(p):
    return json.loads(p.read_text(encoding="utf8"))


def hits(skill, config, folder, row, column, where=None):
    cmd = [sys.executable,"-B","-X","utf8",*(["-S"] if config=="portable" else []),
           str(skill/"scripts/find_evidence.py"),
           str(folder/"document.json"),"--table","1","--row",row,"--column",column,"--limit","100"]
    if where:
        cmd.extend(["--where",where])
    out = subprocess.run(cmd,capture_output=True,encoding="utf8",check=True)
    return [json.loads(s) for s in out.stdout.splitlines()]


def adjust(p, text, low, high, shift=None):
    count=0
    p=deepcopy(p)
    for b in p["blocks"]:
        for line in b.get("lines") or b.get("source_lines",[]):
            for w in list(line["words"]):
                if w["text"] == text and low < w["bbox"][1] < high:
                    count+=1
                    if shift is None:
                        line["words"].remove(w)
                    else:
                        w["bbox"][0]+=shift
                        w["bbox"][2]+=shift
    assert count, (text,low,high)
    return p


def part(p):
    from open_tables import recover
    from table_series import captions
    cap, = captions(p)
    return recover(p,cap,[cap])


def text_matrix(pdf):
    out = subprocess.run(["pdftotext","-layout","-f","6","-l","6",str(pdf),"-"],
                         check=True,capture_output=True,encoding="utf8")
    stop=out.stdout.index("Table 1.")
    return [re.split(r"\s{2,}",line.strip()) for line in out.stdout[:stop].splitlines() if line.strip()]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill",type=Path,help="Skill directory containing scripts/parse_pdf.py")
    parser.add_argument("--inputs",type=Path,default=HOLDOUT,help="Directory containing the two downloaded PDFs a.pdf and b.pdf")
    parser.add_argument("--out",type=Path,default=Path("open-replay"),help="Output directory for fresh parses and open-report.json")
    args=parser.parse_args()
    skill=args.skill.resolve()
    inputs=args.inputs.resolve()
    dest=args.out.resolve()
    hashes=read(HOLDOUT/"freeze.json")["sha256"]
    for name in ("a.pdf","b.pdf"):
        path=inputs/name
        if not path.is_file():
            parser.error(f"Missing {path}. Download the public PDFs with {HOLDOUT/'fetch.py'} first.")
        if hashlib.sha256(path.read_bytes()).hexdigest()!=hashes[name]:
            parser.error(f"PDF differs from the benchmark fingerprint: {path}")
    sys.path.insert(0,str(skill/"scripts"))
    from open_tables import recover
    from table_series import captions
    expected = text_matrix(inputs/"b.pdf")
    assert len(expected)==20 and all(len(row)==9 for row in expected)
    report={}
    for config in ("rich","portable"):
        for paper, page_num, doc_id in (("b",6,"guo"),("a",9,"roberta")):
            subprocess.run([sys.executable,"-B","-X","utf8",*(["-S"] if config=="portable" else []),
                            str(skill/"scripts/parse_pdf.py"),str(inputs/(paper+".pdf")),"--id",doc_id,
                            "--pages",str(page_num),"--out",str(dest/config/doc_id),"--preview","all","--ocr","off"],
                           check=True)
        folder=dest/config/"guo"
        engine=read(folder/"document.json")["vector_engine"]
        assert engine==("pdfplumber" if config=="rich" else None), (
            f"{config} parsed with {engine!r}; use the Python environment documented in open-tables.md")
        table, = read(folder/"tables/index.json")["tables"]
        page=read(folder/"pages/p0006.json")
        rows = table["rows"]
        matrix=[[c["text"] for c in row] for row in rows]
        assert matrix==expected
        blocks={b["id"] for b in page["blocks"]}
        assert all(c["sources"] and all(s["block_id"] in blocks and s["physical_page"]==6 and
                   s["bbox"][2]>s["bbox"][0] for s in c["sources"]) for row in rows for c in row)
        literal=[]
        for row,col,key in [("CIFAR-10","Uncalibrated","ResNet 110"),
                            ("CIFAR-10","Temp. Scaling","ResNet 110"),
                            ("ImageNet","Matrix Scaling","ResNet 152")]:
            hit,=hits(skill,config,folder,row,col,"Model="+key)
            assert hit["conditions"][0]["cell"]["sources"]
            literal.append(hit["cell"]["text"])
        assert literal == ["4.6%","0.83%","-"]
        ambiguous=hits(skill,config,folder,"CIFAR-10","Temp. Scaling")
        assert len(ambiguous)==5
        assert not hits(skill,config,folder,"CIFAR-10","Temp. Scaling","Model=ResNet")
        missing=part(adjust(page,"0.83%",101,106))
        slot=next(c for c in missing["cells"] if (c["row"],c["col"])==(4,7))
        assert slot["text"] is None and not slot["sources"] and slot["status"]=="no_observed_text"
        assert next(c for c in missing["cells"] if (c["row"],c["col"])==(4,8))["text"]=="0.88%"
        assert part(adjust(page,"0.83%",101,106,shift=15)) is None
        fake=deepcopy(captions(page)[0])
        fake["bbox"]=[55,38,542,49]
        fake["caption_bottom"]=49
        pg2={**page,"horizontal_rules_y_x0_x1":[]}
        assert recover(pg2,fake,[fake])["nrows"]==20
        other=read(dest/config/"roberta/pages/p0009.json")
        caps=captions(other)
        assert {c["label"] for c in caps}=={"6","7"} and all(recover(other,c,caps) is None for c in caps)
        report[config]={"vector_engine":engine,"matrix_shape":[20,9],"agreement_with_layout_transcript":180,
                        "cells_with_page_block_bbox_sources":180,"qualified_cli_values":literal,
                        "unqualified_CIFAR_10_matches":len(ambiguous),
                        "imprecise_model_matches":0,"removed_field_status":slot["status"],
                        "shifted_outlier":"declined","caption_above_no_rules":"20 rows",
                        "unrelated_caption_or_prose_candidates_declined":len(caps)}
    (dest/"open-report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    print(json.dumps(report,ensure_ascii=False))


if __name__=="__main__":
    main()
