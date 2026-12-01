"""Optional vector geometry. Text and OCR extraction also work without these libraries."""
import bisect
import math
import re
import statistics
from layout import annotate_typefaces, join_words


def aligned_edges(values, tol=2.0):
    clusters = []
    for value in sorted(values):
        if not clusters or value - clusters[-1][0] > tol:
            clusters.append([])
        clusters[-1].append(value)
    return [round(statistics.median(c), 2) for c in clusters]


def table_from_rectangles(rectangles, matrix, engine):
    xs = aligned_edges(p for box in rectangles for p in (box[0], box[2]))
    ys = aligned_edges(p for box in rectangles for p in (box[1], box[3]))
    if len(xs) < 3 or len(ys) < 3:
        return None
    def nearest(edges, v):
        return min(range(len(edges)), key=lambda n: abs(edges[n] - v))
    cells = []
    for b in sorted(set(tuple(v) for v in rectangles), key=lambda v: (v[1], v[0])):
        i, j = nearest(ys, b[1]), nearest(xs, b[0])
        i2, j2 = nearest(ys, b[3]), nearest(xs, b[2])
        if i2 <= i or j2 <= j:
            continue
        cells.append({"row": i + 1, "col": j + 1, "rowspan": i2-i, "colspan": j2-j, "bbox": list(b)})
    # Rows returned by different PDF libraries compress merged cells differently.
    # Cell values will be assigned by physical word centers, never by matrix index alone.
    return {"kind": "table", "bbox": [xs[0], ys[0], xs[-1], ys[-1]], "text": "",
            "nrows": len(ys)-1, "ncols": len(xs)-1, "cells": cells,
            "engine_matrix": matrix, "method": engine}


def populate_table(table, lines, join_words):
    """Assign once by geometry; retain unassigned glyphs in source_lines."""
    x_edges = aligned_edges(p for c in table["cells"] for p in (c["bbox"][0], c["bbox"][2]))
    y_edges = aligned_edges(p for c in table["cells"] for p in (c["bbox"][1], c["bbox"][3]))
    slots = {(r, col): idx for idx, c in enumerate(table["cells"])
             for r in range(c["row"]-1, c["row"]-1+c["rowspan"])
             for col in range(c["col"]-1, c["col"]-1+c["colspan"])}
    rows = [[] for _ in table["cells"]]
    for line in lines:
        current = {}
        for w in line.get("words", []):
            x0, y0, x1, y1 = w["bbox"]
            cx, cy = (x0+x1)/2, (y0+y1)/2
            idx = slots.get((bisect.bisect_right(y_edges, cy)-1, bisect.bisect_right(x_edges, cx)-1))
            if idx is not None:
                c = table["cells"][idx]["bbox"]
                if c[0]-.5 <= cx <= c[2]+.5 and c[1]-.5 <= cy <= c[3]+.5:
                    current.setdefault(idx, []).append(w)
        for idx, words in current.items():
            rows[idx].append((line["bbox"][1], line["bbox"][0], join_words(words)))
    for cell, texts in zip(table["cells"], rows):
        cell["text"] = "\n".join(t for _, _, t in sorted(texts))
    table["text"] = "\n".join(" | ".join(c["text"].replace("\n", " ") for c in table["cells"] if c["row"] == i)
                               for i in range(1, table["nrows"]+1))


def open_geometry(path):
    try:
        import pdfplumber
        return "pdfplumber", pdfplumber.open(str(path))
    except (ImportError, OSError, ValueError, RuntimeError):
        pass
    try:
        import fitz
        return "pymupdf", fitz.open(str(path))
    except (ImportError, AttributeError, OSError, ValueError, RuntimeError):
        return None, None


def _box(raw, offset=(0, 0)):
    return [round(float(x) - offset[i % 2], 2) for i, x in enumerate(raw)]


