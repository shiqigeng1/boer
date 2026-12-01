"""Compare bibliographic boundaries with open JATS and verify a printed diagram and abstract."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import unicodedata
import re
import xml.etree.ElementTree as ET


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def tokens(text):
    text=re.sub(r"(?<=\w)[\-‐]\s*\n\s*(?=\w)","",text)
    text="".join(c for c in unicodedata.normalize("NFKD",text).casefold() if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+",text)


def windows(words):
    return {tuple(words[n:n+3]) for n in range(len(words)-2)}


def main():
    p=argparse.ArgumentParser()
    for name in ("skill","bert","wilson","jats","out"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    def call(script,*args):
        job=subprocess.run([sys.executable,"-B",str(a.skill/"scripts"/script),*map(str,args)],capture_output=True)
        if job.returncode:
            raise RuntimeError(job.stderr.decode("utf8","replace")[-700:])
    for name,pdf,pages in [("bert",a.bert,"1,3"),("wilson",a.wilson,"1,6,7")]:
        call("parse_pdf.py",pdf,"--id",name,"--pages",pages,"--out",a.out/name,"--ocr","off","--preview","all")
    bert=read(a.out/"bert/paper-objects.json")
    page=read(a.out/"bert/pages/p0003.json")
    figure,=[v for v in bert["captions"] if v["kind"]=="figure_caption"]
    assert "tions/answers)." in figure["parts"][-1]["quote"]
    ref=figure["figure_review"]
    l,t,r,b=ref["graphic_bbox"]
    # Physical dimensions and landmarks on the publisher's original printed page.
    assert l<=80 and t<=69 and r>=516 and 239<=b<255
    assert len(figure["parts"])==5
    assert not any(q["kind"]=="heading" and q["text"] in ("Pre-training","Fine-Tuning") for q in page["blocks"])
    call("region.py",a.out/"bert/document.json",figure["anchor"],"--pdf",a.bert,"--dpi","105","--png",a.out/"figure1.png")
    front=bert["front_matter"]
    joined=lambda group:" ".join(v["quote"] for v in group)
    assert joined(front["title"])=="BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding"
    assert all(name in joined(front["byline"]) for name in ["Jacob Devlin","Ming-Wei Chang","Kenton Lee","Kristina Toutanova"])
    assert joined(front["affiliations"])=="Google AI Language"
    assert "bidirectional" in joined(front["abstract"]).casefold() and "Introduction" not in joined(front["abstract"])
    xml=ET.parse(a.jats)
    obj=read(a.out/"wilson/paper-objects.json")
    expected=xml.findall(".//ref-list/ref")
    print_refs=obj["bibliography"]
    assert [str(i) for i in range(1,len(expected)+1)]==[v["number"] for v in print_refs]
    ref_windows=[windows(tokens(" ".join(ref.itertext()))) for ref in expected]
    matched=[]
    for i,entry in enumerate(print_refs):
        others=set().union(*(x for j,x in enumerate(ref_windows) if j!=i))
        printed=windows(tokens("\n".join(v["quote"] for v in entry["parts"])))
        if (ref_windows[i]-others)&printed:
            matched.append(entry["number"])
    assert len(matched)==len(expected),[i+1 for i in range(len(expected)) if str(i+1) not in matched]
    author_names=[e.findtext("name/surname") for e in xml.findall(".//article-meta/contrib-group/contrib[@contrib-type='author']")]
    assert author_names and all(n in joined(obj["front_matter"]["byline"]) for n in author_names)
    assert joined(obj["front_matter"]["title"])==xml.findtext(".//article-meta/title-group/article-title")
    result={"wilson_jats_numbered_references":len(expected),"matched_by_number_and_unique_text_window":len(matched),
            "wilson_author_surnames":len(author_names),"bert_title_authors_affiliation_abstract":True,
            "bert_figure1_caption_source_blocks":len(figure["parts"]),"bert_figure1_graphic_bounds":ref["graphic_bbox"],
            "two_false_section_titles_removed":True,"scope":"Development papers. Three-token reference anchors do not certify whole-entry equality."}
    (a.out/"checked.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
    print(json.dumps(result))


if __name__=="__main__":
    main()
