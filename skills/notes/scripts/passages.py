"""Find and reopen evidence in a single UTF-8 text / pdftotext -layout extraction."""
import argparse
import json
from pathlib import Path
import sys
import unicodedata


def normalize(text):
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def locate(path, query, block, radius):
    pages = path.read_text(encoding="utf-8-sig").split("\f")
    if len(pages) > 1 and not pages[-1].strip():
        pages.pop()
    if block is not None and not 1 <= block <= len(pages):
        raise ValueError(f"requested block {block} outside 1..{len(pages)}")
    needle = normalize(query)
    if not needle:
        raise ValueError("empty search phrase")
    hits = []
    for number, page in enumerate(pages, 1):
        if block is not None and number != block:
            continue
        lines = page.splitlines()
        for i, line in enumerate(lines):
            if needle in normalize(line):
                start = max(0, i - radius)
                stop = min(len(lines), i + radius + 1)
                hits.append({"block": number, "line": i + 1, "start_line": start + 1,
                             "lines": lines[start:stop]})
    return hits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="UTF-8 text, optional form-feed page boundaries")
    parser.add_argument("phrase", help="literal phrase within one line, case and whitespace normalized")
    parser.add_argument("--block", type=int, help="only this one-based form-feed block")
    parser.add_argument("--context", type=int, choices=range(0, 21), default=2, metavar="0..20")
    parser.add_argument("--limit", type=int, default=8, help="maximum contexts to display")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be positive")
    try:
        hits = locate(args.source, args.phrase, args.block, args.context)
    except (OSError, ValueError) as err:
        parser.exit(2, f"Cannot inspect text: {err}\n")
    print(json.dumps({"source": str(args.source), "matching_lines": len(hits),
                      "shown": hits[:args.limit]}, ensure_ascii=False, indent=2))
    return 0 if hits else 1


if __name__ == "__main__":
    sys.exit(main())
