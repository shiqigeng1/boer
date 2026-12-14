"""Fit glyph footprints before routing. Coordinates are logical pixels at 100 dpi."""
import math
from collections import defaultdict
import unicodedata

def units(s):
    return sum(1.5 if unicodedata.east_asian_width(c) in "WF" else 1.25 if c in "WM@%" else 1 for c in s)

def size(node,font,scale,wrap):
    lines=wrap(node["label"],22).splitlines()
    caption=node["id"]+" · "+node["entity_type"].replace("_"," ")
    w=max(184, max(map(units,lines))*font*1.17+32, (units(caption)*max(7.2,font-2)*1.15+26)/scale)
    h=max(84, len(lines)*font*1.93+25+(max(7.2,font-2)*1.7+14)/scale)
    if node["entity_type"] in {"small_molecule","cell_type"}:
        w,h=w*1.41,h*1.52
    return math.ceil(w),math.ceil(h)

def bands(job,v,footer,wrap):
    font=float(job.get("style",{}).get("font_size_pt",10))
    scales=defaultdict(lambda:1)
    for mapping in v["mappings"].values():
        if mapping["aesthetic"]=="size":
            for entry in mapping["entries"]:
                for n in entry["targets"]:
                    scales[n]=entry["aesthetic_value"]
    dims={n:size(a,font,scales[n],wrap) for n,a in v["nodes"].items()}
    mode=v.get("attempt",0)
    limit=(3,6,2,1)[mode]
    groups=defaultdict(list)
    for n,a in v["nodes"].items():
        groups[a["compartment"],a["rank"]].append(n)
    slots=defaultdict(list)
    widths=defaultdict(float)
    split=[]
    for (band,rank),ids in sorted(groups.items()):
        ids.sort(key=lambda n:(v["nodes"][n].get("order",0),n))
        cap=1 if v["compartments"][band].get("kind")=="membrane" else limit
        count=math.ceil(len(ids)/cap)
        if count>1:
            split.append(dict(band=band,rank=rank,columns=count))
        for j in range(count):
            key=(rank,j)
            # Interleave for equally populated columns.
            for n in ids[j::count]:
                slots[band,key].append(n)
                widths[key]=max(widths[key],dims[n][0]*scales[n])
    gap=(305,455,380,255)[mode]*max(1,font/11)
    labels=max(units(c["label"]) for c in v["compartments"].values())*font*1.14+50
    gutter=max(86,labels if any(c.get("kind")=="membrane" for c in v["compartments"].values()) else 86)
    needed=sum(widths.values())+gap*(len(widths)-1)+gutter+98
    width=math.ceil(max(1320,needed,labels+80,font*128))
    left=gutter+(width-needed)/2
    centers={}
    for key,w in sorted(widths.items()):
        centers[key]=left+w/2
        left+=w+gap
    # A true many-to-one fan can use the complete transverse dimension.
    # Keep source order. Requested scientific ranks and evidence stay untouched.
    links=list(v["edges"].values())
    tails=[e for e in links if all(t["source"]!=e["target"] for t in links)]
    tail=None
    if len(tails)==1 and len(links)>=3:
        final=tails[0]
        if all(e["target"]==final["source"] for e in links if e is not final):
            zones=[v["nodes"][n]["compartment"] for n in (next(e["source"] for e in links if e is not final),final["source"],final["target"])]
            z=[v["compartments"][c]["order"] for c in zones]
            if z[0]<z[1]<z[2] or z[0]>z[1]>z[2]:
                tail=final["target"]
                links=[e for e in links if e is not final]
    sinks={e["target"] for e in links}
    origins={e["source"] for e in links}
    if len(sinks)==1 and len(origins)==len(links)==len(v["nodes"])-1-int(tail is not None) and len(origins)>=2 and mode==0 and not any(c.get("kind")=="membrane" for c in v["compartments"].values()):
        hub=next(iter(sinks))
        hc=v["nodes"][hub]["compartment"]
        ids=[n for n in v["nodes"] if n in origins]
        ids.sort(key=lambda n:(v["nodes"][n]["rank"],v["nodes"][n].get("order",0)))
        sc=v["nodes"][ids[0]]["compartment"]
        if all(v["nodes"][n]["compartment"]==sc for n in ids):
            if sc!=hc:
                step=max(314,max(dims[n][0]*scales[n]+62 for n in ids))
                width=math.ceil(max(1320,labels+80,step*len(ids)+84,max(dims[n][0]*scales[n]+84 for n in dims)))
                slots={(sc,i):[n] for i,n in enumerate(ids)}
                slots[hc,"hub"]=[hub]
                if tail is not None: slots[v["nodes"][tail]["compartment"],"hub"]=[tail]
                centers={i:width/2+(i-(len(ids)-1)/2)*step for i in range(len(ids))}
                centers["hub"]=width/2
                split=[dict(band=sc,columns=len(ids),mode="transverse fan")]
            elif len(ids)<=6:
                slots={(sc,0):ids,(hc,1):[hub]}
                a=max(dims[n][0]*scales[n] for n in ids)
                b=dims[hub][0]*scales[hub]
                width=math.ceil(max(1320,a+b+794,labels+80))
                centers={0:105+a/2,1:width-115-b/2}
                split=[]
    ranges,positions={},{}
    top=138
    for c in sorted(v["compartments"].values(),key=lambda a:a["order"]):
        cid=c["id"]
        mem=c.get("kind")=="membrane"
        cols={k:g for (b,k),g in slots.items() if b==cid}
        pad=12 if mem else (76,106,90,100)[mode]
        between=(79,94,103,80)[mode]
        hs={k:sum(dims[n][1]*scales[n] for n in group)+between*(len(group)-1) for k,group in cols.items()}
        body=max(130 if mem else 176,max(hs.values(),default=0))
        band_h=math.ceil(body+2*pad+(0 if mem else 36))
        ranges[cid]=(top,top+band_h)
        for key,group in cols.items():
            y=top+pad+(0 if mem else 36)+(body-hs[key])/2
            for n in group:
                w,h=dims[n]
                if mem:
                    h=body/scales[n]
                    y=top+pad
                positions[n]=dict(x=centers[key],y=y+h*scales[n]/2,width=w,height=h)
                y+=h*scales[n]+between
        top+=band_h
    height=top+footer
    for xy in positions.values():
        xy["y"]=height-xy["y"]
    v["split"]=split
    return dict(positions=positions,width=width,height=height,band_ranges=ranges,warnings=[],routing_mode="ranked")

