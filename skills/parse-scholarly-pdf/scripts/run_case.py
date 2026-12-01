"""Open a real case, checkpoint it, locate relevant pages and build document evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata

from case_result import contract
from parse_pdf import file_digest, page_set, run, write_json

SCRIPTS=Path(__file__).resolve().parent


def values(obj):
    if isinstance(obj,dict):
        for val in obj.values():
            yield from values(val)
    elif isinstance(obj,list):
        for val in obj:
            yield from values(val)
    elif isinstance(obj,str):
        yield obj


def attachments(case,base,explicit):
    if explicit:
        files={p.resolve() for p in explicit}
        missing=[str(p) for p in files if not p.is_file()]
        if missing:
            raise ValueError("missing explicit PDF: "+", ".join(missing))
        return sorted(files)
    files={p.resolve() for p in base.rglob("*") if p.is_file() and p.suffix.lower()==".pdf"}
    for s in values(case):
        if len(s)<600 and s.strip().lower().endswith(".pdf") and "://" not in s and "\n" not in s:
            p=Path(s.strip())
            p=p if p.is_absolute() else base/p
            if p.is_file():
                files.add(p.resolve())
    return sorted(files)


def normalize(text):
    plain=unicodedata.normalize("NFKC",text).casefold()
    return " ".join(re.sub(r"(?<=\w)[\-‐\u00ad]\s*\n\s*(?=\w)","",plain).split())


def concise(value,limit):
    encoded=json.dumps(value,ensure_ascii=False)
    return value if len(encoded)<=limit else {"preview":encoded[:limit],"characters":len(encoded),"read_full_case":True}


def preview_pages(pdf,terms,timeout):
    raw=run(["pdftotext","-cropbox","-layout","-enc","UTF-8",pdf,"-"],timeout)
    pages=raw.decode("utf8","replace").split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    catalog=[]
    for n,original in enumerate(pages,1):
        text=normalize(original)
        hits=[]
        for term in terms:
            pos=text.find(normalize(term))
            if pos>=0:
                hits.append({"term":term,"search_excerpt":text[max(0,pos-42):pos+len(normalize(term))+64]})
        catalog.append({"physical_page":n,"native_characters":len(text),"hits":hits,
                        "opening":" ".join(original.strip().split())[:140]})
    return catalog


def run_case(args):
    start=time.monotonic()
    case=json.loads(args.case.read_text(encoding="utf-8-sig"))
    args.work.mkdir(parents=True,exist_ok=True)
    args.out.mkdir(parents=True,exist_ok=True)
    result=args.out/"result.json"
    subprocess.run([sys.executable,"-B",str(SCRIPTS/"case_result.py"),"start","--case",str(args.case),
                    "--result",str(result)],check=True,capture_output=True)
    _,required=contract(case)
    path=args.work/"case-run.json"
    plan={"case_id":case["case_id"],"case_file":str(args.case),"required_fields":sorted(set(required)),
          "case_fields":{k:concise(v,2400) for k,v in case.items() if k not in {"case_id","output_contract"}},
          "output_contract":concise(case.get("output_contract"),3500),
          "task_files":[str(p) for p in (args.case.parent/"task.md",Path("task.md").resolve()) if p.is_file()],
          "checkpoint":str(result),"documents":[],"issues":[]}
    write_json(path,plan)
    pdfs=attachments(case,args.case.parent,args.pdf)
    if not pdfs:
        plan["issues"].append("No PDF found. Check the attachment mounts; use --pdf with the actual path.")
    for pos,pdf in enumerate(pdfs):
        doc_id=re.sub(r"[^A-Za-z0-9_-]+","-",pdf.stem).strip("-")[:36] or "paper"
        doc={"pdf":str(pdf)}
        plan["documents"].append(doc)
        try:
            digest=file_digest(pdf)
            doc_id+="-"+hashlib.sha256(str(pdf).encode("utf8")).hexdigest()[:8]+"-"+digest[:12]
            doc.update(id=doc_id,source_sha256=digest)
            remaining=args.seconds-(time.monotonic()-start)
            if remaining<2:
                raise ValueError("case extraction budget expired before this document")
            info=run(["pdfinfo",pdf],min(20,remaining)).decode("utf8","replace")
            count_field=re.search(r"^Pages:\s+(\d+)",info,re.M)
            if not count_field:
                raise ValueError("pdfinfo did not report a physical page count")
            count=int(count_field[1])
            doc["physical_pages"]=count
            if args.inventory_only or args.term:
                catalog=preview_pages(pdf,args.term,min(45,remaining))
                doc["catalog"]=catalog
                doc["sparse_native_pages"]=[v["physical_page"] for v in catalog if v["native_characters"]<35]
            if args.pages:
                chosen=page_set(args.pages,count)
            elif args.term:
                hits=[x["physical_page"] for x in catalog if x["hits"]]
                chosen=sorted({k for n in hits for k in range(max(1,n-args.near),min(count,n+args.near)+1)})
                doc["pages_with_terms"]=hits
            else:
                chosen=list(range(1,count+1))
            doc["selected_pages"]=chosen
            if args.inventory_only:
                continue
            if not chosen:
                doc["issue"]="No native-text match. Check synonyms and sparse/scanned pages. Use --pages to select them for OCR."
                continue
            page_spec=",".join(map(str,chosen))
            label=hashlib.sha256((page_spec+"|"+args.preview+"|"+args.ocr+"|"+str(args.lang)).encode()).hexdigest()[:8]
            target=args.out/"evidence"/(doc_id+"-"+label)
            budget=max(1,int((args.seconds-(time.monotonic()-start))/(len(pdfs)-pos)))
            cmd=[sys.executable,"-B",*(["-S"] if sys.flags.no_site else []),str(SCRIPTS/"parse_pdf.py"),str(pdf),
                 "--id",doc_id,"--out",str(target),"--pages",page_spec,"--seconds",str(budget),
                 "--ocr",args.ocr,"--preview",args.preview]
            if args.lang:
                cmd.extend(["--lang",args.lang])
            job=subprocess.run(cmd,capture_output=True,text=True,encoding="utf8",errors="replace",
                               timeout=max(2,args.seconds-(time.monotonic()-start)),check=False)
            index=target/"document.json"
            if index.is_file():
                parsed=json.loads(index.read_text(encoding="utf8"))
                if parsed.get("sha256")!=digest or parsed.get("document_id")!=doc_id:
                    raise ValueError("evidence index does not identify this attachment revision")
                doc.update(index=str(index),status=parsed["status"],completed_pages=[p["page"] for p in parsed["pages"]],
                           reading_guide=str(target/"reading-guide.md"),issues=parsed["issues"])
            if job.returncode:
                doc["issue"]=job.stderr[-400:] or job.stdout[-400:] or "parser returned "+str(job.returncode)
        except (OSError,ValueError,TypeError,subprocess.TimeoutExpired) as error:
            doc["issue"]=str(error)[:400]
        finally:
            write_json(path,plan)
    write_json(path,plan)
    print(json.dumps({"case_run":str(path),"case_fields":plan["case_fields"],"task_files":plan["task_files"],
          "required_fields":plan["required_fields"],"output_contract":plan["output_contract"],"documents":[
          {k:v for k,v in d.items() if k not in {"catalog","selected_pages","completed_pages"}} for d in plan["documents"]],
          "issues":plan["issues"],"next":"Read the case question and the indexed evidence; publish the actual answer using case_result.py."},ensure_ascii=False))
    return 0 if any(not d.get("issue") for d in plan["documents"]) else 2


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case",type=Path,default=Path("/input/case.json"))
    parser.add_argument("--work",type=Path,default=Path("/app/work"))
    parser.add_argument("--out",type=Path,default=Path("/app/output"))
    parser.add_argument("--pdf",type=Path,action="append",default=[],help="explicit input PDF; may repeat")
    parser.add_argument("--pages",help="select known physical page(s) for each input, e.g. 2-4,9")
    parser.add_argument("--term",action="append",default=[],help="candidate original-language page term; may repeat (OR)")
    parser.add_argument("--near",type=int,default=1,help="neighbor pages on each side of a term hit")
    parser.add_argument("--inventory-only",action="store_true",help="only produce checkpoint and physical-page catalog")
    parser.add_argument("--preview",choices=["auto","all","none"],default="auto")
    parser.add_argument("--ocr",choices=["auto","off"],default="auto")
    parser.add_argument("--lang")
    parser.add_argument("--seconds",type=int,default=540)
    opts=parser.parse_args()
    if opts.seconds<1 or opts.near<0 or any(not normalize(t) for t in opts.term):
        parser.error("invalid time, neighbor count or empty term")
    try:
        raise SystemExit(run_case(opts))
    except (KeyError,OSError,ValueError,subprocess.CalledProcessError) as exc:
        parser.exit(2,"run_case: "+str(exc)+"\n")
