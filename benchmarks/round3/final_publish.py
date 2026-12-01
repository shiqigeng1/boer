"""Publish the third paper's local case from observed cells and anchored notes."""
import argparse
from decimal import Decimal
from pathlib import Path
from evaluate import HERE, cli, put, read


def publish(skill, out):
    report=read(out/"third-report.json")
    case={"case_id":"translation-table-reading","question":read(HERE/"final-gold.json")["question"],
          "output_contract":{"type":"object","required":["case_id","status","cells","changes","missing_beam","cpu_caveat","evidence","uncertainty"]}}
    cells=[];quotes=[];unknown=[]
    for pg,data in report["pages"].items():
        for probe in data["cells"]:
            for method in ("auto","guided"):
                h=probe[method]
                if h.get("qualified") and h.get("value") is not None:
                    cells.append({"physical_page":int(pg),"query":probe["query"],"value":h["value"],"method":method})
                    quotes.extend(h["support"])
                    break
            else:
                cells.append({"physical_page":int(pg),"query":probe["query"],"value":None})
                unknown.append(probe["query"])
    ds=[]
    for a,b in ((1,0),(2,3),(4,5)):
        ds.append(str(Decimal(cells[a]["value"])-Decimal(cells[b]["value"])) if cells[a]["value"] and cells[b]["value"] else None)
    pg7=report["pages"]["7"]
    neg=next((x for x in [*pg7["absence"]["auto"],pg7["absence"]["guided"]] if x["absence_established"]),None)
    if neg:quotes.extend(neg["support"])
    else:unknown.append("beam absence")
    quotes.extend(pg7["cpu_caveat"])
    if not pg7["cpu_caveat"]:unknown.append("CPU comparison")
    # Quotes must be literal even when the PDF embeds a mathematical run with
    # a space absent from its rendered cell. Split composite cell fragments
    # into original positioned words only when the exact fragment cannot be
    # located. All fragments and their references come from the source blocks.
    refs=[]
    for q in quotes:
        pg=read(out/"c/pages"/f'p{q["physical_page"]:04d}.json')
        b=next(b for b in pg["blocks"] if b["id"]==q["block"])
        flat=" ".join(b["text"].split())
        if " ".join(q["quote"].split()) in flat:
            refs.append(q)
            continue
        l,t,r,bot=q["bbox"]
        words=[w for line in b.get("source_lines",b.get("lines",[])) for w in line["words"] if l-.7 <= (w["bbox"][0]+w["bbox"][2])/2 <= r+.7
               and t-.7 <= (w["bbox"][1]+w["bbox"][3])/2 <= bot+.7]
        for w in words:
            refs.append({**q,"quote":w["text"],"bbox":w["bbox"]})
    ans={"case_id":case["case_id"],"status":"partial" if unknown else "success","cells":cells,
         "changes":dict(zip(("seconds_at_beam_5_minus_1","DUC_ConvS2S_minus_MRT","Gigaword_ConvS2S_minus_MRT"),ds)),
         "missing_beam":{"table":"3","beam":3,"observed_GTX1080ti_beams":neg["beams"] if neg else [],
                         "finding":"not reported" if neg else "unresolved"},
         "cpu_caveat":pg7["cpu_caveat"][0]["quote"] if pg7["cpu_caveat"] else None,
         "evidence":refs,"uncertainty":unknown}
    put(out/"case.json",case);put(out/"third-draft.json",ans);put(out/"third-quotes.json",refs)
    cmd=skill/"scripts/case_result.py"
    cli(cmd,"inspect","--case",out/"case.json");cli(cmd,"start","--case",out/"case.json","--result",out/"third-result.json")
    cli(cmd,"publish","--case",out/"case.json","--draft",out/"third-draft.json","--result",out/"third-result.json",
        "--document",out/"c/document.json","--quotes",out/"third-quotes.json")
    print(read(out/"third-result.json")["status"],"literal passages",len(refs))


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("skill",type=Path);p.add_argument("out",type=Path)
    a=p.parse_args();publish(a.skill.resolve(),a.out.resolve())
