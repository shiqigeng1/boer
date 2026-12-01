"""Exercise case matching with the published GloVe page and altered geometry controls."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("skill", type=Path)
    p.add_argument("page_json", type=Path)
    args = p.parse_args()
    sys.path.insert(0, str(args.skill.resolve()/"scripts"))
    from math_review import case_display
    page = json.loads(args.page_json.read_text(encoding="utf8"))
    blocks = page["blocks"]
    anchor, = [b for b in blocks if b["kind"] == "equation" and b["text"].endswith("(22)")]
    parts, markers = case_display(blocks, anchor)
    assert len(parts) == 5 and len(markers) == 2
    for control in ("other column", "misaligned predicates", "no equation equality"):
        sample = deepcopy(blocks)
        alt = next(b for b in sample if b["id"] == anchor["id"])
        first = next(b for b in sample if b["id"] == markers[0]["block_id"])
        if control == "other column":
            first["column"] += 1
        elif control == "misaligned predicates":
            word = next(w for line in first["lines"] for w in line["words"] if w["text"] == "if")
            word["bbox"][0] -= 30
            word["bbox"][2] -= 30
        else:
            for block in sample:
                for line in block.get("lines", []):
                    for word in line["words"]:
                        if word["text"] == "=":
                            word["text"] = "x"
        assert case_display(sample, alt) == ([], []), control
    print("Passed original two-branch display and three rejection controls.")


if __name__ == "__main__":
    main()
