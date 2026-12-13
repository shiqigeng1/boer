"""Compile a short, sourced method and a two-point comparison into the editable engine."""
from decimal import Decimal, InvalidOperation
from pathlib import Path
import argparse
import copy
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import abstract_tool as ga
from figure_tool import read_json, write_json, sha256_file, FigureError


def require(test, message):
    if not test:
        raise FigureError(message)


def decimal(value):
    d = Decimal(str(value).strip().replace("−", "-"))
    require(d.is_finite(), "Only finite decimal numbers are supported.")
    return d


def compile_story(job, root, work):
    """Bind only observed values. Difference is calculated from unrounded numbers."""
    source = (root / job["source"]).resolve()
    case = (root / job["case_file"]).resolve()
    case_id = ga.find_key(read_json(case), "case_id")
    digest = sha256_file(source)
    work.mkdir(parents=True, exist_ok=True)
    pages, evidence, elements = {}, {}, []
    for key in ("context","method","scope","focus","reference"):
        row = job[key]
        page = row.get("page")
        if source.suffix.lower() == ".pdf":
            require(type(page) is int and page > 0, key+" requires a 1-based PDF page.")
            if page not in pages:
                data = subprocess.run(["pdftotext","-layout","-enc","UTF-8","-f",str(page),"-l",str(page),
                                       str(source),"-"], capture_output=True,timeout=45,check=True).stdout
                file = work / f"{digest[:16]}-p{page}.txt"
                file.write_bytes(data)
                pages[page] = file.resolve()
            txt = pages[page]
        else:
            require(source.suffix.lower() in (".txt",".md",".csv",".tsv"), "Use a PDF or UTF-8 text/table.")
            txt = source
        quote = ga.normalize_text(row["quote"])
        require(quote and quote in ga.normalize_text(txt.read_text(encoding="utf-8-sig")),key+": quote missing on cited page. Check pdftotext -layout.")
        require(row["locator"].strip(), key+": give a precise table cell, figure or section.")
        if key in ("focus","reference"):
            require(row["label"].strip(), key+": blank label.")
            tokens = re.findall(r"(?<![\d.])[-−+]?\d+(?:\.\d+)?(?!\d)",quote)
            require(decimal(row["value"]) in [decimal(v) for v in tokens],key+": numeric value missing in row quote.")
        evidence[key] = dict(id=key, claim=row.get("claim") or row.get("text") or row.get("label") or " / ".join(row["steps"]),
                             locator=(f"PDF p.{page}, " if page else "")+row["locator"], source=dict(document=str(source),sha256=digest,version=job["version"]),
                             quote=quote,text_file=str(txt),element_ids=[],claim_type=row.get("kind","reported"))
    focus,ref = job["focus"],job["reference"]
    a,b = decimal(focus["value"]),decimal(ref["value"])
    lo,hi = map(decimal,job["range"])
    require(lo < hi and lo<=a<=hi and lo<=b<=hi,"Choose a common increasing range covering both observations.")
    require(focus["label"]!=ref["label"],"Direct labels must distinguish the groups.")
    unit = job["unit"].strip()
    diff_unit = job.get("difference_unit",unit).strip()
    require(unit and diff_unit and (unit!="%" or diff_unit!="%"), "State measurement and difference units. For % use percentage points.")
    delta = a-b
    display = ("+" if delta>0 else "")+format(delta,"f")
    title,scope = job["context"]["text"],job["scope"]["text"]
    methods = job["method"]["steps"]
    require(len(methods)==3 and all(isinstance(x,str) and x.strip() for x in methods),"Use three short, source-supported process labels.")
    pair=["focus","reference"]
    desc = (f"{title} "+ " → ".join(methods)+f". {focus['label']} {a:f} vs {ref['label']} {b:f} {unit}. "
            f"{focus['label']} minus {ref['label']}: {display} {diff_unit} (calculated). {scope}")
    ink,mid,accent,grey="#102E46","#3D5669","#006B65","#C5D4D9"
    width = int(job.get("width",1920))
    target = int(job.get("target",600))
    require(width%16==0 and width>=960 and 480<=target<=width, "Use a 16:9 width divisible by 16 and a target from 480 px to full width.")
    scale=width/480
    def px(x): return round(float(x)*scale,4)
    def add(eid,typ,refs,role,**args):
        for k in refs:
            evidence[k]["element_ids"].append(eid)
        elem=dict(id=eid,type=typ,evidence=refs,role=role,**args)
        elements.append(elem)
        return elem
    def text(eid,string,x,y,w,size,refs,role,fill=ink,bold=False,anchor="start",lines=1):
        return add(eid,"text",refs,role,text=string,x=px(x),y=px(y),width=px(w),size=px(size),
                   fill=fill,weight="bold" if bold else "normal",anchor=anchor,max_lines=lines,line_height=1.1)
    def line(eid,x,y,x2,y2,color,weight,refs=(),role="decorative",layer="graphics"):
        return add(eid,"line",list(refs),role,x1=px(x),y1=px(y),x2=px(x2),y2=px(y2),stroke=color,stroke_width=px(weight),layer=layer)
    def rect(eid,x,y,w,h,fill,layer="panels"):
        return add(eid,"rect",[],"decorative",x=px(x),y=px(y),width=px(w),height=px(h),fill=fill,layer=layer)
    # A single reading path. Arrows encode the documented method only.
    evidence["context"]["element_ids"].append("main-title")
    rect("title-rule",0,0,4,36,accent)
    rect("method-field",0,39,480,44,"#EAF4F3")
