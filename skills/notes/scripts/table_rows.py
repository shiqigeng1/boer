"""Recover a rectangular table slice from UTF-8 fixed-width text. Preserve printed cells."""
import argparse
import json
from pathlib import Path
import re


SCALAR = re.compile(r"(?:[<>≤≥~≈]=?\s*)?[+−-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+−-]?\d+)?%?[*†‡]*")
EMPTY = {"", "-", "–", "—", "…", "NA", "N/A"}


def interval(spec, lines):
    match = re.fullmatch(r"(\d+):(\d+)", spec)
    if not match:
        raise ValueError("use inclusive, one-based line range FIRST:LAST")
    first, last = map(int, match.groups())
    if not 1 <= first <= last <= len(lines):
        raise ValueError(f"range {spec} exceeds block lines 1..{len(lines)}")
    return first, lines[first - 1:last]


def auto_cuts(rows):
    # Split where at least two blank character positions run down the whole slice.
    width = max(map(len, rows))
    occupied = "".join("x" if any(i < len(r) and not r[i].isspace() for r in rows)
                       else " " for i in range(width))
    return [m.end() for m in re.finditer(r"(?<=x) {2,}(?=x)", occupied)]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("--block", type=int, required=True, help="one-based form-feed block")
    p.add_argument("--header", required=True, help="lines with caption/column headings, FIRST:LAST")
    p.add_argument("--rows", required=True, help="data rows only, FIRST:LAST")
    p.add_argument("--columns", required=True, help="unique, interpreted column names separated by |")
    p.add_argument("--text-cols", type=int, default=1, help="number of leading label columns; rest must be scalar measurements")
    p.add_argument("--starts", help="one-based first character positions of columns 2..N, comma-separated")
    args = p.parse_args()
    try:
        pages = args.source.read_text(encoding="utf-8-sig").split("\f")
        if len(pages) > 1 and not pages[-1].strip():
            pages.pop()
        if not 1 <= args.block <= len(pages):
            raise ValueError("block outside supplied text")
        lines = pages[args.block - 1].splitlines()
        header_line, header = interval(args.header, lines)
        first, rows = interval(args.rows, lines)
        if any(not r.strip() for r in rows) or not any(r.strip() for r in header):
            raise ValueError("empty header or blank data line; select one continuous rectangular part")
        if any("\t" in r for r in header + rows):
            raise ValueError("tab alignment is ambiguous; use layout text or inspect the source table")
        if first <= header_line + len(header) - 1:
            raise ValueError("select header above data, in the same block")
        columns = [s.strip() for s in args.columns.split("|")]
        if len(columns) < 2 or not all(columns) or len(set(columns)) != len(columns):
            raise ValueError("provide at least two distinct, nonempty column names from the header")
        if not 0 <= args.text_cols < len(columns):
            raise ValueError("choose the number of leading text columns; at least one numeric column is needed")
        cuts = [int(s) - 1 for s in args.starts.split(",")] if args.starts else auto_cuts(rows)
        if len(cuts) != len(columns) - 1:
            raise ValueError(f"found {len(cuts) + 1} columns for {len(columns)} labels; inspect header/rows and give --starts if boundaries are clear")
        if min(cuts) <= 0 or sorted(set(cuts)) != cuts or cuts[-1] >= max(map(len, rows)):
            raise ValueError("column starts must increase and lie inside the data")
        cells = []
        for i, row in enumerate(rows, first):
            if any(c < len(row) and not row[c - 1].isspace() and not row[c].isspace() for c in cuts):
                raise ValueError(f"column boundary cuts through a printed token on line {i}")
            values = [row[l:r].strip() for l, r in zip([0] + cuts, cuts + [None])]
            for column, value in zip(columns[args.text_cols:], values[args.text_cols:]):
                if value not in EMPTY and not SCALAR.fullmatch(value):
                    raise ValueError(f"line {i}, {column}: ambiguous scalar cell {value!r}; inspect source layout")
            cells.append(values)
        print(json.dumps({"source": args.source.name, "block": args.block, "header_start": header_line,
                          "printed_header": header, "columns": columns, "first_data_line": first,
                          "rows": cells, "review": "Check supplied column meanings, row groups, units and footnotes against the original."}, ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        p.exit(2, f"Cannot extract table: {exc}\n")


if __name__ == "__main__":
    main()
