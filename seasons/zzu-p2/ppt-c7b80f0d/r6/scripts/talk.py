"""Short route from physical PDF lines to a native, reviewable seminar deck."""
import argparse
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import run_case as engine
import excerpt
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER as PH


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def positive(value, label):
    if type(value) not in (float, int) or not value > 0:
        raise ValueError("Need positive " + label)
    return value


def lines(text):
    return [s.strip() for s in text.splitlines() if s.strip()]


def columns(row):
    return [s.strip() for s in re.split(r"\s{2,}", row.strip())]


def index(work, manifest):
    for source in manifest["sources"]:
        if not source.get("text_pages_file"):
            continue
        pages = read(work / source["text_pages_file"])["pages"]
        data = []
        for p in pages:
            for number, line in enumerate(lines(p["text"]), 1):
                data.append("p{}.{}  {}".format(p["pdf_page"], number, " | ".join(columns(line))))
        (work / (source["source_id"] + ".lines.txt")).write_text("\n".join(data), encoding="utf-8")
    return {s["source_id"]: s["relative_path"] for s in manifest["sources"]}


def select(manifest, name, types):
    possible = [s for s in manifest["sources"] if Path(s["relative_path"]).suffix.lower() in types
                and (not name or name in (s["source_id"], s["relative_path"]))]
    if len(possible) != 1:
        raise ValueError("Select one actual source by relative path or ID: " + str(types))
    return possible[0]


def evidence(item, num, source, pages, role):
    p, label, quote = item[:3]
    if type(p) is not int or p not in pages:
        raise ValueError("Invalid physical page " + str(p))
    kind = "figure" if re.match(r"(?i)(fig|图)", label) else "table" if re.match(r"(?i)(tab|表)", label) else "page"
    rec = dict(evidence_id=num, source_id=source["source_id"], locator=label, pdf_page=p,
               locator_kind=kind, role=item[3] if len(item) > 3 else role,
               verification_mode="mixed" if kind != "page" else "text")
    if type(quote) is int:
        rows = lines(pages[p])
        if quote < 1 or quote > len(rows):
            raise ValueError(f"Bad nonblank line p{p}.{quote}")
        rec["line"] = quote
        quote = rows[quote-1]
    if not isinstance(quote, str) or not quote.strip() or " ".join(quote.split()) not in " ".join(pages[p].split()):
        raise ValueError(f"{num} quote not on p{p}. Check the numbered lines or use original text, without | delimiters.")
    rec["quote"] = quote
    return rec


def rect(ph):
    return [round(v/914400, 4) for v in (ph.left, ph.top, ph.width, ph.height)]


def geometry(layout, W, H, custom):
    title = [ph for ph in layout.placeholders if ph.placeholder_format.type in (PH.TITLE, PH.CENTER_TITLE)]
    if not title:
        raise ValueError("Pick an actual title + content layout, or use full plan mode")
    x, y, w, h = rect(title[0])
    top = max(.2, y+h+.06)
    bottom = H-.86
    for ph in layout.placeholders:
        if ph.placeholder_format.type in (PH.FOOTER, PH.DATE, PH.SLIDE_NUMBER) and ph.top and ph.top/914400>H*.66:
            bottom = min(bottom, ph.top/914400-.5)
    if custom:
        x, top, w, height = custom
        bottom = top + height
    else:
        bodies = [rect(p) for p in layout.placeholders if p.placeholder_format.type in (PH.BODY, PH.OBJECT)]
        if bodies:
            x, by, w, bh = max(bodies, key=lambda b:b[2]*b[3])
            top, bottom = max(top, by), min(bottom, by+bh)
    if bottom-top < 2 or w < 3 or x < 0 or x+w > W+.01 or bottom > H-.5:
        raise ValueError(f"{layout.name}: choose a wider layout or supply safe area [x,y,w,h] in inches")
    return x, top, w, bottom-top


