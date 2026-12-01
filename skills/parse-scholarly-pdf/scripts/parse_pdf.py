"""Extract a verifiable page index, editable text and source-page renders."""
import argparse
import csv
import hashlib
import html
import io
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

from layout import (join_words, line_fragments, make_blocks, margin_signature, middle_y,
                    order_furniture, repeated_margins)
from pdf_elements import open_geometry, visual_elements
from document_structure import FURNITURE, check_words, document_structure, word_inventory
from table_series import export_tables
from reading_view import RECOVERED, outside_table, page_guide, table_views
from math_review import flag_display_math
from scan_quality import hidden_overlay, recognize_scan
from figure_regions import attach_figures
from paper_objects import order_reference_start, paper_objects


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent,
                                     prefix=".writing-", delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(content)
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    os.replace(tmp, path)


def write_json(path, data):
    write(path, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def run(args, timeout):
    proc = subprocess.run([str(s) for s in args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=max(.1, timeout), env={**os.environ, "LC_ALL": "C"})
    if proc.returncode:
        msg = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ValueError(f"{Path(args[0]).stem} exit {proc.returncode}: " + " ".join(msg[-3:])[:450])
    return proc.stdout


def page_set(spec, count):
    if not spec:
        return list(range(1, count+1))
    nums = set()
    for piece in spec.split(","):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", piece.strip())
        if not m:
            raise ValueError(f"invalid page selection: {piece}")
        first, last = int(m[1]), int(m[2] or m[1])
        if not 1 <= first <= last <= count:
            raise ValueError(f"page selection out of 1..{count}: {piece}")
        nums.update(range(first, last+1))
    return sorted(nums)


def xml_page(pdf, n, timeout):
    data = run(["pdftotext", "-f", n, "-l", n, "-cropbox", "-bbox-layout", "-enc", "UTF-8", pdf, "-"], timeout)
    # Some embedded PDF fonts leak raw C0 bytes into Poppler's UTF-8 XHTML.
    # Replace exactly the XML 1.0 forbidden controls. Invalid markup still fails.
    xml = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", "\ufffd".encode("utf-8"), data)
    page = ET.fromstring(xml).find(".//{*}page")
    if page is None:
        raise ValueError("pdftotext supplied no page")
    width, height = (float(page.attrib[k]) for k in ("width", "height"))
    lines = []
    for index, block in enumerate(page.iterfind(".//{*}block")):
        for line in block.iterfind("{*}line"):
            words = []
            for word in line.iterfind("{*}word"):
                val = "".join(word.itertext())
                if val:
                    words.append({"text": val, "bbox": [round(float(word.attrib[k]), 2)
                                  for k in ("xMin", "yMin", "xMax", "yMax")]})
                    if "\ufffd" in val:
                        words[-1]["issues"] = ["unresolved_native_glyph"]
            lines.extend(line_fragments(words, index, width))
    return [width, height], lines


def page_geometry(pdf, n, timeout):
    data = run(["pdfinfo", "-f", n, "-l", n, "-box", pdf], timeout).decode("utf-8", "replace")
    match = re.search(r"CropBox:\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", data)
    if not match:
        raise ValueError("could not recover page crop box")
    x0, y0, x1, y1 = map(float, match.groups())
    rotation = re.search(r"(?:Page\s+\d+\s+rot|Page rot):\s+(-?\d+)", data)
    return [x1-x0, y1-y0], int(rotation[1]) % 360 if rotation else 0


def png_size(path):
    with path.open("rb") as stream:
        header = stream.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError("renderer did not write a PNG")
    return struct.unpack(">II", header[16:24])


def render(pdf, n, dest, dpi, timeout):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as td:
        prefix = Path(td) / "page"
        run(["pdftoppm", "-f", n, "-l", n, "-cropbox", "-singlefile", "-r", dpi, "-png", pdf, prefix], timeout)
        tmp = prefix.with_suffix(".png")
        dims = png_size(tmp)
        os.replace(tmp, dest)
    return dims


def ocr_image(path, size, langs, mode, timeout):
    data = run(["tesseract", path, "stdout", "-l", langs, "--psm", mode, "tsv"], timeout)
    px, py = png_size(path)
    sx, sy = size[0]/px, size[1]/py
    groups, confidence = {}, []
    for row in csv.DictReader(io.StringIO(data.decode("utf-8", "replace")), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row.get("level") != "5" or not (row.get("text") or "").strip():
            continue
        x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
        conf = float(row["conf"])
        word = {"text": row["text"], "confidence": round(conf, 1),
                "bbox": [round(x*sx, 2), round(y*sy, 2), round((x+w)*sx, 2), round((y+h)*sy, 2)]}
        key = (row["block_num"], row["par_num"], row["line_num"])
        groups.setdefault(key, []).append(word)
        confidence.append(conf)
    lines = []
    for k, words in groups.items():
        lines.extend(line_fragments(words, "ocr-"+"-".join(k[:2]), size[0]))
    return lines, {"engine": "tesseract", "languages": langs, "psm": mode, "raster_px": [px, py],
                   "word_count": len(confidence), "words_below_65": sum(c < 65 for c in confidence),
                   "mean_confidence": round(statistics.mean(confidence), 1) if confidence else None}


def corrupt_ratio(lines):
    text = "".join(l["text"] for l in lines)
    bad = sum(c == "\ufffd" or "\ue000" <= c <= "\uf8ff" or ord(c) < 32 for c in text)
    bad += sum(len(m[0]) for m in re.finditer(r"\(cid:\d+\)", text))
    return bad / max(1, len(text))


def supplement_native(native, recognized, width):
    """Prefer reliable native words where the OCR repeats the printed text layer."""
    native_words = [w["bbox"] for line in native for w in line["words"]]
    extra = []
    for line in recognized:
        kept = []
        for word in line["words"]:
            x0,y0,x1,y1 = word["bbox"]
            x,y = (x0+x1)/2, (y0+y1)/2
            if not any(a-2 <= x <= c+2 and b-2 <= y <= d+2 for a,b,c,d in native_words):
                kept.append(word)
        for fragment in line_fragments(kept, line["parent"], width):
            fragment["source"] = "tesseract"
            extra.append(fragment)
    for line in native:
        line["source"] = "poppler-bbox"
    return native + extra, len(extra)


def nearby_tables(page):
    """Unruled regions are hypotheses; retain their observed cells in reading order."""
    blocks = page["blocks"]
    h = page["size_pt"][1]
    for cap in (b for b in blocks if b["kind"] == "table_caption"):
        ruled = [b for b in blocks if b["kind"] == "table" and
                 b["bbox"][0] < cap["bbox"][2]+5 and b["bbox"][2] > cap["bbox"][0]-5]
        if ruled:
            def distance(b):
                return max(0, b["bbox"][1]-cap["bbox"][3], cap["bbox"][1]-b["bbox"][3])
            nearest = min(ruled, key=distance)
            if distance(nearest) < min(65, h*.10):
                cap["target_candidate"] = nearest["id"]
                continue
        # Restrict to compact, aligned rows immediately adjacent to the printed caption.
        # A missing cell stays absent. This avoids turning the second prose column into numbers.
        owners = {id(l): b["id"] for b in blocks for l in b.get("lines", [])}
        all_lines = [l for b in blocks if b["kind"] in ("paragraph", "heading", "heading_candidate")
                     for l in b.get("lines", [])]
        for after in (True, False):
            boundaries = [b["bbox"] for b in blocks if b is not cap and
                          b["kind"] in ("table_caption", "figure_caption", "table")]
            if after:
                edge = cap["bbox"][3]
                stop = min((b[1] for b in boundaries if b[1] >= edge), default=h)
                nearby = [l for l in all_lines if edge <= l["bbox"][1] < stop]
            else:
                edge = cap["bbox"][1]
                stop = max((b[3] for b in boundaries if b[3] <= edge), default=0)
                nearby = [l for l in all_lines if stop < l["bbox"][3] <= edge]
            rows = []
            for line in sorted(nearby, key=middle_y):
                for row in rows[-1:]:
                    if abs(middle_y(line)-middle_y(row[0])) < max(2.5, (line["bbox"][3]-line["bbox"][1])*.4):
                        row.append(line)
                        break
                else:
                    rows.append([line])
            if not after:
                rows.reverse()
            if not rows or abs(middle_y(rows[0][0])-edge) > min(70, .20*h):
                continue
            selected, anchors = [], []
            previous_y = None
            full_rows = 0
            for row in rows:
                row.sort(key=lambda l: l["bbox"][0])
                if len(row) < 2 or any(len(l["text"]) > 65 for l in row):
                    break
                y = middle_y(row[0])
                if previous_y is not None and abs(y-previous_y) > 35:
                    break
                if not anchors:
                    anchors = [l["bbox"][0] for l in row]
                # Use the observed column starts. A short row can skip a column;
                # shifting its remaining values left would fabricate cell ownership.
                slots = [None] * len(anchors)
                for line in row:
                    options = [j for j,x in enumerate(anchors) if abs(line["bbox"][0]-x) <= 16]
                    if len(options) != 1 or slots[options[0]] is not None:
                        break
                    slots[options[0]] = line
                else:
                    full_rows += all(cell is not None for cell in slots)
                    selected.append(slots)
                    previous_y = y
                    continue
                break
            numeric = sum(bool(re.search(r"\d", cell["text"])) for row in selected for cell in row if cell)
            if len(selected) >= 3 and full_rows >= 2 and numeric >= 2:
                if not after:
                    selected.reverse()
                cap["unruled_rows_candidate"] = [
                    [dict(row=i, col=j, text=cell["text"], bbox=cell["bbox"], source_block=owners[id(cell)])
                     if cell is not None else dict(row=i, col=j, text=None, bbox=None, status="no_observed_text")
                     for j,cell in enumerate(row,1)] for i,row in enumerate(selected,1)]
                break


def parse_page(opts, n, out, geom, langs, deadline):
    def left(cap=45):
        if time.monotonic() >= deadline:
            raise TimeoutError("document time budget reached")
        return min(cap, deadline-time.monotonic())
    issues, hints = [], []
    source_lines = None
    try:
        size, native = xml_page(opts.pdf, n, left())
        if any("\ufffd" in word["text"] for line in native for word in line["words"]):
            issues.append("unresolved_native_glyphs")
    except (ValueError, OSError, ET.ParseError, subprocess.TimeoutExpired) as exc:
        size, rot = page_geometry(opts.pdf, n, left())
        if rot in (90, 270):
            size.reverse()
        native = []
        issues.append("native_text_error: "+str(exc)[:220])
    # Poppler's XHTML can report an unrotated page box with rotated text coordinates.
    # Use the displayed CropBox for both text and raster references.
    try:
        media, rotation = page_geometry(opts.pdf, n, left(15))
        if rotation in (90, 270):
            media.reverse()
        if any(abs(a-b)>1.5 for a,b in zip(media, size)):
            size = media
            hints.append("size_from_displayed_cropbox")
    except (ValueError, OSError, subprocess.TimeoutExpired):
        hints.append("page_rotation_unchecked")
    lines = native
    method, ocr = "poppler-bbox", None
    text_length = sum(len(l["text"].strip()) for l in native)
    obvious_garble = corrupt_ratio(native) >= .035
    try:
        elements, info = visual_elements(geom, n, size, native)
        hints.extend(info)
    except Exception as exc:
        elements = []
        hints.append("vector_geometry_unavailable: "+str(exc)[:180])
    sparse_grids = [el for el in elements if el["kind"] == "sparse_vector_grid"]
    if sparse_grids:
        elements = [el for el in elements if el["kind"] != "sparse_vector_grid"]
        hints.append("sparse_vector_grids_retained_for_visual_review")
    if native and not any("font_evidence" in line for line in native) and shutil.which("pdftohtml"):
        try:
            from poppler_fonts import attach
            matched = attach(opts.pdf, n, size, native, run, left(15))
            hints.append(f"poppler_font_lines_matched:{matched}/{len(native)}")
        except (OSError, ValueError, ET.ParseError, subprocess.TimeoutExpired):
            hints.append("poppler_font_evidence_unavailable")
    sparse = text_length < 18
    # A scan inside publisher margins can cover much less than the whole page.
    body_count = sum(len(l["text"]) for l in native if .13*size[1] < middle_y(l) < .87*size[1])
    large_images = [e for e in elements if e["kind"] == "image_region" and
                    (e["bbox"][2]-e["bbox"][0])*(e["bbox"][3]-e["bbox"][1]) > .38*size[0]*size[1]]
    scan = body_count < 35 and ("page_size_raster" in hints or bool(large_images))
    hidden = bool(native and shutil.which("pdftohtml") and
                  ("page_size_raster" in hints or large_images or
                   any(s.startswith("poppler_font_lines_matched:0/") for s in hints)) and
                  hidden_overlay(opts.pdf,n,run,left(10)))
    if hidden:
        issues.append("hidden_text_layer_verify_against_scan")
    reread_hidden = hidden and opts.ocr=="auto" and opts.overlay_reads<2 and n not in opts.force_ocr
    if reread_hidden:
        opts.overlay_reads += 1
    margins_only = bool(native) and body_count == 0
    if scan:
        hints.append("sparse_native_body_with_raster")
    need_ocr = n in opts.force_ocr or reread_hidden or (opts.ocr == "auto" and (sparse or obvious_garble or scan or margins_only))
    backdrops = []
    alternate_visual = []
    if need_ocr and opts.ocr != "off":
        if not langs:
            issues.append("ocr_unavailable_or_language_missing")
        else:
            try:
                with tempfile.TemporaryDirectory(dir=out) as temp:
                    raster = Path(temp)/"scan.png"
                    render(opts.pdf, n, raster, opts.ocr_dpi, left(70))
                    recognized, ocr = recognize_scan(raster, size, langs, opts.psm, left(opts.ocr_timeout), ocr_image)
                if recognized and hidden and n not in opts.force_ocr:
                    alternate_visual = recognized
                    hints.append("separate_ocr_read_for_hidden_text; compare critical fields with the source preview")
                elif recognized and (n in opts.force_ocr or obvious_garble or scan or margins_only or
                                   sum(len(l["text"]) for l in recognized) >= text_length):
                    if native and not obvious_garble and n not in opts.force_ocr:
                        lines, additions = supplement_native(native,recognized,size[0])
                        method = "native+tesseract" if additions else "poppler-bbox"
                    else:
                        source_lines = native
                        lines, method = recognized, "tesseract"
                    if method != "poppler-bbox":
                        for el in large_images:
                            a,b,c,d = el["bbox"]
                            if any(a <= (ln["bbox"][0]+ln["bbox"][2])/2 <= c and
                                   b <= middle_y(ln) <= d for ln in recognized):
                                backdrops.append(el)
                        elements = [e for e in elements if e not in backdrops]
                    # Existing grid cells need their text repopulated from the selected layer.
                    from pdf_elements import populate_table
                    for el in elements:
                        if el["kind"] == "table":
                            populate_table(el, lines, join_words)
                    if method != "poppler-bbox" and ocr["words_below_65"]:
                        issues.append("ocr_low_confidence_words")
                elif not recognized:
                    issues.append("ocr_no_words")
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                issues.append("ocr_failed: "+str(exc)[:200])
    horizontal_rules, equation_rules = [], []
    has_table_label = any(re.match(r"^(?:Table|Tab\.|表|续表)\s*(?:[A-Z][.\-]?)?(?:\d|[IVX]+\b|[一二三四五六七八九十Ⅰ-Ⅻ])",
                                   ln["text"], re.I) for ln in lines)
    has_equation_label = any(re.search(r"[（(]\d+(?:[.\-]\d+)*[)）]\s*$",ln["text"]) for ln in lines)
    if shutil.which("pdftocairo") and (has_table_label or has_equation_label):
        try:
            from ruled_grid import read_grids
            elements.extend(read_grids(opts.pdf, n, size, lines, run, left(18), rule_sink=horizontal_rules,
                                       equation_rules=equation_rules if has_equation_label else None,
                                       detect_grids=has_table_label and not any(e["kind"] == "table" for e in elements)))
        except (OSError, ValueError, ET.ParseError, subprocess.TimeoutExpired):
            hints.append("vector_grid_unavailable")
    if not lines:
        issues.append("no_readable_text")
    elif obvious_garble and method == "poppler-bbox":
        issues.append("unresolved_font_mapping")
    elif (scan or (margins_only and not geom[0])) and method == "poppler-bbox":
        issues.append("raster_body_without_verified_text")
    observed = word_inventory(lines)
    cuts, blocks = make_blocks(lines, elements, *size, n)
    coverage = check_words(observed, blocks)
    if coverage["missing"] or coverage["additional"]:
        issues.append("word_inventory_mismatch")
    for i, b in enumerate(blocks, 1):
        b["id"] = f"{opts.doc_id}:p{n:04d}:b{i:04d}"
    flag_display_math(blocks, equation_rules)
    page = {"physical_page": n, "size_pt": size, "text_method": method, "gutters_x_pt": cuts,
            "blocks": blocks, "issues": issues, "observations": hints, "ocr": ocr, "word_audit": coverage}
    if source_lines:
        page["alternate_native_lines"] = source_lines
    if sparse_grids:
        page["sparse_vector_grids"] = sparse_grids
    if alternate_visual:
        page["alternate_visual_ocr_lines"] = alternate_visual
    if horizontal_rules:
        page["horizontal_rules_y_x0_x1"] = horizontal_rules
    if backdrops:
        page["raster_backgrounds"] = backdrops
    nearby_tables(page)
    try:
        attach_figures(opts.pdf,page,run,left(20))
    except (ValueError,OSError,TimeoutError,subprocess.TimeoutExpired) as exc:
        hints.append("figure_region_render_unavailable: "+str(exc)[:140])
    interesting = any(b["kind"] in ("table", "equation", "table_caption", "figure_caption") for b in blocks)
    if opts.preview == "all" or (opts.preview == "auto" and
                               (n == opts.selected[0] or interesting or need_ocr or issues)):
        rel = f"previews/p{n:04d}.png"
        try:
            px = render(opts.pdf, n, out/rel, opts.preview_dpi, left(60))
            page["preview"] = {"path": rel, "pixels": list(px), "source": "pdftoppm"}
        except (ValueError, OSError, subprocess.TimeoutExpired, TimeoutError) as exc:
            issues.append("render_failed: "+str(exc)[:200])
    return page


def markdown(pages, parts=()):
    def operand_text(operand):
        if operand.get("html_candidate"):
            return operand["html_candidate"]
        raw = " ".join(w["text"] for w in operand.get("words",[]))
        return html.escape(raw) + "（原始词形，层级待核）"
    rows = []
    for p in pages:
        tables_at, covered = table_views(p, parts)
        replaced_caps = {(part.get("caption") or {}).get("block_id") for part in parts if part["method"] in RECOVERED}
        rows += [f"## PDF page {p['physical_page']}", ""]
        grid_lines = {(c["source_block"], tuple(c["bbox"])) for b in p["blocks"] if b["id"] not in replaced_caps
                      for r in b.get("unruled_rows_candidate", []) for c in r if c.get("bbox")}
        notes = [b for b in p["blocks"] if b["kind"] == "footnote"]
        for b in p["blocks"]:
            loc = b["id"]
            kind = b["kind"]
            if loc in tables_at:
                rows.extend([*tables_at[loc], ""])
            if kind in FURNITURE or kind == "footnote":
                continue
            rows.extend([f'<a id="{loc}"></a>', f"<!-- {loc} · {kind} · {b['bbox']} -->"])
            if loc in covered:
                rows.extend(outside_table(b, covered[loc]))
            elif b.get("unruled_rows_candidate") and loc not in replaced_caps:
                rows.extend([b["text"], "", "<!-- Borderless grid candidate; empty cells have no observed text. -->", "<table>"])
                for row in b["unruled_rows_candidate"]:
                    rows.append("<tr>" + "".join("<td>" + html.escape(c["text"] or "") + "</td>" for c in row) + "</tr>")
                rows.append("</table>")
            elif any((loc,tuple(l["bbox"])) in grid_lines for l in b.get("lines", [])):
                rows.extend(l["text"] for l in b["lines"] if (loc,tuple(l["bbox"])) not in grid_lines)
            elif kind == "table":
                rows.append("<table>")
                for ri in range(1,b["nrows"]+1):
                    cells = [c for c in b["cells"] if c["row"] == ri]
                    rows.append("<tr>"+"".join(f'<td rowspan="{c["rowspan"]}" colspan="{c["colspan"]}">'
                                +html.escape(c["text"]).replace("\n","<br>")+"</td>" for c in cells)+"</tr>")
                rows.append("</table>")
            elif kind == "image_region":
                rows.append(f"[Image region, PDF page {p['physical_page']}, box {b['bbox']}]")
            elif kind == "heading":
                rows.append("#"*min(6,2+b.get("level",1))+" "+b["text"])
            elif b.get("equation_review"):
                review = b["equation_review"]
                rows.extend([b["text"], "", f"[二维公式须对照原页；见本页块 {loc} 的 equation_review 框与相关区块。]"])
                if review.get("prefix"):
                    rows.extend(["", "分数左侧 · "+operand_text(review["prefix"])])
                for fraction in review.get("fractions", []):
                    rows.extend(["", "分子 · "+operand_text(fraction["numerator"]),
                                 "", "分母 · "+operand_text(fraction["denominator"])])
            elif kind == "equation" and b["lines"][0].get("math_markup_candidate"):
                rows.append(b["lines"][0]["math_markup_candidate"])
            else:
                rows.append(b["text"])
            rows.append("")
        if notes:
            rows.extend(["### Footnotes", ""])
            for note in notes:
                rows.extend([f'<a id="{note["id"]}"></a>', note["text"], ""])
    return "\n".join(rows)


def file_digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def main_doc(opts):
    out = opts.out
    out.mkdir(parents=True, exist_ok=True)
    if not opts.pdf.is_file():
        raise ValueError(f"input PDF not found: {opts.pdf}")
    digest = file_digest(opts.pdf)
    opts.doc_id = opts.doc_id or ("doc-"+digest[:10])
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", opts.doc_id):
        raise ValueError("--id must be 1..64 ASCII letters, digits, underscores or hyphens")
    manifest = {"schema": "pdf-evidence/1", "document_id": opts.doc_id, "input_file": opts.pdf.name,
                "sha256": digest, "coordinate_system": "1-based physical page; points from displayed CropBox top left; bbox=[left,top,right,bottom]",
                "pages": [], "status": "partial", "issues": [], "changes": []}
    index = out/"document.json"
    old = {}
    geometry_profile = {k: getattr(opts,k) for k in ("pages","ocr","ocr_pages","lang","psm","ocr_dpi","preview","preview_dpi")}
    manifest["options"] = geometry_profile
    if index.exists():
        old = json.loads(index.read_text(encoding="utf-8"))
        if (old.get("sha256"),old.get("document_id")) != (digest,opts.doc_id):
            raise ValueError("output belongs to another input or id; choose a different directory")
        if old.get("options",geometry_profile) != geometry_profile:
            raise ValueError("output was built with different page/OCR/preview settings; choose a new directory")
    elif any(out.iterdir()):
        raise ValueError("use a new output directory or an existing matching document index")
    # The index is a checkpoint, so an interrupted run never implies completion.
    write_json(index, manifest)
    deadline = time.monotonic() + opts.seconds
    try:
        info = run(["pdfinfo", opts.pdf], min(30,opts.seconds)).decode("utf-8","replace")
        match = re.search(r"^Pages:\s+(\d+)", info, re.M)
        if not match:
            raise ValueError("pdfinfo did not report a physical page count")
        count = int(match[1])
        opts.selected = page_set(opts.pages, count)
        opts.overlay_reads = 0
        opts.force_ocr = set(page_set(opts.ocr_pages, count)) if opts.ocr_pages else set()
        if not opts.force_ocr.issubset(opts.selected) or (opts.ocr == "off" and opts.force_ocr):
            raise ValueError("--ocr-pages must be within --pages and OCR must be enabled")
        manifest.update(page_count=count, requested_pages=opts.selected,
                        metadata={k.lower(): v.strip() for k,v in re.findall(
                            r"^(Title|Author|Subject|Encrypted):\s*(.+)$",info,re.M)})
        manifest["metadata_provenance"] = "pdfinfo metadata; verify names and title against the printed page"
        langs = None
        if opts.ocr != "off" and shutil.which("tesseract"):
            try:
                available = set(run(["tesseract","--list-langs"], 8).decode("utf-8","replace").split())
                requested = opts.lang.split("+") if opts.lang else [s for s in ("eng","chi_sim","chi_tra") if s in available]
                if requested and all(s in available for s in requested):
                    langs = "+".join(requested)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
        try:
            geom = open_geometry(opts.pdf)
        except Exception as exc:
            geom = (None, None)
            manifest["issues"].append("vector library could not open input: "+str(exc)[:160])
        manifest["vector_engine"] = geom[0]
        if not geom[0]:
            manifest["geometry_scope"] = "word boxes, caption-guided tables and available Poppler vector grids; inspect figures and script baselines on source renders"
        try:
            for n in opts.selected:
                if time.monotonic() >= deadline:
                    manifest["issues"].append("document time budget reached")
                    break
                try:
                    page = parse_page(opts, n, out, geom, langs, deadline)
                except (OSError, ValueError, ET.ParseError, subprocess.TimeoutExpired, TimeoutError) as exc:
                    manifest["issues"].append(f"page {n}: {exc}"[:320])
                    continue
                rel = f"pages/p{n:04d}.json"
                write_json(out/rel, page)
                manifest["pages"].append({"page": n, "path": rel, "blocks": len(page["blocks"]),
                          "method": page["text_method"], "issues": page["issues"], "preview": page.get("preview",{}).get("path")})
                write_json(index, manifest)
        finally:
            if geom[1] is not None:
                geom[1].close()
        page_files = [out/p["path"] for p in manifest["pages"]]
        # Stream page-sized records. Long articles do not require loading every word box at once.
        def records():
            for f in page_files:
                yield json.loads(f.read_text(encoding="utf-8"))
        repeated = repeated_margins(records())
        headings = []
        previous_page = None
        for f, page in zip(page_files, records()):
            order_reference_start(page)
            if previous_page is not None and page["physical_page"] != previous_page+1:
                headings.clear()
            previous_page = page["physical_page"]
            for b in page["blocks"]:
                sig = margin_signature(b, page["size_pt"][1])
                if sig in repeated:
                    b["kind"] = sig[0]
                if b["kind"] == "heading":
                    number = re.match(r"^(\d+(?:\.\d+)*|[A-Z](?:\.\d+)+)", b["text"])
                    level = number[1].count(".")+1 if number else 1
                    b["level"] = level
                    headings = [pair for pair in headings if pair[0] < level] + [(level,b["id"])]
                b["section_path"] = [v for _,v in headings]
            page["blocks"] = order_furniture(page["blocks"], page["size_pt"][1])
            write_json(f, page)
        transcripts, guide = [], ["# 阅读索引\n", "按物理页列出原文入口、结构和需要复核的区块。完整正文在 [document.md](document.md)。\n"]
        def record_view(page, parts):
            transcripts.append(markdown([page],parts))
            guide.append(page_guide(page,parts))
        manifest["tables"] = export_tables(records(), out, write_json, write, on_page=record_view)
        write(out/"document.md", "\n".join(transcripts))
        write(out/"reading-guide.md", "\n".join(guide))
        manifest["reading_guide"] = "reading-guide.md"
        structure = document_structure(records())
        write_json(out/"structure.json", structure)
        manifest["structure"] = "structure.json"
        write_json(out/"paper-objects.json", paper_objects(records(),structure))
        manifest["paper_objects"] = "paper-objects.json"
        finished = {p["page"] for p in manifest["pages"]}
        manifest["unprocessed_pages"] = [n for n in opts.selected if n not in finished]
        manifest["changes"] = ["grouped positioned words into page-local blocks; raw line/word boxes retained",
                               "classified repeated margin text using distinct physical pages"]
        if any("tesseract" in p["method"] for p in manifest["pages"]):
            manifest["changes"].append("used OCR on the indicated pages; inspect confidence and alternate native text where present")
        manifest["status"] = ("partial" if manifest["issues"] or manifest["unprocessed_pages"] or
                              any(p["issues"] for p in manifest["pages"]) else "extracted")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        message = str(exc)
        manifest["status"] = "locked" if "password" in message.lower() else "failed"
        manifest["issues"].append(message[:450])
    write_json(index, manifest)
    print(json.dumps({"status": manifest["status"], "index": str(index), "pages_written": len(manifest["pages"]),
                      "issues": manifest["issues"]}, ensure_ascii=False))
    return 2 if manifest["status"] in ("failed","locked") else 0


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--id", dest="doc_id")
    p.add_argument("--pages", help="1-based physical pages, e.g. 1-3,7")
    p.add_argument("--ocr", choices=("auto","off"), default="auto")
    p.add_argument("--ocr-pages", help="force recognition on these physical pages, even with an existing text layer")
    p.add_argument("--lang", help="Tesseract language(s), e.g. eng or chi_sim+eng")
    p.add_argument("--psm", choices=("3","4","6","11"), default="3")
    p.add_argument("--ocr-dpi", type=int, default=280)
    p.add_argument("--preview", choices=("auto","all","none"), default="auto")
    p.add_argument("--preview-dpi", type=int, default=105)
    p.add_argument("--seconds", type=int, default=540)
    p.add_argument("--ocr-timeout", type=int, default=45)
    opts = p.parse_args()
    if opts.doc_id is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",opts.doc_id):
        p.error("--id must have 1..64 ASCII letters, digits, underscores or hyphens")
    if not (36 <= opts.preview_dpi <= 400 and 72 <= opts.ocr_dpi <= 600 and opts.seconds > 0 and opts.ocr_timeout > 0):
        p.error("invalid DPI or time limit")
    try:
        return main_doc(opts)
    except (OSError, ValueError) as exc:
        p.exit(2, f"parse_pdf: {exc}\n")


if __name__ == "__main__":
    sys.exit(cli())
