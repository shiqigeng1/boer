"""Check figure/caption linkage on one separately registered publisher page."""
import argparse
import hashlib
import re
from decimal import Decimal
from pathlib import Path
import struct
import sys
from replay import HERE, box, cli, key, put, read

def run(skill,out,parse,portable):
    p=read(HERE/"figure-gold.json")
    assert hashlib.sha256((HERE/"b.pdf").read_bytes()).hexdigest()==read(HERE/"freeze.json")["sha256"]["b.pdf"]
    assert hashlib.sha256((HERE/"figure-gold.json").read_bytes()).hexdigest()=="18d78f84ca643e0e7d8177ef6613cfe3de80de9b9ac0aff1681bcb0d966b4af8"
    assert hashlib.sha256((HERE/"b-fig.png").read_bytes()).hexdigest()=="1f836a36a9b1fc53c5a4e92c1823347111bb769ae16695516c3b5c85219f384c"
    if parse:
        cli(skill/"scripts/parse_pdf.py",HERE/"b.pdf","--id","fig","--pages","1","--out",out,
            "--ocr","off","--preview","all",portable=portable)
    sys.path.insert(0,str(skill/"scripts"))
    pg=read(out/"pages/p0001.json");sx,sy=[v/w for v,w in zip(pg["size_pt"],p["source_pixels"])]
    cap,=[b for b in pg["blocks"] if b["kind"]=="figure_caption" and re.match(r"Figure\s*1\b",b["text"])]
    review=cap.get("figure_review") or {};extent=review.get("graphic_bbox")
    def inside(pt,rect,tol=0):
        x,y=pt
        return bool(rect and rect[0]-tol<=x*sx<=rect[2]+tol and rect[1]-tol<=y*sy<=rect[3]+tol)
    covered=sum(inside(pt,extent,1.5) for pt in p["inner_required"])
    spilled=sum(inside(pt,extent) for pt in p["prohibited_ordinary_text"])
    delivered=review.get("bbox",cap["bbox"])
    delivered_count=sum(inside(pt,delivered,1.5) for pt in p["inner_required"])
    delivered_spill=sum(inside(pt,delivered) for pt in p["prohibited_ordinary_text"])
    rect=p["figure_extent"]
    visual=[rect[i]*(sx if i%2==0 else sy) for i in range(4)]
    false_tables=[b["id"] for b in pg["blocks"] if b["kind"]=="table" and
                  visual[0]<=0.5*(b["bbox"][0]+b["bbox"][2])<=visual[2]
                  and visual[1]<=0.5*(b["bbox"][1]+b["bbox"][3])<=visual[3]]
    output_labels=[]
    for bounds in ((526,545,619,570),(688,544,779,571)):
        c=box(pg,p["source_pixels"],bounds)
        match=re.search(r"error\s*=\s*([0-9]+\.[0-9]+)",c["literal"],re.I)
        output_labels.append({"text":match.group(1) if match else None,"evidence":c})
    found=[k for k,v in p["expected"].items() if k in ("left_model","right_model","dataset","top","bottom")
           and key(v) in key(cap["text"])]
    out_png=out/"figure-1.png"
    cli(skill/"scripts/region.py",out/"document.json",cap["id"],"--pdf",HERE/"b.pdf","--png",out_png,portable=portable)
    dims=struct.unpack(">II",out_png.read_bytes()[16:24])
    digits=[v["text"] for v in output_labels]
    delta=str(Decimal(digits[0])-Decimal(digits[1])) if all(digits) else None
    report={"figure_block":cap["id"],"graphic_bbox":extent,"automatic_landmarks":covered,"required_landmarks":7,
            "ordinary_prose_points_inside":spilled,"graphic_only_full":covered==7 and not spilled,
            "default_crop_bbox":delivered,"default_crop_landmarks":delivered_count,
            "default_crop_prose_points_inside":delivered_spill,"automatic_full_figure":delivered_count==7 and not delivered_spill,
            "page_table_blocks_inside_chart":false_tables,"caption_facts":found,"printed_depths":
            all(k in key(cap["text"]) for k in ("5-layerlenet","110-layerresnet")),"source_crop_pixels":dims,
            "local_words_for_bottom_labels":output_labels,"text_reading_difference":delta,
            "labels_visible_on_original":["44.9","30.6"],"visual_review_difference":"14.3"}
    put(out/"figure-report.json",report)
    print({k:v for k,v in report.items() if k!="local_words_for_bottom_labels"})

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("skill",type=Path);ap.add_argument("out",type=Path)
    ap.add_argument("--parse",action="store_true");ap.add_argument("--portable",action="store_true")
    a=ap.parse_args();run(a.skill.resolve(),a.out.resolve(),a.parse,a.portable)
