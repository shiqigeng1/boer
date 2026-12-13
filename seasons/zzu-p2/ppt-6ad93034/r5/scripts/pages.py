"""Create pages and notes on the actual masters; preserve untouched OPC parts."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from io import BytesIO
from PIL import Image
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.enum.shapes import PP_PLACEHOLDER as PH
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.enum.chart import XL_CHART_TYPE
from pptx.chart.data import CategoryChartData
from pptx.parts.slide import SlidePart
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from lxml import etree as ET
from parts import slide_parts

TEXT = (PH.OBJECT, PH.BODY, PH.SUBTITLE)
MEDIA = (PH.OBJECT, PH.PICTURE, PH.CHART, PH.TABLE, PH.BODY, PH.BITMAP)
TITLES = (PH.TITLE, PH.CENTER_TITLE)
META = ("ppt/presentation.xml", "ppt/_rels/presentation.xml.rels", "[Content_Types].xml")


def layouts(p):
    return [(i, j, l) for i, m in enumerate(p.slide_masters) for j, l in enumerate(m.slide_layouts)]


def coords(sh):
    return tuple(int(x or 0) for x in (sh.left, sh.top, sh.width, sh.height))


def describe(path):
    p = Presentation(str(path)) if path else Presentation()
    return {"size_inches": [round(x / 914400, 3) for x in (p.slide_width, p.slide_height)],
            "layouts": [{"layout": [i,j], "name": l.name,
                         "slots": [[s.placeholder_format.idx, s.placeholder_format.type.name,
                                    *[round(x/914400, 2) for x in coords(s)]]
                                   for s in l.placeholders]} for i,j,l in layouts(p)],
            "slide_layouts": [s.slide_layout.name for s in p.slides]}


def pick(p, spec):
    options = layouts(p)
    if "layout" in spec or "layout_name" in spec:
        match = [l for i,j,l in options if spec.get("layout",[i,j]) == [i,j]
                 and spec.get("layout_name",l.name) == l.name]
        if len(match) != 1:
            raise ValueError("layout must match once; supply layout:[master,layout] from scan")
        return match[0]
    visual = any(k in spec for k in ("figure","table","chart"))
    def score(item):
        types = [s.placeholder_format.type for s in item[2].placeholders]
        body = sum(t in TEXT for t in types)
        need = int(bool(spec.get("bullets"))) + int(visual)
        return (any(t in TITLES for t in types), (PH.CENTER_TITLE in types) == (spec.get("role")=="title"),
                -abs(body-need), body>=need, -len(types))
    return max(options,key=score)[2]


def put(shape, lines, size=None):
    tf=shape.text_frame
    tf.clear()
    tf.word_wrap=True
    for i,line in enumerate(lines):
        par=tf.add_paragraph() if i else tf.paragraphs[0]
        par.text=str(line)
        if size:
            par.font.size=Pt(size)
    return shape


def explicit_box(spec,key):
    box=spec.get("boxes",{}).get(key)
    return tuple(Inches(n) for n in box) if box is not None else None


def title_style(slide):
    """Read only uniform local formatting; never copy links, fields or text."""
    source=slide.shapes.title
    if source is None or source.placeholder_format.type!=PH.TITLE:
        return None
    par=source.text_frame.paragraphs[0]
    styles=[]
    for run in par.runs:
        if not run.text.strip():continue
        prop=run._r.find(qn("a:rPr"))
        if prop is None:return None
        attrs=tuple((k,prop.get(k)) for k in ("b","i","sz") if prop.get(k) is not None)
        children=tuple(ET.tostring(e,method="c14n",exclusive=True) for e in prop
                       if e.tag in (qn("a:solidFill"),qn("a:latin"),qn("a:ea"),qn("a:cs")))
        styles.append((par.alignment,attrs,children))
    return styles[0] if styles and len(set(styles))==1 else None


def draw(sl, spec, p, base, style):
    W,H=p.slide_width,p.slide_height
    slots={s.placeholder_format.idx:s for s in sl.placeholders}
    occupied=[]
    def reserve(box,label):
        x,y,w,h=box
        if min(x,y)<-100 or min(w,h)<=0 or x+w>W+100 or y+h>H+100:
            raise ValueError(f"{label} outside page or empty: {box}")
        for other,(a,b,c,d) in occupied:
            if min(x+w,a+c)-max(x,a)>Pt(1) and min(y+h,b+d)-max(y,b)>Pt(1):
                raise ValueError(f"{label} overlaps {other}; select other slots or boxes")
        occupied.append((label,box))
        return box
    def slot(key,types,idx,skip=()):
        if idx is not None:
            if explicit_box(spec,key) or idx not in slots or slots[idx].placeholder_format.type not in types:
                raise ValueError(f"missing, reused or incompatible {key} slot {idx}")
            return slots.pop(idx)
        if explicit_box(spec,key):return None
        for i,s in slots.items():
            if i not in skip and s.placeholder_format.type in types:
                return slots.pop(i)
    def fill(key,s,fallback,lines,pt):
        box=reserve(coords(s) if s is not None else explicit_box(spec,key) or fallback,key)
        if s is None:
            s=sl.shapes.add_textbox(*box)
            s.name=key
        put(s,lines,pt)
        return s
    allowed={"after","role","claim","layout","layout_name","speaker_notes","evidence","bullets","title_from",
             "table","chart","figure","body_placeholder_idx","visual_idx","evidence_placeholder_idx",
             "boxes","caption","title_pt","body_pt","table_pt","seconds","notes_only_source","widths"}
    if set(spec)-allowed:
        raise ValueError(f"unknown page keys: {set(spec)-allowed}")
    if not all(str(spec.get(k) or "").strip() for k in ("claim","speaker_notes","evidence")):
        raise ValueError("new slide needs claim, speaker_notes and evidence")
    visual=[k for k in ("table","figure","chart") if k in spec]
    if len(visual)>1:raise ValueError("one main visual per new page")
    lines=spec.get("bullets",[])
    if not isinstance(lines,list):raise ValueError("bullets must be an array")
    title=slot("title",TITLES,None)
    heading=fill("title",title,(int(.05*W),int(.04*H),int(.9*W),int(.15*H)),
                 [spec["claim"]],spec.get("title_pt",None if title is not None else 30))
    if style and spec.get("role")!="title":
        alignment,attrs,children=style
        for para in heading.text_frame.paragraphs:
            if alignment is not None:para.alignment=alignment
            for run in para.runs:
                prop=run._r.get_or_add_rPr()
                for key,value in attrs:
                    if key!="sz" or "title_pt" not in spec:prop.set(key,value)
                for xml in children:prop.append(ET.fromstring(xml))
    vi=spec.get("visual_idx")
    ei=spec.get("evidence_placeholder_idx")
    bi=spec.get("body_placeholder_idx")
    body=slot("body",TEXT,bi,(ei,vi)) if lines else None
    media=slot("visual",MEDIA,vi,(ei,)) if visual else None
    source=slot("evidence",TEXT,ei) if ei is not None else None
    split=bool(visual and lines and (body is None or media is None)
               and not explicit_box(spec,"body") and not explicit_box(spec,"visual"))
    if split and (bi is not None or vi is not None):
        raise ValueError("not enough slots; choose a two-column layout or supply boxes")
    def area(a,b):
        return (int(a*W),int(.25*H),int(b*W),int(.58*H))
    if split:
        for sh in (media,body):
            if sh is not None:sh._element.getparent().remove(sh._element)
        media=body=None
    if (not lines and bi is not None) or (not visual and vi is not None):
        raise ValueError("unused body or visual index")
    if lines:
        fill("body",body,area(.63,.32) if split else area(.05,.90),lines,
             spec.get("body_pt",20 if visual else 23) if spec.get("role")!="title" else spec.get("body_pt"))
    if visual:
        rect=coords(media) if media is not None else explicit_box(spec,"visual") or area(.05,.55 if split else .90)
        if media is not None:
            media._element.getparent().remove(media._element)
        x,y,w,h=reserve(rect,"visual")
        if "table" in spec:
            rows=spec["table"]
            if not rows or not rows[0] or len({len(r) for r in rows})!=1:
                raise ValueError("rectangular table with heading row required")
            th=min(h,Pt(46)*len(rows))
            t=sl.shapes.add_table(len(rows),len(rows[0]),x,y,w,th).table
            widths=spec.get("widths",[1]*len(rows[0]))
            if len(widths)!=len(rows[0]) or min(widths)<=0:raise ValueError("invalid widths")
            for j,n in enumerate(widths):t.columns[j].width=int(w*n/sum(widths))
            for i,row in enumerate(rows):
                for j,v in enumerate(row):
                    cell=t.cell(i,j)
                    cell.text=str(v)
                    cell.vertical_anchor=MSO_ANCHOR.MIDDLE
                    par=cell.text_frame.paragraphs[0]
                    par.alignment=PP_ALIGN.CENTER
                    par.font.size=Pt(spec.get("table_pt",17))
                    par.font.bold=i==0
        elif "figure" in spec:
            file=base/spec["figure"]["path"]
            with Image.open(file) as im:
                ratio=min(w/im.width,h/im.height)
                a,b=round(im.width*ratio),round(im.height*ratio)
            sl.shapes.add_picture(str(file),x+(w-a)//2,y+(h-b)//2,a,b)
        else:
            v=spec["chart"]
            data=CategoryChartData()
            data.categories=[str(x) for x in v["categories"]]
            for label,values in v["series"].items():
                if len(values)!=len(data.categories):raise ValueError("category/value count mismatch")
                data.add_series(label,values,number_format=v.get("format","General"))
            typ={"column":XL_CHART_TYPE.COLUMN_CLUSTERED,"line":XL_CHART_TYPE.LINE_MARKERS,
                 "bar":XL_CHART_TYPE.BAR_CLUSTERED}[v.get("kind","column")]
            chart=sl.shapes.add_chart(typ,x,y,w,h,data).chart
            chart.has_title=True
            chart.chart_title.text_frame.text=v["title"]
            chart.has_legend=len(v["series"])>1
            chart.plots[0].has_data_labels=v.get("labels",True)
    if not spec.get("notes_only_source"):
        bottom=max(y+h for k,(x,y,w,h) in occupied)
        label=spec.get("caption") or spec["evidence"]
        fill("evidence",source,(int(.05*W),max(int(.87*H),bottom+Pt(2)),int(.9*W),int(.055*H)),[label],12)
    sl.notes_slide.notes_text_frame.text=spec["speaker_notes"]+"\n"+spec["evidence"]


def compose(src,dest,plan,base):
    """Add uniquely named parts without Slides' eager renumbering of old slides."""
    p=Presentation(str(src)) if src else Presentation()
    listing=p._element.get_or_add_sldIdLst()
    if "template" in plan and len(listing):
        if not plan.get("discard_examples"):
            raise ValueError("template has example slides; confirm discard_examples or use deck")
        if any(
                e.tag.endswith(("}custShowLst","}sectionLst")) for e in p._element.iter()):
            raise ValueError("remove custom shows/sections explicitly before discarding examples")
        for item in list(listing):
            p.part.drop_rel(item.rId)
            listing.remove(item)
    old=list(listing)
    index={n:[] for n in range(len(old)+1)}
    for k in plan.get("add_notes",[]):
        i=k["slide"]
        if not 1<=i<=len(old):raise ValueError("bad notes slide")
        sl=p.part.related_part(old[i-1].rId).slide
        if sl.has_notes_slide:raise ValueError("use notes_changes for existing notes")
        sl.notes_slide.notes_text_frame.text=k["text"]
    for page in plan.get("slides",[]):
        pos=page.get("after",len(old))
        if pos not in index:raise ValueError("after refers to an original slide or 0")
        layout=pick(p,page)
        part=SlidePart.new(p.part.package.next_partname("/ppt/slides/slide%d.xml"),p.part.package,layout.part)
        rid=p.part.relate_to(part,RT.SLIDE)
        sl=part.slide
        sl.shapes.clone_layout_placeholders(layout)
        item=listing.add_sldId(rid)
        style=None
        if "title_from" in page:
            ref=page["title_from"]
            if ref!=0:
                if not 1<=ref<=len(old):raise ValueError("bad title_from page")
                style=title_style(p.part.related_part(old[ref-1].rId).slide)
                if not style:raise ValueError("no uniform title styling on reference slide")
        elif 0<pos<len(old):
            left,right=[title_style(p.part.related_part(s.rId).slide) for s in old[pos-1:pos+1]]
            if left==right:style=left
        draw(sl,page,p,base,style)
        index[pos].append((item,page))
    order=[]
    for i in index:
        if i:
            listing.append(old[i-1])
            order.append((i,None))
        for item,page in index[i]:
            listing.append(item)
            order.append((None,page))
    stream=BytesIO()
    p.save(stream)
    if not src:
        dest.write_bytes(stream.getvalue())
        return order
    with ZipFile(src) as original,ZipFile(stream) as shadow,ZipFile(dest,"w",ZIP_DEFLATED) as output:
        names=set(original.namelist())
        mutable=set(META)
        for k in plan.get("add_notes",[]):
            part=Path(slide_parts(original)[k["slide"]-1])
            mutable.add(f"{part.parent.as_posix()}/_rels/{part.name}.rels")
        if "template" in plan:
            for key in shadow.namelist():
                use_old=key in names and key.startswith(("ppt/slideMasters/","ppt/slideLayouts/","ppt/theme/"))
                output.writestr(key, original.read(key) if use_old else shadow.read(key))
        else:
            for key in names:
                output.writestr(key,shadow.read(key) if key in mutable else original.read(key))
            for key in sorted(set(shadow.namelist())-names):
                output.writestr(key,shadow.read(key))
    return order
