"""Checks that require actual source, PPTX or rendered pages, not just a plan."""
import hashlib
import excerpt
import json
from pathlib import Path
import re
import subprocess
import unicodedata
from pptx.enum.shapes import MSO_SHAPE_TYPE as ST


def issue(code, msg, sid=None, category="structure"):
    return dict(code=code, message=msg, slide_id=sid, category=category)


def caps(case, plan, count, errors, timing):
    sources = [case] + [case[k] for k in ("constraints","requirements") if isinstance(case.get(k),dict)]
    def limits(names):
        return [d[k]*mult for d in sources for k,mult in names.items() if type(d.get(k)) in (int,float) and d[k]>0]
    nums=limits({"max_slides":1,"slide_count_limit":1,"slide_limit":1})
    secs=limits({"duration_minutes":60,"duration_seconds":1,"time_limit_minutes":60,"time_limit_seconds":1})
    if nums and count>min(nums):
        errors.append(issue("case_slide_limit",f"{count} slides exceed case limit {min(nums)}"))
    total=timing.get("planned_seconds")
    if secs:
        timing["case_seconds"]=min(secs)
        if total is None or total>min(secs):
            errors.append(issue("case_timing","Missing allocations or exceed actual case limit of {} seconds".format(min(secs))))
            timing["status"]="fail"


def same_picture(slide,shape):
    if slide is None:
        return False
    for old in slide.shapes:
        if old.shape_id==shape.shape_id and old.shape_type==ST.PICTURE:
            return (old.image.blob==shape.image.blob and
                    all(getattr(old,k)==getattr(shape,k) for k in
                        ("left","top","width","height","rotation","crop_left","crop_top","crop_right","crop_bottom")))
    return False


def collision(a,b):
    try:
        return (min(a.left+a.width,b.left+b.width)-max(a.left,b.left)>.05*914400 and
                min(a.top+a.height,b.top+b.height)-max(a.top,b.top)>.05*914400)
    except TypeError:
        return False


def norm(s):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",str(s))).lower()


