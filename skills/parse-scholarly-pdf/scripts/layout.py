"""Order positioned lines without using PDF paint order as reading order."""
import bisect
import html
import itertools
import re
import statistics
import unicodedata
from collections import Counter, defaultdict


CAPTION_NUMBER = r"(?:[A-Z]?[.\-]?\d+(?:[.\-]\d+)*|[IVXLCDM]+\b|[一二三四五六七八九十Ⅰ-Ⅻ]+)"
TABLE_CAPTION = re.compile(r"^(?:table|tab\.|表|续表)\s*" + CAPTION_NUMBER, re.I)
FIGURE_CAPTION = re.compile(r"^(?:figure|fig\.?|图|圖)\s*" + CAPTION_NUMBER, re.I)
SECTION_NUMBER = r"(?:[1-9]\d?(?:\.\d+)*|[A-Z](?:\.\d+)+)"
NOTE_MARK = re.compile(r"(?:\d{1,2}|[*†‡§])")
HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")


def union(items):
    boxes = [item["bbox"] for item in items]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def middle_y(item):
    box = item["bbox"]
    return (box[1] + box[3]) / 2


def line_height(item):
    return max(1.0, item["bbox"][3] - item["bbox"][1])


def join_words(words):
    text = ""
    previous = None
    for word in words:
        token = word["text"]
        if previous is not None and token:
            gap = word["bbox"][0] - previous["bbox"][2]
            cjk = lambda c: unicodedata.east_asian_width(c) in ("W", "F")
            small_caps = (re.fullmatch(r"[A-Z]", previous["text"]) and re.fullmatch(r"[A-Z]{2,}", token)
                          and line_height(word) < .91 * line_height(previous) and abs(gap) < .15 * line_height(word))
            if not small_caps and (gap > 0.8 or (gap >= 0 and text[-1:].isalnum() and token[0].isalnum())):
                if not (text and (cjk(text[-1]) or cjk(token[0])) and gap < line_height(word) * .38):
                    text += " "
        text += token
        previous = word
    return text


def line_fragments(words, parent, width):
    """Undo a native line that crosses a large gap; retain every word box."""
    if not words:
        return []
    groups = [[]]
    for word in words:
        if groups[-1]:
            prev = groups[-1][-1]
            gap = word["bbox"][0] - prev["bbox"][2]
            if gap > max(width * .022, 1.45 * min(line_height(word), line_height(prev))):
                groups.append([])
        groups[-1].append(word)
    return [{"bbox": union(g), "text": join_words(g), "words": g, "parent": parent} for g in groups]


def merge_cjk_font_runs(lines):
    """Restore a Chinese line when an embedded Latin font split its run into overlapping fragments."""
    groups = defaultdict(list)
    for ln in lines:
        if isinstance(ln["parent"],int):
            groups[ln["parent"]].append(ln)
    replaced = {}
    removed = set()
    for members in groups.values():
        if len(members)<2:
            continue
        han = [w for ln in members for w in ln["words"] if HAN.search(w["text"])]
        if not han or not any(re.search("[A-Za-z0-9]",ln["text"]) for ln in members):
            continue
        size = statistics.median(line_height(w) for w in han)
        rows = []
        for ln in sorted(members,key=middle_y):
            if not rows or middle_y(ln)-middle_y(rows[-1][0]) > .58*size:
                rows.append([])
            rows[-1].append(ln)
        for row in rows:
            runs = []
            right = float("-inf")
            for ln in sorted(row,key=lambda item:item["bbox"][0]):
                if not runs or ln["bbox"][0]-right > .38*size:
                    runs.append([])
                    right = ln["bbox"][2]
                right=max(right,ln["bbox"][2])
                runs[-1].append(ln)
            for run in runs:
                if len(run)<2 or any(ln.get("glyphs") or ln.get("math_markup_candidate") for ln in run):
                    continue
                if not any(a["bbox"][2]-b["bbox"][0]>.14*size for a,b in zip(run,run[1:])):
                    continue
                if not (any(HAN.search(ln["text"]) for ln in run) and any(re.search("[A-Za-z0-9]",ln["text"]) for ln in run)):
                    continue
                words = sorted((w for ln in run for w in ln["words"]),key=lambda w:w["bbox"][0])
                source=max(run,key=lambda ln:len(HAN.findall(ln["text"])))
                merged = dict(source,words=words,bbox=union(words),text=join_words(words),
                              recovered_font_runs=len(run))
                replaced[id(run[0])]=merged
                removed.update(id(ln) for ln in run[1:])
    return [replaced.get(id(ln),ln) for ln in lines if id(ln) not in removed]


