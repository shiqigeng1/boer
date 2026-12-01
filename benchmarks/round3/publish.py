"""Publish a real local case with answers taken from returned cells and quotations."""
import argparse
import re
from pathlib import Path
from evaluate import cli, put, read


def publish(skill,out):
    report=read(out/"report.json")
    context=report["context"]
    # At decision time the result reads observed hits. Expected numbers and
    # evaluator correctness flags do not select or populate a response value.
    items=[]
    for c in report["cells"]:
        q=c["query"]
        hit=c["auto"] or c["guided"]
        items.append(dict(table=q["table"],paper=q["doc"],row=q["row"],column=q["column"],
                          qualifiers=q.get("selectors",{}),value=hit["value"] if hit else None,
                          method="structural" if c["auto"] else "visually_selected_grid" if hit else "unresolved",
                          sources=hit["support"] if hit else []))
    bench=re.search(r"([\w-]+) data set.*?(\d+) instances and (\d+) attributes",context.get("benchmark",{}).get("quote",""),re.I)
    unit=re.search(r"time in (\w+)",context.get("unit",{}).get("quote",""),re.I)
    conditions={key:context[key]["quote"].split(":",1)[-1].strip(". ") for key in ("star_note","dash_note") if key in context}
    complete=all(i["sources"] for i in items) and bool(bench and unit) and len(conditions)==2
    obj={"case_id":"public-research-page-check","status":"success" if complete else "partial",
         "answers":items,"benchmark":{"dataset":bench[1] if bench else None,"instances":int(bench[2]) if bench else None,
         "attributes":int(bench[3]) if bench else None,"time_unit":unit[1] if unit else None,
         "codes":conditions,"codes_are_zero":False if len(conditions)==2 else None},
         "evidence":list(context.values()),"uncertainty":[] if complete else ["missing source information"],
         "changes":["Extraction from actual PDF with local position evidence; operator grid boundaries when needed."]}
    case={"case_id":obj["case_id"],"question":"Return the requested six cells and the benchmark conditions and markers, with sources.",
          "output_contract":{"type":"object","required":list(obj),"properties":{
              "case_id":{"type":"string"},"status":{"type":"string"},"answers":{"type":"array","minItems":6,"maxItems":6},
              "benchmark":{"type":"object"},"evidence":{"type":"array"},"uncertainty":{"type":"array"},"changes":{"type":"array"}}}}
    put(out/"case.json",case);put(out/"draft.json",obj)
    quotes=list(context.values())
    for item in items:
        for s in item["sources"]:
            if not {"physical_page","block_id"}<=s.keys():continue
            if s.get("text"):
                literals=[s["text"]]
            else:
                pg=read(out/item["paper"]/"pages"/f'p{s["physical_page"]:04d}.json')
                block=next(b for b in pg["blocks"] if b["id"]==s["block_id"])
                l,t,r,bot=s["bbox"]
                literals=[w["text"] for line in block.get("source_lines",block.get("lines",[])) for w in line["words"]
                          if l-.4 <= (w["bbox"][0]+w["bbox"][2])/2 <= r+.4 and t-.4 <= (w["bbox"][1]+w["bbox"][3])/2 <= bot+.4]
                if not literals:raise ValueError("No original words in cited rectangle")
            quotes.extend({"physical_page":s["physical_page"],"block":s["block_id"],"quote":w} for w in literals)
    put(out/"quotes.json",quotes)
    script=skill/"scripts"/"case_result.py"
    cli(script,"inspect","--case",out/"case.json")
    cli(script,"start","--case",out/"case.json","--result",out/"result.json")
    cli(script,"publish","--case",out/"case.json","--draft",out/"draft.json",
        "--document",out/"a/document.json","--document",out/"b/document.json",
        "--quotes",out/"quotes.json","--result",out/"result.json")
    print("actual publication",read(out/"result.json")["status"],"quoted passages",len(quotes))


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("skill",type=Path);p.add_argument("out",type=Path)
    a=p.parse_args();publish(a.skill.resolve(),a.out.resolve())
