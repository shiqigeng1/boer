"""Validate the files a reader receives, independently of the job's path promises."""
from pathlib import Path
import json, re, tempfile, os
import xml.etree.ElementTree as ET

def bind(path,v):
    tree=ET.parse(path)
    byid={g.get("id"):g for g in tree.iter()}
    for key,prefix in (("nodes","node-"),("edges","edge-"),("compartments","compartment-")):
        for n,item in v[key].items():
            g=byid[prefix+n]
            for field in ("source","target","compartment","entity_type","relation","direction","claim_status","directness"):
                if field in item:
                    g.set("data-"+field.replace("_","-"),str(item[field]))
            refs=[(r["source_id"],r["locator"]) for r in item.get("evidence",[])+item.get("localization_evidence",[])]
            g.set("data-citations",json.dumps(refs,ensure_ascii=False))
    tree.write(path,encoding="utf-8",xml_declaration=True)

def check(result,folder,pending=None):
    found=set()
    def inspect(path):
        path=Path(path)
        if path.is_absolute():
            if not Path("/app/output") in path.parents:
                raise ValueError("Use a relative deliverable: "+str(path))
            path=path.relative_to("/app/output")
        if ".." in path.parts or (folder/path).resolve().parent!=folder.resolve() and folder.resolve() not in (folder/path).resolve().parents:
            raise ValueError("Path outside delivery: "+str(path))
        f=folder/path
        if pending and str(path)==pending and not f.exists():
            return
        if not f.is_file() or not f.stat().st_size:
            raise ValueError("Missing or empty deliverable: "+str(path))
        if str(path) in found:
            return
        ext=f.suffix.lower()
        if ext==".svg":
            if ET.parse(f).getroot().tag.split("}")[-1]!="svg":
                raise ValueError("Not an SVG: "+str(path))
        elif ext==".png":
            from PIL import Image
            with Image.open(f) as im:
                im.load()
                if im.format!="PNG": raise ValueError("Wrong raster format")
        elif ext==".pdf":
            b=f.read_bytes()
            if not b.startswith(b"%PDF-") or b"%%EOF" not in b[-2048:]:
                raise ValueError("Incomplete PDF")
            try:
                import pymupdf as fitz
            except ImportError:
                pass
            else:
                if hasattr(fitz,"open"):
                    with fitz.open(f) as doc:
                        if not len(doc): raise ValueError("No PDF page")
                        for page in doc: page.get_pixmap(matrix=fitz.Matrix(.35,.35))
        elif ext==".json":
            json.loads(f.read_text("utf-8-sig"))
        else:
            f.read_bytes()
        found.add(str(path))
    def visit(value,key=""):
        if isinstance(value,dict):
            for k,x in value.items(): visit(x,k)
        elif isinstance(value,list):
            for x in value: visit(x,key)
        elif isinstance(value,str):
            if key.lower() in ("case_id","source","source_file","input","input_file","locator","excerpt","document","url","observation","doi","source_path"):
                return
            for part in re.split(r"[;,；\n]",value):
                p=part.strip().strip("'\x22\140")
                if p.startswith(("http:","https:","/input/")): continue
                if re.fullmatch(r"[^<>|?*\x22]+\.(?:svg|png|pdf|json|tsv|csv|md|txt|jpg|jpeg|pptx|drawio)",p,re.I):
                    inspect(p)
    def mandatory(value):
        if isinstance(value,dict):
            for item in value.values(): mandatory(item)
        elif isinstance(value,list):
            for item in value: mandatory(item)
        elif isinstance(value,str) and value.strip() and len(value.split())<=4 and "." in value and not any(sep in value for sep in ",;\n"):
            inspect(value)
    for key in ("skill_artifacts","skill_render_report","editable_source","exports","svg","pdf","png"):
        if key in result: mandatory(result[key])
    visit(result)
    return sorted(found)

def commit(stage,folder,overwrite):
    ordered=sorted(stage.iterdir(),key=lambda f:f.name=="result.json")
    if not overwrite and any((folder/f.name).exists() for f in ordered if f.name!="result.json"):
        raise ValueError("Destination occupied. Use a fresh directory or --overwrite.")
    with tempfile.TemporaryDirectory(dir=stage.parent) as tmp:
        backup=Path(tmp)
        changed=[]
        try:
            for f in ordered:
                target=folder/f.name
                if target.exists(): os.replace(target,backup/f.name)
                changed.append(target)
                os.replace(f,target)
        except BaseException:
            for target in reversed(changed):
                if (backup/target.name).exists(): os.replace(backup/target.name,target)
                elif target.is_file(): target.unlink()
            raise

def salvage(path,folder,error):
    """Never replace an earlier deliverable. Keep one reusable job and a diagnostic on a fresh failure."""
    try:
        old=folder/"result.json"
        job=json.loads(path.read_text("utf-8-sig"))
        if old.exists() and "_scaffold" not in json.loads(old.read_text("utf-8-sig")): return
        out=folder/"recovery.job.json"
        if not out.exists():
            saved=json.loads(path.read_text("utf-8-sig"))
            for source in saved.get("sources",[]):
                if source.get("path"): source["path"]=str((path.parent/source["path"]).resolve())
            out.write_text(json.dumps(saved,ensure_ascii=False,indent=2),encoding="utf8")
        partial=json.loads(old.read_text("utf-8-sig")) if old.exists() else {"case_id":job.get("case_id")}
        partial.update(status="partial",_scaffold={"status":"partial","reason":error,"action":"Review input or dependencies and rerender from the original job. No new topology certified."})
        old.write_text(json.dumps(partial,ensure_ascii=False,indent=2),encoding="utf8")
    except Exception:
        return

if __name__=="__main__":
    import sys
    file=Path(sys.argv[1])
    print(json.dumps(check(json.loads(file.read_text("utf-8-sig")),file.parent),ensure_ascii=False))