def annotate_typefaces(lines, glyphs):
    """Attach compact evidence for bold headings without copying every page glyph."""
    glyphs = sorted((g for g in glyphs if g["text"].strip()), key=middle_y)
    centers = [middle_y(g) for g in glyphs]
    for line in lines:
        x0, y0, x1, y1 = line["bbox"]
        start = bisect.bisect_left(centers, y0 - .6)
        end = bisect.bisect_right(centers, y1 + .6)
        selected = [g for g in glyphs[start:end] if x0 - .3 <= (g["bbox"][0]+g["bbox"][2])/2 <= x1 + .3]
        if selected:
            heavy = sum(bool(re.search(r"bold|demi|black|heavy|cmbx", g["font"], re.I)) for g in selected)
            line["font_evidence"] = {"dominant_font": Counter(g["font"] for g in selected).most_common(1)[0][0],
                                     "median_pt": round(statistics.median(g["size"] for g in selected), 2),
                                     "bold_fraction": round(heavy / len(selected), 3)}


def classify(line, width, height, typical, page_no):
    text = line["text"].strip()
    box = line["bbox"]
    if re.match(r"^>>>\s+\S", text):
        return "code"
    if re.match(r"^(?:box|框)\s*(?:\d+|[IVX]+)\s*[.:：、]", text, re.I):
        return "box_caption"
    if TABLE_CAPTION.match(text):
        return "table_caption"
    if FIGURE_CAPTION.match(text):
        return "figure_caption"
    if (box[1] < height * .10 or box[3] > height * .90) and re.fullmatch(
            r"(?:[-–—·]\s*)?(?:(?:page|第)\s*)?(?:\d+|[ivxlcdm]+)(?:\s*(?:of|/|共)\s*\d+)?\s*(?:页|頁|[-–—·])?", text, re.I):
        return "page_number"
    if re.match(r"^(?:abstract|summary|摘\s*要|概\s*要)\s*[:：.。]?\s*$", text, re.I):
        return "heading"
    if re.fullmatch(r"(?:references|bibliography|introduction|results(?: and discussion)?|discussion|conclusions?|materials and methods|methods|acknowledg[e]?ments?|参考文献|引言|方法|结[论果]|讨论|致谢)\s*[:：]?", text, re.I):
        return "heading"
    numbered = re.match(r"^(?:" + SECTION_NUMBER + r"[.、]?\s+(?=[^\W\d_])|第[一二三四五六七八九十\d]+[章节])", text)
    # For a corroborated heading style, assess the title itself. Counting the
    # section index as data penalizes titles containing a model version or year.
    title = text[numbered.end():] if numbered and line.get("_numbered_style") and not text.startswith("第") else text
    if (len(text) < 125 and numbered
            and (line.get("_standalone") or line_height(line) > typical * 1.07 or line.get("bold"))
            and not re.search(r"[=∫∑{}|≤≥]", text)
            and sum(c.isalpha() for c in title) >= 2 * sum(c.isdigit() for c in title)
            and not re.search(r"[，,。；;.!?\-]$", text)):
        return "heading"
    if box[1] > .65 * height and len(line["words"]) > 1:
        marker, first = line["words"][:2]
        if (NOTE_MARK.fullmatch(marker["text"]) and line_height(first) <= .95 * typical
                and line_height(marker) < .85 * line_height(first)
                and re.search(r"[^\W\d_]", text) and middle_y(marker) < middle_y(first)):
            return "footnote"
    # Do not call prose with a trailing year a numbered equation.
    symbols = re.search(r"[=≈≃≠≤≥∫∑∏√∂∇×±←→↔∈∝]|[α-ωΑ-Ω]", text)
    number = re.search(r"[（(]\s*[A-Za-z]?\d+(?:[.\-]\d+)*[a-z]?\s*[）)]\s*$", text)
    if symbols and (number or (len(text) < 115 and not re.search(r"(?:[a-zA-Z]{4,}\s+){3}", text))):
        return "equation"
    centered_title = (box[1] < .18 * height and abs((box[0] + box[2]) / 2 - width / 2) < .08 * width
                      and line_height(line) >= typical * 1.20)
    if page_no == 1 and box[1] < .42 * height and (line_height(line) >= typical * 1.35 or centered_title):
        return "title_candidate"
    if len(text) < 135 and (line_height(line) > typical * 1.19 or line.get("bold")) and not re.search(r"[。；;.!?]$", text):
        return "heading_candidate"
    return "paragraph"


