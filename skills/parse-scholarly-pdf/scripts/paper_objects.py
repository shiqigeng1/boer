"""Printed article metadata, caption spans and bibliographic records with source lines."""
from collections import defaultdict
import re

from layout import union


ABSTRACT = re.compile(r"^(?:abstract|摘\s*要|要\s*旨|résumé)(?:\s*$|\s*[:：.。—–-])", re.I)
KEYWORDS = re.compile(r"^(?:key\s*words?|index terms|关键词|關鍵詞|キーワード|mots[- ]clés)\s*[:：—–-]", re.I)
AFFILIATION = re.compile(r"\b(?:universit\w*|department|institut\w*|laborator\w*|research (?:center|centre)|academy|college|faculty|school of|AI (?:Language|Research))\b|大学|大學|研究所|科学院|实验室", re.I)
MASTHEAD = re.compile(r"^(?:proc\. of|proceedings of|community page$|research article$|original article$|open access$|arxiv:|https?://|doi:|volume\s+\d|received\b|published\b)",re.I)
NUMBERED = re.compile(r"^\s*(?:\[(\d{1,4})\]|【(\d{1,4})】|(\d{1,3})[.)、](?!\d))\s*")
FURNITURE = {"running_header","running_footer","page_number","footnote"}


def order_reference_start(page):
    """A short References heading can start a horizontal band across both columns."""
    blocks=page["blocks"]
    heading=next((b for b in blocks if b["kind"]=="heading" and re.fullmatch(r"(?:references|bibliography|参考文献|參考文獻)\s*[:：]?",b["text"].strip(),re.I)),None)
    if not heading or heading["column"]!=0:
        return
    edge=heading["bbox"][1]
    body=[b for b in blocks if b is not heading and b["kind"] not in FURNITURE]
    if any(b["bbox"][1]<edge<b["bbox"][3] for b in body):
        return
    markers=defaultdict(list)
    for b in body:
        if b["bbox"][1]<edge or b["column"]<0:
            continue
        for line in b.get("lines",[]):
            m=NUMBERED.match(line["text"].strip())
            if m:
                markers[b["column"]].append((int(next(s for s in m.groups() if s)),line["bbox"][1]))
    first,second=markers[0][:2],markers[1][:2]
    if (len(first)!=2 or len(second)!=2 or first[0][0]!=1 or
        first[1][0]!=2 or second[1][0]!=second[0][0]+1 or second[0][0]<=2 or
        abs(first[0][1]-second[0][1])>20):
        return
    upper=[b for b in body if b["bbox"][3]<=edge]
    lower=[b for b in body if b["bbox"][1]>=edge]
    page["blocks"]=upper+[heading]+lower+[b for b in blocks if b["kind"] in FURNITURE]
    page["observations"].append("reference_heading_spans_two_numbered_columns")


def packet(pg, block, number, line):
    return {"physical_page":pg, "block":block["id"], "line_first":number, "line_last":number,
            "quote":line["text"], "bbox":line["bbox"]}


def append_line(parts, item):
    if parts and parts[-1]["block"]==item["block"] and parts[-1]["line_last"]+1==item["line_first"]:
        old = parts[-1]
        old["line_last"] = item["line_last"]
        old["quote"] += "\n"+item["quote"]
        old["bbox"] = union([old,item])
    else:
        parts.append(dict(item))


def line_size(line):
    return line.get("font_evidence",{}).get("median_pt") or max(1,line["bbox"][3]-line["bbox"][1])


def source_lines(page):
    for block in page["blocks"]:
        if block["kind"] in FURNITURE:
            continue
        for n,line in enumerate(block.get("lines",[]),1):
            if line["text"].strip():
                yield block,n,line


def front_matter(page):
    items = list(source_lines(page))
    result = {name:[] for name in ("title","byline","affiliations","contacts","other_front_matter","abstract","keywords")}
    pg = page["physical_page"]
    abs_pos = next((i for i,(_,_,l) in enumerate(items) if ABSTRACT.match(l["text"].strip())),None)
    first_section = next((i for i,(b,_,_) in enumerate(items) if b["kind"]=="heading"),len(items))
    front = items[:min(first_section,abs_pos if abs_pos is not None else len(items))]
    candidates = [(b,n,l) for b,n,l in front if l["bbox"][1]<page["size_pt"][1]*.45
                  and not MASTHEAD.match(l["text"]) and len(l["text"].strip())>=4
                  and b["kind"] in {"paragraph","heading_candidate","title_candidate"}]
    if candidates:
        biggest = max(line_size(l) for _,_,l in candidates)
        seed = next((l for b,_,l in candidates if line_size(l)>=.97*biggest and
                     (b["kind"]=="title_candidate" or l.get("font_evidence",{}).get("bold_fraction",0)>.5)),None)
        if seed is not None:
            end = seed["bbox"][1]
            for b,n,l in candidates:
                if l["bbox"][1]<seed["bbox"][1]-.5:
                    continue
                text = l["text"].strip()
                if abs(line_size(l)-line_size(seed))<max(.6,.05*biggest) and l["bbox"][1]-end<.95*biggest and not result["byline"] and not result["affiliations"]:
                    field = "title"
                    end=max(end,l["bbox"][3])
                elif "@" in text:
                    field="contacts"
                elif AFFILIATION.search(text) or (result["affiliations"] and b["id"]==result["affiliations"][-1]["block"]):
                    field="affiliations"
                elif (not result["affiliations"] and not result["contacts"] and
                      2<=len(text)<=240 and not re.search(r"[。!?;]|\b(?:copyright|accepted|licensed)\b",text,re.I)):
                    field="byline"
                else:
                    field="other_front_matter"
                append_line(result[field],packet(pg,b,n,l))
    if abs_pos is not None:
        for i in range(abs_pos,len(items)):
            b,n,l=items[i]
            if i>abs_pos and ((b["kind"]=="heading" and n==1) or KEYWORDS.match(l["text"]) or
                              b["kind"] in {"table_caption","figure_caption"}):
                break
            if b["kind"] in {"heading","paragraph","heading_candidate"}:
                append_line(result["abstract"],packet(pg,b,n,l))
    for b,n,l in items:
        if KEYWORDS.match(l["text"]) or (result["keywords"] and b["id"]==result["keywords"][-1]["block"]):
            append_line(result["keywords"],packet(pg,b,n,l))
    return result


