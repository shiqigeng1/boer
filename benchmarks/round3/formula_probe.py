"""Measure the frozen equation review-box probe. Structured candidates require visual sign-off."""
import argparse
import json
from pathlib import Path

from evaluate import HERE, pageinfo, put, read, sha


def score(out):
    spec = read(HERE / "formula-freeze.json")
    assert sha(HERE / "paper-a.pdf") == spec["source_pdf_sha256"]
    pg = pageinfo(out, spec["doc"], spec["physical_page"])
    sx, sy = [pt / px for pt, px in zip(pg["size_pt"], spec["render_px"])]
    anchors = [b for b in pg["blocks"] if spec["equation"] in b["text"].replace(" ", "")]
    areas = []
    for anchor in anchors:
        review = anchor.get("equation_review", {})
        bbox = review.get("bbox")
        covers = False
        if bbox:
            x0, y0, x1, y1 = spec["required_source_pixels"]
            covers = (bbox[0] <= (x0 + 4) * sx and bbox[1] <= (y0 + 4) * sy
                      and bbox[2] >= (x1 - 4) * sx and bbox[3] >= (y1 - 4) * sy)
        areas.append({"id": anchor["id"], "bbox": anchor["bbox"], "text": anchor["text"],
                      "review": review, "review_box_pass": bool(covers and review.get("status") == "needs_visual_review"),
                      "explicit_math_fields": {k: v for k, v in anchor.items()
                                               if k not in {"id","kind","text","bbox","lines","zone","column","section_path","equation_review"}},
                      "markup": [line["math_markup_candidate"] for line in anchor["lines"]
                                 if line.get("math_markup_candidate")]})
    report = {"review_box_pass": any(a["review_box_pass"] for a in areas),
              "automatic_structure": "needs_inspection_of_recorded_fields",
              "anchors": areas}
    put(out / "formula-score.json", report)
    print(json.dumps(report, ensure_ascii=True)[:1800])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    score(p.parse_args().out.resolve())
