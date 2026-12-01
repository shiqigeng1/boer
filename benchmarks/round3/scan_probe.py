"""Additional preregistered stress test using a simulated print/scan of a real fourth page."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from evaluate import HERE, cli, put, read, sha


def simulate():
    from PIL import Image,ImageFilter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas
    assert sha(HERE/"paper-b.pdf")==read(HERE/"freeze.json")["sha256"]["paper-b.pdf"]
    prefix=HERE/"b5"
    subprocess.run(["pdftoppm","-f","5","-l","5","-r","110","-singlefile","-gray","-png",
                    str(HERE/"paper-b.pdf"),str(prefix)],check=True)
    img=Image.open(prefix.with_suffix(".png")).convert("L").rotate(3.8,Image.Resampling.BICUBIC,expand=False,fillcolor=255)
    img=img.filter(ImageFilter.GaussianBlur(.38)).point(lambda p:int(35+p*.80))
    dest=HERE/"scan-probe.pdf";pdf=Canvas(str(dest),pagesize=(612,792),invariant=1)
    pdf.drawImage(ImageReader(img),0,0,612,792);pdf.showPage();pdf.save()


def distance(query,document):
    norm=lambda s:"".join(c for c in s.casefold() if c.isalnum())
    query,document=norm(query),norm(document)
    prior=[0]*(len(document)+1)
    for i,ch in enumerate(query,1):
        nxt=[i]
        for j,other in enumerate(document,1):
            nxt.append(min(prior[j]+1,nxt[-1]+1,prior[j-1]+(ch!=other)))
        prior=nxt
    return min(prior),len(query)


def run(skill,out):
    spec=read(HERE/"scan-freeze.json")
    assert sha(HERE/"scan-probe.pdf")==spec["input_sha256"]
    out.mkdir(parents=True,exist_ok=True)
    cli(skill/"scripts/parse_pdf.py",HERE/"scan-probe.pdf","--id","scan","--out",out/"evidence",
        "--lang","eng","--preview","all","--seconds","160")
    page=read(out/"evidence/pages/p0001.json")
    text="\n".join(b.get("text","") for b in page["blocks"]); scores=[distance(s,text) for s in spec["quotes"]]
    sg={"reference_characters":sum(v[1] for v in scores),"substring_edit_cost":sum(v[0] for v in scores),
        "local_costs":scores,"method":page["text_method"],"issues":page["issues"],
        "input_sha256":spec["input_sha256"],"scripts":{p.name:sha(p) for p in sorted((skill/"scripts").glob("*.py"))}}
    put(out/"scan-score.json",sg);print(sg["substring_edit_cost"],sg["reference_characters"],scores,page["text_method"])


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--simulate",action="store_true");p.add_argument("--skill",type=Path);p.add_argument("--out",type=Path)
    a=p.parse_args()
    if a.simulate:simulate()
    if a.skill and a.out:run(a.skill.resolve(),a.out.resolve())
