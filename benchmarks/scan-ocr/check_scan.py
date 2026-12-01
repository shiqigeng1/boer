"""Compare OCR on two original archive pages and controlled, explicitly derived image PDFs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata
import urllib.request

from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas


URL = "https://raw.githubusercontent.com/brianhill/physics90/master/resources_unit_5/Hubble1929Paper.pdf"
SHA = "bc98cc36e172a76db65988d813510c1fe34b7ba2ea15ccefa2ef413cd6499ba2"
# The reference rectangle is measured on a source-page preview scaled to height=1400 px.
REGIONS = {
    1: ([170,724,810,889],
        "Determinations of the motion of the sun with respect to the extra- "
        "galactic nebulae have involved a K term of several hundred kilometers "
        "which appears to be variable. Explanations of this paradox have been "
        "sought in a correlation between apparent radial velocities and distances, "
        "but so far the results have not been convincing. The present paper is a "
        "re-examination of the question, based on only those nebular distances "
        "which are believed to be fairly reliable."),
    6: ([104,605,741,789],
        "New data to be expected in the near future may modify the significance "
        "of the present investigation or, if confirmatory, will lead to a solution "
        "having many times the weight. For this reason it is thought premature "
        "to discuss in detail the obvious consequences of the present results. For "
        "example, if the solar motion with respect to the clusters represents the "
        "rotation of the galactic system, this motion could be subtracted from the "
        "results for the nebulae and the remainder would represent the motion of "
        "the galactic system with respect to the extra-galactic nebulae.")
}


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKC",s).casefold() if c.isalnum())


def edits(a,b):
    row=list(range(len(b)+1))
    for i,c in enumerate(a,1):
        nxt=[i]
        for j,d in enumerate(b,1):
            nxt.append(min(row[j]+1,nxt[-1]+1,row[j-1]+(c!=d)))
        row=nxt
    return row[-1]


def scored(page, number, angle):
    region, truth = REGIONS[number]
    width,height = page["size_pt"]
    scale = 1400/height
    a = math.radians(angle)
    words=[]
    for b in page["blocks"]:
        for line in b.get("lines",b.get("source_lines",[])):
            for w in line["words"]:
                box = w["bbox"]
                dx,dy=(box[0]+box[2]-width)/2,(box[1]+box[3]-height)/2
                x=(math.cos(a)*dx-math.sin(a)*dy+width/2)*scale
                y=(math.sin(a)*dx+math.cos(a)*dy+height/2)*scale
                if region[0]<=x<=region[2] and region[1]<=y<=region[3]:
                    words.append((y,x,w["text"]))
    rows=[]
    for w in sorted(words):
        if not rows or w[0]-rows[-1][0][0]>10:
            rows.append([])
        rows[-1].append(w)
    hypothesis=norm("".join(w[2] for row in rows for w in sorted(row,key=lambda w:w[1])))
    ref=norm(truth)
    return {"reference_chars":len(ref),"observed_chars":len(hypothesis),"edits":edits(ref,hypothesis),
            "inspected_words":len(words),"reference_region_at_1400px":region}


def run():
    p=argparse.ArgumentParser()
    p.add_argument("--skill",type=Path,required=True)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--jobs",type=int,default=2)
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    if not args.source.exists():
        args.source.write_bytes(urllib.request.urlopen(URL,timeout=40).read())
    assert hashlib.sha256(args.source.read_bytes()).hexdigest()==SHA
    env=dict(os.environ, OMP_THREAD_LIMIT="1", PYTHONUTF8="1")
    def execute(item):
        number,dpi,angle=item
        tag=f"p{number}-{dpi}dpi-{angle:g}deg"
        dest=args.out/tag
        dest.mkdir(exist_ok=True)
        pdf=args.source
        source_number=number
        if dpi:
            first=dest/"raster"
            subprocess.run(["pdftoppm","-f",str(number),"-l",str(number),"-r",str(dpi),"-singlefile",
                            "-gray","-png",str(pdf),str(first)],check=True,env=env,capture_output=True)
            with Image.open(first.with_suffix(".png")) as img:
                result=img.convert("L").rotate(angle,resample=Image.Resampling.BICUBIC,fillcolor=255)
            pdf=dest/"image-only.pdf"
            w,h=result.size
            c=Canvas(str(pdf),pagesize=(w*72/dpi,h*72/dpi),invariant=1)
            c.drawImage(ImageReader(result),0,0,width=w*72/dpi,height=h*72/dpi);c.showPage();c.save()
            source_number=1
        start=time.monotonic()
        out=dest/"extraction"
        subprocess.run([sys.executable,"-B",str(args.skill/"scripts/parse_pdf.py"),str(pdf),"--pages",str(source_number),
                        "--id","scan","--out",str(out),"--ocr-pages",str(source_number),"--lang","eng",
                        "--ocr-dpi","250","--preview","none","--seconds","70"],env=env,timeout=90,check=True,capture_output=True)
        page=json.loads((out/f"pages/p{source_number:04d}.json").read_text(encoding="utf8"))
        record=scored(page,number,angle)
        record.update(page=number,source_dpi=dpi or "original 600 dpi image",camera_tilt=angle,
                      elapsed_s=round(time.monotonic()-start,2),ocr=page.get("ocr"),issues=page["issues"])
        print(tag,record["edits"],record["reference_chars"],page.get("ocr",{}).get("quality_check"),flush=True)
        return record
    plan = [(1,0,0),(6,0,0),(1,110,0),(6,110,0),(1,110,6.5),(6,110,-6.5)]
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        rows=list(ex.map(execute,plan))
    data={"source_url":URL,"source_sha256":SHA,"normalization":"casefold NFKC alphanumeric only",
          "evaluation":"manually transcribed continuous paragraph on each of two original pages; position-selected words",
          "runs":rows}
    (args.out/"report.json").write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n",encoding="utf8")


if __name__=="__main__":
    run()
