"""One plan -> original-number edits, layout-based pages, evidence and actual export."""
import argparse, json, sys, tempfile, os, shutil, hashlib, time
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile, ZIP_DEFLATED
import parts as pkg
import chart_values as charts
import isolation


def load(file):
    return json.loads(Path(file).read_text(encoding="utf-8-sig"))


def digest(file):
    with open(file,"rb") as fh:
        h=hashlib.sha256()
        for buf in iter(lambda:fh.read(1048576),b""):
            h.update(buf)
        return h.hexdigest()


def scan(src):
    data=pkg.inspect_presentation(src) if src else {}
    try:
        import pages
        data.update(pages.describe(src))
    except Exception as e:
        data["layout_scan_error"]=str(e)
    return data


def patch(source,dest,edit):
    keys={"slide","changes","notes_changes","chart_values","reason","source","case_id"}
    if set(edit)-keys:raise ValueError(f"unknown edit keys {set(edit)-keys}")
    n=edit["slide"]
    records=[]
    with ZipFile(source) as z:
        names=pkg.slide_parts(z)
        if not isinstance(n,int) or not 1<=n<=len(names):raise ValueError("bad original slide number")
        slide=names[n-1]
        mods={}
        note=pkg.notes_part(z,slide)
        for key,part in [("changes",slide),("notes_changes",note)]:
            if not edit.get(key):continue
            if not part:raise ValueError("no notes part; use add_notes explicitly")
            if key=="notes_changes" and sum(pkg.notes_part(z,path)==part for path in names)!=1:
                raise ValueError("shared notes part")
            root=pkg.ET.fromstring(z.read(part))
            for req in edit[key]:
                if key=="notes_changes":
                    ph=pkg.shape_metadata(pkg.select_shape(root,req))["placeholder"] or {}
                    if ph.get("type")!="body":raise ValueError("target speaker notes body only")
                if req["old"]==req["new"]:raise ValueError("no-op replacement")
                if any(x in req["new"] for x in "\t\r\n"):raise ValueError("edit per visible line")
                records.append(pkg.apply_change_to_root(root,req,n,part))
            mods[part]=pkg.serialize_xml(root)
        if edit.get("chart_values"):
            if len(edit["chart_values"])!=1:raise ValueError("one point per edits entry; repeat the entry for more points")
            req=dict(edit["chart_values"][0],slide=n)
            if set(req)-{"slide","shape_id","shape_name","chart_title","series","category","old","new","input","expected_occurrences"}:
                raise ValueError("Unknown chart selectors; see SKILL.md")
            records.append(isolation.edit(z,slide,req,mods))
        if not mods:raise ValueError("empty edit")
        isolation.write(z,mods,dest)
    if edit.get("chart_values"):
        with ZipFile(dest) as z:
            records[-1]["verified"]=charts.readback(z,slide,req,False)
    return {"original":n,"changes":records,"parts":list(mods),"reason":edit.get("reason"),"source":edit.get("source")}


def fields(contract):
    if isinstance(contract,list):
        return [x if isinstance(x,str) else x.get("name",x.get("field")) for x in contract if isinstance(x,(str,dict))]
    if not isinstance(contract,dict):return []
    names=[]
    for k in ("properties","fields","required","required_fields","required_keys","top_level_fields"):
        v=contract.get(k)
        if isinstance(v,dict):names.extend(v)
        elif isinstance(v,list):names.extend(fields(v))
    return list(dict.fromkeys(names)) or [k for k in contract if k not in ("type","description","schema","example")]


def check_files(out,res,log,n):
    if res.get("case_id")!=log["case_id"]:
        raise ValueError("case_id changed")
    paths = log.get("artifacts",{})
    if not paths or not log.get("rendered"):
        raise ValueError("No verified export from make; render a fresh version first")
    for key,h in paths.items():
        file=(out/key).resolve()
        if not file.is_relative_to(out) or not file.is_file() or digest(file)!=h:
            raise ValueError(f"Stale or missing artifact: {key}")
    for key in ("deck","evidence","sources","change_records","previews"):
        value=res.get(key)
        refs=value if isinstance(value,list) else [value]
        for ref in refs:
            if isinstance(ref,str) and Path(ref).suffix.lower() in (".json",".pdf",".pptx",".png",".csv",".md",".txt"):
                file=(out/ref).resolve()
                if not file.is_relative_to(out) or not file.is_file():
                    raise ValueError(f"{key} refers to a missing delivery: {ref}")
                if key=="deck" and file!=(out/log["filename"]).resolve():
                    raise ValueError("result points at a different deck")
    if sorted(pkg.rendered_images(out/"preview"))!=list(range(1,n+1)):
        raise ValueError("Preview numbering mismatch")
    if pkg.inspect_presentation(out/log["filename"])["slide_count"]!=n:
        raise ValueError("Slide count mismatch after export")