def compile_story(work, manifest, story):
    case = manifest["case_metadata"]
    paper = select(manifest, story.get("paper"), {".pdf"})
    template = select(manifest, story.get("template"), {".pptx", ".potx"})
    p = Presentation(template["path"])
    pages = {i["pdf_page"]: i["text"] for i in read(work / paper["text_pages_file"])["pages"]}
    W, H = p.slide_width/914400, p.slide_height/914400
    cap = positive(story.get("max_slides", case.get("slide_count_limit")), "max_slides")
    budget = positive(story.get("seconds") or case.get("duration_seconds") or
                      float(case.get("duration_minutes") or 0)*60, "seconds")
    plan = dict(schema_version="paper-deck-plan/v1", case_id=manifest["case_id"], base_mode="template",
                base_source_id=template["source_id"], slide_count_limit=cap, slides=[],
                timing_plan=dict(limit_seconds=budget, allocations={}), result_fields=story.get("fields", {}),
                result_metadata={"change_records":story.get("changes") or ["Used template layouts and replaced example slides with an evidence-based talk."]},
                design={"title_font_size":30,"body_font_size":22,"citation_font_size":13,
                        "caption_font_size":14, **story.get("design", {})})
    if story.get("limits"):
        plan["result_metadata"]["uncertainties"] = story["limits"]
    plan["align_title_left"]=story.get("align_title_left",False)
    for i, item in enumerate(story["slides"], 1):
        sid = f"s{i:02d}"
        layout = item.get("layout", story.get("layout"))
        if type(layout) is not int or not 0 <= layout < len(p.slide_layouts):
            raise ValueError("Supply zero-based layout index on the first master; use full plan for other masters")
        x,y,w,h = geometry(p.slide_layouts[layout], W,H,item.get("area",story.get("area")))
        secs = positive(item["seconds"], sid+".seconds")
        plan["timing_plan"]["allocations"][sid] = secs
        refs = [evidence(r,f"{sid}e{n}",paper,pages,item.get("role","result")) for n,r in enumerate(item["refs"],1)]
        if not refs:
            raise ValueError(sid+" needs refs")
        keys = [e["evidence_id"] for e in refs]
        short = "   ·   ".join(dict.fromkeys("p. {}, {}".format(e["pdf_page"],e["locator"]) for e in refs))
        cite = Path(paper["relative_path"]).name+"   "+short
        note = item["notes"].strip()
        if not note:
            raise ValueError(sid+" needs speaking notes")
        slide = dict(slide_id=sid, claim_id=sid+"c", title=item["title"], claim=item["title"],
                     layout_index=layout, evidence=refs, citations=[cite], bullets=[], elements=[],
                     spoken=note, notes=note+"\n\n"+str(secs)+" s  |  "+cite,
                     source_bottom=round(y+h+.44,4))
        plan["slides"].append(slide)
        points=list(item.get("points",[]))
        if item.get("grid"):
            if item.get("figure") or item.get("rows"):
                raise ValueError("Use one table or figure per page")
            grid=dict(item["grid"])
            n=grid.pop("ref")
            if type(n) is not int or not 1<=n<=len(refs):
                raise ValueError("grid.ref is a local one-based index")
            ref=refs[n-1]
            grid["evidence_id"]=keys[n-1]
            rows,cells=excerpt.project(pages[ref["pdf_page"]],ref,grid)
            item=dict(item,rows=rows)
        for tag,n,body in item.get("readout",[]):
            if tag not in ("visible","table_only","unreported") or type(n) is not int or not 1<=n<=len(refs):
                raise ValueError("readout needs visible/table_only/unreported and a local reference")
            kind=refs[n-1]["locator_kind"]
            if tag=="visible" and (kind!="figure" or item.get("figure",{}).get("ref")!=n):
                raise ValueError("visible requires the actual figure on this slide")
            if tag=="table_only" and kind!="table":
                raise ValueError("table_only requires table evidence")
            point={"refs":[n],"evidence_status":tag}
            if isinstance(body,dict):
                grid_read=dict(body,evidence_id=keys[n-1])
                ref=refs[n-1]
                _,bound=excerpt.project(pages[ref["pdf_page"]],ref,grid_read)
                body=excerpt.statement(grid_read,bound,tag)
                point.update(grid=grid_read,source_cells=bound)
            point["text"]=body
            points.append(point)
        if sum(bool(item.get(k)) for k in ("figure","rows"))>1:
            raise ValueError(sid+" use full plan for combined tables and figures")
        def add(kind, name, box, ids=keys, **fields):
            a,b,c,d=box
            slide["elements"].append(dict(kind=kind,element_id=sid+name,x=a,y=b,w=c,h=d,evidence_ids=ids,**fields))
        if item.get("figure"):
            f=item["figure"]
            idx=f["ref"]
            if type(idx) is not int or not 1<=idx<=len(refs):
                raise ValueError("figure.ref is one-based")
            ref=refs[idx-1]
            if ref["locator_kind"]!="figure":
                raise ValueError(sid+" needs a figure locator")
            fw=w*f.get("share",.59) if points else w
            add("image","figure",(x,y,fw,h),[ref["evidence_id"]],source_id=paper["source_id"],
                pdf_page=ref["pdf_page"],locator=ref["locator"],bbox_normalized=f["bbox"],
                caption=f["caption"],render_dpi=f.get("dpi",220))
            x,w=x+fw+.22,w-fw-.22
        if item.get("rows"):
            slide["short_table"]=True
            rows, bindings = [], []
            for ri,row in enumerate(item["rows"],1):
                vals=[]
                for ci,v in enumerate(row,1):
                    if isinstance(v,str) and re.fullmatch(r"@\d+\.\d+",v):
                        a,b=map(int,v[1:].split("."))
                        if not 1<=a<=len(refs) or "line" not in refs[a-1] or not 1<=b<=len(columns(refs[a-1]["quote"])):
                            raise ValueError(sid+" bad source cell "+v+"; number references and fields from one")
                        v=columns(refs[a-1]["quote"])[b-1]
                        bindings.append(dict(row=ri,col=ci,evidence_id=keys[a-1],field=b))
                    vals.append(v)
                rows.append(vals)
            th=h-(min(h*.36,1.4) if points else 0)
            add("table","table",(x,y,w,th),rows=rows,caption=item["caption"],font_size=item.get("table_size",18),
                col_widths=item.get("widths",[1]*len(rows[0])),cell_sources=bindings)
            if item.get("grid"):
                slide["elements"][-1].update(grid=grid,source_cells=cells)
            y,h=y+th+.08,h-th-.08
        if points:
            ht=h/len(points)
            for j,point in enumerate(points):
                body=point if isinstance(point,str) else point["text"]
                ids=keys if isinstance(point,str) else [keys[n-1] for n in point["refs"] if 1<=n<=len(keys)]
                if not ids or (isinstance(point,dict) and len(ids)!=len(point["refs"])):
                    raise ValueError("Point refs must be local one-based indices")
                add("text","point"+str(j+1),(x,y+j*ht,w,ht-.04),ids,text=body,
                    font_size=item.get("size",21 if w<6 or item.get("rows") else 24),bold=(j==0 and len(points)>1))
                if isinstance(point,dict) and "evidence_status" in point:
                    slide["elements"][-1].update({k:point[k] for k in ("evidence_status","grid","source_cells") if k in point})
        if not slide["elements"]:
            raise ValueError(sid+" supply points, figure or rows")
    return plan


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command",choices=["index","draft","finish"])
    for k,v in dict(work="/app/work",out="/app/output",case="/input/case.json",task="/input/task.md",
                    story=None,review=None).items():
        cli.add_argument("--"+k,type=Path,default=Path(v) if v else None)
    args=cli.parse_args()
    w=args.work.resolve()
    a=SimpleNamespace(work=w,out=args.out.resolve(),plan=w/"plan.json",renderer="auto",
                      visual_review=args.review or w/"rendered_review.json")
    if args.command=="index":
        engine.command_discover(SimpleNamespace(work=w,case=args.case,task=args.task,input_dir=args.case.resolve().parent))
        manifest=read(w/"input_manifest.json")
        print(index(w,manifest))
        print("Case",manifest["case_id"],"contract",manifest.get("output_contract"))
        return 0
    if args.command=="draft":
        plan=compile_story(w,read(w/"input_manifest.json"),read(args.story or w/"story.json"))
        write(a.plan,plan)
        engine.command_build(a)
        # Save partial even when render is unavailable or the budget expires.
        code,report=engine.command_verify(a)
        print(report["summary"])
        qa=read(a.out/"qa_report.json")
        for issue in (qa["errors"]+qa["warnings"])[:12]:
            print(issue.get("slide_id",""),issue["code"],issue["message"][:250])
        a.visual_review=w/"review-pending.no-review"
        engine.command_finalize(a)
        return code
    code,result=engine.command_finalize(a)
    print(json.dumps(result,ensure_ascii=False)[:1800])
    return code


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError,IndexError,KeyError,TypeError,OSError,RuntimeError) as exc:
        sys.exit("Check selected sources and story fields: "+str(exc))

