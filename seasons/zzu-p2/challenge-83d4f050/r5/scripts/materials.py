"""Read only supplied files. Resolve citations independently of biological interpretation."""
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

def fields(obj):
    if isinstance(obj, list):
        result = {}
        for field in obj:
            if isinstance(field, str):
                result[field] = None
            elif isinstance(field, dict):
                key = field.get("name") or field.get("field") or field.get("key")
                if isinstance(key, str):
                    result[key] = field
                else:
                    result.update(field)
        return result
    if not isinstance(obj, dict):
        return {}
    if isinstance(obj.get("properties"), dict):
        return obj["properties"]
    if isinstance(obj.get("fields"), (dict, list)):
        return fields(obj["fields"])
    if isinstance(obj.get("required"), list) and set(obj) <= {"title","description","required","type","$schema","additionalProperties"}:
        return fields(obj["required"])
    return obj

def nested(v):
    if not isinstance(v, dict):
        return {}
    if "properties" in v or "fields" in v:
        return fields(v)
    if v.get("type") in ("string","integer","boolean","array","number","object","null") or (
            set(v)<= {"name","field","key","type","description","required","example","default","enum","items"}
            and set(v).intersection({"name","field","key","required","example","default","enum","items"})):
        return {}
    return v

def checklist(contract, prefix=""):
    out = []
    for k,v in fields(contract).items():
        p = prefix + k
        out.extend(checklist(nested(v),p+".") if nested(v) else [p])
    return out

def scaffold(v,k):
    if nested(v):
        return {key:scaffold(val,key) for key,val in nested(v).items()}
    if isinstance(v,list) or isinstance(v,dict) and v.get("type")=="array":
        return []
    return "partial" if k=="status" else None

def check_types(contract, result, prefix=""):
    for key, spec in fields(contract).items():
        if key not in result:
            raise ValueError("Missing contracted key "+prefix+key)
        val = result[key]
        if isinstance(spec,dict):
            typ = spec.get("type")
            types = {"array":list,"object":dict,"integer":int,"number":(float,int),"boolean":bool,"string":str}
            if isinstance(typ,str) and typ in types and (not isinstance(val,types[typ]) or
                    typ in ("number","integer") and isinstance(val,bool)):
                raise ValueError(f"{prefix}{key} must be {typ}")
            if isinstance(spec.get("enum"),list) and val not in spec["enum"]:
                raise ValueError(f"{prefix}{key} outside enum")
            if isinstance(val,list) and isinstance(spec.get("items"),dict):
                for i,item in enumerate(val):
                    check_types({str(i):spec["items"]},{str(i):item},prefix+key+".")
            if nested(spec):
                if not isinstance(val,dict):
                    raise ValueError(prefix+key+" must be an object")
                check_types(nested(spec),val,prefix+key+".")

def read_material(p):
    if p.suffix.lower()==".pdf":
        if not shutil.which("pdftotext"):
            raise ValueError("pdftotext unavailable; inspect rendered pages")
        data=subprocess.run(["pdftotext","-layout","-enc","UTF-8",str(p),"-"],capture_output=True,timeout=35,check=True)
        return data.stdout.decode("utf8").split("\f")
    if p.suffix.lower() in {".txt",".md",".tsv",".csv",".json",".jsonl",".xml",".html",".svg",".yaml",".yml"}:
        return [p.read_text(encoding="utf-8-sig")]
    raise ValueError("inspect visually or use format-specific reader")

def index(case, task, work):
    files = [case,task] + [p for p in sorted(case.parent.rglob("*"))
             if p.is_file() and p.resolve() not in (case,task) and case.parent in p.resolve().parents
             and work not in p.resolve().parents and not p.is_symlink() and not p.name.startswith(".")]
    inventory=[]
    for idx,p in enumerate(files[:100],1):
        code=f"M{idx}"
        rec=dict(id=code,path=str(p),version="supplied bytes",required_local_file=True)
        inventory.append(rec)
        try:
            if p.stat().st_size>50000000:
                raise ValueError("over 50 MB; inspect separately")
            rec["sha256"]=hashlib.sha256(p.read_bytes()).hexdigest()
            pages=read_material(p)
            lines=[f"{code}:p{n}:L{i}\t{line}" for n,page in enumerate(pages,1)
                   for i,line in enumerate(page.splitlines(),1) if line.strip()]
            if not lines:
                raise ValueError("No text; inspect page images/OCR")
            rec["index_file"]=code+".txt"
            (work/rec["index_file"]).write_text("\n".join(lines)+"\n",encoding="utf8")
        except (ValueError, OSError, subprocess.SubprocessError) as err:
            rec["needs_review"]=str(err)
    (work/"materials.json").write_text(json.dumps(dict(files=inventory,not_indexed=max(0,len(files)-len(inventory))),ensure_ascii=False,indent=2),encoding="utf8")
    return [(r["id"],Path(r["path"]).name,r.get("index_file","manual")) for r in inventory]

