"""Resolve comparable observations from source records. No search for a chosen value."""
import csv
import re
import subprocess
from decimal import Decimal
from pathlib import Path

from figure_tool import FigureError, sha256_file

NUM = r"[+−-]?(?:\d+(?:\.\d+)?|\.\d+)"
PERCENT = {"%", "％", "percent", "percentage", "百分比"}
POINTS = {"pp", "p.p.", "percentage points", "percentage point", "个百分点"}


def need(ok, problem):
    if not ok:
        raise FigureError(problem)


def norm(s):
    return " ".join(str(s).split())


def num(s):
    return Decimal(str(s).strip().replace("−", "-"))


def extract(source, page, work):
    if source.suffix.lower() != ".pdf":
        need(not page, "Only PDFs have page numbers.")
        return source
    need(type(page) is int and page > 0, "Specify a 1-based PDF page.")
    work.mkdir(exist_ok=True, parents=True)
    text = work / f"{sha256_file(source)[:16]}-p{page}.txt"
    data = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", "-f", str(page),
                           "-l", str(page), str(source), "-"], capture_output=True, timeout=45, check=True)
    text.write_bytes(data.stdout)
    return text.resolve()


def metric_words(text):
    return tuple(re.findall(r"[^\W_]+|[%％]",text.casefold()))


UNIT_CODES={"%":"%", "％":"%", "pct":"%", "percent":"%", "percentage":"%", "百分比":"%",
            "pp":"pp", "百分点":"pp", "ms":"ms", "kg":"kg", "mpx":"mpx", "mm":"mm", "hz":"hz"}


def check_header_unit(column,unit):
    # Interpret only explicit trailing codes. In a tolerance such as within_2ms_pct
    # the ms belongs to the condition, while the values are percentages.
    words=metric_words(column)
    if not words:
        return
    code=UNIT_CODES.get(words[-1])
    if code:
        normalized=unit.casefold()
        actual="%" if normalized in PERCENT else "pp" if normalized in POINTS else normalized
        need(actual==code, f"Column {column!r} encodes {code}, not {unit}. Check unit and denominator.")


def matched_columns(job,table):
    labels=[job[k]["label"] for k in ("focus","reference")]
    for label in labels:
        check_header_unit(label,job["unit"])
    # Wide headers with a repeated metric must match the same indicator at the
    # same end. Keep group-only columns available for separate row-keyed metrics.
    names=[metric_words(s) for s in labels]
    structured=[len(n)>1 and (n[-1] in UNIT_CODES or "_" in s) for n,s in zip(names,labels)]
    field=table.get("indicator")
    if not any(structured) and not field:
        return
    measure=metric_words(field or job.get("metric",""))
    need(measure, "For compound columns set table.indicator to their shared metric, including the unit suffix.")
    if len(measure)==1 and measure[0] in UNIT_CODES:
        need(all(len(n)==2 and n[-1:]==measure for n in names) and bool(table["where"]),
             "A unit alone cannot select among multiple measurement channels.")
    # Do not accept a suffix such as 'lock_pct' inside 'no_lock_pct' for one arm.
    n=len(measure)
    suffix=all(len(t)>n and t[-n:]==measure for t in names)
    prefix=all(len(t)>n and t[:n]==measure for t in names)
    need(suffix or prefix, "Mismatched measurement columns. Use the exact shared indicator in both groups.")
    if any(len(t)!=n+1 for t in names):
        groups=table.get("groups",[])
        need(len(groups)==2 and all(metric_words(g)==(t[:-n] if suffix else t[n:]) for g,t in zip(groups,names)),
             "Multiword groups need table.groups in focus, reference order. Verify full group and indicator names.")


def as_number(token, unit, header="", declared=""):
    percent = unit.casefold() in PERCENT
    if declared:
        need(declared == unit or (percent and declared.casefold() in PERCENT), "Unit column disagrees with job.")
    if re.search(r"[%％]|\bpercent(?:age)?\b", header, re.I):
        need(percent and not re.search("percentage points?", header, re.I), "Header and measurement unit disagree.")
    if re.search(r"\bpp\b|百分点", header, re.I):
        need(unit.casefold() in POINTS, "Percentage points are not percentages.")
    suffix = re.search(r"[\[(]([^()\[\]]+)[\])]\s*$", header)
    if suffix:
        u = suffix[1].strip()
        need(u == unit or (percent and u.casefold() in PERCENT), "Check parenthesized table unit against job.")
    match = re.fullmatch(r"("+NUM+r")\s*(.*)", token.strip())
    need(match and (not match[2] or match[2] == unit or (percent and match[2].casefold() in PERCENT)),
         "Expected one plain decimal in the specified unit. Check missing values, intervals or extra columns.")
    return format(num(match[1]),"f")


