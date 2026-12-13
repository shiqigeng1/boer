"""Physical-size relation panels for a narrow journal column. Units are printer points."""
import re
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from matplotlib import pyplot as plt
from matplotlib.patches import Rectangle, Polygon, Circle
from matplotlib.backends.backend_agg import RendererAgg
from matplotlib.font_manager import FontProperties

INK="#142D3F"
MUTED="#3D5667"
NS="{http://www.w3.org/2000/svg}"
TAGS={"supported_direction":"Supported direction","author_hypothesis":"Author hypothesis",
      "observed_association":"Observed association"}

def encode(edge, style):
    arrow,color,dash,rings=style(edge)
    end={"-|>":"filled","->":"open","-[":"bar","-":"plain"}[arrow]
    if rings:
        end="rings" if edge["direction"]=="undetermined" else "ring"
    # Do not allow the baseline bracket wings to look like arrowheads.
    return dict(end=end,color=color,dash=dash,claim=edge["claim_status"],relation=edge["relation"],directness=edge.get("directness","not_determined"))

def cite(items):
    return " · ".join(dict.fromkeys(r["source_id"]+" "+r["locator"] for r in items))

def panel_data(job,style,relations):
    nodes={v["id"]:v for v in job["nodes"]}
    zones={v["id"]:v for v in job["compartments"]}
    out=[]
    for e in job["edges"]:
        pair=[nodes[e[k]] for k in ("source","target")]
        symbol=encode(e,style)
        info=e.get("label") or relations[e["relation"]]
        if e.get("site") and e["site"] not in info:
            info+=" "+e["site"]
        qualifier=[]
        if e.get("directness")=="indirect":
            qualifier.append("indirect")
        missing=e.get("unresolved_aspects",[])
        if missing:
            qualifier.append(", ".join(missing)+" unresolved")
        out.append(dict(edge=e["id"],source=e["source"],target=e["target"],symbol=symbol,
            label=info,qualifier=" · ".join(qualifier),nodes=[dict(id=n["id"],label=n["label"],
                kind=n["entity_type"].replace("_"," "),where=zones[n["compartment"]]["label"]
                if zones[n["compartment"]].get("kind")!="unresolved" else ("location unresolved" if n["entity_type"] not in ("process","other") else ""),
                refs=sorted({r["source_id"] for r in n["evidence"]+n.get("localization_evidence",[])})) for n in pair],
            contexts=[dict(id=c["id"],label=c["label"],source=c["source_id"],locator=c["display_locator"],
                      cited=cite(c["evidence"])) for c in e.get("scope_contexts",[])],
            cite=cite(e["evidence"])))
    return out