def check_slide(slide, spec, tables, sources, work, cache, report, errors, warnings, secs):
    sid=spec["slide_id"]
    report["layout"]=slide.slide_layout.name
    speak=spec.get("spoken",spec["notes"])
    units=len(re.findall(r"[A-Za-z0-9]+(?:[./'-][A-Za-z0-9]+)*",speak))
    cjk=len(re.findall(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]",speak))
    estimate=round(units*.5+cjk*.25,1)
    report["rehearsal"]={"seconds_budget":secs,"rough_read_seconds":estimate,"words":units,"cjk":cjk,
                         "basis":"120 words or 240 characters/min; excludes unspoken source lines in short route"}
    if isinstance(secs,(float,int)) and estimate>secs*1.15:
        warnings.append(issue("notes_overrun",f"Estimated read {estimate}s vs {secs}s. Cut notes or rebalance.",sid))
    if "spoken" in spec and (norm(speak) not in norm(slide.notes_slide.notes_text_frame.text) or not norm(speak)):
        errors.append(issue("notes_script_missing","Planned speech not found in native notes",sid))
    title=slide.shapes.title
    for s in slide.shapes:
        if title is not None and s.shape_id!=title.shape_id and collision(title,s) and (
                s.has_table or s.shape_type==ST.PICTURE or (s.has_text_frame and s.text.strip())):
            warnings.append(issue("title_overlap",f"Check overlap between title and {s.name}",sid))
    ev={e["evidence_id"]:e for e in spec.get("evidence",[])}
    cells=[]
    originals={}
    for key,e in ev.items():
        if "line" not in e:
            continue
        try:
            src=e["source_id"]
            if src not in cache:
                p=(work/sources[src]["text_pages_file"]).resolve()
                if work.resolve() not in p.parents:
                    raise ValueError("outside work")
                cache[src]={j["pdf_page"]:j["text"] for j in json.loads(p.read_text(encoding="utf-8"))["pages"]}
            line=e["line"]
            if type(line) is not int or line<1:
                raise ValueError("invalid row")
            actual=[v.strip() for v in cache[src][e["pdf_page"]].splitlines() if v.strip()][line-1]
            if actual!=e["quote"]:
                raise ValueError("quote differs")
            originals[key]=re.split(r"\s{2,}",actual)
        except (ValueError,OSError,IndexError,KeyError,TypeError):
            errors.append(issue("source_line_mismatch","Check physical page and nonblank line for "+key,sid,"scientific"))
    table_elements=[e for e in spec.get("elements",[]) if e["kind"]=="table"]
    for n,el in enumerate(table_elements):
        if "grid" in el:
            try:
                actual=tables[len(tables)-len(table_elements)+n]
                cells.extend(excerpt.recheck(el,ev,sources,actual,cache))
            except (ValueError,TypeError,IndexError,OSError,KeyError,subprocess.SubprocessError) as exc:
                errors.append(issue("source_grid_mismatch",str(exc),sid,"scientific"))
            continue
        bindings=el.get("cell_sources",[])
        if "checked_edits" in spec:
            report["revision_cells"]=spec["checked_edits"]
            continue
        if (bindings or spec.get("short_table")) and any(re.search(r"^[<>=≈~−+\- ]*\d",str(v)) for r in el["rows"][1:] for v in r[1:]):
            errors.append(issue("row_key_required","Numeric comparison lacks joint header/row binding. Use grid or a full result claim.",sid,"scientific"))
        if not bindings and not spec.get("result_claims") and any(re.search(r"\d",str(v)) for r in el["rows"][1:] for v in r):
            # Look for an explicit control name/value conflict in the linked PDF.
            # Also look for an explicit transposition in excerpts with named source rows.
            for idx,label in enumerate(el["rows"][0]):
                if not re.fullmatch(r"(?i)control|baseline|对照组?|基线",str(label).strip()):
                    continue
                for row in el["rows"][1:]:
                    val=str(row[idx]).strip()
                    if not re.fullmatch(r"\d+[.]\d+",val):
                        continue
                    names=re.findall(r"(?<!\w)[A-Za-z]+(?:[-_]\w+)*\d+\w*",str(row[0]))
                    peers={str(v) for v in row[1:] if re.fullmatch(r"\d+[.]\d+",str(v))}-{val}
                    for e in ev.values():
                        src=sources.get(e.get("source_id"),{})
                        if not src.get("text_pages_file") or not e.get("pdf_page"):
                            continue
                        pdf=(work/src["text_pages_file"]).resolve()
                        if work.resolve() not in pdf.parents or not pdf.is_file():
                            continue
                        if src["source_id"] not in cache:
                            cache[src["source_id"]]={j["pdf_page"]:j["text"] for j in json.loads(pdf.read_text(encoding="utf-8"))["pages"]}
                        text=cache[src["source_id"]].get(e["pdf_page"],"")
                        for name in names:
                            values=set()
                            for line in text.splitlines():
                                if re.match(r"^\s*"+re.escape(name)+r"(?![-\w])",line):
                                    values.update(re.findall(r"(?<![.\d])\d+[.]\d+(?![.\d])",line))
                            if val not in values and peers & values:
                                hint=f"{name} control shows {val}, but PDF p.{e['pdf_page']} has {sorted(peers & values)} in its leading row. Check for an arm swap."
                                errors.append(issue("possible_arm_swap",hint,sid,"scientific"))
                                break
                        else:
                            continue
                        break
            # Match distinctive arm labels even when transposed. Use only table evidence.
            for e in ev.values():
                if e.get("locator_kind")!="table" or e["evidence_id"] not in el.get("evidence_ids",[]):
                    continue
                key=e["source_id"]
                values=re.findall(r"(?<![\d.])\d+\.\d+(?!\d)",e.get("quote",""))
                if not values:
                    continue
                for orientation in [el["rows"],list(zip(*el["rows"]))]:
                    def clean(label):
                        return re.sub(r"\s*[\(（]%[\)）]\s*$","",str(label)).strip()
                    names=[clean(r[0]) for r in orientation[1:]]
                    matches=[i for i,v in enumerate(names) if len(v)>=3 and re.search(r"(?<![\w-])"+re.escape(v)+r"(?![\w-])",e["quote"],re.I)]
                    if len(matches)!=1:
                        continue
                    i=matches[0]
                    own={str(v).rstrip("%") for v in orientation[i+1][1:]}
                    peers={str(v).rstrip("%") for j,r in enumerate(orientation[1:]) if j!=i for v in r[1:]}
                    if len(peers.intersection(values)-own)>=2 and not own.intersection(values):
                        errors.append(issue("row_conflict",f"Values for {names[i]} occur in another arm. Inspect {key} {e['locator']}.",sid,"scientific"))
            warnings.append(issue("unbound_numeric_table","Check arm order against PDF headers. No automatic row/column binding for "+el["element_id"],sid,"scientific"))
        for b in bindings:
            try:
                r,c,f,k=b["row"],b["col"],b["field"],b["evidence_id"]
                if not all(type(i) is int and i>0 for i in [r,c,f]):
                    raise ValueError()
                ref=ev[k]
                srcval=originals[k][f-1]
                target=tables[len(tables)-len(table_elements)+n][r-1][c-1]
                if srcval!=target:
                    raise ValueError()
                cells.append(dict(table=el["element_id"],row=r,column=c,value=target,
                                  source=ref["source_id"],page=ref["pdf_page"],locator=ref["locator"],
                                  line=ref["line"],field=f))
            except (KeyError,IndexError,TypeError,ValueError):
                errors.append(issue("native_cell_mismatch","PDF field differs from the actual editable table or the binding is invalid: "+str(b),sid,"scientific"))
    report["checked_cells"]=cells
    report["readout"]=[]
    for item in spec.get("elements",[]):
        tag=item.get("evidence_status")
        if tag:
            report["readout"].append({k:item.get(k) for k in ("evidence_status","text","evidence_ids")})
            link=item["evidence_ids"][0]
            expected={"visible":"figure","table_only":"table"}.get(tag)
            if expected and ev.get(link,{}).get("locator_kind")!=expected:
                errors.append(issue("readout_type","Check source kind for "+tag,sid,"scientific"))
            if "grid" in item:
                try:
                    cells.extend(excerpt.recheck(item,ev,sources,None,cache))
                except (KeyError,ValueError,OSError,IndexError,TypeError,subprocess.SubprocessError) as exc:
                    errors.append(issue("source_readout_mismatch",str(exc),sid,"scientific"))
            elif tag=="unreported" or (tag=="table_only" and re.search(r"\d",item["text"])) or re.search(r"\d+\.\d+|\d+,\d{1,2}(?!\d)|\d+\s*%",item["text"]):
                errors.append(issue("unbound_readout","Use a caption-linked grid for numeric or missing cells. Describe the plot qualitatively.",sid,"scientific"))
            if tag=="table_only" and "grid" not in item:
                for v in re.findall(r"(?<![\d.])\d+\.\d+",item["text"]):
                    if not re.search(r"(?<![\d.])"+re.escape(v)+r"(?!\d)",ev[link]["quote"]):
                        errors.append(issue("readout_value","Decimal absent from cited table line: "+v,sid,"scientific"))


def check_pdf(out,render,prs,reports,warnings):
    if render.get("status")!="pass":
        return
    try:
        raw=subprocess.run(["pdftotext","-layout",str(out/"presentation.pdf"),"-"],capture_output=True,
                           timeout=30,check=True).stdout.decode("utf-8","replace").split("\f")
    except (OSError,subprocess.SubprocessError):
        warnings.append(issue("render_text_unavailable","Inspect every PNG for clipped text and font substitution"))
        return
    for i,(s,r) in enumerate(zip(prs.slides,reports)):
        text=norm(raw[i]) if i<len(raw) else ""
        bits=[sh.text for sh in s.shapes if sh.has_text_frame]
        bits += [cell.text for sh in s.shapes if sh.has_table for row in sh.table.rows for cell in row.cells]
        missing=[v[:100] for v in bits if norm(v) and norm(v) not in text]
        r["render_text_review"]=missing
        if missing:
            warnings.append(issue("render_text_review","PDF text order, font or clipping risk: "+repr(missing[:2]),r["slide_id"]))


def review_form(out, render, reports):
    return dict(schema_version="paper-deck-rendered-review/v1",reviewer="",editable_source_opened=False,
                presentation_sha256=hashlib.sha256((out/"presentation.pptx").read_bytes()).hexdigest(),
                opened_previews=[], remaining_uncertainties=[],
                reviewed_slides=[dict(slide_id=r["slide_id"],preview=p["path"],preview_sha256=p["sha256"],
                                      layout_pass=False,notes_checked=False,evidence_checked=False,
                                      observations="",problems=[]) for r,p in zip(reports,render.get("previews",[]))])


def contract_values(contract, fields, out, plan, render, reviewed):
    """Never copy an instruction or missing artifact name into a successful answer."""
    generated={"case_id","status","sources","artifacts","verification","uncertainties","change_records","timing","incomplete_items"}
    values=dict(fields)
    errors=[]
    auto={"presentation":"presentation.pptx","evidence_map":"evidence_map.json","speaker_notes":"speaker_notes.md",
          "rendered_pdf":"presentation.pdf","visual_review":"visual_review.json","previews_dir":"previews",
          "talk_schedule":(plan.get("timing_plan") or {}).get("allocations"),
          "evidence_limits":plan.get("result_metadata",{}).get("uncertainties")}
    if isinstance(contract,list):
        contract={k:None for k in contract if isinstance(k,str)}
    if isinstance(contract,dict):
        for key,value in contract.items():
            if key in generated or key in values:
                continue
            if key in auto and (not isinstance(value,str) or not re.search(r"\.(pptx|json|md|pdf)$",value,re.I) or value==auto[key]):
                values[key]=auto[key]
            elif isinstance(value,str) and value in [v for v in auto.values() if isinstance(v,str)]:
                values[key]=value
            else:
                values[key]=None
    def resolve(v,k):
        if isinstance(v,list):
            return [resolve(x,k) for x in v]
        if isinstance(v,dict):
            return {a:resolve(x,k+"."+a) for a,x in v.items()}
        if isinstance(v,str) and (re.fullmatch(r"[^\r\n]+\.(?:pptx|potx|pdf|png|jpe?g|json|txt|md|csv)",v,re.I) or v=="previews"):
            p=(out/v).resolve()
            if (Path(v).is_absolute() or out.resolve() not in p.parents or not p.exists()
                or (v=="visual_review.json" and not reviewed) or
                ((v in ("presentation.pdf","previews") or v.startswith("previews/")) and render.get("status")!="pass")):
                errors.append(issue("missing_contract_file","No verified output for "+k+": "+v,category="finalization"))
                return None
        return v
    for k,v in values.items():
        if v is None or v=="":
            errors.append(issue("contract_unresolved","Fill result_fields."+k+" from the actual task",category="finalization"))
        values[k]=resolve(v,k)
    return values,errors