def delimited(source, table, label, unit):
    delimiter = table.get("delimiter", "\t" if source.suffix.lower()==".tsv" else ",")
    need(delimiter in ("\t", ",", ";", "|"), "Use a single supported delimiter.")
    lines = source.read_text(encoding="utf-8-sig").splitlines(keepends=True)
    start = table.get("header_line", 1)
    need(type(start) is int and 1 <= start <= len(lines), "Missing header line.")
    reader = csv.reader(lines[start-1:], delimiter=delimiter, strict=True)
    headers = [s.strip() for s in next(reader)]
    need(all(headers) and len(headers)==len(set(headers)), "Blank or duplicated column name.")
    where = table.get("where", {})
    group = table.get("group")
    if group:
        need(group not in where and group in headers, "Choose a group column distinct from the fixed keys.")
        column = table["column"]
        criteria = {**where, group:label}
    else:
        need(where and "column" not in table, "Wide tables require fixed row keys. Group labels are column names.")
        criteria, column = where, label
    need(column in headers and column not in criteria and set(criteria)<=set(headers), "Check target column and fixed row keys.")
    matches = []
    while True:
        i = start + reader.line_num
        row = next(reader, None)
        if row is None:
            break
        if not row:
            continue
        need(len(row)==len(headers), f"Ragged record on line {i}.")
        record = dict(zip(headers, (s.strip() for s in row)))
        if all(record[k]==str(v) for k,v in criteria.items()):
            u = record[table["unit_column"]] if "unit_column" in table else ""
            need("unit_column" not in table or u, "Missing unit.")
            end = start-1+reader.line_num
            matches.append(dict(line=i, end_line=end, column=column, column_index=headers.index(column)+1,
                keys=criteria, token=record[column], unit_cell=u, quote=norm("".join(lines[i-1:end]))))
    need(len(matches)==1, f"{criteria}: {len(matches)} rows. Specify all dataset, time, stratum and metric keys.")
    item = matches[0]
    item["value"] = as_number(item["token"], unit, column if group else "", item["unit_cell"])
    return item


def layout(lines, table, label, unit):
    # Use actual x positions in pdftotext -layout. A missing entry must stay missing.
    h = table["header_line"]
    need(1 <= h < len(lines), "No layout header on page.")
    headers = list(re.finditer(r"\S+",lines[h-1]))
    col = table["column"]
    hit = [i for i,m in enumerate(headers) if m[0]==col]
    nth = table.get("occurrence", 1)
    need(hit and 1 <= nth <= len(hit) and (len(hit)==1 or "occurrence" in table),
         "Choose a unique layout column or give its 1-based occurrence among repeated headings.")
    idx = hit[nth-1]
    center = lambda m: (m.start()+m.end())/2
    x = center(headers[idx])
    tolerance = min([abs(center(m)-x)*.49 for j,m in enumerate(headers) if j!=idx]+[4.5])
    rows = [(i+1,s) for i,s in enumerate(lines) if h <= i < table["last_line"]
            and re.match(r"^\s*"+re.escape(label)+r"\s{2,}",s)]
    need(len(rows)==1, f"Expected one exact printed row for {label}. Check label and table limits.")
    i,line = rows[0]
    hits = [m for m in re.finditer(r"\S+",line) if abs(center(m)-x)<tolerance]
    need(len(hits)==1, f"{label} / {col}: empty or misaligned cell. Check rendered table.")
    m = hits[0]
    return dict(line=i,column=col,header_line=h,occurrence=nth,header=norm(lines[h-1]),keys={"row":label},
                header_start=headers[idx].start()+1,token_start=m.start()+1,token=m[0],
                quote=norm(line),value=as_number(m[0],unit,col))


def inline(lines, row, unit):
    # Narrow grammar. Match the complete physical line, not a chosen substring.
    quote,label = norm(row["quote"]),row["label"]
    found = [(i+1,norm(s)) for i,s in enumerate(lines) if norm(s)==quote]
    need(len(found)==1, label+": quote missing or repeated. Use one full line or select a table column.")
    i,line = found[0]
    loc = re.fullmatch(r"L(\d+)",row["locator"])
    need(loc and int(loc[1])==i, "Use the exact 1-based evidence line, e.g. L3.")
    matches = list(re.finditer(r"(?<!\w)"+re.escape(label)+r"(?:\s*[:=]\s*|\s+)("+NUM+r"(?:\s*[%％])?)(?=$|[\s;,])",line))
    need(len(matches)==1, label+": expected one exact group followed by its numeric value.")
    m = matches[0]
    # Remaining fields must be complete named pairs, never bare adjacent measurements.
    rest = line[:m.start()]+" "+line[m.end():]
    if unit.casefold() not in PERCENT:
        need(not re.search("[%％]",line), "Mixed percentage units on line.")
    if rest.strip() != unit or not line.endswith(unit):
        rest = re.sub(r"(?<!\w)[^\W\d_][\w.-]*(?:\s*[:=]\s*|\s+)"+NUM+r"(?:\s*[%％])?(?=$|[\s;,])","",rest)
        need(not rest.strip(" ;,"), "Ambiguous inline fields or units. Select an explicit table column.")
    return dict(line=i,column=label,keys={"group":label},token=m[1],quote=quote,value=as_number(m[1],unit))