def _paired_count(left, right, tolerance):
    right = sorted(right)
    count = 0
    for y in left:
        index = bisect.bisect_left(right, y - tolerance)
        if index < len(right) and right[index] <= y + tolerance:
            count += 1
    return count


def gutters(lines, width, typical):
    """Find persistent white gaps supported by differently aligned, concurrent text."""
    sample = [l for l in lines if l.get("words") and l["kind"] in ("paragraph", "heading", "heading_candidate")
              and l["bbox"][2] - l["bbox"][0] < .72 * width]
    candidates = []
    for pct in range(17, 85):
        x = width * pct / 100
        pad = max(2, .23 * typical)
        left = [l for l in sample if l["bbox"][2] <= x - pad]
        right = [l for l in sample if l["bbox"][0] >= x + pad]
        near_left = [l for l in left if x - l["bbox"][2] < .24 * width]
        near_right = [l for l in right if l["bbox"][0] - x < .16 * width]
        pairs = min(_paired_count([middle_y(l) for l in near_left], [middle_y(l) for l in near_right], 1.8 * typical),
                    _paired_count([middle_y(l) for l in near_right], [middle_y(l) for l in near_left], 1.8 * typical))
        if pairs < 2:
            continue
        crossing = sum(l["bbox"][0] < x - pad and l["bbox"][2] > x + pad for l in sample)
        if pairs < 2 or crossing > max(1, pairs * .42):
            continue
        end = max(l["bbox"][2] for l in near_left)
        start = min(l["bbox"][0] for l in near_right)
        clearance = min(x - end, start - x)
        if start - end < max(5.0, .6 * typical):
            continue
        score = pairs - min(pairs, 2 * crossing) + min(clearance / width, .1)
        candidates.append((score, x))
    selected = []
    for _, x in sorted(candidates, reverse=True):
        if all(abs(x - old) > .21 * width for old in selected):
            selected.append(x)
        if len(selected) == 2:
            break
    return sorted(round(x, 2) for x in selected)


def _inside(line, box):
    x0, y0, x1, y1 = line["bbox"]
    return box[0] - 1 <= (x0+x1)/2 <= box[2] + 1 and box[1] - 1 <= (y0+y1)/2 <= box[3] + 1


def _type_key(line):
    style = line.get("font_evidence", {})
    return style.get("dominant_font"), round(style.get("median_pt", 0), 1)


def _caption_header_rows(lines, typical):
    """Detect aligned labels immediately below a caption, even without table rules."""
    excluded = set()
    for cap in lines:
        if not TABLE_CAPTION.match(cap["text"]):
            continue
        x0, y0, x1, y1 = cap["bbox"]
        if x1 - x0 < 8 * typical:
            continue
        pool = [ln for ln in lines if ln["parent"] != cap["parent"] and ln["bbox"][1] >= y1 - 1
                and ln["bbox"][3] <= y1 + 5*typical and x0-2 <= ln["bbox"][0] < x1
                and ln["bbox"][2] <= x1 + 2*typical and len(ln["text"]) <= 60]
        for item in sorted(pool, key=middle_y):
            row = sorted((ln for ln in pool if abs(middle_y(item)-middle_y(ln)) < .35*typical),
                         key=lambda ln: ln["bbox"][0])
            if len(row) >= 3 and all(b["bbox"][0]-a["bbox"][2] >= .6*typical for a,b in zip(row, row[1:])):
                excluded.update(id(ln) for ln in row)
                break
    return excluded


