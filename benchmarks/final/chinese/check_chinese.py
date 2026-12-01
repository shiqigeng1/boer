"""Check a public Chinese document-intelligence paper against its printed pages 2–4."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


FIELDS={2:["Transformer架构[1]","Few-shot Learning"],3:["ResNet[2]"],
        4:["LayoutLM[15]","Bounding Box","2-D Position Embedding"]}
SECTIONS=["1 主流文档智能模型框架、任务及数据集","1.1 基于卷积神经网络的文档版面分析模型",
          "1.2 基于图神经网络的文档信息抽取模型","1.3 基于Transformer结构的通用文档理解预训练模型"]
SHA="2124fb0df8481e311dc530a52c33335377092f0d9b0f9ad0a65eaea3ebc87047"


def inspect(out):
    look=lambda p:json.loads(p.read_text("utf8"))
    sections=look(out/"structure.json")["sections"]
    titles=[s["title"].replace("\n","") for s in sections]
    primary=next((s["id"] for s in sections if s["title"]==SECTIONS[0]),None)
    found=0
    contexts=[]
    word_count=0
    for n,terms in FIELDS.items():
        page=look(out/f"pages/p{n:04d}.json")
        word_count+=page["word_audit"]["input_words"]
        assert not page["word_audit"]["missing"] and not page["word_audit"]["additional"]
        for term in terms:
            cells=[{"block":b["id"],"bbox":ln["bbox"]} for b in page["blocks"] for ln in b.get("lines",[]) if term in ln["text"]]
            found+=bool(cells)
            contexts.append({"query":term,"physical_page":n,"hits":cells})
    return {"printed_terms_in_source_line":found,"expected_terms":6,"fields":contexts,
            "headings_with_expected_text":sum(t in titles for t in SECTIONS),"expected_headings":4,
            "unexpected_headings":[t for t in titles if t not in SECTIONS],
            "subsections_with_correct_parent":sum(s["parent"]==primary and s["title"].replace("\n","") in SECTIONS[1:] for s in sections),
            "source_words":word_count}


def main():
    p=argparse.ArgumentParser()
    for k in ("skill","pdf","out"):
        p.add_argument("--"+k,required=True,type=Path)
    p.add_argument("--portable",action="store_true")
    a=p.parse_args()
    assert hashlib.sha256(a.pdf.read_bytes()).hexdigest()==SHA
    subprocess.run([sys.executable,"-B","-X","utf8",*(["-S"] if a.portable else []),str(a.skill/"scripts/parse_pdf.py"),str(a.pdf),
                    "--pages","2,3,4","--id","zh","--out",str(a.out),"--ocr","off","--preview","all"],check=True,timeout=150)
    report=inspect(a.out)
    (a.out/"chinese-check.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n","utf8")
    print(json.dumps({k:v for k,v in report.items() if k!="fields"},ensure_ascii=False))


if __name__=="__main__":
    main()