def caption_parts(page, index):
    blocks=page["blocks"]
    anchor=blocks[index]
    own=anchor.get("lines",[])
    if not own:
        return []
    spans=[]
    for n,line in enumerate(own,1):
        append_line(spans,packet(page["physical_page"],anchor,n,line))
    last=own[-1]
    for block in blocks[index+1:]:
        if block["kind"] not in {"paragraph","heading_candidate"} or (anchor["column"]!=-1 and block["column"]!=anchor["column"]):
            break
        for n,line in enumerate(block.get("lines",[]),1):
            h=line_size(last)
            same_style=abs(line_size(line)-h)<=max(.5,.07*h)
            aligned=abs(line["bbox"][0]-anchor["bbox"][0])<max(14,1.4*h)
            gap=line["bbox"][1]-last["bbox"][3]
            if not same_style or not aligned or not -.3*h<=gap<=.65*h or (
                    n==1 and re.search(r"[.!?。！？]\s*$",last["text"])):
                return spans
            append_line(spans,packet(page["physical_page"],block,n,line))
            last=line
    return spans


def caption_objects(page):
    objects=[]
    pg=page["physical_page"]
    for i,b in enumerate(page["blocks"]):
        if b["kind"] not in {"figure_caption","table_caption"}:
            continue
        parts=caption_parts(page,i)
        if not parts:
            continue
        obj={"kind":b["kind"],"anchor":b["id"],"physical_page":pg,"parts":parts}
        if b.get("figure_review"):
            obj["figure_review"]=b["figure_review"]
        objects.append(obj)
    return objects


def bibliography(page, ref_sections, entries, previous):
    rows=[(b,n,l) for b,n,l in source_lines(page) if b["kind"] not in {"heading","table_caption","figure_caption"}
          and ref_sections.intersection(b.get("section_path",[]))]
    by_col=defaultdict(list)
    for b,n,l in rows:
        by_col[b["column"]].append(l["bbox"][0])
    starts={col:sorted(xs)[int(.05*(len(xs)-1))] for col,xs in by_col.items()}
    hanging={col:sum(x>starts[col]+4 for x in xs)>=2 and sum(abs(x-starts[col])<=2 for x in xs)>=2
             for col,xs in by_col.items()}
    for b,n,l in rows:
        s=l["text"].strip()
        marker=NUMBERED.match(s)
        col=b["column"]
        number=next((t for t in marker.groups() if t),None) if marker else None
        if number and l["bbox"][0]-starts[col]>max(6,.75*line_size(l)):
            # A page range or DOI suffix at a hanging continuation can also
            # look like "101.". Accept it as a number only with serial support.
            prev_num=entries[-1]["number"] if entries else None
            if prev_num is None or int(number)!=int(prev_num)+1:
                number=None
        line_start=hanging[col] and abs(l["bbox"][0]-starts[col])<=2 and re.match(r"[^\W\d_]",s)
        # Wrapped author-year entries commonly indent subsequent lines. Never
        # infer a new entry from capitalization alone in a flush-left bibliography.
        split=number is not None or (line_start and (not entries or entries[-1]["number"] is None))
        if not entries or split or previous is None or page["physical_page"]>previous+1:
            entries.append({"number":number,"boundary":"printed_number" if number else "hanging_indent" if line_start else "unresolved_start","parts":[]})
        append_line(entries[-1]["parts"],packet(page["physical_page"],b,n,l))
        previous=page["physical_page"]
    return previous if rows else None


def paper_objects(pages, structure):
    ref_sections=set(structure["bibliography_sections"])
    result={"front_matter":{}, "captions":[], "bibliography":[], "numbered_equations":[],
            "note":"Printed front-matter roles and hanging-indent reference boundaries are candidates; source lines remain verbatim."}
    previous=None
    for page in pages:
        if page["physical_page"]==1:
            result["front_matter"]=front_matter(page)
        result["captions"].extend(caption_objects(page))
        previous=bibliography(page,ref_sections,result["bibliography"],previous)
        for b in page["blocks"]:
            if b["kind"]=="equation" and (b.get("equation_review") or any(l.get("equation_label") for l in b.get("lines",[]))):
                box=b.get("equation_review",{}).get("bbox",b["bbox"])
                result["numbered_equations"].append({"physical_page":page["physical_page"],"anchor":b["id"],
                    "bbox":box,"text":b["text"],"requires_visual_review":bool(b.get("equation_review"))})
    return result
