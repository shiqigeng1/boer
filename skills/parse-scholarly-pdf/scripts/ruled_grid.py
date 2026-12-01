"""Recover closed rectangular cells from Poppler/Cairo strokes, without Python PDF libraries."""
from collections import defaultdict
from pathlib import Path
import re
import tempfile
import xml.etree.ElementTree as ET

from layout import join_words
from pdf_elements import aligned_edges, populate_table, table_from_rectangles


def visible_rule_fill(node, style):
    """A light page background, clipping mask or invisible shape is not an ink rule."""
    fields=dict(s.strip().split(":",1) for s in style.split(";") if ":" in s)
    color=fields.get("fill",node.get("fill","black")).strip().lower()
    for prop in ("fill-opacity","opacity"):
        if re.fullmatch(r"0(?:\.0*)?%?",fields.get(prop,node.get(prop,"1")).strip()):
            return False
    if color in {"black","gray","grey"}:
        return True
    if re.fullmatch(r"#[0-9a-f]{3}(?:[0-9a-f]{3})?",color):
        digits=color[1:]
        if len(digits)==3:
            digits="".join(c+c for c in digits)
        return max(int(digits[i:i+2],16) for i in (0,2,4))<=160
    rgb=re.fullmatch(r"rgb\(\s*(\d+(?:\.\d+)?%?)\s*,\s*(\d+(?:\.\d+)?%?)\s*,\s*(\d+(?:\.\d+)?%?)\s*\)",color)
    return bool(rgb and all(float(v.rstrip("%")) <= (63 if v.endswith("%") else 160) for v in rgb.groups()))


def segments(root, filled_bars=None):
    # Cairo emits page-space matrices and absolute M/L paths. Skip unsupported
    # transforms, curves, font outlines, and clipping definitions.
    number = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
    horizontal, vertical = [], []
    def walk(node, parent):
        tag = node.tag.rsplit("}",1)[-1]
        if tag in ("defs", "symbol", "clipPath", "mask"):
            return
        a,b,c,d,e,f = parent
        tr = node.get("transform","")
        if tr:
            if not re.fullmatch(r"matrix\([^()]+\)",tr):
                return
            vals = list(map(float,re.findall(number,tr)))
            if len(vals) != 6:
                return
            g,h,i,j,k,l = vals
            a,b,c,d,e,f = a*g+c*h,b*g+d*h,a*i+c*j,b*i+d*j,a*k+c*l+e,b*k+d*l+f
        if tag == "path":
            style = node.get("style","")
            path = node.get("d","")
            if not (node.get("stroke") not in (None,"none") or re.search(r"(?:^|;)\s*stroke:(?!none)",style)):
                # Cairo can encode a printed table rule as a narrow filled rectangle.
                # Keep these apart from equation rules and closed-cell grid strokes.
                if filled_bars is not None and visible_rule_fill(node,style):
                    pts=r"\s*("+number+r")\s+("+number+r")\s*"
                    rectangle=re.fullmatch("M"+pts+("L"+pts)*3+r"Z(?:\s*M"+pts+")?",path.strip())
                    if rectangle:
                        raw=list(map(float,rectangle.groups()[:8]))
                        corners=[(a*x+c*y+e,b*x+d*y+f) for x,y in zip(raw[::2],raw[1::2])]
                        xs,ys=zip(*corners)
                        width,height=max(xs)-min(xs),max(ys)-min(ys)
                        axis=all(abs(x-u)<.02 or abs(y-v)<.02 for (x,y),(u,v) in
                                 zip(corners,corners[1:]+corners[:1]))
                        if axis and len(set(corners))==4 and .08<=height<=2 and width>=max(20,24*height):
                            filled_bars.append(((min(ys)+max(ys))/2,min(xs),max(xs)))
                return
            ops = re.findall(r"[A-Za-z]", re.sub(number, "", path))
            if not set(ops).issubset("MLHVZz"):
                return
            tokens = re.findall(r"[MLHVZz]|"+number,path)
            cursor, start, cmd, ix = None, None, None, 0
            while ix < len(tokens):
                if tokens[ix] in ("M","L","H","V","Z","z"):
                    cmd=tokens[ix]
                    ix+=1
                try:
                    if cmd in ("M","L"):
                        target=(float(tokens[ix]),float(tokens[ix+1]))
                        ix+=2
                    elif cmd in ("H","V") and cursor:
                        val=float(tokens[ix])
                        ix+=1
                        target=(val,cursor[1]) if cmd=="H" else (cursor[0],val)
                    elif cmd in ("Z","z") and start:
                        target=start
                    else:
                        break
                except (ValueError,IndexError):
                    break
                if cursor and cmd!="M":
                    x0,y0=cursor
                    x1,y1=target
                    x0,y0,x1,y1 = a*x0+c*y0+e,b*x0+d*y0+f,a*x1+c*y1+e,b*x1+d*y1+f
                    if abs(y1-y0)<.8 and abs(x1-x0)>5:
                        horizontal.append(((y0+y1)/2,min(x0,x1),max(x0,x1)))
                    if abs(x1-x0)<.8 and abs(y1-y0)>5:
                        vertical.append(((x0+x1)/2,min(y0,y1),max(y0,y1)))
                cursor=target
                if cmd=="M":
                    start=target
                    cmd="L"
                elif cmd in ("Z","z"):
                    cmd=None
        for child in node:
            walk(child,(a,b,c,d,e,f))
    walk(root,(1,0,0,1,0,0))
    return horizontal,vertical