def resolve(job, root, work):
    unit = job["unit"].strip()
    need(unit, "Missing measurement unit.")
    percent = unit.casefold() in PERCENT
    du = job.get("difference_unit", "percentage points" if percent else unit).strip()
    need((du.casefold() in POINTS) if percent else (du==unit),
         "Use percentage points for the difference of percentages, otherwise keep the source unit.")
    table = job.get("table", {})
    source = (root/(table.get("source") or job["source"])).resolve()
    page = table.get("page")
    mode = table.get("mode","delimited") if table else "inline"
    need(mode in ("inline","layout","delimited"), "Unknown observation mode.")
    need(source.suffix.lower()!=".pdf" or mode=="layout", "Select a PDF layout column, not a numeric substring.")
    if mode == "delimited":
        if table.get("group"):
            check_header_unit(table["column"],unit)
        else:
            matched_columns(job,table)
        need(not set(table)-{"source","version","mode","delimiter","header_line","group","column","where","unit_column","indicator","groups"},
             "Use exact table keys. Check spelling, especially where, group and column.")
    elif mode=="layout":
        need(not set(table)-{"source","version","mode","page","header_line","column","occurrence","last_line"},
             "Use an exact layout header and row range.")
    else:
        need(not table, "Omit table for inline pairs.")
    txt = extract(source,page,work)
    lines = txt.read_text(encoding="utf-8-sig").splitlines()
    if table and job.get("metric") and (table.get("group") or mode=="layout"):
        header = table["column"]
        measured = re.sub(r"\s*[\[(].*?[\])]\s*$","",header).strip()
        if measured and mode=="delimited":
            need(re.search(r"(?<!\w)"+re.escape(measured.casefold())+r"(?!\w)",job["metric"].casefold()) or measured.casefold() in ("value","mean","estimate","score","result","measurement","数值","均值"),
                 "Name the selected metric column on the chart or use a custom layout with explicit translation.")
    pair = {}
    for role in ("focus","reference"):
        row = job[role]
        label = row["label"].strip()
        need(label and label==row["label"], "Use the exact printed label.")
        if table:
            need(not set(row)-{"label","value"}, "Table rows take label and optional check value only. Set shared keys in table.")
        if mode=="delimited":
            item = delimited(source,table,label,unit)
        elif mode=="layout":
            item = layout(lines,table,label,unit)
        else:
            item = inline(lines,row,unit)
        if "value" in row:
            need(num(item["value"])==num(row["value"]), f"{label}: numeric value contradicts selected cell {item['value']}.")
        item["label"] = label
        item["locator"] = (f"PDF p.{page}, " if page else "") + f"L{item['line']} · {item['keys']} · {item['column']}"
        if mode=="layout":
            item["locator"] += f" #{item['occurrence']} at header L{item['header_line']}"
        pair[role] = item
    a,b = pair["focus"],pair["reference"]
    need(a["label"]!=b["label"],"Select two different groups.")
    d = num(a["value"])-num(b["value"])
    delta = ("+" if d>0 else "")+format(abs(d) if not d else d,"f")
    return dict(mode=mode,table=table,metric=job.get("metric"),document=str(source),sha256=sha256_file(source),text_file=str(txt),
                unit=unit,difference=delta,difference_unit=du,**pair)


if __name__=="__main__":
    import argparse
    import json
    import sys
    from decimal import InvalidOperation
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("selection",type=Path)
    ap.add_argument("work",type=Path)
    args=ap.parse_args()
    try:
        selection=json.loads(args.selection.read_text(encoding="utf-8-sig"))
        print(json.dumps(resolve(selection,args.selection.resolve().parent,args.work.resolve()),ensure_ascii=False,indent=2))
    except (OSError,TypeError,ValueError,InvalidOperation,csv.Error,KeyError,subprocess.SubprocessError) as exc:
        print("Observation:",exc,file=sys.stderr)
        sys.exit(2)
