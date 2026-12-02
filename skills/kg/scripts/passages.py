"""Browse indexed passages a paper at a time, retaining original locators for extraction."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re


def browse(rows, terms, source, limit, around):
    by_paper = defaultdict(list)
    for row in rows:
        by_paper[row["source_id"]].append(row)
    if source and source not in by_paper:
        raise ValueError("unknown source; available IDs: " + ", ".join(by_paper))
    patterns = [re.compile((r"(?<!\w)" if t[0].isalnum() and t[0].isascii() else "")
                           + re.escape(t) + (r"(?!\w)" if t[-1].isalnum() and t[-1].isascii() else ""), re.I)
                for t in terms if t.strip()]
    result = {}
    for sid, records in by_paper.items():
        if source and sid != source:
            continue
        ranked = []
        for i,row in enumerate(records):
            matched = sum(bool(p.search(row["text"])) for p in patterns)
            if not patterns or matched:
                ranked.append((-matched, i))
        ranked.sort()
        selected = {i for _,i in ranked[:limit]}
        context = {j for i in selected for j in range(max(0,i-around), min(len(records),i+around+1))}
        result[sid] = {"total":len(records), "hits":len(ranked), "selected":len(selected),
                       "passages":[dict(records[i],hit=i in selected) for i in sorted(context)]}
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("paragraphs",type=Path)
    p.add_argument("terms",nargs="*")
    p.add_argument("--source")
    p.add_argument("--limit",type=int,default=4,help="maximum matching excerpts per paper")
    p.add_argument("--around",type=int,default=0,help="adjacent excerpts in the same paper")
    a = p.parse_args()
    if a.limit < 1 or a.around < 0:
        p.error("limit must be positive and around nonnegative")
    try:
        rows = json.loads(a.paragraphs.read_text("utf-8-sig"))
        print(json.dumps(browse(rows,a.terms,a.source,a.limit,a.around),ensure_ascii=False,indent=2))
    except (ValueError,KeyError,OSError) as exc:
        p.exit(2, str(exc)+"\n")