def _wrapped_headings(lines, typical):
    """Propagate a heading role to other physical lines of the same source title."""
    groups = {}
    for ln in lines:
        groups.setdefault(ln["parent"], []).append(ln)
    for group in groups.values():
        # Hanging CJK subsection titles wrap below the first title character,
        # with a gap to the left-aligned numeric hierarchy. Verify the actual
        # Chinese glyphs' size/position, including when XML has no font label.
        if 2<=len(group)<=3 and any(HAN.search(ln["text"]) for ln in group):
            group.sort(key=middle_y)
            head=group[0]
            if re.match(r"^[1-9]\d?(?:\.\d{1,2}){1,3}\s*(?=[\u3400-\u9fff\uf900-\ufaff])",head["text"]):
                leading=next(w for w in head["words"] if HAN.search(w["text"]))
                h = line_height(leading)
                aligned = all(ln["kind"] in {"heading","paragraph","heading_candidate"} and
                              HAN.search(ln["text"]) and len(ln["text"])<=36 and
                              not re.search(r"[，,。；;：:=<>！？]",ln["text"]) for ln in group)
                if aligned and leading["bbox"][0]-head["bbox"][0]>h and all(
                        abs(ln["bbox"][0]-leading["bbox"][0])<.35*h and
                        .65*h< middle_y(ln)-middle_y(prev)<2.3*h and
                        abs(line_height(ln["words"][0])-h)<.3*h and
                        ln["bbox"][2]<head["bbox"][2]-h
                        for prev,ln in zip(group,group[1:])):
                    for ln in group:
                        ln["kind"]="heading"
                        ln["wrapped_heading"]=True
                    continue
        if not 2 <= len(group) <= 4 or not any(ln["kind"] == "heading" for ln in group):
            continue
        group.sort(key=middle_y)
        if (sum(len(ln["text"]) for ln in group) > 190 or any(
                ln["kind"] not in ("heading", "paragraph", "heading_candidate")
                or not ln.get("font_evidence") for ln in group)):
            continue
        head = group[0]
        # The body may begin in the same Poppler block. A font/size change or
        # terminal punctuation before the last line is a hard boundary.
        if any(_type_key(ln) != _type_key(head) or ln["font_evidence"].get("bold_fraction", 0) < .75
               for ln in group):
            continue
        if any(not (.68*typical < middle_y(b)-middle_y(a) < 2.2*typical)
               or abs(a["bbox"][0]-b["bbox"][0]) > 1.1*typical
               or re.search(r"[.!?。！？;；:]$", a["text"])
               for a,b in zip(group, group[1:])):
            continue
        for ln in group:
            ln["kind"] = "heading"
            ln["wrapped_heading"] = True


def _style_heading(line, by_y, centers, width, height, typical, page_no, display_styles):
    """Require title typography AND neighboring body text in the same column."""
    text, box = line["text"], line["bbox"]
    if (line["kind"] not in ("paragraph", "heading_candidate") or not 3 <= len(text) < 115
            or not re.match(r"[^\W\d_]", text)
            or re.search(r"[.!?;。；，,\-]$|[|=<>]|\d\s*(?:±|%)", text)
            or (page_no == 1 and box[1] < .15 * height)):
        return False
    style = line.get("font_evidence", {})
    is_bold = style.get("bold_fraction", 0) >= .82
    # Some embedded fonts have opaque names that carry no weight information.
    # Require recurring standalone type plus a measured size change into prose.
    recurrent = line.get("_standalone") and _type_key(line) in display_styles
    if not is_bold:
        # A superscript in regular body text inflates the enclosing line box.
        # Require the actual alphabetic words to use the larger type size.
        lexical_heights = [line_height(w) for w in line["words"] if sum(ch.isalpha() for ch in w["text"]) >= 2]
        large_print = lexical_heights and min(lexical_heights) > 1.20 * typical and line.get("_standalone")
        if not large_print and not recurrent:
            return False
    else:
        large_print = False
    start = bisect.bisect_right(centers, box[3])
    end = bisect.bisect_right(centers, box[3] + 3.5 * typical)
    for following in by_y[start:end]:
        a, b, c, d = following["bbox"]
        aligned = abs(a - box[0]) < .045 * width or a <= (box[0] + box[2]) / 2 <= c
        if not aligned or b < box[3] - 1 or c - a < .15 * width:
            continue
        # Exclude column labels and chart legends above rows of values.
        words = re.findall(r"[^\W\d_]+", following["text"])
        if len(words) < 3 and not re.search(r"[\u3400-\u9fff]{7,}", following["text"]):
            continue
        body_style = following.get("font_evidence", {})
        if recurrent and not is_bold and not large_print:
            body_size = body_style.get("median_pt", 0)
            nearby_body = (body_size > 0 and style["median_pt"] >= 1.07 * body_size
                           and style["dominant_font"] != body_style.get("dominant_font")
                           and b - box[3] >= .46 * typical)
            if not nearby_body:
                continue
        if body_style.get("bold_fraction", 0) < .55 and sum(map(len, words)) > .55 * len(following["text"]):
            return True
    return False


