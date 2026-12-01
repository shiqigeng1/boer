"""Read one evidence block or render its bounding rectangle from the source PDF."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile

from parse_pdf import png_size, run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("block", help="stable block id copied from the page record")
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--png", type=Path)
    parser.add_argument("--table-page", type=int, help="crop the logical table at this physical page")
    parser.add_argument("--dpi", type=int, default=210)
    parser.add_argument("--pad", type=float, default=5, help="extra points on each side")
    args = parser.parse_args()
    doc = json.loads(args.index.read_text(encoding="utf-8"))
    pattern = re.escape(doc["document_id"]) + r":p(\d{4,}):b\d{4,}"
    match = re.fullmatch(pattern,args.block)
    if not match:
        parser.error("block id belongs to another document or has invalid syntax")
    number = int(match[1])
    table_part = None
    if args.table_page is not None:
        if not doc.get("tables", {}).get("json"):
            parser.error("index has no logical table collection")
        catalogue = json.loads((args.index.parent / doc["tables"]["json"]).read_text(encoding="utf8"))
        parts = [p for t in catalogue["tables"] if t["id"]==args.block
                 for p in t["parts"] if p["page"]==args.table_page]
        if len(parts)!=1:
            parser.error("the requested table does not have a unique part on this physical page")
        table_part, number = parts[0], args.table_page
    entry = next((p for p in doc["pages"] if p["page"] == number), None)
    if not entry:
        parser.error("physical page is absent from this document index")
    page = json.loads((args.index.parent/entry["path"]).read_text(encoding="utf-8"))
    block = table_part or next((b for b in page["blocks"] if b["id"] == args.block), None)
    if block is None:
        parser.error("no such block in the indexed page")
    if args.png:
        if not args.pdf or not args.pdf.is_file() or not (36 <= args.dpi <= 600) or not (0 <= args.pad <= 150):
            parser.error("a crop needs the original --pdf, 36..600 DPI and 0..150 points of padding")
        h = hashlib.sha256()
        with args.pdf.open("rb") as f:
            for chunk in iter(lambda: f.read(1024*1024), b""):
                h.update(chunk)
        if h.hexdigest() != doc["sha256"]:
            parser.error("the PDF digest differs from the indexed source")
        review = block.get("equation_review") or block.get("figure_review") or {}
        x0,y0,x1,y1 = review.get("bbox",block["bbox"])
        w,h = page["size_pt"]
        scale = args.dpi/72
        left,top = math.floor(max(0,x0-args.pad)*scale), math.floor(max(0,y0-args.pad)*scale)
        right,bottom = math.ceil(min(w,x1+args.pad)*scale), math.ceil(min(h,y1+args.pad)*scale)
        if right <= left or bottom <= top:
            parser.error("block is outside the displayed page; inspect the full-page render")
        args.png.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.png.parent) as td:
            prefix = Path(td)/"region"
            run(["pdftoppm","-cropbox","-f",number,"-l",number,"-r",args.dpi,"-x",left,"-y",top,
                 "-W",right-left,"-H",bottom-top,"-png","-singlefile",args.pdf,prefix],45)
            tmp = prefix.with_suffix(".png")
            png_size(tmp)
            os.replace(tmp,args.png)
    print(json.dumps(block,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
