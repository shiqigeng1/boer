"""Transcribe an explicit rectangular grid from positioned words on one physical PDF page."""
import argparse
import json
import math
import statistics
from bisect import bisect_right
from pathlib import Path

from layout import join_words, middle_y
from parse_pdf import write_json


def cuts(s, bound):
    edges = [float(v) for v in s.split(",")]
    if (len(edges)<2 or not all(math.isfinite(x) and 0<=x<=bound for x in edges)
            or any(b<=a for a,b in zip(edges,edges[1:]))):
        raise ValueError("cuts must increase within the displayed page in PDF points")
    return edges


def suggest_from_body(page, bounds, columns):
    """Find shared empty gutters and printed baselines within a user-selected body."""
    if not 2 <= columns <= 32:
        raise ValueError("expected column count must be between 2 and 32")
    left,top,right,bottom = bounds
    words = []
    for block in page["blocks"]:
        for line in block.get("lines",block.get("source_lines",[])):
            for word in line["words"]:
                x0,y0,x1,y1 = word["bbox"]
                if left <= (x0+x1)/2 < right and top <= (y0+y1)/2 < bottom:
                    words.append(word)
    if len(words) < columns+1:
        raise ValueError("too few positioned words; inspect the original or run OCR")
    height = statistics.median(w["bbox"][3]-w["bbox"][1] for w in words)
    bands = []
    for word in sorted(words,key=middle_y):
        if not bands or middle_y(word)-middle_y(bands[-1][0]) > max(1.5,height*.48):
            bands.append([])
        bands[-1].append(word)
    if len(bands)<2 or len(bands)>800:
        raise ValueError("select a body with two or more single-line rows, or specify --ys")
    # A gutter must be empty across the entire region and have printed words
    # on both sides in at least two rows. An internal word space is weaker.
    extents = sorted((w["bbox"][0],w["bbox"][2]) for w in words)
    last = extents[0][1]
    gaps = []
    row_extents = [(min(w["bbox"][0] for w in row),max(w["bbox"][2] for w in row)) for row in bands]
    for start,end in extents[1:]:
        if start-last > max(1.5,height*.26):
            mid = (start+last)/2
            support = sum(a < mid < b for a,b in row_extents)
            if support >= max(2,len(bands)*.5):
                gaps.append((start-last,mid))
        last = max(last,end)
    gaps.sort(reverse=True)
    needed = columns-1
    if len(gaps)<needed:
        raise ValueError("no shared gap for every column; inspect wrapped or merged cells and specify --xs/--ys")
    if len(gaps)>needed and gaps[needed-1][0]<1.35*gaps[needed][0]:
        raise ValueError("multiple plausible column cuts; specify --xs/--ys on the preview")
    xs = [left,*sorted(mid for _,mid in gaps[:needed]),right]
    occupied = [[bisect_right(xs,(word["bbox"][0]+word["bbox"][2])/2)-1 for word in row] for row in bands]
    if any(sum(j in row for row in occupied)<2 for j in range(columns)):
        raise ValueError("a proposed column has less than two observed rows; specify the cuts explicitly")
    centers = [statistics.median(middle_y(w) for w in line) for line in bands]
    ys = [top,*[(a+b)/2 for a,b in zip(centers,centers[1:])],bottom]
    return xs,ys


def transcribe(page, xs, ys):
    grid = [[{"row":r+1, "col":c+1, "bbox":[xs[c],ys[r],xs[c+1],ys[r+1]],"runs":[]}
             for c in range(len(xs)-1)] for r in range(len(ys)-1)]
    for b in page["blocks"]:
        for line in b.get("lines", b.get("source_lines", [])):
            bins = {}
            for w in line["words"]:
                a,t,z,d = w["bbox"]
                col = bisect_right(xs,(a+z)/2)-1
                row = bisect_right(ys,(t+d)/2)-1
                if 0<=col<len(xs)-1 and 0<=row<len(ys)-1:
                    bins.setdefault((row,col), []).append(w)
            for (ri,ci), group in bins.items():
                grid[ri][ci]["runs"].append({"block":b["id"],"words":group,
                                              "y":middle_y(line),"x":group[0]["bbox"][0]})
    for row in grid:
        for c in row:
            runs = sorted(c.pop("runs"),key=lambda v:(round(v["y"],1),v["x"]))
            left,top,right,bottom = c["bbox"]
            cross = []
            c["sources"] = []
            for run in runs:
                for w in run["words"]:
                    a,t,z,d = w["bbox"]
                    overlap = max(0,min(z,right)-max(a,left))*max(0,min(d,bottom)-max(t,top))
                    item={"physical_page":page["physical_page"],"block_id":run["block"],
                          "bbox":w["bbox"],"text":w["text"]}
                    c["sources"].append(item)
                    if overlap < .85 * (z-a)*(d-t):
                        cross.append(item)
            c["text"]="\n".join(join_words(run["words"]) for run in runs) or None
            c["status"]="check_boundary" if cross else ("observed" if runs else "no_observed_text")
            if cross:
                c["intersected_words"]=cross
    return grid


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("index",type=Path)
    p.add_argument("--page",type=int,required=True)
    p.add_argument("--xs",help="column boundaries from left to right, in PDF points")
    p.add_argument("--ys",help="row boundaries from top to bottom, in PDF points")
    p.add_argument("--box",help="body without headings, left,top,right,bottom in PDF points; visually verify")
    p.add_argument("--columns",type=int,help="column count seen on the original, including the row label")
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    doc=json.loads(args.index.read_text(encoding="utf8"))
    entry=next((r for r in doc["pages"] if r["page"]==args.page),None)
    if not entry:
        p.error("physical page is absent from the document index")
    page=json.loads((args.index.parent/entry["path"]).read_text(encoding="utf8"))
    width,height = page["size_pt"]
    try:
        if args.box is not None or args.columns is not None:
            if not args.box or args.columns is None or args.xs or args.ys:
                raise ValueError("use --box with --columns, or use --xs with --ys")
            left,top,right,bottom = args.box.split(",")
            xbounds = cuts(",".join((left,right)),width)
            ybounds = cuts(",".join((top,bottom)),height)
            xs,ys = suggest_from_body(page,(xbounds[0],ybounds[0],xbounds[1],ybounds[1]),args.columns)
            method = "operator_selected_body_inferred_grid"
        elif args.xs and args.ys:
            xs,ys=cuts(args.xs,width),cuts(args.ys,height)
            method = "operator_supplied_visual_grid"
        else:
            raise ValueError("specify --xs with --ys, or --box with --columns")
    except ValueError as exc:
        p.error(str(exc))
    if (len(xs)-1)*(len(ys)-1)>50000:
        p.error("select a smaller table region")
    grid=transcribe(page,xs,ys)
    write_json(args.out,{"document_id":doc["document_id"],"source_sha256":doc["sha256"],"physical_page":args.page,
                         "source_preview":entry.get("preview"),"method":method,
                         "xs":xs,"ys":ys,"rows":grid})
    print(f"{len(grid)} rows, {len(grid[0])} columns; {args.out}")


if __name__=="__main__":
    main()
