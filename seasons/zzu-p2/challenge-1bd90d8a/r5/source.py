"""Read literal table coordinates, then build an auditable mark ledger."""

import csv
import datetime as dt
import hashlib
import json
import math
import re
from decimal import Decimal
from pathlib import Path


def require(test, message):
    if not test:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dump(path, obj):
    Path(path).write_text(
        json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf8",
    )


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def num(value, ref):
    require(
        not isinstance(value, bool) and value is not None,
        f"{ref}: invalid number {value}",
    )
    try:
        n = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"{ref}: expected a number, got {value!r}")
    require(math.isfinite(n), f"{ref}: nonfinite {value}")
    return n


def rows(path, a):
    suffix = path.suffix.lower()
    if suffix == ".json":
        data = load(path)
        prefix = ""
        if isinstance(data, dict):
            key = a.array or "records"
            require(key in data, f"Choose --array among {list(data)[:20]}")
            data = data[key]
            prefix = "/" + key.replace("~", "~0").replace("/", "~1")
        require(
            isinstance(data, list) and all(isinstance(r, dict) for r in data),
            "Need JSON array of records",
        )
        yield from ((prefix + "/" + str(i), row) for i, row in enumerate(data))
        return
    if suffix == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True, data_only=False)
        require(
            a.sheet or len(wb.sheetnames) == 1, f"Choose --sheet from {wb.sheetnames}"
        )
        ws = wb[a.sheet] if a.sheet else wb.active

        def excel():
            for i, cells in enumerate(ws.rows, 1):
                if i >= a.header and (not a.end or i <= a.end):
                    require(
                        not any(c.data_type in ("f", "e") for c in cells),
                        f"{ws.title}!{i}: formula or error. Inspect and recalculate in source application first.",
                    )
                yield (
                    i,
                    [
                        v.isoformat() if isinstance(v, dt.date) else v
                        for v in (c.value for c in cells)
                    ],
                    ws.title + "!",
                )

        stream = excel()
    else:
        require(suffix in (".csv", ".tsv"), "Use CSV, TSV, XLSX or a JSON array")

        def text():
            with path.open(encoding="utf-8-sig", newline="") as f:
                reader = csv.reader(
                    f, delimiter="\t" if suffix == ".tsv" else ",", strict=True
                )
                while True:
                    start = reader.line_num + 1
                    record = next(reader, None)
                    if record is None:
                        return
                    yield start, record, "line:"

        stream = text()
    fields = None
    for i, values, prefix in stream:
        if i < a.header:
            continue
        if a.end and i > a.end:
            break
        if i == a.header:
            fields = [str(v) if v is not None else "" for v in values]
            require(
                fields
                and all(x.strip() for x in fields)
                and len(fields) == len(set(fields)),
                f"Empty or repeated header at {i}",
            )
            continue
        require(fields, "Header must start at the selected physical row")
        if not values or all(v is None for v in values):
            continue
        require(
            len(values) == len(fields),
            f"{i}: inconsistent width, check --header and --end",
        )
        yield prefix + str(i), dict(zip(fields, values))
    if suffix == ".xlsx":
        wb.close()


def tables(a):
    records, sources = [], []
    require(
        len(set(Path(f).name for f in a.files)) == len(a.files),
        "Select distinct file names",
    )
    for f in a.files:
        p = Path(f)
        entries = list(rows(p, a))
        require(entries, f"No records in {p.name}")
        sources.append(dict(file=p.name, sha256=digest(p), count=len(entries)))
        for loc, r in entries:
            ref = p.name + "#" + loc if len(a.files) > 1 else loc
            records.append((ref, r))
    return records, sources