def _labelled_lines(lines, tables, width, height, typical, page_no):
    """Reunite detached section labels and superscript footnote markers with their text."""
    parents = Counter(line["parent"] for line in lines)
    body_fonts = Counter()
    for line in lines:
        if len(line["text"]) >= 35 and parents[line["parent"]] >= 3:
            name, size = _type_key(line)
            if name and sum(c.isalpha() for c in line["text"]) >= .60 * len(line["text"]):
                body_fonts[name] += len(line["text"])
    all_weight = sum(body_fonts.values())
    common_fonts = {name for name, weight in body_fonts.items() if weight >= .2 * all_weight}
    style_counts = Counter(_type_key(line) for line in lines if parents[line["parent"]] == 1
                           and line.get("font_evidence") and 3 <= len(line["text"]) < 115
                           and not re.search(r"[.;:!?;。；，,\-]$", line["text"]))
    display_styles = {key for key, count in style_counts.items() if key[0] and common_fonts
                      and key[0] not in common_fonts and count >= 2}
    by_y = sorted(lines, key=middle_y)
    centers = [middle_y(line) for line in by_y]
    attached = set()
    for marker in lines:
        number = marker["text"].strip()
        section = re.fullmatch(SECTION_NUMBER, number) and parents[marker["parent"]] == 1
        note = NOTE_MARK.fullmatch(number) and marker["bbox"][1] > .65 * height
        if not (section or note) or any(_inside(marker, box) for box in tables):
            continue
        y = middle_y(marker)
        lo, hi = bisect.bisect_left(centers, y - typical), bisect.bisect_right(centers, y + typical)
        neighbors = sorted((line for line in by_y[lo:hi] if line["bbox"][0] >= marker["bbox"][2] - .2),
                           key=lambda line: line["bbox"][0])
        for line in neighbors:
            gap = line["bbox"][0] - marker["bbox"][2]
            if gap > 2.1 * typical:
                break
            if id(line) in attached or not re.match(r"[^\W\d_]", line["text"]):
                continue
            h = line_height(line)
            start_note = (note and gap < .65 * typical and .30 * h < line_height(marker) < .85 * h
                          and h <= .95 * typical and .10 * h < middle_y(line) - y < .75 * h)
            start_section = (section and parents[line["parent"]] == 1 and .33 * h <= gap
                             and abs(middle_y(line) - y) <= .16 * h and abs(h-line_height(marker)) < .16 * h
                             and .90 * typical < h and not re.search(r"[,，。；;.!?\-]$", line["text"]))
            if not (start_note or start_section):
                continue
            line["words"] = marker["words"] + line["words"]
            line["text"] = number + " " + line["text"]
            line["bbox"] = union([marker, line])
            if start_section:
                line["_numbered_style"] = True
            attached.add(id(marker))
            break
    kept = [line for line in lines if id(line) not in attached]
    header_rows = _caption_header_rows(kept, typical)
    for line in kept:
        line["_standalone"] = parents[line["parent"]] == 1
        if _type_key(line) in display_styles or line.get("font_evidence", {}).get("bold_fraction", 0) >= .82:
            line["_numbered_style"] = True
        line["kind"] = classify(line, width, height, typical, page_no)
        line.pop("_numbered_style", None)
        if (line["bbox"][1] > .72 * height and line_height(line) < .90 * typical
                and re.match(r"^\d{1,2}[.)]\s+[^\W\d_]", line["text"])):
            # Some journals set note numbers on the ordinary baseline. The next
            # wrapped line outdents the numbered line and shares its text block.
            y = middle_y(line)
            start = bisect.bisect_right(centers, y)
            end = bisect.bisect_right(centers, y + 1.8 * typical)
            if any(n["parent"] == line["parent"] and .35 * typical < line["bbox"][0] - n["bbox"][0] < 2.5 * typical
                   and .75 * line_height(line) <= middle_y(n) - y for n in by_y[start:end]):
                line["kind"] = "footnote"
        if id(line) in header_rows:
            line["kind"] = "table_header_candidate"
        elif not any(_inside(line, box) for box in tables) and _style_heading(
                line, by_y, centers, width, height, typical, page_no, display_styles):
            line["kind"] = "heading"
        del line["_standalone"]
        if line["kind"] == "page_number":
            # A number in a table row near the page edge is distinct from a folio.
            y = middle_y(line)
            lo, hi = bisect.bisect_left(centers, y - .65 * typical), bisect.bisect_right(centers, y + .65 * typical)
            if any(neighbor is not line and max(neighbor["bbox"][0] - line["bbox"][2],
                                                line["bbox"][0] - neighbor["bbox"][2]) < .16 * width
                   for neighbor in by_y[lo:hi]):
                line["kind"] = "paragraph"
    _wrapped_headings(kept, typical)
    return kept


