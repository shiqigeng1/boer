"""Locate visual evidence for figure captions using non-text pixels in a real source render."""
import math
import re

from layout import union
from paper_objects import caption_parts


def masked_render(pdf,page,run,timeout):
    n=page["physical_page"]
    raw=run(["pdftoppm","-f",n,"-l",n,"-cropbox","-singlefile","-gray","-scale-to","900",pdf],timeout)
    header=re.match(rb"P5\s+(\d+)\s+(\d+)\s+255\r?\n",raw)
    if not header:
        raise ValueError("renderer did not return an 8-bit grayscale page")
    w,h=map(int,header.groups())
    if w*h!=len(raw)-header.end():
        raise ValueError("incomplete page raster")
    sx,sy=w/page["size_pt"][0],h/page["size_pt"][1]
    ink=bytearray(raw[header.end():].translate(bytes(1 if v<190 else 0 for v in range(256))))
    for b in page["blocks"]:
        for line in b.get("lines",b.get("source_lines",[])):
            for word in line["words"]:
                x,y,r,d=word["bbox"]
                a,z=max(0,math.floor(x*sx)-1),min(w,math.ceil(r*sx)+1)
                if z<=a:
                    continue
                clear=bytes(z-a)
                for row in range(max(0,math.floor(y*sy)-1),min(h,math.ceil(d*sy)+1)):
                    ink[row*w+a:row*w+z]=clear
    return ink,w,h,sx,sy


def candidate(page,cap,extent,raster):
    ink,w,h,sx,sy=raster
    width,height=page["size_pt"]
    l,t,r,b=extent
    gutters=[0,*page["gutters_x_pt"],width]
    crossed=any(l<x<r for x in gutters[1:-1])
    if crossed:
        left,right=0,width
    else:
        left,right=next(((x,z) for x,z in zip(gutters,gutters[1:]) if x<=(l+r)/2<=z),(0,width))
    x0,x1=max(0,int(left*sx)),min(w,math.ceil(right*sx))
    # Horizontal bands are grown on rendered ink after masking actual source
    # words. Small printing noise, a page rule and normal paragraphs cannot
    # on their own establish a figure.
    bands=[]
    for y in range(h):
        row=ink[y*w+x0:y*w+x1]
        hits=row.count(1)
        if hits<3:
            continue
        start,end=x0+row.find(1),x0+row.rfind(1)+1
        if not bands or y-bands[-1][3]>14*sy:
            bands.append([start,y,end,y,0,0])
        band=bands[-1]
        band[0]=min(band[0],start); band[2]=max(band[2],end); band[3]=y
        band[4]+=hits; band[5]+=1
    options=[]
    graphics=[]
    def intervenes(middle):
        for block in page["blocks"]:
            x,y,z,d=block["bbox"]
            if block is cap or not left<(x+z)/2<right or not middle[0]+1<(y+d)/2<middle[1]-1:
                continue
            if block["kind"] in {"figure_caption","table_caption","table"} or (
                    block["kind"]=="paragraph" and len(block["text"])>65):
                return True
        return False
    for a,y,z,d,ink_count,active_rows in bands:
        rect=[a/sx,y/sy,z/sx,(d+1)/sy]
        if rect[2]-rect[0]<45 or rect[3]-rect[1]<19 or active_rows<10*sy or ink_count<95*sx*sy:
            continue
        graphics.append(rect)
        if rect[3]<=t+1:
            gap=t-rect[3]; middle=(rect[3],t)
        elif rect[1]>=b-1:
            gap=rect[1]-b; middle=(b,rect[1])
        else:
            continue
        if gap>58 or min(r,rect[2])-max(l,rect[0])<=0:
            continue
        if not intervenes(middle):
            options.append((gap,rect))
    options.sort(key=lambda item:item[0])
    if not options or (len(options)>1 and options[1][0]-options[0][0]<9):
        return
    _,rect=options[0]
    above=rect[3]<=t+1
    others=(reversed(graphics[:graphics.index(rect)]) if above else graphics[graphics.index(rect)+1:])
    bands_used=1
    for other in others:
        gap=(other[3],rect[1]) if above else (rect[3],other[1])
        overlap=min(other[2],rect[2])-max(other[0],rect[0])
        if (gap[1]-gap[0]>42 or intervenes(gap) or
                overlap<.7*max(rect[2]-rect[0],other[2]-other[0])):
            break
        rect=union([{"bbox":rect},{"bbox":other}])
        bands_used+=1
    labels=[]
    for block in page["blocks"]:
        x,y,z,d=block["bbox"]
        vertical_title=block["kind"]=="title_candidate" and d-y>2*(z-x)
        if (vertical_title and left-1<=x<z<=right+1 and rect[1]<=y<d<=rect[3] and
                (0<=rect[0]-z<=35 or 0<=x-rect[2]<=35)):
            labels.append(block)
            continue
        if (block is not cap and (vertical_title or block["kind"] in {"paragraph","heading","heading_candidate","equation"})
                and len(block["text"])<=70 and rect[0]-22<=x<=z<=rect[2]+22
                and rect[1]-17<=y<=d<=rect[3]+20
                and (d<t-1 if rect[3]<=t+1 else y>b+1)):
            labels.append(block)
    # Axis titles can sit a line beyond a row of ticks. Require actual tick
    # labels, horizontal overlap and a short gap before the printed caption.
    if above:
        ticks=[q for q in labels if q["bbox"][3]>=rect[3] and
               re.search(r"\d\s+[-−+]?\d",q["text"])]
        for block in page["blocks"]:
            x,y,z,d=block["bbox"]
            if (block in labels or block is cap or block["kind"] not in {"paragraph","heading_candidate"} or
                    len(block.get("lines",[]))!=1 or len(block["text"])>36 or not rect[0]<=x<z<=rect[2] or
                    d>t-2 or y<rect[3] or d-rect[3]>42):
                continue
            if any(0<=y-q["bbox"][3]<=7 and q["bbox"][0]<=(x+z)/2<=q["bbox"][2] for q in ticks):
                labels.append(block)
    graphic=union([{"bbox":rect},*labels])
    graphic=[round(max(0,graphic[0]-3),2),round(max(0,graphic[1]-3),2),
             round(min(width,graphic[2]+3),2),round(min(height,graphic[3]+3),2)]
    return {"status":"candidate_verify_render","method":"nontext_pixels_and_adjacent_caption",
            "graphic_bbox":graphic,"bbox":union([{"bbox":graphic},{"bbox":extent}]),
            "graphic_bands":bands_used,"label_blocks":[v["id"] for v in labels]}