def build(a):
    require(
        a.kind == "heatmap"
        or not (
            a.anchors or a.na_color != "#e0e4e8" or a.equal or a.edge_ticks or a.signed
        ),
        "Color scale and grid options require --kind heatmap",
    )
    records, sources = tables(a)
    if a.inspect:
        for meta in sources:
            print(meta)
        print("Fields", list(dict.fromkeys(key for _, r in records for key in r)))
        for ref, r in records[:4]:
            print(ref, str(r)[:800])
        return
    require(
        (a.xlim is None or a.xlim[0] < a.xlim[1])
        and (a.ylim is None or a.ylim[0] < a.ylim[1]),
        "Limits must increase",
    )
    require(not a.flag or (a.dates and a.gap), "Flag strip requires --dates and --gap")
    require(a.x and a.y, "Specify --x and --y after inspecting the actual fields")
    require(len(set(a.y)) == len(a.y), "Repeated y field")
    require(
        not a.group or len(a.y) == 1,
        "Use either one long-form y with --group or multiple wide y fields",
    )
    require(not a.group or a.group not in (a.x, *a.y), "Group must identify series")
    require(
        not a.errors
        or (
            not a.error
            and not a.bounds
            and len(a.errors) == len(a.y)
            and a.meaning
            and a.meaning.strip()
        ),
        "Use --errors in y order with --meaning; no simultaneous --bounds or --error",
    )
    require(not a.error or not a.bounds, "Choose magnitudes OR absolute bounds")
    require(
        not (a.error or a.bounds)
        or (a.meaning and a.meaning.strip() and len(a.y) == 1),
        "Need --meaning and one y for uncertainty",
    )
    require(
        not a.meaning or a.errors or a.error or a.bounds, "Need --bounds or --error"
    )
    require(not a.edit or a.reason, "State --reason with the change authority")
    require(
        (a.to is None) == (a.factor is None)
        and (not a.to or a.unit)
        and (not a.offset or a.to),
        "For conversion set --unit FROM --to TO --factor K [--offset B]",
    )
    k = num(a.factor if a.factor is not None else 1, "factor")
    b = num(a.offset, "offset")
    require(k > 0, "Require positive conversion factor")
    require(
        not a.to or a.to != a.unit or (k == 1 and b == 0),
        "Different units needed for rescaling",
    )
    require(
        not a.to or not (k == 1 and b == 0) or a.reason,
        "Document a numerically equivalent change of units",
    )
    require(
        not a.dates or (a.kind in ("line", "scatter") and a.xscale == "linear"),
        "Calendar needs linear x, line/scatter",
    )
    require(
        a.kind != "bar" or (a.yscale == a.xscale == "linear"),
        "Use linear bar axes with zero baseline",
    )
    require(not a.labels or 0 <= a.labels <= 12, "--labels is decimal precision 0..12")

    def scale(n):
        return float(Decimal(str(n)) * Decimal(str(k)) + Decimal(str(b)))

    series, categories, changes, marks, gaps = {}, [], [], [], []
    missing = set(a.missing + [""])

    def absent(v):
        return v is None or str(v).strip() in missing

    def key(value, ref):
        require(not absent(value), ref + ": missing group or x")
        return str(value)

    require(
        a.kind == "heatmap"
        or not (
            a.value
            or a.quantity
            or a.clim
            or a.xedges
            or a.yedges
            or a.no_values
            or a.grid != ["category", "category"]
            or a.cmap != "viridis"
        ),
        "Grid options require --kind heatmap",
    )
    require(
        not a.to or (a.to.strip() and a.unit.strip()), "State input and display units"
    )
    require(a.x not in a.y, "x and y cannot be the same field")
    require(not a.edit or a.reason.strip(), "Explain the revision")
    edits = {}
    for ref, field, old, new in a.edit:
        require(
            field in ([a.value] if a.kind == "heatmap" else a.y)
            and (ref, field) not in edits,
            "Target a unique y cell",
        )
        edits[ref, field] = (old, new)
    xf = a.xfactor if a.xfactor is not None else 1
    xd = a.xdivisor if a.xdivisor is not None else 1
    require(
        math.isfinite(xf) and math.isfinite(xd) and xf > 0 and xd > 0,
        "Use one positive x multiplier or divisor",
    )
    require(
        a.xunit is None
        or (a.xunit.strip() and a.kind in ("scatter", "line") and not a.dates),
        "Use --xunit only for numeric line or scatter x",
    )
    require(
        (a.xto is not None) == (a.xfactor is not None or a.xdivisor is not None)
        and (a.xto is None or (a.xunit and a.xto.strip() and a.xunit != a.xto)),
        "Specify --xunit FROM --xto TO and --xdivisor D or --xfactor K",
    )
    errors = a.errors or a.bounds or ([a.error] if a.error else [])
    require(
        len(set(errors)) == len(errors)
        and not set(errors).intersection([a.x, *a.y, a.group]),
        "Select distinct uncertainty columns",
    )
    if a.kind == "heatmap":
        from heat import prepare

        return prepare(a, records, sources, edits, scale, k, b)
    expected = {}
    if a.dates:
        start, end = map(dt.date.fromisoformat, a.dates)
        require(
            0 <= (end - start).days <= 10000
            and a.step > 0
            and (end - start).days % a.step == 0,
            "Check inclusive dates and step",
        )
        expected = {
            (start + dt.timedelta(days=i)).isoformat(): i
            for i in range(0, (end - start).days + 1, a.step)
        }
    for ref, row in records:
        if any(f not in row or str(row[f]) != v for f, v in a.where):
            continue
        require(a.x in row, ref + ": missing " + a.x)
        label = key(row[a.x], ref)
        if a.dates:
            require(
                label in expected,
                ref + ": off calendar, select the intended input first",
            )
            x = expected[label]
        elif a.kind == "bar":
            if label not in categories:
                categories.append(label)
            x = categories.index(label)
        else:
            num(row[a.x], ref)
            x = num(Decimal(str(row[a.x])) * Decimal(str(xf)) / Decimal(str(xd)), ref)
        require(a.xscale != "log" or x > 0, ref + ": invalid log x")
        for field in a.y:
            group = key(row.get(a.group), ref) if a.group else field
            seq = series.setdefault(group, [])
            require(field in row or a.gap, ref + ": missing field " + field)
            raw = row.get(field)
            m = dict(row=ref, series=group, x=x, x_raw=row[a.x], field=field, raw=raw)
            if a.flag and not absent(raw):
                column, pattern, description = a.flag
                require(
                    column in row and description.strip(),
                    ref + ": missing qualifier field/meaning",
                )
                m["qualifier"] = row[column]
                if re.search(pattern, str(row[column])):
                    m["state"] = description
                    gaps.append(m)
                    seq.append(m)
                    continue
            if absent(raw):
                require(a.gap, ref + ": null y, consider --gap only with evidence")
                m["state"] = "null" if field in row else "absent_field"
                gaps.append(m)
                seq.append(m)
                continue
            y = num(raw, ref)
            if (ref, field) in edits:
                old, new = edits.pop((ref, field))
                require(
                    Decimal(str(raw)) == Decimal(old) and y != num(new, ref),
                    ref + ": stale or no-op edit",
                )
                changes.append(
                    dict(
                        row=ref,
                        field=field,
                        series=group,
                        old=raw,
                        new=new,
                        reason=a.reason,
                    )
                )
                require(not absent(new), ref + ": edit would insert a missing code")
                y = num(new, ref)
            m.update(
                id="m-"
                + hashlib.sha256(json.dumps([ref, field]).encode()).hexdigest()[:16],
                effective=y,
                y=scale(y),
            )
            if a.errors:
                errors = [a.errors[a.y.index(field)]]
            if errors:
                m["error_raw"] = {f: row.get(f) for f in errors}
                require(
                    all(not absent(row.get(f)) for f in errors),
                    ref + ": missing uncertainty",
                )
                vals = [num(row.get(f), ref + " " + f) for f in errors]
                require(a.bounds or vals[0] >= 0, ref + ": negative uncertainty")
                lo, hi = (
                    vals
                    if a.bounds
                    else (
                        float(Decimal(str(y)) - Decimal(str(vals[0]))),
                        float(Decimal(str(y)) + Decimal(str(vals[0]))),
                    )
                )
                require(
                    lo <= y <= hi,
                    ref + ": reversed bounds, negative error or point outside interval",
                )
                m.update(low=scale(lo), high=scale(hi))
            require(
                a.yscale != "log" or m.get("low", m["y"]) > 0,
                ref + ": invalid log y or endpoint",
            )
            marks.append(m)
            seq.append(m)
    require(not edits, f"Unmatched edit or missing value: {list(edits)}")
    for field in a.y:
        require(
            any(m["field"] == field for m in marks), "No observed values for " + field
        )
    require(marks, "No plotted values after selection")
    for group, seq in series.items():
        xs = {m["x"] for m in seq}
        require(
            a.kind == "scatter" and not a.dates or len(xs) == len(seq),
            group + ": repeated x, check --group or use scatter",
        )
        if a.dates:
            for date, x in expected.items():
                if x not in xs:
                    require(a.gap, f"{group}: missing {date}")
                    gap = dict(
                        row=None, series=group, state="absent_row", x=x, x_raw=date
                    )
                    seq.append(gap)
                    gaps.append(gap)
        if a.sort or a.dates:
            seq.sort(key=lambda m: m["x"])
        if a.kind == "line":
            require(
                all(l["x"] < r["x"] for l, r in zip(seq, seq[1:])),
                group + ": nonincreasing x, confirm --sort or grouping",
            )
        require(any("id" in m for m in seq), group + ": no observed y")
    require(len(series) <= 8, "Facet more than eight series into separate panels")
    require(len(marks) <= 5000, "Split large tables into explicitly selected panels")
    return dict(
        sources=sources,
        marks=marks,
        gaps=gaps,
        changes=changes,
        categories=categories,
        x_units=dict(
            source=a.xunit, display=a.xto or a.xunit, multiplier=xf, divisor=xd
        ),
        units=dict(source=a.unit, display=a.to or a.unit, factor=k, offset=b),
        dates=list(expected),
        series=sorted(series),
        options=vars(a),
    ), series
