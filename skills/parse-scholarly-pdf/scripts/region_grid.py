"""Transcribe an explicit rectangular grid from positioned words on one physical PDF page."""
import argparse
import json
import math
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
    p.add_argument("--xs",required=True,help="column boundaries from left to right, in PDF points")
    p.add_argument("--ys",required=True,help="row boundaries from top to bottom, in PDF points")
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    doc=json.loads(args.index.read_text(encoding="utf8"))
    entry=next((r for r in doc["pages"] if r["page"]==args.page),None)
    if not entry:
        p.error("physical page is absent from the document index")
    page=json.loads((args.index.parent/entry["path"]).read_text(encoding="utf8"))
    try:
        xs,ys=cuts(args.xs,page["size_pt"][0]),cuts(args.ys,page["size_pt"][1])
    except ValueError as exc:
        p.error(str(exc))
    if (len(xs)-1)*(len(ys)-1)>50000:
        p.error("select a smaller table region")
    grid=transcribe(page,xs,ys)
    write_json(args.out,{"document_id":doc["document_id"],"source_sha256":doc["sha256"],"physical_page":args.page,
                         "source_preview":entry.get("preview"),"method":"operator_supplied_visual_grid",
                         "xs":xs,"ys":ys,"rows":grid})
    print(f"{len(grid)} rows, {len(grid[0])} columns; {args.out}")


if __name__=="__main__":
    main()
