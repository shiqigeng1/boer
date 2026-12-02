"""Locate short literal phrases and reopen original layout lines. Python 3.8+."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import unicodedata


GAP = re.compile(r"(?<=\S)[ \t]{4,}(?=\S)|(?<=\S)\t+(?=\S)")
CUES = re.compile(
    r"\b(?:not|no|never|without|except(?:ion(?:s)?|ing)?|unless|only|"
    r"excluded?|excluding|neither|failed to)\b|"
    r"不属于|不包括|不包含|不显著|除外|除非|排除|未见|仅限|并非", re.I)


def normal(s):
    return " ".join(unicodedata.normalize("NFC", s).replace("\u00ad", "").casefold().split())


def read_blocks(path):
    is_pdf = path.suffix.lower() == ".pdf"
    if is_pdf:
        with path.open("rb") as src:
            p = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", "-", "-"],
                               stdin=src, capture_output=True, timeout=90)
        if p.returncode:
            raise ValueError("pdftotext failed: " + p.stderr.decode("utf8", "replace")[:300])
        raw = p.stdout.decode("utf-8-sig")
    else:
        raw = path.read_text(encoding="utf-8-sig")
    pages = raw.split("\f")
    if len(pages) > 1 and not pages[-1].strip():
        pages.pop()
    basis = "PDF physical page" if is_pdf else (
        "form-feed block; confirm pagination against source" if "\f" in raw
        else "text block; PDF page unknown")
    return [page.splitlines() for page in pages], basis


def cells(line):
    """Each pair holds the character offset and normalized text of one layout cell."""
    pieces = []
    start = len(line) - len(line.lstrip())
    for gap in GAP.finditer(line):
        pieces.append((start, normal(line[start:gap.start()])))
        start = gap.end()
    pieces.append((start, normal(line[start:])))
    return pieces


def wrap_variants(a, b):
    # Preserve a lexical hyphen and also try a discretionary line-ending hyphen.
    if len(a) >= 2 and a[-1] in "-‐" and a[-2].isalpha() and b[0].isalpha():
        return [a + b, a[:-1] + b]
    return [a + " " + b]


def candidates(lines):
    previous = []
    for idx, raw in enumerate(lines):
        current = cells(raw)
        for _, cell in current:
            if cell:
                yield idx, idx, "line" if len(current) == 1 else "layout_cell", cell, ()
        if previous and max(len(previous), len(current)) <= 2:
            # The second column may be empty in one of two adjacent rows.
            column = max(len(previous), len(current)) == 2
            for offset_a, a in previous:
                for offset_b, b in current:
                    if (not a or not b or abs(offset_a - offset_b) > (3 if column else 12)
                            or (column and min(len(a), len(b)) < 12)):
                        continue
                    for joined in wrap_variants(a, b):
                        yield idx-1, idx, ("column_wrap_review" if column else "wrap_review"), joined, (a,b)
        previous = current


def locate(blocks, which, phrases, limit):
    keys = [normal(p) for p in phrases]
    results = [dict(query=p, spans=0, hits=[]) for p in phrases]
    for number in which:
        last_hit = [None] * len(keys)
        for first, last, kind, candidate, parts in candidates(blocks[number-1]):
            for j, key in enumerate(keys):
                if (key not in candidate or any(key in part for part in parts)
                        or last_hit[j] == (first, last)):
                    continue
                last_hit[j] = (first, last)
                record = results[j]
                record["spans"] += 1
                if len(record["hits"]) < limit:
                    cues = list(dict.fromkeys(CUES.findall(candidate)))
                    hit = dict(block=number, lines=[first+1,last+1], kind=kind)
                    if cues:
                        hit["scope_cues"] = cues
                    record["hits"].append(hit)
    for row in results:
        if not row["spans"]:
            row["state"] = "no_literal_hit; try a shorter fragment or inspect the original"
    return results


def preview(line, phrases):
    if len(line) <= 640:
        return line
    for p in phrases:
        pos = line.casefold().find(p.casefold())
        if pos >= 0:
            start = min(max(0, pos - 120), len(line) - 640)
            break
    else:
        start = 0
    return ("… " if start else "") + line[start:start+640] + (" …" if start+640 < len(line) else "")


def windows(blocks, ranges, phrases):
    merged = []
    for number, start, end in sorted(ranges):
        if merged and merged[-1][0] == number and start <= merged[-1][2] + 1:
            merged[-1][2] = max(merged[-1][2], end)
        else:
            merged.append([number,start,end])
    out = []
    for number, start, end in merged:
        lines = blocks[number-1][start-1:end]
        w = dict(block=number, first=start, last=end, text=lines)
        if phrases and any(len(line) > 640 for line in lines):
            w["text"] = [preview(line, phrases) for line in lines]
            w["clipped"] = "long lines excerpted; --at reopens full lines"
        if any(GAP.search(s) for s in lines):
            w["review"] = "layout gaps: check original columns, table headers or figure"
        out.append(w)
    return out


HEADING = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+[^\W\d]|(?:table|fig(?:ure)?\.?|algorithm)\s+[A-Z]?\d+"
    r"|(?:abstract|introduction|methods?|results?|discussion|conclusions?|limitations?|appendix|references)\b"
    r"|[图表]\s*[一二三四五六七八九十\d]+)", re.I)


def page_map(blocks):
    """Return cues for navigation. Unnumbered and graphical headings may be absent."""
    result = []
    for page, lines in enumerate(blocks, 1):
        cues = []
        for no, line in enumerate(lines, 1):
            for part in GAP.split(line.strip()):
                if HEADING.match(part) and len(cues) < 8:
                    cues.append([no, part[:100]])
        result.append({"block": page, "lines": len(lines), "cues": cues})
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path, help="UTF-8 text; PDF requires Poppler pdftotext")
    ap.add_argument("phrase", nargs="*", help="one or more short literal anchors")
    ap.add_argument("--block", type=int, help="restrict search to one 1-based block")
    ap.add_argument("--limit", type=int, default=2, help="shown spans per query (default 2)")
    ap.add_argument("--context", type=int, default=2, help="source lines beside each span (0..20)")
    ap.add_argument("--at", nargs=3, type=int, action="append", metavar=("BLOCK","FIRST","LAST"),
                    help="reopen inclusive line intervals in one call; repeat for other pages")
    ap.add_argument("--map", action="store_true", help="list page sizes and candidate headings/captions")
    a = ap.parse_args()
    if not (1 <= a.limit <= 30 and 0 <= a.context <= 20):
        ap.error("--limit must be 1..30 and --context 0..20")
    if a.at and (a.phrase or a.block is not None or a.map):
        ap.error("--at takes no search query, --map or --block")
    if (not a.at and not a.phrase and not a.map) or any(not normal(p) for p in a.phrase):
        ap.error("supply a nonempty phrase, --map or --at BLOCK FIRST LAST")
    try:
        blocks, basis = read_blocks(a.source)
        doc = dict(source=str(a.source), basis=basis, blocks=len(blocks))
        requested = a.block
        if requested is not None and not 1 <= requested <= len(blocks):
            raise ValueError("block outside 1..%d" % len(blocks))
        which = [requested] if requested is not None else range(1, len(blocks)+1)
        empty = [n for n in which if not any(s.strip() for s in blocks[n-1])]
        if empty:
            doc["no_text_blocks"] = empty
        if a.at:
            for n, start, end in a.at:
                if not 1 <= n <= len(blocks) or not 1 <= start <= end <= len(blocks[n-1]) or end-start >= 100:
                    raise ValueError("invalid source-line range (1-based, inclusive, at most 100 per interval)")
            ranges = a.at
        else:
            queries = list(dict.fromkeys(a.phrase))
            results = locate(blocks, which, queries, a.limit) if queries else []
            if a.map:
                doc["page_map"] = page_map(blocks)
            doc["queries"] = results
            ranges = [(h["block"], max(1,h["lines"][0]-a.context),
                       min(len(blocks[h["block"]-1]), h["lines"][1]+a.context))
                      for row in results for h in row["hits"]]
        doc["windows"] = windows(blocks, ranges, a.phrase)
        print(json.dumps(doc, ensure_ascii=False, separators=(",",":")))
        return 0 if ranges or a.map else 1
    except (OSError, ValueError, subprocess.TimeoutExpired) as err:
        ap.exit(2, "Cannot inspect source: %s\n" % err)


if __name__ == "__main__":
    sys.exit(main())