def make(job, directory, stem, font, style, relations):
    records=panel_data(job,style,relations)
    if not records:
        return []
    result=[]
    measure=RendererAgg(100,100,144)
    for mm,columns in ((85,1),(178,2)):
        w=mm*72/25.4
        margin=6
        gutter=9
        cw=(w-2*margin-gutter*(columns-1))/columns
        boxes=(cw-44)/2
        def wrap(t,limit,size,bold=False,italic=False):
            prop=FontProperties(family=font,size=size,weight="bold" if bold else "normal",
                                style="italic" if italic else "normal")
            def fits(s):
                return measure.get_text_width_height_descent(s,prop,False)[0]/2<=limit-5
            lines=[]
            for s in str(t).splitlines():
                line=""
                for word in s.split():
                    joined=(line+" "+word).strip()
                    if fits(joined):
                        line=joined
                        continue
                    if line:
                        lines.append(line)
                    line=word
                    while len(line)>1 and not fits(line):
                        cut=next((j for j in range(len(line)-1,0,-1) if fits(line[:j])),1)
                        if len(line)-cut<4:
                            cut=(len(line)+1)//2
                        for j in range(cut,max(2,cut//2),-1):
                            if line[j-1] in "/-_":
                                cut=j
                                break
                        lines.append(line[:cut])
                        line=line[cut:]
                if line:
                    lines.append(line)
            return lines
        def mark(ax,x,y,length,s,gid):
            col=s["color"]
            end=s["end"]
            pad=4 if end in ("filled","open") else 0
            ax.plot([x,x+length-pad],[y,y],color=col,lw=1.5,ls=s["dash"],gid=gid,solid_capstyle="butt")
            right=x+length
            if pad:
                ax.add_patch(Polygon([(right-5,y-3),(right,y),(right-5,y+3)],closed=end=="filled",
                                     facecolor=col if end=="filled" else "none",edgecolor=col,lw=1.25,gid=gid+"-end"))
            elif end=="bar":
                ax.plot([right,right],[y-5,y+5],color=col,lw=1.7,gid=gid+"-end")
            elif end.startswith("ring"):
                for j,c in enumerate([right,x] if end=="rings" else [right]):
                    ax.add_patch(Circle((c,y),2.4,facecolor="white",edgecolor=col,lw=1.3,gid=gid+"-ring"+str(j)))

        def label(x,y,lines,size,color=INK,bold=False,align="left",italic=False,gid=None):
            for i,t in enumerate(lines):
                ax.text(x,y+size*.9,t,fontsize=size,color=color,weight="bold" if bold else "normal",
                        style="italic" if italic else "normal",ha=align,va="baseline",parse_math=False,
                        gid=(gid+"-"+str(i)) if gid else None)
                y+=size*1.47
            return y
        def card(r,x,y,draw):
            e=r["edge"]
            s=r["symbol"]
            if draw:
                ax.add_patch(Rectangle((x,y),cw,2,color=s["color"],lw=0,gid="rule-"+e))
            y+=5
            def row(txt,size,b=False,c=INK,gid=None):
                nonlocal y
                lines=wrap(txt,cw-4,size,b)
                if draw:
                    label(x+1,y,lines,size,c,b,gid=gid)
                y+=len(lines)*size*1.47+1.7
            row(e+"   /   "+TAGS[s["claim"]]+"   ·   "+s["relation"],8.2,True,INK,"claim-"+e)
            nd=[]
            for n in r["nodes"]:
                fs=8.5
                for fs in (8.5,8,7.6,7.2):
                    if all(len(wrap(word,boxes-4,fs,True,n["kind"]=="gene"))==1 for word in n["label"].split()):
                        break
                nd.append((wrap(n["label"],boxes-4,fs,True,n["kind"]=="gene"),
                           wrap(n["id"]+" · "+n["kind"],boxes-6,7.2),
                           wrap(n["where"],boxes-6,7.2),fs))
            bh=max(7+(len(a)*fs+len(b)*7.2+len(c)*7.2)*1.47 for a,b,c,fs in nd)
            if draw:
                for j,(a,b,c,fs) in enumerate(nd):
                    left=x+j*(cw-boxes)
                    nid="pair-"+e+"-"+str(j)
                    ax.add_patch(Rectangle((left,y),boxes,bh,facecolor="#EFF5F5",edgecolor="#9BAFB4",lw=.55,gid=nid))
                    mid=left+boxes/2
                    yy=label(mid,y+3+(bh-7-(len(a)*fs+len(b)*7.2+len(c)*7.2)*1.47)/2,a,fs,INK,True,"center",r["nodes"][j]["kind"]=="gene",nid+"-label")
                    yy=label(mid,yy+.7,b,7.2,MUTED,False,"center")
                    label(mid,yy,c,7.2,MUTED,False,"center")
                mark(ax,x+boxes+4,y+bh/2,36,s,"arrow-"+e)
            y+=bh+3
            row(r["label"]+("  ·  "+r["qualifier"] if r["qualifier"] else ""),7.7,False,INK,"relation-"+e)
            for i,ctx in enumerate(r["contexts"]):
                pointer=ctx["source"]+" "+ctx["locator"]
                # Keep complete context references in the SVG binding and ledger.
                # Print only the selected locator next to the condition.
                row(ctx["id"]+"   "+ctx["label"]+"  ["+pointer+"]",7.4,False,MUTED,"condition-"+e+"-"+str(i))
            if not r["contexts"]:
                row("Evidence   "+r["cite"],7.2,False,MUTED,"ref-"+e)
            else:
                extra=sorted({ref["source_id"] for ref in next(edge for edge in job["edges"] if edge["id"]==e)["evidence"]}
                             -{ctx["source"] for ctx in r["contexts"]})
                if extra:
                    row("Additional evidence   "+", ".join(extra)+"  /  "+e,7.2,False,MUTED,"ref-"+e)
            return y+6
        title=wrap(job.get("figure",{}).get("title","Evidence-bound pathway"),w-2*margin,11,True)
        sub=wrap(str(mm)+" mm   ·   Same ID = same entity",w-2*margin,7.3)
        if job.get("data_mappings"):
            sub+=wrap("Values and quantitative encodings are on the topology sheet.",w-2*margin,7.3)
        top=9+len(title)*11*1.47+len(sub)*7.3*1.47+6
        # Each page carries the exact keys in use. Keys and marks call the same drawing function.
        def keys(rows,y,draw):
            used={}
            for r in rows:
                s=r["symbol"]
                code=json.dumps(s,sort_keys=True)
                if code not in used:
                    used[code]=(s,[])
                used[code][1].append(r["edge"])
            if draw:
                label(margin,y,["Key   /   edge IDs link to the source ledger"],7.6,INK,True)
            y+=13
            for j,(s,ids) in enumerate(used.values()):
                txt=s["relation"]+" · "+TAGS[s["claim"]]+"  ["+", ".join(ids)+"]"
                if s["dash"]=="solid": txt+=" · solid"
                elif s["claim"]=="author_hypothesis": txt+=" · long dashes"
                elif s["dash"][1][0]==1: txt+=" · dotted, "+("directness unresolved" if s["directness"]=="not_determined" else "qualified")
                else: txt+=" · dashed, unresolved"
                lines=wrap(txt,w-2*margin-42,7.2)
                if draw:
                    mark(ax,margin+1,y+4,32,s,"key-"+str(j))
                    label(margin+40,y,lines,7.2,MUTED,gid="key-text-"+str(j))
                y+=max(14,len(lines)*7.2*1.47+3)
            return y+4
        def layout(rows,draw=False):
            y=top
            for i in range(0,len(rows),columns):
                y=max(card(r,margin+j*(cw+gutter),y,draw) for j,r in enumerate(rows[i:i+columns]))
            return keys(rows,y,draw)
        sheets=[]
        rows=[]
        for r in records:
            if rows and layout(rows+[r])>701:
                sheets.append(rows)
                rows=[]
            rows.append(r)
        if rows:
            sheets.append(rows)
        for page,rows in enumerate(sheets,1):
            name=f"{stem}.{mm}mm-{page}"
            height=math.ceil(layout(rows))
            if height>1400:
                raise ValueError("One relation is too tall. Shorten display labels while retaining full evidence.")
            fig=plt.figure(figsize=(w/72,height/72),dpi=144,facecolor="white")
            ax=fig.add_axes([0,0,1,1])
            ax.set_xlim(0,w)
            ax.set_ylim(height,0)
            ax.axis("off")
            y=label(margin,5,title,11,INK,True,gid="title")
            label(margin,y+2,sub,7.3,MUTED)
            layout(rows,True)
            try:
                fig.canvas.draw()
                b=[t.get_window_extent() for t in ax.texts]
                for i,bx in enumerate(b):
                    if not fig.bbox.contains(*bx.min) or not fig.bbox.contains(*bx.max) or bx.count_overlaps(b[:i]):
                        raise ValueError(f"{name}: text bounds conflict near {ax.texts[i].get_text()} {bx.bounds} {fig.bbox.bounds} {[ax.texts[z].get_text() for z in range(i) if b[z].overlaps(bx)]}")
                for ext in ("svg","png","pdf"):
                    fig.savefig(directory/(name+"."+ext),dpi=300,metadata={"Date":None} if ext=="svg" else None)
            finally:
                plt.close(fig)
            svg=directory/(name+".svg")
            root=ET.parse(svg).getroot()
            groups={e.get("id"):e for e in root.iter() if e.get("id")}
            for r in rows:
                g=groups["arrow-"+r["edge"]]
                g.set("data-source",r["source"])
                g.set("data-target",r["target"])
                g.set("data-claim",r["symbol"]["claim"])
                g.set("data-evidence",r["cite"])
                g.set("data-scope",json.dumps(r["contexts"],ensure_ascii=False))
            ET.register_namespace("",NS[1:-1])
            ET.register_namespace("xlink","http://www.w3.org/1999/xlink")
            ET.ElementTree(root).write(svg,encoding="utf-8",xml_declaration=True)
            result.append(dict(name=name,mm=mm,height_pt=height,dpi=300,min_font_pt=7.2,edges=rows))
    return result