def _bands(objects, width, height, typical):
    # A full-width float often has a short left-aligned caption. Infer column
    # support separately on either side of large, page-wide whitespace.
    stripes = []
    bottom = float("-inf")
    for obj in sorted(objects, key=lambda o: o["bbox"][1]):
        if not stripes or obj["bbox"][1] - bottom > max(2.5 * typical, .033 * height):
            stripes.append([])
        stripes[-1].append(obj)
        bottom = max(bottom, obj["bbox"][3])
    zones = []
    for stripe in stripes:
        cuts = gutters(stripe, width, typical)
        front_matter_break = (zones and any("@" in o.get("text", "") for o in zones[-1][0])
                              and any(re.match(r"^(?:abstract\b|摘\s*要)", o.get("text", ""), re.I) for o in stripe))
        if (zones and not front_matter_break and len(cuts) == len(zones[-1][1])
                and all(abs(a-b)<.09*width for a,b in zip(cuts,zones[-1][1]))):
            zones[-1][0].extend(stripe)
        else:
            zones.append((stripe,cuts))
    return zones


def _zone_order(objects, cuts, zone):
    spanners = sorted([o for o in objects if any(o["bbox"][0] < x - 2 and o["bbox"][2] > x + 2 for x in cuts)],
                      key=lambda o: (middle_y(o), o["bbox"][0]))
    spanning_ids = {id(o) for o in spanners}
    centers = [middle_y(o) for o in spanners]
    bands = {}
    for obj in objects:
        if id(obj) in spanning_ids:
            continue
        band = bisect.bisect_right(centers, middle_y(obj))
        col = bisect.bisect_right(cuts, (obj["bbox"][0] + obj["bbox"][2]) / 2)
        bands.setdefault((band, col), []).append(obj)
    for band in range(len(spanners) + 1):
        for col in range(len(cuts) + 1):
            group = sorted(bands.get((band, col), []), key=lambda o: (round(o["bbox"][1], 1), o["bbox"][0]))
            for o in group:
                yield o, (zone, band, col)
        if band < len(spanners):
            yield spanners[band], (zone, band, -1)


def _paragraph_breaks(lines, typical):
    """Recover first-line indents even when Poppler grouped a whole column as one block."""
    groups = {}
    for item in lines:
        if item["kind"] == "paragraph":
            groups.setdefault(item["parent"], []).append(item)
    starts = set()
    for group in groups.values():
        if len(group) < 4:
            continue
        group.sort(key=middle_y)
        left = statistics.median(item["bbox"][0] for item in group)
        right = statistics.median(item["bbox"][2] for item in group)
        if right - left < 12 * typical:
            continue
        for prev, line, following in zip(group, group[1:], group[2:]):
            box = line["bbox"]
            if (.55 * typical <= box[0] - left <= 2.4 * typical
                    and abs(following["bbox"][0] - left) < .3 * typical
                    and (prev["bbox"][2] < right - .65 * typical
                         or abs(group[0]["bbox"][0] - box[0]) < .25 * typical)
                    and re.search(r"[.!?。！？][”’'\")\]]?$", prev["text"].rstrip())
                    and line["text"][:1] and (line["text"][0].isupper() or "\u3400" <= line["text"][0] <= "\u9fff")
                    and 0 < middle_y(following) - middle_y(line) < 1.8 * typical):
                starts.add(id(line))
    return starts