def attach_figures(pdf,page,run,timeout):
    targets=[(i,b) for i,b in enumerate(page["blocks"]) if b["kind"]=="figure_caption"]
    if not targets:
        return
    raster=masked_render(pdf,page,run,timeout)
    for i,cap in targets:
        parts=caption_parts(page,i)
        if not parts:
            continue
        review=candidate(page,cap,union(parts),raster)
        if review:
            review["caption_blocks"]=[v["block"] for v in parts]
            cap["figure_review"]=review
            # Retain plot-internal cells and source lines but do not advertise
            # axes and graph-paper rulings as separate, captionless data tables.
            x,y,r,d=review["graphic_bbox"]
            linked={b.get("target_candidate") for b in page["blocks"] if b["kind"]=="table_caption"}
            for block in page["blocks"]:
                a,t,z,v=block["bbox"]
                if (block["kind"]=="table" and block["id"] not in linked and
                        x-2<=a<z<=r+2 and y-2<=t<v<=d+2):
                    block["kind"]="figure_grid"
                    block["figure_caption_id"]=cap["id"]
                    block["lines"]=block.pop("source_lines",[])
                    block["text"]="\n".join(line["text"] for line in block["lines"])
                    review.setdefault("embedded_grids",[]).append(block["id"])
            labels=[b for b in page["blocks"] if b["id"] in review["label_blocks"]]
            for label in labels:
                x,y,z,d=label["bbox"]
                if label["kind"]=="title_candidate" and d-y>2*(z-x):
                    label["kind"]="figure_label"
                    label["figure_caption_id"]=cap["id"]
                    continue
                if label["kind"]!="heading" or re.match(r"\s*(?:\d+[.\s]|第)",label["text"]):
                    continue
                # Sibling labels at the same y in a diagram should not start
                # document sections. Keep isolated titles available for review.
                if any(other is not label and abs(other["bbox"][1]-label["bbox"][1])<2.0
                       and abs(other["bbox"][0]-label["bbox"][0])>35 for other in labels):
                    label["kind"]="figure_label"
                    label["figure_caption_id"]=cap["id"]
