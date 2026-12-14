"""Open local deliverables named in result.json. Read-only, never upgrades a status."""
import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
from PIL import Image,ImageStat


def inspect(case,folder):
    result=json.loads((folder/"result.json").read_text(encoding="utf-8-sig"))
    failed=[]
    files={}
    def contract(obj,pattern,loc):
        if isinstance(pattern,dict):
            if not isinstance(obj,dict):
                failed.append(loc+" requires an object")
                return
            for k,v in pattern.items():
                if k not in obj:
                    failed.append(loc+"/"+k+" absent")
                else:
                    contract(obj[k],v,loc+"/"+k)
        elif obj is None or obj=="" or str(obj).lower() in ("todo","tbd","required","path","string","..."):
            failed.append(loc+" empty or placeholder")
        elif isinstance(pattern,str):
            kinds={"string":(str,), "path":(str,), "array":(list,), "object":(dict,), "boolean":(bool,),
                   "integer":(int,), "number":(float,int)}
            if type(obj) not in kinds.get(pattern.lower().strip(),(str,)):
                failed.append(loc+" type mismatch")
            elif re.fullmatch(r"[^\n]+\.(?:svg|png|pdf|json|csv|pptx|md|txt)",pattern,re.I) and obj!=pattern:
                failed.append(loc+" expected "+pattern)
        elif pattern is not None and type(obj)!=type(pattern):
            failed.append(loc+" type mismatch")
    expected=case.get("output_contract",{})
    if isinstance(expected,list) and all(isinstance(k,str) for k in expected):
        expected=dict.fromkeys(expected)
    contract(result,expected,"")
    if not case.get("case_id") or result.get("case_id")!=case.get("case_id"):
        failed.append("case_id mismatch")
    if result.get("contract_issues"):
        failed.append("unresolved contract_issues")
    def open_file(s):
        p=(folder/s).resolve()
        if folder.resolve() not in p.parents or not p.is_file() or not p.stat().st_size:
            raise ValueError("missing, empty or outside delivery folder")
        ext=p.suffix.lower()
        if ext==".svg":
            tree=ET.parse(p)
            if tree.getroot().tag.split("}")[-1]!="svg":
                raise ValueError("not an SVG")
            ids=[e.get("id") for e in tree.iter() if e.get("id")]
            live=len(tree.findall(".//{*}text"))
            if len(ids)!=len(set(ids)) or not live:
                raise ValueError("duplicate id or no live text")
            return dict(live_text=live,ids=len(ids),groups=len(tree.findall(".//{*}g")))
        if ext==".png":
            with Image.open(p) as im:
                im.load()
                if im.format!="PNG" or not max(ImageStat.Stat(im.convert("RGB")).stddev):
                    raise ValueError("invalid or blank PNG")
                return im.size
        if ext==".pdf":
            if not p.read_bytes().startswith(b"%PDF-"):
                raise ValueError("bad PDF")
            if shutil.which("pdfinfo"):
                info=subprocess.run(["pdfinfo",str(p)],capture_output=True,check=True).stdout
                if not re.search(rb"Pages:\s+1\b",info):
                    raise ValueError("PDF page count")
                return "one page"
            return "signature only, inspect manually"
        if ext==".json":
            json.loads(p.read_text(encoding="utf-8-sig"))
        return p.stat().st_size
    def walk(obj):
        if isinstance(obj,dict):
            for k,v in obj.items():
                if k not in ("sources","source","document","input","observations","output_contract","quote","locator","source_version","reader_review","changes","change_records","uncertainty"):
                    walk(v)
        elif isinstance(obj,list):
            for v in obj:
                walk(v)
        elif isinstance(obj,str) and re.fullmatch(r".+\.(?:svg|png|pdf|json|csv|pptx|md|txt)",obj,re.I) and obj not in files:
            try:
                files[obj]=open_file(obj)
            except Exception as exc:
                failed.append(obj+" "+str(exc))
    walk(result)
    for ext in (".svg",".png",".pdf"):
        if not any(p.lower().endswith(ext) for p in files):
            failed.append("no open "+ext+" file declared")
    return dict(status=result.get("status"),opened=files,issues=failed,
                limits="Standard local paths and basic types only. Inspect sources, nested evidence, geometry, fonts, PDF pages and meaning separately.")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("case",type=Path)
    p.add_argument("folder",type=Path)
    a=p.parse_args()
    report=inspect(json.loads(a.case.read_text(encoding="utf-8-sig")),a.folder)
    print(json.dumps(report,ensure_ascii=False))
    raise SystemExit(2 if report["issues"] else 0)