def squash(s):
    return " ".join(s.split())

def resolve(job, folder):
    """Bind once, reuse by reference. Expand before validation and provenance."""
    sources={s["id"]:s for s in job["sources"]}
    pages={}
    def load(sid):
        if sid not in pages:
            source=sources[sid]
            file=folder/source["path"]
            if source.get("sha256") and hashlib.sha256(file.read_bytes()).hexdigest()!=source["sha256"]:
                raise ValueError("Source changed: "+sid)
            pages[sid]=read_material(file)
        return pages[sid]
    refs={}
    for code, selection in job.get("snippets",{}).items():
        if not isinstance(selection,list) or len(selection) not in (3,4):
            raise ValueError("Snippet needs [source_id,page,line or range,optional exact phrase]: "+code)
        sid,n,span=selection[:3]
        if not re.fullmatch(r"\d+(-\d+)?",str(span)):
            raise ValueError("Bad line range for "+code)
        start,end=int(str(span).split("-")[0]),int(str(span).split("-")[-1])
        doc=load(sid)
        if not isinstance(n,int) or not 1<=n<=len(doc):
            raise ValueError("Page outside document: "+code)
        rows=doc[n-1].splitlines()
        if not 1<=start<=end<=len(rows):
            raise ValueError("Lines outside page: "+code)
        region=squash(" ".join(rows[start-1:end]))
        excerpt=squash(selection[3]) if len(selection)==4 else region
        if not excerpt or excerpt not in region:
            raise ValueError(f"{code}: excerpt not found at {sid} p{n} L{span}")
        refs[code]=dict(source_id=sid,locator=f"p{n} L{span}",excerpt=excerpt,snippet_id=code)
    log=[]
    def walk(v,owner):
        if isinstance(v,dict):
            for key,item in list(v.items()):
                if key in ("evidence","identifier_evidence","localization_evidence"):
                    items=item if isinstance(item,list) else [item]
                    for i,value in enumerate(items):
                        if isinstance(value,str):
                            if value not in refs:
                                raise ValueError(f"Unknown snippet {value} in {owner}")
                            value=items[i]=refs[value].copy()
                        if not isinstance(value,dict):
                            raise ValueError("Invalid evidence in "+owner)
                        sid=value.get("source_id","")
                        q=value.get("excerpt","")
                        record=dict(owner=owner,role=key,source_id=sid,locator=value.get("locator"),excerpt=q,
                                    status="manual observation or non-text source")
                        if value.get("observation"): record["observation"]=value["observation"]
                        if value.get("snippet_id"):
                            if refs.get(value["snippet_id"])!=value:
                                raise ValueError("Changed snippet binding at "+owner)
                            record.update(status="page and lines matched",snippet=value["snippet_id"])
                        elif q and sources.get(sid,{}).get("path"):
                            try:
                                doc=load(sid)
                            except (ValueError,OSError,subprocess.SubprocessError):
                                doc=None
                            if doc is not None:
                                matched=[n for n,page in enumerate(doc,1) if squash(q) in squash(page)]
                                locator=re.fullmatch(r"p(\d+) L(\d+)(?:-(\d+))?",str(value.get("locator","")))
                                if locator:
                                    page,lo,hi=int(locator[1]),int(locator[2]),int(locator[3] or locator[2])
                                    if page not in matched or not 1<=lo<=hi<=len(doc[page-1].splitlines()) or squash(q) not in squash(" ".join(doc[page-1].splitlines()[lo-1:hi])):
                                        raise ValueError(owner+": text not found at claimed page and line range")
                                record.update(status="text matched; check locator" if matched else "unmatched text",pages=matched)
                                if not matched and job.get("strict_quotes",True):
                                    raise ValueError(f"{owner}: excerpt absent in {sid}. Check material; for visual evidence use observation.")
                        log.append(record)
                    if not isinstance(item,list):
                        v[key]=items[0]
                elif isinstance(item,(list,dict)):
                    walk(item,owner)
        if isinstance(v,list):
            for i,item in enumerate(v):
                if isinstance(item,dict):
                    walk(item,owner+"/"+str(item.get("id",i)))
    for name in ("compartments","nodes","edges","omissions","data_mappings"):
        walk(job.get(name,[]),name)
    return log