def _annotate_formula(line, glyphs):
    a, b, c, d = line["bbox"]
    inside = [g for g in glyphs if a-1 <= (g["bbox"][0]+g["bbox"][2])/2 <= c+1
              and b-1 <= (g["bbox"][1]+g["bbox"][3])/2 <= d+1]
    if not inside:
        return
    # Baseline and size are evidence. Positional script labels are tentative.
    sizes = [g["size"] for g in inside if g["text"].strip()]
    if not sizes:
        return
    main = max(statistics.median(sizes), max(sizes) * .9)
    baseline = statistics.median(g["bbox"][3] for g in inside if g["size"] >= .9 * main)
    for glyph in inside:
        role = "baseline"
        if glyph["size"] < .9 * main:
            delta = glyph["bbox"][3] - baseline
            role = "sup_candidate" if delta < -.16 * main else "sub_candidate" if delta > .08 * main else "small"
        glyph["position_hint"] = role
    line["glyphs"] = inside


def visual_elements(geometry, number, size, lines):
    kind, doc = geometry
    if doc is None:
        return [], []
    page = None
    width, height = size
    elements, glyphs, notes = [], [], []
    try:
        if kind == "pdfplumber":
            page = doc.pages[number-1]
            pb = page.cropbox or page.bbox
            if abs(pb[2]-pb[0]-width) > 2 or abs(pb[3]-pb[1]-height) > 2:
                return [], ["vector_geometry_coordinate_mismatch"]
            offset = pb[0], pb[1]
            images = [_box([i["x0"], i["top"], i["x1"], i["bottom"]], offset) for i in page.images]
            # Few/no ruling edges is common in prose and camera-ready figures.
            tables = page.find_tables() if len(page.edges) >= 4 else []
            table_boxes = [([_box(c, offset) for c in t.cells if c], t.extract(), "pdfplumber-lines") for t in tables]
            glyphs = [{"text": c["text"], "size": round(c["size"], 2), "font": c["fontname"],
                       "bbox": _box([c["x0"], c["top"], c["x1"], c["bottom"]], offset)} for c in page.chars]
        else:
            page = doc[number-1]
            if page.rotation or abs(page.rect.width-width) > 2 or abs(page.rect.height-height) > 2:
                return [], ["vector_geometry_coordinate_mismatch"]
            images = [_box(i["bbox"]) for i in page.get_image_info()]
            tables = page.find_tables().tables if hasattr(page, "find_tables") else []
            table_boxes = [([_box(c) for c in t.cells if c], t.extract(), "pymupdf-lines") for t in tables]
            raw = page.get_text("rawdict", flags=0)
            for b in raw["blocks"]:
                for ln in b.get("lines", []):
                    for span in ln["spans"]:
                        glyphs.extend({"text": c["c"], "size": round(span["size"], 2),
                                       "font": span["font"], "bbox": _box(c["bbox"])} for c in span["chars"])
        for rectangles, matrix, method in table_boxes:
            t = table_from_rectangles(rectangles, matrix, method)
            if t and any(str(v or "").strip() for row in matrix for v in row):
                populate_table(t, lines, join_words)
                # Chart gridlines can form a large rectangular mesh with a
                # single legend fragment. Keep its geometry for inspection;
                # it has insufficient printed cells to appropriate a caption.
                if min(t["nrows"],t["ncols"])>=3 and sum(bool(c["text"].strip()) for c in t["cells"])<=1:
                    t["kind"] = "sparse_vector_grid"
                elements.append(t)
        for box in images:
            if min(box[2]-box[0], box[3]-box[1]) < 10 or not all(math.isfinite(x) for x in box):
                continue
            if (box[2]-box[0])*(box[3]-box[1]) >= .82 * width*height:
                notes.append("page_size_raster")
                continue
            if box[2] <= 0 or box[3] <= 0 or box[0] >= width or box[1] >= height:
                continue
            elements.append({"kind": "image_region", "bbox": [max(0,box[0]),max(0,box[1]),min(width,box[2]),min(height,box[3])],
                             "text": "", "method": kind})
        annotate_typefaces(lines, glyphs)
        for line in lines:
            if re.search(r"[=≈≠≤≥∫∑√∂∇×±α-ωΑ-Ω⁰-₉]", line["text"]):
                _annotate_formula(line, glyphs)
        return elements, list(dict.fromkeys(notes))
    finally:
        if kind == "pdfplumber" and page is not None and hasattr(page, "close"):
            page.close()
