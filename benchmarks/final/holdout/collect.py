"""Combine local measurements; arguments are directories produced by the replay commands."""
import argparse
from pathlib import Path
from replay import put, read

def measurements(folder):
    answers=read(folder/"report.json")
    figure=read(folder/"figure/figure-report.json")
    return {"tasks":answers,"retrieved_prose":read(folder/"text-report.json"),
            "figure":{k:figure[k] for k in ("graphic_bbox","automatic_landmarks","required_landmarks","automatic_full_figure",
            "ordinary_prose_points_inside","graphic_only_full","default_crop_bbox","default_crop_landmarks",
            "default_crop_prose_points_inside","page_table_blocks_inside_chart","caption_facts","printed_depths","source_crop_pixels",
            "text_reading_difference","visual_review_difference")}}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("base-rich","base-portable","candidate-rich","candidate-portable"):
        p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args();data={k:measurements(v) for k,v in vars(a).items() if k!="out"}
    put(a.out,{"baseline_git":"4c53eae15985b36e379cc92971f3d7333c2aa9bb",
               "scope":"Two new public papers; operator-registered crops distinguished from automatic structures. Final scores belong to the competition.",
               "measurements":data})
