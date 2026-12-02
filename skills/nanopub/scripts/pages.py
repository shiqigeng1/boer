"""Extract selected physical PDF pages into a UTF-8 layout transcript and locator index."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def command(argv):
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
                       env={**os.environ, "LC_ALL": "C"})
    if p.returncode:
        reason = p.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"{Path(argv[0]).name} exit {p.returncode}: {reason[:450]}")
    return p.stdout.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def pages_requested(spec, total):
    requested = set()
    for part in spec.split(","):
        match = re.fullmatch(r"([1-9][0-9]*)(?:-([1-9][0-9]*))?", part.strip())
        if not match:
            raise ValueError(f"invalid page selection {part!r}; use e.g. 2,5-7")
        start = int(match[1])
        end = int(match[2] or start)
        if end < start or end > total:
            raise ValueError(f"page range {part!r} outside physical pages 1..{total} or reversed")
        requested.update(range(start, end + 1))
    return sorted(requested)


def inspect_page(pdf, page, output, args):
    row = {"pdf_page": page, "issues": []}
    selector = ["-f", str(page), "-l", str(page)]
    layout = ""
    try:
        layout = command(["pdftotext", *selector, "-layout", "-enc", "UTF-8", "-nopgbrk", str(pdf), "-"]).rstrip("\n\f")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        row["issues"].append(f"layout extraction: {exc}")
    count = sum(not char.isspace() for char in layout)
    row["nonspace_characters"] = count
    row["sparse"] = count < args.min_chars
    row["ocr_status"] = "not_attempted"
    if args.render or (args.ocr and row["sparse"]):
        prefix = output / f"page-{page:04d}"
        png = prefix.with_suffix(".png")
        try:
            command(["pdftoppm", *selector, "-singlefile", "-r", str(args.dpi), "-png", str(pdf), str(prefix)])
            if not png.is_file() or png.stat().st_size == 0:
                raise ValueError("no page image produced")
            row["image"] = png.name
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            row["issues"].append(f"page rendering: {exc}")
        if args.ocr and row["sparse"] and "image" in row:
            row["ocr_status"] = "failed"
            try:
                proposal = command(["tesseract", str(png), "stdout", "-l", args.lang])
                ocr_path = prefix.with_suffix(".ocr.txt")
                ocr_path.write_text(proposal, encoding="utf-8")
                row["ocr_text"] = ocr_path.name
                row["ocr_status"] = "needs_visual_check" if proposal.strip() else "empty"
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                row["issues"].append(f"OCR: {exc}")
    return layout, row


def extract(args):
    pdf = args.pdf.resolve(strict=True)
    if args.min_chars < 1 or args.dpi <= 0:
        raise ValueError("--min-chars and --dpi must be positive")
    # pdfinfo metadata may contain localized, non-UTF8 bytes. Read only its ASCII page count.
    p = subprocess.run(["pdfinfo", str(pdf)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=60, env={**os.environ, "LC_ALL": "C"})
    match = re.search(rb"(?m)^Pages:[ \t]*(\d+)[ \t\r]*$", p.stdout)
    if p.returncode or not match:
        raise ValueError("pdfinfo could not determine page count: " + p.stderr.decode("utf-8", errors="replace")[:450])
    total = int(match[1])
    selected = pages_requested(args.pages, total)
    output = args.directory.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("select an empty directory for this PDF run to keep its index and images together")
    manifest = {"pdf": pdf.name, "pdf_sha256": digest(pdf), "physical_page_count": total,
                "layout_transcript": "pages.txt", "page_numbering": "1-based PDF physical pages",
                "sparse_below_nonspace_chars": args.min_chars, "requested_pages": selected,
                "render_dpi": args.dpi, "ocr_language": args.lang if args.ocr else None,
                "tools_found": {tool: bool(shutil.which(tool)) for tool in
                                ("pdfinfo", "pdftotext", "pdftoppm", "tesseract")},
                "pages": []}
    line = 1
    with (output / "pages.txt").open("w", encoding="utf-8", newline="\n") as transcript:
        for page in selected:
            layout, row = inspect_page(pdf, page, output, args)
            transcript.write(f"[PDF physical page {page}]\n")
            line += 1
            if layout:
                n_lines = layout.count("\n") + 1
                row["layout_lines"] = [line, line + n_lines - 1]
                transcript.write(layout + "\n")
                line += n_lines
            else:
                row["layout_lines"] = None
            transcript.flush()
            manifest["pages"].append(row)
            index = output / "index.json"
            staged = index.with_suffix(".tmp")
            staged.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            staged.replace(index)
    print(json.dumps({"index": str(index), "pages": len(selected),
                      "sparse": [r["pdf_page"] for r in manifest["pages"] if r["sparse"]]}))
    return int(any(row["issues"] for row in manifest["pages"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("directory", type=Path, help="new or empty working directory")
    parser.add_argument("--pages", required=True, help="physical pages, e.g. 2,5-7")
    parser.add_argument("--min-chars", type=int, default=48, help="mark fewer non-space characters as sparse")
    parser.add_argument("--render", action="store_true", help="render every selected page to PNG for inspection")
    parser.add_argument("--ocr", action="store_true", help="render sparse pages and save separate unchecked OCR transcripts")
    parser.add_argument("--lang", default="eng", help="Tesseract model(s), e.g. eng or chi_sim+eng")
    parser.add_argument("--dpi", type=int, default=220)
    args = parser.parse_args()
    try:
        return extract(args)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
