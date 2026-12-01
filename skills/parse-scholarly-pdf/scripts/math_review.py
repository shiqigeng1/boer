"""Group visible pieces of a numbered, two-dimensional display for visual review."""
import html
import re
import statistics


NUMBER = re.compile(r"[（(]\s*[A-Za-z]?\d+(?:[.\-]\d+)*[a-z]?\s*[）)]\s*$")
LARGE_OPERATOR = re.compile(r"[∑Σ∫∬∮∏⋃⋂]|arg\s*(?:min|max)")


def body_box(block):
    words = [w["bbox"] for line in block["lines"] for w in line["words"] if not NUMBER.fullmatch(w["text"])]
    return envelope(words) if words else block["bbox"]


def envelope(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def fraction_operand(words):
    """Transcribe positioned words; retain nested rises only for adjacent smaller type."""
    ordered = sorted(words, key=lambda w: w["bbox"][0])
    box = envelope([w["bbox"] for w in ordered])
    levels, output, previous_depth = [], [], 0
    for w in ordered:
        x, y, r, b = w["bbox"]
        h, center = max(1., b-y), (b+y)/2
        if not levels:
            depth = 0
        else:
            taller, baseline, right = levels[-1]
            if (.45*taller <= h <= .86*taller and center < baseline-.15*taller
                    and -.18*taller <= x-right <= .65*taller and len(levels)<3):
                depth = len(levels)
            else:
                matches = [i for i,(size, mid, _) in enumerate(levels)
                           if .84*size <= h <= 1.22*size and abs(center-mid)<.25*size]
                if not matches:
                    return {"bbox":box, "words":ordered}
                depth = matches[-1]
        output.append("</sup>"*(previous_depth-depth) if depth < previous_depth else "<sup>"*(depth-previous_depth))
        output.append(html.escape(w["text"]))
        levels = levels[:depth]+[(h,center,r)]
        previous_depth = depth
    output.append("</sup>"*previous_depth)
    return {"bbox":box, "words":ordered, "html_candidate":"".join(output)}


def fractions_for(blocks, anchor, rules):
    if not rules:
        return [], []
    line_words = [w for l in anchor["lines"] for w in l["words"]]
    number = next((w for w in reversed(line_words) if NUMBER.fullmatch(w["text"])), None)
    if number is None:
        return [], []
    nx, top, _, bottom = number["bbox"]
    mid, h = (top+bottom)/2, max(3.,bottom-top)
    line_blocks = [b for b in blocks if b["column"] == anchor["column"] and b.get("lines")
                   and b["bbox"][1] < mid+2.4*h and b["bbox"][3] > mid-2.4*h]
    found, related = [], []
    for y, left, right in rules:
        width = right-left
        if abs(y-mid) > .48*h or not .55*h < width < 17*h or right >= nx-2:
            continue
        # A fraction belongs to this numbered expression only if its bar meets a
        # same-baseline equation operator. A figure axis or underline nearby is insufficient.
        if not any(re.search(r"[=+−≈<>≤≥∑∫∏]",w["text"]) and
                   abs((w["bbox"][1]+w["bbox"][3])/2-y)<.65*h and
                   min(abs(left-w["bbox"][2]),abs(right-w["bbox"][0])) <= 1.1*h for w in line_words):
            continue
        sides = [[], []]
        owners = []
        for b in line_blocks:
            for line in b["lines"]:
                for w in line["words"]:
                    x, t, r, bot = w["bbox"]
                    if x < left-1.35 or r > right+1.35:
                        continue
                    cy = (t+bot)/2
                    if abs(cy-y) > 2.0*h:
                        continue
                    if bot <= y+.45 or t >= y-.45:
                        sides[int(cy > y)].append({"text":w["text"],"bbox":w["bbox"],"block_id":b["id"]})
                        if b["id"] not in owners:
                            owners.append(b["id"])
        if any(not side or len(side)>50 for side in sides):
            continue
        boxes = [envelope([w["bbox"] for w in side]) for side in sides]
        if (any(abs((box[0]+box[2]-left-right)/2) > max(.55*h,.14*width) for box in boxes)
                or max(box[2]-box[0] for box in boxes)<.55*width
                or y-boxes[0][3]>.9*h or boxes[1][1]-y>.9*h):
            continue
        # Reject an underline in prose: neither operand should come from a line
        # that spans substantially beyond both ends of the short local rule.
        if any(l["bbox"][0] < left-1.5*h and l["bbox"][2] > right+1.5*h
               for b in line_blocks if b["id"] in owners and b is not anchor for l in b["lines"]):
            continue
        found.append({"rule_y_x0_x1":[y,left,right], "source":"pdftocairo-vector-rule",
                      "numerator":fraction_operand(sides[0]), "denominator":fraction_operand(sides[1])})
        related.extend(b for b in line_blocks if b["id"] in owners)
        # Collect the rest of the very same display baseline. A fraction can
        # occupy only a small part of an expression extending to either side.
        for b in line_blocks:
            if (b is not anchor and b not in related and b["bbox"][2] <= nx+1 and
                    b["bbox"][1] <= y <= b["bbox"][3] and
                    re.search(r"[=+−∑∫∏]",b["text"]) and len(b["text"]) < 95
                    and not re.search(r"[a-zA-Z]{5,}", b["text"])):
                related.append(b)
    return found, related


def case_display(blocks, anchor):
    """Locate aligned conditions, a left-hand equality and their shared equation number."""
    label = next((w for line in anchor["lines"] for w in reversed(line["words"])
                  if NUMBER.fullmatch(w["text"])), None)
    if not label:
        return [], []
    nx, nt, nr, nb = label["bbox"]
    h, ny = max(3., nb-nt), (nt+nb)/2
    nearby = [b for b in blocks if b["column"] == anchor["column"] and b.get("lines")
              and b["bbox"][1] < ny+3*h and b["bbox"][3] > ny-3*h]
    words = [(b, w) for b in nearby for line in b["lines"] for w in line["words"]]
    markers = [(b, w) for b,w in words
               if w["text"].lower().strip(",:，：") in {"if","when","otherwise","若","当","其他"}
               and w["bbox"][2] < nx and abs((w["bbox"][1]+w["bbox"][3])/2-ny) <= 2.3*h]
    for _, seed in markers:
        cx = seed["bbox"][0]
        rows = sorted(((b,w) for b,w in markers if abs(w["bbox"][0]-cx) < .8*h),
                      key=lambda pair: pair[1]["bbox"][1])
        centers = [(w["bbox"][1]+w["bbox"][3])/2 for _,w in rows]
        if (len(centers) < 2 or not centers[0]-.55*h <= ny <= centers[-1]+.55*h
                or not all(.55*h <= b-a <= 2.15*h for a,b in zip(centers, centers[1:]))):
            continue
        # Require an actual left-hand mathematical equality between the rows.
        # Ordinary prose containing multiple "if" lines cannot supply a display.
        lefts = [b["bbox"][0] for b,w in words if w["text"].endswith("=")
                 and b["kind"] == "equation" and len(b["text"]) <= 75
                 and not re.search(r"[A-Za-z]{5,}", b["text"])
                 and w["bbox"][2] <= cx-h and abs((w["bbox"][1]+w["bbox"][3])/2-ny) <= .65*h]
        if not lefts:
            continue
        top, bottom = rows[0][1]["bbox"][1]-.95*h, rows[-1][1]["bbox"][3]+.45*h
        parts = [b for b in nearby if b["kind"] in {"equation", "paragraph", "heading_candidate"}
                 and b["bbox"][0] >= min(lefts)-.45*h and b["bbox"][2] <= nr+.4*h
                 and b["bbox"][1] >= top and b["bbox"][3] <= bottom and len(b["text"]) <= 120]
        if anchor in parts and all(b in parts for b,_ in rows):
            evidence = [{"text": w["text"], "bbox": w["bbox"], "block_id": b["id"]} for b,w in rows]
            return parts, evidence
    return [], []


def flag_display_math(blocks, equation_rules=()):
    displays = [b for b in blocks if b["kind"] == "equation" and b.get("lines")]
    bodies = {b["id"]: body_box(b) for b in displays}
    for anchor in displays:
        match = NUMBER.search(anchor["text"])
        if not match:
            continue
        a = bodies[anchor["id"]]
        h = statistics.median(max(1, w["bbox"][3]-w["bbox"][1]) for l in anchor["lines"] for w in l["words"])
        # A wide space can split an equation from its right-hand condition and number.
        left = [b for b in displays if b is not anchor and not NUMBER.search(b["text"])
                and b["column"] == anchor["column"] and LARGE_OPERATOR.search(b["text"])
                and -1 <= a[0]-bodies[b["id"]][2] < 4*h
                and abs(a[1]+a[3]-bodies[b["id"]][1]-bodies[b["id"]][3]) < 1.7*h]
        main = [*left, anchor]
        fractions, side_blocks = fractions_for(blocks, anchor, equation_rules)
        cases, condition_markers = case_display(blocks, anchor)
        operators = [w["bbox"] for b in main for line in b["lines"] for w in line["words"]
                     if LARGE_OPERATOR.search(w["text"])]
        if not operators and not fractions and not cases:
            continue
        pieces = []
        for part in displays:
            if part in main or part["column"] != anchor["column"] or NUMBER.search(part["text"]):
                continue
            compact = "".join(part["text"].split())
            if len(compact) > 14:
                continue
            x, y, r, bottom = bodies[part["id"]]
            if any(x <= op[2]+.85*h and r >= op[0]-.85*h and
                   .36*h < abs((bottom+y-op[1]-op[3])/2) < 2.7*h for op in operators):
                pieces.append(part)
        has_displaced = any(
            s.get("source") != "pdftohtml-xml-font-run" and
            any(s["bbox"][0] <= op[2]+.6*h and s["bbox"][2] >= op[0]-.6*h for op in operators)
            for b in main for line in b["lines"] for s in line.get("script_components", []))
        if not pieces and not (has_displaced or left or fractions or cases):
            continue
        selected = list({b["id"]:b for b in [*main, *pieces, *side_blocks, *cases]}.values())
        anchor["equation_review"] = {
            "status": "needs_visual_review", "number": match.group().strip(),
            "reason": ("aligned case conditions beside an equality; verify each branch, operator and script in the image" if cases else
                       "positioned numerator and denominator separated by a printed rule" if fractions else
                       "large operator with detached runs or neighboring mathematical fragments"),
            "bbox": envelope([b["bbox"] for b in selected]),
            "block_ids": [b["id"] for b in selected],
        }
        if cases:
            # These are source word positions, not inferred branch semantics.
            anchor["equation_review"]["condition_markers"] = condition_markers
        if fractions:
            review = anchor["equation_review"]
            review["fractions"] = fractions
            first_edge = min(f["rule_y_x0_x1"][1] for f in fractions)
            prefix = [{"text":w["text"], "bbox":w["bbox"], "block_id":anchor["id"]}
                      for line in anchor["lines"] for w in line["words"] if w["bbox"][2] <= first_edge+.4]
            if prefix:
                review["prefix"] = fraction_operand(prefix)
        for b in selected:
            if b is not anchor:
                b["equation_review_parent"] = anchor["id"]
            for line in b["lines"]:
                # Raw words and their original boxes survive; a one-line string
                # cannot distinguish a limit from an exponent on this display.
                line.pop("math_markup_candidate", None)
