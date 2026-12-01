"""Recover line-level typeface evidence from Poppler when Python geometry is absent."""
from collections import defaultdict
import bisect
import html
import re
import statistics
import unicodedata
import xml.etree.ElementTree as ET


def key(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def script_evidence(line, rows, centers):
    """Recognize printed one-line scripts from font runs without changing native text."""
    text = line["text"]
    if (not re.search(r"[=≈≠≤≥∫∑√∂∇×±α-ωΑ-Ω]", text) or text.lstrip().startswith((">>>", "..."))
            or len(text) > 240 or not text.strip()):
        return
    x0, y0, x1, y1 = line["bbox"]
    lo = bisect.bisect_left(centers, y0-.6)
    hi = bisect.bisect_right(centers, y1+.6)
    spans = sorted((s for s in rows[lo:hi] if s["bbox"][0] >= x0-1 and s["bbox"][2] <= x1+1),
                   key=lambda s: s["bbox"][0])
    # Require literal identity including every mathematical symbol. This also
    # rejects fractions, stacked limits and incidental nearby text in another row.
    compact = lambda value: "".join(value.split())
    if len(spans) < 2 or compact("".join(s["text"] for s in spans)) != compact(text):
        return
    size = statistics.median_high(s["size"] for s in spans)
    main = [s for s in spans if s["size"] >= .93*size]
    if size <= 0 or not main:
        return
    body_center = statistics.median((s["bbox"][1]+s["bbox"][3])/2 for s in main)
    # Anchor every script to a preceding base on the same printed line.
    markup, evidence = [], []
    source_chars = [i for i, char in enumerate(text) if not char.isspace()]
    plain_start = char_index = 0
    for i,s in enumerate(spans):
        count = len(compact(s["text"]))
        if not count:
            continue
        left, top, _, bottom = s["bbox"]
        delta = (top+bottom)/2 - body_center
        if i and .42*size <= s["size"] <= .86*size and len(compact(s["text"])) <= 10:
            gap = left - spans[i-1]["bbox"][2]
            tag = "sup" if delta < -.15*size else "sub" if delta > .115*size else None
            if tag and -.20*size <= gap <= .55*size:
                start, end = source_chars[char_index], source_chars[char_index+count-1]+1
                markup.extend((html.escape(text[plain_start:start]),
                               f"<{tag}>{html.escape(text[start:end])}</{tag}>"))
                plain_start = end
                evidence.append({**s, "position_hint": tag+"_candidate", "source": "pdftohtml-xml-font-run"})
        char_index += count
    if evidence:
        markup.append(html.escape(text[plain_start:]))
        line["math_markup_candidate"] = "".join(markup)
        line["script_components"] = evidence


def attach(pdf, number, size, lines, run, timeout):
    data = run(["pdftohtml", "-f", number, "-l", number, "-xml", "-stdout", "-i", "-zoom", "1",
                "-noroundcoord", "-fontfullname", pdf], timeout)
    root = ET.fromstring(re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"\xef\xbf\xbd", data))
    page = root.find("page")
    if page is None or any(abs(float(page.get(k)) - v) > 1.2 for k, v in zip(("width", "height"), size)):
        return 0
    fonts = {f.get("id"): f.attrib for f in page.findall("fontspec")}
    by_text = defaultdict(list)
    spans = []
    for t in page.findall("text"):
        x, y, w, h = (float(t.get(k)) for k in ("left", "top", "width", "height"))
        font = fonts.get(t.get("font"))
        if font and w > 0 and h > 0:
            text = "".join(t.itertext())
            by_text[key(text)].append((x, y, w, h, font, t))
            if text.strip():
                spans.append({"text": text, "bbox": [round(v, 3) for v in (x,y,x+w,y+h)],
                              "size": float(font["size"]), "font": font["family"]})
    center = lambda s: (s["bbox"][1]+s["bbox"][3])/2
    spans.sort(key=center)
    centers = [center(s) for s in spans]
    matched = 0
    for line in lines:
        script_evidence(line, spans, centers)
        a, b, c, d = line["bbox"]
        if "font_evidence" in line:
            continue
        candidates = []
        for x, y, w, h, font, node in by_text.get(key(line["text"]), ()):
            overlap = max(0, min(c, x+w) - max(a, x))
            if overlap/max(c-a, w, 1) > .83 and abs((b+d)/2 - (y+h/2)) <= max(2.2, .38*h):
                candidates.append((font, node))
        if len(candidates) == 1:
            font, node = candidates[0]
            name = font["family"]
            chars = key("".join(node.itertext()))
            bold = sum(len(key("".join(ele.itertext()))) for ele in node.iter("b"))
            fraction = 1.0 if re.search(r"bold|demi|black|heavy|cmbx", name, re.I) else min(1, bold/max(1, len(chars)))
            line["font_evidence"] = {"dominant_font": name, "median_pt": float(font["size"]),
                                     "bold_fraction": round(fraction, 3), "source": "poppler-xml"}
            matched += 1
    return matched