def make_blocks(lines, elements, width, height, page_no):
    lines = merge_cjk_font_runs(lines)
    prose_heights = [line_height(l) for l in lines if len(l["text"]) >= 30 and l["bbox"][2] - l["bbox"][0] > .19 * width
                     and sum(ch.isalpha() for ch in l["text"]) > .52 * len(l["text"])]
    if len(prose_heights) >= 8:
        prose_heights.sort()
        # Mixed prose, captions and references often occupy different sizes.
        # The upper quartile is more stable when small-print material dominates.
        prose_heights = [prose_heights[int(.75 * (len(prose_heights) - 1))]]
    typical = statistics.median(prose_heights or [line_height(l) for l in lines] or [10.0])
    tables = [e["bbox"] for e in elements if e["kind"] == "table"]
    lines = _labelled_lines(lines, tables, width, height, typical, page_no)
    paragraph_breaks = _paragraph_breaks(lines, typical)
    # Adjacent components of a numbered equation may have been split at tab stops.
    # Keep a prose line containing '(1)' separate unless math can be located beside it.
    consumed = set()
    for eq in (ln for ln in lines if ln["kind"] == "equation"):
        h = line_height(eq)
        box = eq["bbox"]
        glyphs = sorted(eq.get("glyphs", []), key=lambda g: g["bbox"][0])
        visible = lambda s: "".join(s.split())
        if (any(g.get("position_hint") in ("sup_candidate", "sub_candidate") for g in glyphs) and
                visible("".join(g["text"] for g in glyphs)) == visible(eq["text"])):
            text = eq["text"]
            positions = [i for i, char in enumerate(text) if not char.isspace()]
            cursor = plain_start = 0
            marked = []
            for role, group in itertools.groupby(glyphs, key=lambda g: g.get("position_hint")):
                count = sum(len(visible(g["text"])) for g in group)
                if count and role in ("sup_candidate","sub_candidate"):
                    # Put tags around the native characters, preserving all
                    # word separators in neighboring prose on this same line.
                    start, end = positions[cursor], positions[cursor+count-1]+1
                    tag = "sup" if role == "sup_candidate" else "sub"
                    marked.extend([html.escape(text[plain_start:start]), f"<{tag}>{html.escape(text[start:end])}</{tag}>"])
                    plain_start = end
                cursor += count
            marked.append(html.escape(text[plain_start:]))
            eq["math_markup_candidate"] = "".join(marked)
        # Superscripts emitted as independent Poppler lines still belong to
        # the neighboring expression; keep source positions and the inferred role.
        detached = [ln for ln in lines if id(ln) not in consumed and ln["kind"] == "paragraph"
                    and len(ln["text"]) <= 4 and line_height(ln) < .88 * h
                    and not re.fullmatch(r"[（(]\d+[）)]", ln["text"].strip())
                    and box[0]-2 <= ln["bbox"][0] <= box[2]+.65*h
                    and .18*h <= abs(middle_y(ln)-middle_y(eq)) <= h]
        if detached:
            parts = [(w["bbox"][0], html.escape(w["text"]), w, None) for w in eq["words"]]
            eq["script_components"] = []
            for ln in detached:
                tag = "sup" if middle_y(ln)<middle_y(eq) else "sub"
                eq["script_components"].append({"text": ln["text"], "bbox": ln["bbox"], "position_hint": tag+"_candidate"})
                for w in ln["words"]:
                    parts.append((w["bbox"][0], f"<{tag}>{html.escape(w['text'])}</{tag}>", w, tag))
                consumed.add(id(ln))
            parts.sort(key=lambda p: p[0])
            eq["math_markup_candidate"] = "".join((" " if i and p[3] is None else "") + p[1] for i,p in enumerate(parts))
            eq["words"] = [p[2] for p in parts]
            eq["text"] = join_words(eq["words"])
            eq["bbox"] = union([eq,*detached])
    for label in lines:
        if id(label) in consumed or not re.fullmatch(r"[（(]\s*[A-Za-z]?\d+(?:[.\-]\d+)*[a-z]?\s*[）)]", label["text"].strip()):
            continue
        nearby = [l for l in lines if l["kind"] == "equation" and l["bbox"][2] <= label["bbox"][0]
                  and abs(middle_y(l) - middle_y(label)) < typical * .7]
        if nearby:
            eq = max(nearby, key=lambda l: l["bbox"][2])
            eq["words"] += label["words"]
            eq["text"] = eq["text"] + "  " + label["text"]
            eq["equation_label"] = label["text"]
            if "math_markup_candidate" in eq:
                eq["math_markup_candidate"] += "  " + html.escape(label["text"])
            eq["bbox"] = union([eq, label])
            consumed.add(id(label))

    keep = [l for l in lines if id(l) not in consumed]
    # Move in-grid text into its own table block, preserving original line/word evidence.
    for el in elements:
        if el["kind"] == "table":
            captured = [l for l in keep if _inside(l, el["bbox"])]
            el["source_lines"] = captured
            captured_ids = {id(l) for l in captured}
            keep = [l for l in keep if id(l) not in captured_ids]
    objects = keep + elements
    zones = _bands(objects,width,height,typical)
    cuts = sorted({x for _, xs in zones for x in xs})
    ordered = (item for i,(objs,xs) in enumerate(zones) for item in _zone_order(objs,xs,i))

    blocks = []
    last_group = None
    last_line = None
    for obj, group in ordered:
        if "words" not in obj:
            blocks.append(dict(obj, column=group[2], zone=group[0]))
            last_line = None
        else:
            continuation = (last_line is not None and id(obj) not in paragraph_breaks
                            and group == last_group and obj["parent"] == last_line["parent"]
                            and obj["bbox"][1] >= last_line["bbox"][1] + .4 * typical
                            and obj["bbox"][1] - last_line["bbox"][3] < typical * .95
                            and abs(obj["bbox"][0] - last_line["bbox"][0]) < .09 * width)
            wrapped_title = (obj.get("wrapped_heading") and last_line and last_line.get("wrapped_heading")
                             and blocks[-1]["kind"] == "heading")
            can_merge = (continuation and (wrapped_title or (obj["kind"] == "paragraph"
                         and blocks[-1]["kind"] in ("paragraph", "figure_caption", "table_caption", "footnote"))))
            if can_merge:
                block = blocks[-1]
                block["lines"].append(obj)
                block["text"] += "\n" + obj["text"]
                block["bbox"] = union(block["lines"])
            else:
                blocks.append({"kind": obj["kind"], "bbox": obj["bbox"], "text": obj["text"],
                               "column": group[2], "zone": group[0], "lines": [obj]})
            last_line = obj
        last_group = group
    return cuts, blocks