def finish(out,review_path):
    """Bind the agent's actual review to the saved artifact and contract."""
    review=load(review_path)
    run=load(out/"run.json")
    res=load(out/"result.json")
    records=load(out/"change-records.json")
    pages=load(out/"evidence-map.json")
    name=run["filename"]
    if records["final_sha256"]!=digest(out/name):
        raise ValueError("deck changed; rebuild evidence and previews")
    data=review.get("result",{})
    if {"case_id","status","pending_review"} & set(data):
        raise ValueError("use top-level review.status, keep original case_id")
    res.update(data)
    absent=[k for k in fields(run["output_contract"]) if k and k not in res]
    if review["status"]=="completed":
        check_files(out,res,run,len(pages))
        if absent or not all(str(r.get("evidence") or "").strip() for r in pages):
            raise ValueError(f"missing evidence or contract keys {absent}; complete them or stay partial")
        if not (out/"preview"/Path(name).with_suffix(".pdf")).is_file() or len(pkg.rendered_images(out/"preview"))!=len(pages):
            raise ValueError("missing PDF or page previews")
        if len(review["pages"])!=len(pages) or not all(isinstance(s,str) and s.strip() for s in review["pages"]):
            raise ValueError("record a concrete observation for each rendered page")
        if not review.get("sources_checked") or not review.get("scope_checked"):
            raise ValueError("record source and scope review")
        if len(run["pending_review"])>1 and not review.get("resolution"):
            raise ValueError("address each outstanding warning first")
        res.pop("pending_review",None)
    elif review["status"]!="partial":raise ValueError("status must be completed or partial")
    else:res["pending_review"]=run["pending_review"]
    res["status"]=review["status"]
    pkg.write_json(out/"review.json",review)
    pkg.write_json(out/"result.json",res)
    if load(out/"result.json")!=res:raise ValueError("Result did not round-trip")
    print(res["case_id"],res["status"],"unmapped",absent)


def render(src,folder):
    pkg.render_presentation(SimpleNamespace(pptx=src,outdir=folder,renderer="auto",dpi=115,timeout=120,force=False))
    return [str(x.relative_to(folder.parent).as_posix()) for x in sorted(folder.iterdir())
            if x.suffix.lower() in {".png",".pdf"}]


def compare(out,order):
    from PIL import Image, ImageChops
    rows=[]
    for j,(i,_) in enumerate(order,1):
        if i is None:continue
        with Image.open(out/"before"/f"slide-{i:03}.png") as a, Image.open(out/"preview"/f"slide-{j:03}.png") as b:
            if a.size!=b.size:raise ValueError("rendered size differs")
            delta=ImageChops.difference(a.convert("RGB"),b.convert("RGB"))
            hist=delta.convert("L").histogram()
            rows.append(dict(original=i,final=j,bbox=delta.getbbox(),changed_gray_pixels=sum(hist[1:])))
            if delta.getbbox():delta.save(out/f"delta-{j:03}.png")
    return rows


