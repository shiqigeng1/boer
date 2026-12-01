"""Recover line-level typeface evidence from Poppler when Python geometry is absent."""
from collections import defaultdict
import re
import unicodedata
import xml.etree.ElementTree as ET


def key(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def attach(pdf, number, size, lines, run, timeout):
    data = run(["pdftohtml", "-f", number, "-l", number, "-xml", "-stdout", "-i", "-zoom", "1",
                "-noroundcoord", "-fontfullname", pdf], timeout)
    root = ET.fromstring(re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"\xef\xbf\xbd", data))
    page = root.find("page")
    if page is None or any(abs(float(page.get(k)) - v) > 1.2 for k, v in zip(("width", "height"), size)):
        return 0
    fonts = {f.get("id"): f.attrib for f in page.findall("fontspec")}
    by_text = defaultdict(list)
    for t in page.findall("text"):
        x, y, w, h = (float(t.get(k)) for k in ("left", "top", "width", "height"))
        font = fonts.get(t.get("font"))
        if font and w > 0 and h > 0:
            by_text[key("".join(t.itertext()))].append((x, y, w, h, font, t))
    matched = 0
    for line in lines:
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