def margin_signature(block, height):
    if block["kind"] not in ("paragraph", "heading_candidate", "heading", "title_candidate"):
        return None
    y0, y1 = block["bbox"][1], block["bbox"][3]
    if y1 < height * .105:
        edge = "running_header"
    elif y0 > height * .90:
        edge = "running_footer"
    else:
        return None
    text = re.sub(r"\s+", " ", block["text"].strip().casefold())
    if len(text) > 160 or not text:
        return None
    return edge, re.sub(r"\d+", "#", text), round(((y0 + y1) / 2) / height * 40)


def repeated_margins(pages):
    counts = Counter()
    for page in pages:
        counts.update(set(filter(None, (margin_signature(b, page["size_pt"][1]) for b in page["blocks"]))))
    return {s for s, count in counts.items() if count >= 2}


def order_furniture(blocks, height):
    """Keep publisher furniture out of column seams while preserving evidence IDs."""
    # First-page correspondence and copyright lines often occur once only,
    # under the left column, while the sentence continues at the top right.
    for block in blocks:
        if block["kind"] != "paragraph" or block["bbox"][1] < .72*height:
            continue
        text = block["text"].strip()
        if (re.match(r"^[✉*∗†‡§\d.\s]*(?:corresponding author|correspondence to|通讯作者|通信作者)\b", text, re.I)
                and "@" in text):
            block["kind"] = "footnote"
        elif (re.match(r"^(?:copyright\s+)?©\s*(?:19|20)\d\d", text, re.I)
              and re.search(r"open.access|creative commons|rights reserved|licen[sc]", text, re.I)):
            block["kind"] = "running_footer"
    # A single selected page has no cross-page repeats. Recognize a three-part
    # publisher strip only when both sides corroborate an isolated printed folio.
    edge = [b for b in blocks if b["bbox"][1] > .92 * height and
            b["kind"] in ("paragraph", "running_footer", "page_number") and len(b.get("lines", [])) == 1]
    for number in edge:
        if not re.fullmatch(r"\s*(?:\d{1,5}|[ivxlcdm]{1,8})\s*", number["text"], re.I):
            continue
        same_line = [b for b in edge if b is not number and abs(middle_y(b)-middle_y(number)) < .5*line_height(number)]
        left = [b for b in same_line if b["bbox"][2] < number["bbox"][0] - 2*line_height(number)]
        right = [b for b in same_line if b["bbox"][0] > number["bbox"][2] + 2*line_height(number)]
        for a, c in itertools.product(left, right):
            text = a["text"] + " " + c["text"]
            if re.search(r"https?://|\bwww\.|copyright|©", text, re.I) and re.search(r"\b(?:vol(?:ume)?\.?|issue|issn)\s*\d", text, re.I):
                a["kind"] = c["kind"] = "running_footer"
                number["kind"] = "page_number"
    top, body, notes, bottom = [], [], [], []
    for block in blocks:
        kind = block["kind"]
        if kind == "running_header" or (kind == "page_number" and middle_y(block) < height / 2):
            top.append(block)
        elif kind in ("running_footer", "page_number"):
            bottom.append(block)
        elif kind == "footnote":
            notes.append(block)
        else:
            body.append(block)
    return top + body + notes + bottom