def build(plan_path,out,skip):
    t0=time.monotonic()
    base=plan_path.parent
    plan=load(plan_path)
    if set(plan)-{"deck","template","discard_examples","case","case_id","count","slides","edits","sources","evidence",
                  "add_notes","uncertainty","result","filename","audience","seconds","output_contract"}:
        raise ValueError("unknown plan keys; see SKILL.md")
    if "deck" in plan and "template" in plan:raise ValueError("choose deck OR template")
    if (plan.get("edits") or plan.get("add_notes")) and "deck" not in plan:raise ValueError("edits require deck")
    if not any(plan.get(k) for k in ("edits","slides","add_notes")):raise ValueError("no requested operations")
    case=load(base/plan["case"]) if "case" in plan else plan
    cid=case["case_id"]
    contract=case.get("output_contract",{})
    name=plan.get("filename","deck.pptx")
    if Path(name).name!=name or not name.lower().endswith(".pptx"):raise ValueError("filename must be a plain .pptx filename")
    inputs=[plan_path]+[base/plan[k] for k in ("case","deck","template") if k in plan]
    inputs.extend(base/s for s in plan.get("sources",[]))
    inputs.extend(base/s["figure"]["path"] for s in plan.get("slides",[]) if "figure" in s)
    manifest=[{"file":x.name,"sha256":digest(x)} for x in inputs]
    if out.exists() and any(out.iterdir()):raise ValueError("use a new or empty output directory")
    out.mkdir(parents=True,exist_ok=True)
    src=next((base/plan[k] for k in ("deck","template") if k in plan),None)
    before=pkg.inspect_presentation(src) if src else None
    records=[]
    with tempfile.TemporaryDirectory() as scratch:
        working=src
        for i,edit in enumerate(plan.get("edits",[])):
            dest=Path(scratch)/f"step-{i}.pptx"
            records.append(patch(working,dest,edit))
            working=dest
        if plan.get("slides") or plan.get("add_notes"):
            import pages
            draft=Path(scratch)/"draft.pptx"
            order=pages.compose(working,draft,plan,base)
        else:
            draft=working
            order=[(i+1,None) for i in range(before["slide_count"])]
        if plan.get("count",len(order))!=len(order):raise ValueError("requested final page count mismatch")
        check=pkg.inspect_presentation(draft)
        if len(order)!=check["slide_count"]:raise ValueError("unexpected page count on reopen")
        diff=pkg.package_delta(src,draft) if src else {}
        if src:
            hashes=check["master_layout_theme_part_sha256"]
            for key,value in before["master_layout_theme_part_sha256"].items():
                if hashes.get(key)!=value:raise ValueError("template mutation: "+key)
        if "deck" in plan:
            allow={k for r in records for k in r["parts"]}
            if plan.get("slides") or plan.get("add_notes"):
                allow.update(("ppt/presentation.xml","ppt/_rels/presentation.xml.rels","[Content_Types].xml"))
            for k in plan.get("add_notes",[]):
                part=Path(before["slides"][k["slide"]-1]["part"])
                allow.add(f"{part.parent.as_posix()}/_rels/{part.name}.rels")
            if diff["removed_parts"] or set(diff["changed_parts"])-allow:
                raise ValueError("unexpected package changes: "+str(diff))
            targets={(r["original"],str(c["shape_id"])) for r in records for c in r["changes"] if c.get("type")=="native_chart_value"}
            with ZipFile(src) as orig,ZipFile(draft) as final:
                for i,old in enumerate(before["slides"],1):
                    for ch in old["charts"]:
                        if (i,str(ch["shape_id"])) in targets: continue
                        match=[x for x in check["slides"][next(k for k,t in enumerate(order) if t[0]==i)]["charts"] if x["shape_id"]==ch["shape_id"]]
                        for key in ("chart_part","embedded_workbook_part"):
                            k=ch.get(key)
                            if len(match)!=1 or match[0].get(key)!=k or (k and orig.read(k)!=final.read(k)):
                                raise ValueError(f"Unselected chart or workbook changed on original page {i}")
                last=set()
                for e in reversed(plan.get("edits",[])):
                    for point in e.get("chart_values",[]):
                        n=e["slide"]
                        path=before["slides"][n-1]["part"]
                        key=(path,str(point.get("shape_id")),point.get("series"),point.get("category"))
                        if key not in last:charts.readback(final,path,dict(point,slide=n),False)
                        last.add(key)
        positions={page["part"]:n for n,page in enumerate(check["slides"],1)}
        mapping=[]
        missing=[]
        for j,((i,page),actual) in enumerate(zip(order,check["slides"]),1):
            if i:
                if actual["part"]!=before["slides"][i-1]["part"] or (before["slides"][i-1]["notes_part"] and actual["notes_part"]!=before["slides"][i-1]["notes_part"]):raise ValueError("page identity changed")
                if actual["slide_links"]!=before["slides"][i-1]["slide_links"]:
                    raise ValueError(f"Internal slide links changed on original page {i}")
                ev=plan.get("evidence",{}).get(str(i))
                if not ev:
                    ev=next((r["source"] for r in reversed(records) if r["original"]==i and r["source"]),None)
            else:
                ev=page["evidence"]
                if page["claim"] not in actual["text"] or page["speaker_notes"] not in actual["notes"]:
                    raise ValueError(f"new page {j} missing claim or notes")
            if not ev:missing.append(j)
            mapping.append(dict(slide=j,original=i,part=actual["part"],evidence=ev,
                                role=(page or {}).get("role"),seconds=(page or {}).get("seconds"),
                                text=actual["text"],notes=actual["notes"],notes_part=actual["notes_part"],charts=actual["charts"],
                                slide_links=[dict(link,final=positions.get(link["target"])) for link in actual["slide_links"]]))
        deck=out/name
        shutil.copyfile(draft,deck)
    issues=["Review every rendered page, evidence, timing and exact contract before completion."]
    if any(link["final"] is None for m in mapping for link in m["slide_links"]):
        issues.append("Unresolved internal slide link. Check destination in slide show mode.")
    if missing:issues.append(f"Missing source locators on pages {missing}")
    if not plan.get("sources"):issues.append("No separate scientific source files registered.")
    report=dict(edits=records,add_notes=plan.get("add_notes",[]),
                inserted=[r["slide"] for r in mapping if not r["original"]],package_delta=diff,
                final_sha256=digest(deck),original_master_parts_unchanged=True if src else None)
    pkg.write_json(out/"evidence-map.json",mapping)
    pkg.write_json(out/"change-records.json",report)
    pkg.write_json(out/"sources.json",manifest)
    result=dict(deck=name,evidence="evidence-map.json",sources="sources.json",change_records="change-records.json",
                uncertainty=plan.get("uncertainty",[]),previews=[])
    result.update(plan.get("result",{}))
    result.update(case_id=cid,status="partial",pending_review=issues)
    absent=[k for k in fields(contract) if k and k not in result]
    if absent:issues.append("Map required contract fields manually: "+str(absent))
    pkg.write_json(out/"result.json",result)
    print("Saved",deck,"pages",len(mapping),"seconds",round(time.monotonic()-t0,2),flush=True)
    log=dict(inputs=manifest,command=sys.argv,python=sys.version,output_contract=contract,unmapped=absent,
             filename=name,audience=plan.get("audience"),seconds_budget=plan.get("seconds"))
    log.update(case_id=cid,rendered=False)
    if not skip:
        try:
            previews=render(deck,out/"preview")
            log["rendered"]=True
            log["artifacts"]={f:digest(out/f) for f in [name,"sources.json","evidence-map.json","change-records.json",*previews]}
            if "previews" not in plan.get("result",{}):result["previews"]=previews
            if "deck" in plan:
                render(src,out/"before")
                log["page_diff"]=compare(out,order)
                visible={e["slide"] for e in plan.get("edits",[]) if e.get("changes") or e.get("chart_values")}
                for r in log["page_diff"]:
                    if bool(r["bbox"])!=(r["original"] in visible):
                        issues.append(f"Inspect unexpected render diff or missing visible change on final page {r['final']}")
        except Exception as e:
            issues.append("Preview or diff incomplete: "+str(e))
    else:issues.append("Render skipped")
    log.update(seconds=round(time.monotonic()-t0,2),pending_review=issues)
    pkg.write_json(out/"run.json",log)
    pkg.write_json(out/"result.json",result)
    print(json.dumps(issues,ensure_ascii=False))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cmd=cli.add_subparsers(dest="action",required=True)
    inspect=cmd.add_parser("scan")
    inspect.add_argument("source",nargs="?",type=Path)
    inspect.add_argument("-o",type=Path)
    go=cmd.add_parser("make")
    go.add_argument("plan",type=Path)
    go.add_argument("output",type=Path)
    go.add_argument("--no-render",action="store_true")
    close=cmd.add_parser("finish")
    close.add_argument("output",type=Path)
    close.add_argument("review",type=Path)
    args=cli.parse_args()
    try:
        if args.action=="scan":
            info=scan(args.source)
            if args.o:
                with args.o.open("x",encoding="utf8") as f:json.dump(info,f,ensure_ascii=False,indent=2)
            else:print(json.dumps(info,ensure_ascii=False))
        elif args.action=="finish":finish(args.output.resolve(),args.review)
        else:build(args.plan.resolve(),args.output.resolve(),args.no_render)
    except Exception as exc:
        cli.exit(2,f"{type(exc).__name__}: {exc}\n")
