"""Document a separate manual review arm using rectangles read from the displayed PDF."""
import argparse
import json
from pathlib import Path
from evaluate import cmd, put, read

def read_box(page, bbox):
    x0,y0,x1,y1 = bbox
    selected = []
    for block in page["blocks"]:
        for line in block.get("lines", block.get("source_lines",[])):
            for w in line["words"]:
                a,b,c,d = w["bbox"]
                if x0 <= (a+c)/2 <= x1 and y0 <= (b+d)/2 <= y1:
                    selected.append({"quote":w["text"],"bbox":w["bbox"],"block":block["id"],"physical_page":5})
    selected.sort(key=lambda it:(round(it["bbox"][1]),it["bbox"][0]))
    return selected

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("skill", type=Path)
    parser.add_argument("run", type=Path)
    args=parser.parse_args()
    run=args.run
    page=read(run/"positive/pages/p0005.json")
    case=read(run/"case.json")
    # Single physical page, PDF points, rectangles picked by a reviewer from the row bands
    # in the original raster. No known numerical answers are passed to this extraction.
    intervals=[(566.3,584.5),(586.0,604),(645.3,663.4)]
    header=read_box(page,(307,487,340,497))
    assert [w["quote"] for w in header]==["PPV"]
    quotes=header[:]
    items=[]
    for query,(y0,y1) in zip(case["queries"],intervals):
        observed=read_box(page,(307,y0,340,y1))
        label=read_box(page,(198,y0,307,y1))
        assert len(observed)==1 and label
        items.append({**query,"value":observed[0]["quote"],"source":{"row_words":label,"header_words":header,
                                                                    "value_words":observed},"method":"human selected row rectangles on source-page raster"})
        quotes.extend(observed+label)
    put(run/"visual-quotes.json",quotes)
    put(run/"visual-draft.json",{"case_id":case["case_id"],"status":"success","items":items})
    cmd(args.skill/"scripts/case_result.py","publish","--case",run/"case.json","--document",run/"positive/document.json",
        "--draft",run/"visual-draft.json","--quotes",run/"visual-quotes.json","--result",run/"visual-result.json")
    print([it["value"] for it in read(run/"visual-result.json")["items"]])

if __name__=="__main__":
    main()
