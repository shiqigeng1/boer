"""Replace a reference directly in supplied SVG, checking old marks and rendered boundaries."""
import argparse
import csv
import json
import re
import sys
import subprocess
from pathlib import Path
from decimal import InvalidOperation
from xml.etree import ElementTree as ET

from PIL import Image, ImageChops, ImageDraw

import abstract_tool as ga
from observations import resolve, num, need
from figure_tool import read_json, write_json, sha256_file
from svg_edit import parse_svg, local_name


def tokens(pair):
    a,b = pair["focus"],pair["reference"]
    rel = ">" if num(a["value"])>num(b["value"]) else "<" if num(a["value"])<num(b["value"]) else "="
    return dict(focus=a["label"], reference=b["label"], a=a["value"], b=b["value"],
                unit=pair["unit"], delta=pair["difference"], du=pair["difference_unit"], relation=rel)


def substitute(template,fields):
    def field(m):
        return fields[m[1]]
    return re.sub(r"\{(\w+)\}",field,template)


def change(tree, job, before, after):
    root = tree.getroot()
    nodes = [n for n in root.iter() if n.get("id")]
    ids = {n.get("id"):n for n in nodes}
    need(len(ids)==len(nodes),"Duplicate ids. Resolve the source ambiguity first.")
    parents = {child:p for p in root.iter() for child in p}
    shared = {v[1:] for n in root.iter() for k,v in n.attrib.items() if k.endswith("href") and v.startswith("#")}
    changes = []
    for key,template in job["text"].items():
        n = ids[key]
        need(local_name(n) in ("text","tspan","title","desc") and not len(n),key+": target one leaf.")
        old,new = [substitute(template,tokens(pair)) for pair in (before,after)]
        need(n.text==old,f"{key}: original text does not match the source. Expected {old!r}, read {n.text!r}.")
        if new!=old:
            changes.append(dict(id=key,field="text",old=old,new=new))
            n.text=new
    for mark in job.get("marks",[]):
        key,field = mark["id"],mark["field"]
        n = ids[key]
        need(field in ("cx","cy","x","y","width","height","x1","x2","y1","y2"),"Use one named linear coordinate.")
        lo,hi,p,q = map(num,mark["axis"])
        need(lo<hi and p!=q,"Use a nonempty linear axis.")
        if field in ("width","height"):
            need(lo==0 and p==0 and q>0, "Bar lengths start at zero.")
        def position(pair):
            value = num(pair["reference"]["value"])
            need(lo<=value<=hi, "New reference outside existing axis. Do not rescale silently.")
            return p+(q-p)*(value-lo)/(hi-lo)
        old,new = position(before),position(after)
        need(abs(num(n.get(field))-old)<=num("0.01"),key+": old coordinate contradicts axis.")
        if old!=new:
            value = format(new,".6f").rstrip("0").rstrip(".")
            changes.append(dict(id=key,field=field,old=n.get(field),new=value))
            n.set(field,value)
    for op in changes:
        n = ids[op["id"]]
        while n is not None:
            need(n.get("id") not in shared,"Shared SVG instance. Isolate references before modifying.")
            n = parents.get(n)
    need(changes,"No changed objects.")
    return changes


def compare(old, new, areas):
    with Image.open(old) as a, Image.open(new) as b:
        diff = ImageChops.difference(a.convert("RGB"),b.convert("RGB"))
    bbox = diff.getbbox()
    need(bbox,"No visible change in rendered image.")
    mask = ImageDraw.Draw(diff)
    need(areas,"Set allowed_pixels to the authorized pixel rectangles.")
    for x,y,r,b in areas:
        need(0<=x<r<=diff.width and 0<=y<b<=diff.height,"Pixel mask outside canvas.")
        mask.rectangle((x,y,r-1,b-1),fill="black")
    return dict(change_bbox=bbox,unexpected_bbox=diff.getbbox(),allowed_pixels=areas)


def edit(job,root,out,work,renderer):
    source = (root/job["svg"]).resolve()
    case = read_json(root/job["case_file"])
    work.mkdir(exist_ok=True,parents=True)
    need(out!=work and (not out.exists() or not any(out.iterdir())),"Use a fresh output directory.")
    need(job["reason"].strip(),"Give the requested change.")
    base = dict(job,reference={"label":job["old_reference"]})
    before, after = (resolve(j,root,work) for j in (base,job))
    need(before["focus"]==after["focus"] and before["sha256"]==after["sha256"],"Changed source or focus.")
    tree,root_node = parse_svg(source)
    changes = change(tree,job,before,after)
    out.mkdir(exist_ok=True,parents=True)
    target = out/"edited.svg"
    tree.write(target,encoding="utf-8",xml_declaration=True)
    _,again = parse_svg(target)
    need(ET.tostring(again)==ET.tostring(root_node),"Unexpected XML serialization change.")
    width,height=job["pixels"]
    for folder,src in [(work,source),(out,target)]:
        engine=ga.export_svg(src,folder/"edited.png",folder/"edited.pdf",width,height,96,renderer)
    ga.make_target(out/"edited.png",out/"thumbnail.png",job.get("target",480),96)
    check=compare(work/"edited.png",out/"edited.png",job["allowed_pixels"])
    report=dict(before=before,after=after,original_sha256=sha256_file(source),changes=changes,
                reason=job["reason"],renderer=engine,**check)
    report["sha256"]={p.name:sha256_file(p) for p in out.iterdir()}
    write_json(out/"edit.json",report)
    standard=dict(case_id=case["case_id"],status="partial" if check["unexpected_bbox"] else "awaiting_visual_review",
        figure_svg="edited.svg",editable_source="edited.svg",figure_png="edited.png",figure_pdf="edited.pdf",
        target_png="thumbnail.png",small_png="thumbnail.png",exports=["edited.svg","edited.png","edited.pdf","thumbnail.png"],
        source_mapping="edit.json",export_checks="edit.json",validation="edit.json",provenance="edit.json",
        sources=[dict(document=str(source),sha256=sha256_file(source),version=job["version"]),after]+job.get("sources",[]),
        changes=changes,change_records=changes,summary=job.get("summary"),uncertainty=job.get("uncertainty",[]))
    issues=[]
    contract=case.get("output_contract",{})
    if isinstance(contract,list):
        contract=dict.fromkeys(contract)
    for k,v in contract.items():
        if k not in standard:
            standard[k]=ga.value_for_contract(k,v,standard,"/"+k,issues)
    if issues:
        standard.update(status="partial",contract_issues=issues)
    write_json(out/"result.json",standard)
    need(not check["unexpected_bbox"],"Changes outside authorized areas. Inspect edit.json and retain partial status.")
    print(json.dumps(check))


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ("job","work","out"):
        ap.add_argument("--"+k,type=Path,required=True)
    ap.add_argument("--renderer",choices=["auto","cairosvg","browser"],default="auto")
    args=ap.parse_args()
    try:
        edit(read_json(args.job),args.job.resolve().parent,args.out.resolve(),args.work.resolve(),args.renderer)
    except (OSError,TypeError,ValueError,InvalidOperation,csv.Error,ET.ParseError,KeyError,subprocess.SubprocessError) as exc:
        print("Reference edit:",exc,file=sys.stderr)
        sys.exit(2)
