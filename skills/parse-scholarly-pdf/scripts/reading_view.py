"""Publish recovered table cells inside the editable transcript and index problem pages."""
from collections import defaultdict
import itertools

from layout import join_words
from table_series import logical_table, render_table


RECOVERED = {"horizontal_rules_metric_alignment", "horizontal_rules_numeric_grid", "ruled_header_mixed_records", "ruled_header_aligned_fields",
             "character_ruled_statistics", "numbered_aligned_words", "grouped_measurement_columns",
             "caption_aligned_matrix", "sectioned_metric_matrix"}


def table_views(page, parts):
    insertions = defaultdict(list)
    covered = defaultdict(list)
    blocks = page["blocks"]
    for i,part in enumerate(parts,1):
        if part["method"] not in RECOVERED:
            continue
        # Replace only the positioned words that actually contributed to a cell.
        # Table titles, explanatory prose and words from the neighboring column survive.
        sources = defaultdict(list)
        for cell in part["cells"]:
            for ref in cell["sources"]:
                sources[ref["block_id"]].append(ref["bbox"])
        first = next((b["id"] for b in blocks if b["id"] in sources), None)
        if first is None:
            continue
        table = logical_table([part])
        insertions[first].append(render_table(table,f'p{page["physical_page"]}-{i}',False))
        for bid,boxes in sources.items():
            covered[bid].extend(boxes)
    return insertions, covered


def outside_table(block, boxes):
    def covered(word):
        l,t,r,b = word["bbox"]
        return any(x0-.05 <= (l+r)/2 <= x1+.05 and y0-.05 <= (t+b)/2 <= y1+.05
                   for x0,y0,x1,y1 in boxes)
    for line in block.get("lines", block.get("source_lines", [])):
        if not any(covered(w) for w in line["words"]):
            yield line["text"]
        else:
            for owned, words in itertools.groupby(line["words"],key=covered):
                if not owned:
                    yield join_words(list(words))


def page_guide(page, parts):
    n = page["physical_page"]
    lines = [f"## PDF {n}", "", f"原页块数据 · [p{n:04d}.json](pages/p{n:04d}.json)"]
    if page.get("preview"):
        path = page["preview"]["path"]
        lines.append(f"原页图 · [预览]({path})")
    if page["issues"]:
        lines.append("需核查 · " + ", ".join(page["issues"]))
    for grid in page.get("sparse_vector_grids", []):
        lines.append(f'- 稀疏网格 · {grid["bbox"]} · 可能是图中网格或待填表格，见页面图和页数据')
    linked = {p["caption"]["block_id"] for p in parts if p.get("caption")}
    for b in page["blocks"]:
        bid = b["id"]
        kind = b["kind"]
        if kind not in {"heading","title_candidate","table_caption","figure_caption","equation","footnote"}:
            continue
        if kind=="equation" and not (b.get("equation_review") or
                                     any(line.get("equation_label") for line in b.get("lines",[]))):
            continue
        label = " ".join(b.get("text","").split())[:105].replace("[","\\[").replace("]","\\]")
        tag = {"heading":"章节","title_candidate":"候选标题","table_caption":"表题候选","figure_caption":"图题候选",
               "equation":"编号公式","footnote":"脚注"}[kind]
        if kind=="table_caption" and bid not in linked:
            tag += "，未关联结构表"
        if b.get("equation_review"):
            tag += "，需看原图"
        if b.get("figure_review"):
            tag += "，已定位候选图区"
        lines.append(f"- {tag} · [{bid}](document.md#{bid}) · {label}")
    for p in parts:
        lines.append(f'- 结构表 · {p["nrows"]} 行 × {p["ncols"]} 列 · {p["block_id"]} · {p["method"]}')
    return "\n".join(lines)+"\n"