def connected(horizontal,vertical):
    parts = defaultdict(set)
    for hi,(y,x0,x1) in enumerate(horizontal):
        for vi,(x,y0,y1) in enumerate(vertical):
            if x0-1.6<=x<=x1+1.6 and y0-1.6<=y<=y1+1.6:
                parts[hi].add(~vi)
                parts[~vi].add(hi)
    seen=set()
    for node in parts:
        if node in seen:
            continue
        stack=[node]
        component=set()
        while stack:
            k=stack.pop()
            if k not in component:
                component.add(k)
                stack.extend(parts[k]-component)
        seen.update(component)
        yield [horizontal[i] for i in component if i>=0],[vertical[~i] for i in component if i<0]


def walls(edges, at, lo, hi):
    intervals=sorted((a,b) for pos,a,b in edges if abs(pos-at)<2 and b>=lo-2 and a<=hi+2)
    reached=lo
    for a,b in intervals:
        if a>reached+2:
            break
        reached=max(reached,b)
    return reached>=hi-2


def cells_from_grid(horizontal,vertical):
    xs=aligned_edges(x for x,_,_ in vertical)
    ys=aligned_edges(y for y,_,_ in horizontal)
    if not (3<=len(xs)<=70 and 3<=len(ys)<=160):
        return []
    rects=[]
    # From each top-left corner, stop at the nearest complete right/bottom
    # boundary. Partial dividers naturally create rowspans and colspans.
    for row,y in enumerate(ys[:-1]):
        for col,x in enumerate(xs[:-1]):
            if not (walls(horizontal,y,x,xs[col+1]) and walls(vertical,x,y,ys[row+1])):
                continue
            found=False
            for right in xs[col+1:]:
                if not walls(horizontal,y,x,right):
                    break
                for bottom in ys[row+1:]:
                    if not walls(vertical,x,y,bottom):
                        break
                    if walls(vertical,right,y,bottom) and walls(horizontal,bottom,x,right):
                        rects.append([x,y,right,bottom])
                        found=True
                        break
                if found:
                    break
    return rects


def read_grids(pdf, page_no, size, lines, runner, timeout, *, rule_sink=None, equation_rules=None, detect_grids=True):
    with tempfile.TemporaryDirectory() as td:
        output=Path(td)/"page.svg"
        runner(["pdftocairo","-f",page_no,"-l",page_no,"-svg",pdf,output],timeout)
        if output.stat().st_size>20*1024*1024:
            return []
        root=ET.parse(output).getroot()
    view=list(map(float,root.get("viewBox","").split()))
    if len(view)!=4 or any(abs(a-b)>2 for a,b in zip(view,[0,0,*size])):
        return []
    filled_bars=[]
    horizontal,vertical=segments(root,filled_bars)
    if equation_rules is not None:
        short = sorted({(round(y,2),round(a,2),round(b,2)) for y,a,b in horizontal
                        if 5 < b-a < size[0]*.65})
        if len(short)<=600:
            equation_rules.extend(short)
    if rule_sink is not None:
        printable = [(round(y, 2), round(a, 2), round(b, 2)) for y,a,b in [*horizontal,*filled_bars]
                     if b-a > size[0] * .105]
        if len(printable) <= 600:
            rule_sink.extend(sorted(set(printable)))
    if not detect_grids or len(horizontal)*len(vertical)>160000:
        return []
    out=[]
    for h,v in connected(horizontal,vertical):
        recs=cells_from_grid(h,v)
        if not recs:
            continue
        table=table_from_rectangles(recs, [], "poppler-svg-lines")
        if table:
            populate_table(table,lines,join_words)
            # An empty drawn grid or plot with one label is insufficient evidence.
            if sum(bool(c["text"].strip()) for c in table["cells"])>=2:
                out.append(table)
    return out