def check(fig,ax,layout,v,artists,arrows,labels):
    from matplotlib.transforms import Bbox
    renderer=fig.canvas.get_renderer()
    def box(a):
        return a.get_window_extent(renderer)
    def as_list(b):
        return [round(float(i),3) for i in b.extents]
    def assert_inside(b,c,why):
        if not c.contains(*b.min) or not c.contains(*b.max):
            raise ValueError(why)
    result=dict(nodes={},edges={},splits=v.get("split",[]))
    seen=[]
    for n,g in artists.items():
        p=g["patch"]
        b=box(p)
        zone=v["nodes"][n]["compartment"]
        lo,hi=layout["band_ranges"][zone]
        region=Bbox.from_extents(16,layout["height"]-hi,layout["width"]-16,layout["height"]-lo)
        assert_inside(b.padded(p.get_linewidth()*fig.dpi/144),region,"Outside band: "+n)
        for key in ("label","type_label"):
            text=box(g[key]).padded(1)
            assert_inside(text,b,"Caption escapes node: "+n)
            if not all(p.contains_point((x,y)) for x in (text.x0,text.x1) for y in (text.y0,text.y1)):
                raise ValueError("Caption near curved boundary: "+n)
        if b.count_overlaps(seen):
            raise ValueError("Node overlap: "+n)
        seen.append(b)
        result["nodes"][n]=dict(band=zone,glyph=as_list(b),label=as_list(box(g["label"])),caption=as_list(box(g["type_label"])))
    for k,a in arrows.items():
        e=v["edges"][k]
        route=a.get_transform().transform_path(a.get_path())
        if route.codes is not None:
            keep=route.codes!=79
            route=type(route)(route.vertices[keep],route.codes[keep])
        if e["relation"]=="inhibition" and route.intersects_bbox(box(artists[e["target"]]["patch"]).padded(2),filled=False):
            raise ValueError("Inhibition endpoint touches its target: "+k)
        for n,g in artists.items():
            if n not in (e["source"],e["target"]) and route.intersects_bbox(box(g["patch"]).padded(3),filled=False):
                raise ValueError("Blocked route: "+k+" "+n)
        for text in ax.texts:
            if text.get_text().strip() and route.intersects_bbox(box(text).padded(1.5),filled=False):
                raise ValueError("Obscured label on "+k)
        result["edges"][k]=dict(bounds=as_list(route.get_extents()),label=as_list(box(labels[k])))
    return result