# Optional symbolic views of actual topology. Glyph multiplicity is illustrative.
    glyphs=job["method"].get("symbols",["none"]*3)
    require(len(glyphs)==3,"Specify three method symbols, using none where needed.")
    for i,(x,w) in enumerate(((76,125),(240,134),(404,125))):
        symbol=glyphs[i]
        midx=x-47
        def edge(num,u,v,q,r):
            line(f"method-{i}-link-{num}",midx+u,61+v,midx+q,61+r,accent,1.55,["method"],"method")
        def dot(num,u,v):
            add(f"method-{i}-site-{num}","circle",["method"],"method",cx=px(midx+u),cy=px(61+v),r=px(2.7),fill=accent)
        if symbol=="stack":
            for j in range(3):
                y=54+7*j
                add(f"method-{i}-layer-{j}","rect",["method"],"method",x=px(midx-11),y=px(y-2),
                    width=px(22),height=px(4),rx=px(1),fill=accent)
        elif symbol in ("merge","split","links"):
            for j in range(3):
                edge(j,-9,8*(j-1) if symbol!="split" else 0,9,8*(j-1) if symbol!="merge" else 0)
                if symbol!="split": dot(j,-9,8*(j-1))
                if symbol!="merge": dot(3+j,9,8*(j-1))
            if symbol=="merge": dot(6,9,0)
            elif symbol=="split": dot(6,-9,0)
            else:
                edge(3,-9,8,9,-8)
                edge(4,-9,-8,9,8)
        elif symbol=="series":
            for j in range(3): dot(j,8*(j-1),0)
        elif symbol=="vessel":
            edge(0,-9,-10,-9,10)
            edge(1,-9,10,9,10)
            edge(2,9,10,9,-10)
            edge(3,-9,-1,9,-1)
        elif symbol=="membrane":
            for j in range(4): edge(j,-6+j*4,-9,-6+j*4,9)
        else:
            require(symbol=="none","Unknown method symbol: "+symbol)
        icon=symbol!="none"
        text("stage-"+str(i),methods[i],x+14 if icon else x,47 if "\n" in methods[i] else 54, w-35 if icon else w,
             12.5,["method"],"method",accent,True,"middle",2 if "\n" in methods[i] else 1)

    for i,x in enumerate((145,309)):
        line("flow-"+str(i),x,61,x+20,61,accent,1.8,["method"],"relation")
        add("head-"+str(i),"polygon",["method"],"relation",points=[[px(x+j),px(y)] for j,y in [(15,56),(23,61),(15,66)]],fill=accent)
    text("metric",job["metric"]+"  ·  "+unit,14,92,289,12.5,["context"]+pair,"data",mid,True)
    # An interval in position, never a truncated bar. Hollow vs filled markers survive grayscale.
    x0,x1=142,374
    def pos(v): return x0+(x1-x0)*float((v-lo)/(hi-lo))
    for i,v in enumerate((lo,(lo+hi)/2,hi)):
        x=pos(v)
        line("grid-"+str(i),x,119,x,196,grey,0.8)
        text("tick-"+str(i),format(v,"f"),x,197,65,11.5,pair,"data",mid,False,"middle")
    for k,row,y,c,v in (("focus",focus,133,accent,a),("reference",ref,179,ink,b)):
        text(k+"-name",row["label"],14,y-9,118,13,[k],"entity",c,True)
        text(k+"-value","{{"+k+"}}",466,y-13,77,19,[k],"data",c,True,"end")
        line(k+"-rail",x0,y,x1,y,grey,1.25)
        add(k+"-point","circle",[k],"data",cx_data="{{"+k+"}}",cy=px(y),r=px(6.2),
            fill=c if k=="focus" else "#FFFFFF",stroke=c,stroke_width=px(2.2),layer="data")
    line("interval",pos(a),133,pos(b),179,mid,1.6,pair,"data")
    text("difference",display+" "+diff_unit,466,86,157,17,pair,"data",accent,True,"end")
    text("comparison",job.get("difference_label","top minus bottom"),465,106,153,11,pair,"data",mid,False,"end")
    rect("boundary-field",0,221,480,49,ink)
    text("boundary",scope,14,227 if "\n" in scope else 235,452,13,["scope"],"limit","#FFFFFF",True,"start",2 if "\n" in scope else 1)
    # A measured fit, with a real lower limit. Keep placements fixed across revisions.
    style=job.get("style",{"font_families":["Arial","Liberation Sans","Noto Sans CJK SC","Microsoft YaHei","DejaVu Sans"]})
    fname,fpath=ga.choose_font(style)
    values={k:dict(value=float(decimal(job[k]["value"])),format="{:."+str(max(0,-decimal(job[k]["value"]).as_tuple().exponent))+"f}",evidence=k) for k in pair}
    spec=dict(contrast_managed=True,schema_version=ga.SPEC_SCHEMA,case_id=case_id,case_file=str(case),source_version=job["version"],
              title=title,title_size=px(20),title_role="claim",title_evidence=["context"],summary=desc,style=style,
              canvas=dict(width=width,height=width*9//16,background="#FFFFFF"),panels=[],elements=elements,
              export=dict(dpi=96,shrink_scale=.5,min_font_px=px(10),min_shrink_font_px=10,target_width_px=target,min_target_font_px=10),
              probe=dict(text_id="stage-1",geometry_id="reference-point",value_id="reference-value",legend_id="reference-name"),
              values=values,evidence=list(evidence.values()),uncertainty=[scope]+job.get("uncertainty",[]),
              data_axis=dict(value_min=float(lo),value_max=float(hi),pixel_min=px(x0),pixel_max=px(x1)),
              changes=job.get("changes",["Created an editable comparison from supplied evidence."]),
              contract_values=job.get("contract_values",{}))
    specs=ga.auto_elements(spec)
    for elem in specs:
        if elem["type"]!="text": continue
        if elem["id"]=="main-title": elem.update(max_lines=1,width=width-96)
        while True:
            try:
                ga.text_layout(elem,fpath,fname)
                break
            except FigureError as exc:
                elem["size"]-=.5*scale
                if elem["size"]<max(px(10),10*width/target)-1e-5:
                    raise FigureError(elem["id"]+": shorten the phrase or use a larger custom layout.") from exc
        if elem["id"]=="main-title": spec["title_size"]=elem["size"]
        else: next(e for e in elements if e["id"]==elem["id"])["size"]=elem["size"]
    audit=dict(raw=[str(a),str(b)],labels=[focus["label"],ref["label"]],unit=unit,
               formula="focus - reference (descriptive, no significance inferred)",difference=display,
               difference_unit=diff_unit,axis=spec["data_axis"],expected_point_x=[px(pos(a)),px(pos(b))],
               source_sha256=digest,case_sha256=sha256_file(case),method_symbols=glyphs,
               symbol_note="Schematic only. Counts, links and distances do not encode quantities.")
    return spec,audit


def make(job,root,out,work,renderer,previous=None,reason=None):
    work.mkdir(parents=True,exist_ok=True)
    spec,audit=compile_story(job,root,work)
    path=work/"compiled.json"
    write_json(path,spec)
    old={}
    if previous:
        old=ga.node_snapshots(ET.parse(previous/"graphical_abstract.svg").getroot())
    ga.render(path,out,work/"probes",renderer,False)
    tree=ET.parse(out/"graphical_abstract.svg").getroot()
    result=read_json(out/"result.json")
    require(read_json(out/"graphical_abstract.validation.json")["status"]=="passed","Mechanical checks failed. Inspect validation report.")
    for name,x in zip(("focus","reference"),audit["expected_point_x"]):
        point=tree.find(".//*[@id='"+name+"-point']")
        require(abs(float(point.get("cx"))-x)<.01,"Incorrect marker mapping: "+name)
    if old:
        new=ga.node_snapshots(tree)
        allowed={"reference-name","reference-point","reference-value","interval","difference","figure-description"}
        changed={k for k in set(old)|set(new) if old.get(k)!=new.get(k)}
        require(not changed-allowed,"Unexpected change to "+str(changed-allowed))
        require("figure-description" in changed and len(changed)>1,"No visible reference update.")
        audit["revision"]=dict(reason=reason,changed_ids=sorted(changed),unchanged_ids=sorted(set(old)-changed),
                               previous=read_json(previous/"contrast.json"),previous_svg_hash=sha256_file(previous/"graphical_abstract.svg"))
    write_json(out/"contrast.json",audit)
    result["comparison_record"]="contrast.json"
    write_json(out/"result.json",result)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("job","out","work","replace"):
        parser.add_argument("--"+key,type=Path,required=key!="replace")
    parser.add_argument("--renderer",choices=["auto","browser","cairosvg"],default="auto")
    args=parser.parse_args()
    job=read_json(args.job)
    root=args.job.resolve().parent
    out,work=args.out.resolve(),args.work.resolve()
    make(job,root,out,work/"first",args.renderer)
    if args.replace:
        patch=read_json(args.replace)
        require(set(patch)=={"reference","reason"} and patch["reason"].strip(),"Only a complete reference replacement and reason are allowed.")
        revised=copy.deepcopy(job)
        revised.update(reference=patch["reference"],changes=["Reference replacement: "+patch["reason"]])
        require(decimal(revised["reference"]["value"])!=decimal(job["reference"]["value"]) or
                revised["reference"]["label"]!=job["reference"]["label"],"No-op replacement.")
        make(revised,root,out/"revised",work/"second",args.renderer,out,patch["reason"])


if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,TypeError,KeyError,InvalidOperation,subprocess.SubprocessError) as exc:
        print("Contrast error:",str(exc),file=sys.stderr)
        sys.exit(2)
