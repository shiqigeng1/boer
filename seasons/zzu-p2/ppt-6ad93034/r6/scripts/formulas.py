"""Conservative numeric subset for embedded XLSX. Never execute worksheet code."""
import re
from decimal import Decimal, ROUND_HALF_UP
from chart_values import (NS, ET, ChartDataError, numeric, number_text, column_label,
                          worksheet_rect, cell_text)

REF = r"(?:(?:'(?:[^']|'')+'|[\w.]+)!)?\$?[A-Za-z]{1,3}\$?[1-9][0-9]*"
TOKEN = re.compile(rf"{REF}(?::\$?[A-Za-z]{{1,3}}\$?[1-9][0-9]*)?|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|[A-Za-z]+|[-+*/%(),]")


def require(condition, why):
    if not condition:
        raise ChartDataError(why)


def expression(text, sheet, names):
    """Build a small arithmetic tree and enumerate every referenced cell."""
    raw = text.strip().removeprefix("=").strip()
    tokens = TOKEN.findall(raw)
    require("".join(tokens) == re.sub(r"\s+(?=(?:[^']*'[^']*')*[^']*$)", "", raw)
            and len(tokens) < 512, f"Unsupported worksheet expression: {text}")
    tokens.append(None)
    pos = 0
    refs = set()

    def take(want=None):
        nonlocal pos
        item = tokens[pos]
        require(item is not None and (want is None or item == want), "Invalid formula near " + str(item))
        pos += 1
        return item

    def parse(level=0):
        term = take()
        if term == "(":
            node = parse()
            take(")")
        elif term in ("+", "-"):
            node = ("*", Decimal(term + "1"), parse(3))
        elif term.upper() in ("SUM", "AVERAGE", "MIN", "MAX", "ROUND"):
            take("(")
            args = [parse()]
            while tokens[pos] == ",":
                take()
                args.append(parse())
            take(")")
            node = (term.upper(), *args)
        elif re.match(r"[\d.]", term):
            node = Decimal(term)
        else:
            s, sep, addr = term.rpartition("!")
            local = s if sep else "'" + sheet.replace("'", "''") + "'"
            name, x, y, u, v = worksheet_rect(local + "!" + addr.upper())
            name = names.get(name.casefold())
            require(name and (u-x+1)*(v-y+1) <= 4096, "Worksheet missing or range too large")
            cells = [(name, column_label(i)+str(j)) for i in range(x,u+1) for j in range(y,v+1)]
            refs.update(cells)
            node = ("cell", cells[0]) if len(cells)==1 else ("range", *cells)
        if tokens[pos]=="%":
            take()
            node = ("/", node, Decimal(100))
        prec = {"+":1, "-":1, "*":2, "/":2}
        while prec.get(tokens[pos], 0) > level:
            op = take()
            node = (op, node, parse(prec[op]))
        return node

    result = parse()
    require(tokens[pos] is None, "Extra tokens in worksheet formula")
    return result, refs


def compute(node, get):
    if isinstance(node, Decimal):
        return node
    op, *args = node
    if op == "cell":
        return get(args[0])
    vals = []
    for item in args:
        if isinstance(item, tuple) and item[0]=="range":
            require(op in ("SUM","MIN","MAX","AVERAGE"), "Range outside aggregate")
            vals.extend(get(k) for k in item[1:])
        else:
            vals.append(compute(item, get))
    a = vals[0]
    if op=="SUM": return sum(vals)
    if op=="MIN": return min(vals)
    if op=="MAX": return max(vals)
    if op=="AVERAGE": return sum(vals)/len(vals)
    if op=="ROUND":
        require(len(vals)==2 and -15<=vals[1]<=15 and int(vals[1])==vals[1], "Unsupported ROUND digits")
        return a.quantize(Decimal(1).scaleb(-int(vals[1])),rounding=ROUND_HALF_UP)
    if op=="+": return a+vals[1]
    if op=="-": return a-vals[1]
    if op=="*": return a*vals[1]
    if op=="/": return a/vals[1]
    raise ChartDataError("Unsupported operator or range")


def verify_input(book, target, request, before):
    """Require a single authorized input. Reject any dependent outside the path."""
    names = {s.casefold():s for s in book.sheet_names}
    forms, reverse = {}, {}
    require(not any("externalLinks/" in n or n.endswith("vbaProject.bin") for n in book.archive.namelist()),
            "Workbook has macros or external links")
    for name, part in book.sheet_names.items():
        if part not in book.sheet_roots:
            book.sheet_roots[part] = ET.fromstring(book.archive.read(part))
        for f in book.sheet_roots[part].findall("./s:sheetData/s:row/s:c/s:f", NS):
            require(f.text and f.get("t","normal")=="normal" and not f.get("ref"),
                    "Shared/array formulas require native review")
            key = (name, f.getparent().get("r"))
            tree, refs = expression(f.text, name, names)
            forms[key] = tree
            for k in refs:
                reverse.setdefault(k,set()).add(key)
    source = request.get("input")
    if target in forms:
        require(isinstance(source,dict) and set(source)=={"sheet","cell","old","new"},
                f"{target} is a formula. Supply an authorized input with sheet, cell, old, new")
        origin = (source["sheet"],source["cell"])
        require(origin not in forms, "input must be a literal numeric cell")
    else:
        require("input" not in request, "A literal target takes no separate input")
        origin, source = target, request
    old, new = [numeric(source[k],k) for k in ("old","new")]
    require(old!=new, "input would not change")
    values, dirty = {}, {origin}
    todo = [origin]
    while todo:
        for child in reverse.get(todo.pop(),()):
            if child not in dirty:
                dirty.add(child)
                todo.append(child)
    require(target in dirty, "input does not feed this point")
    # Only change cells on a path ending at the requested worksheet point.
    visiting = set()
    def pair(k):
        if k in values:
            return values[k]
        require(k not in visiting, "Circular formula dependency")
        visiting.add(k)
        cell,_ = book.cell(*k)
        require(cell.get("t","n")=="n", "Expected numeric input at "+str(k))
        val = cell_text(cell, book.shared_strings)
        if k in forms:
            a,b = [compute(forms[k], lambda ref:pair(ref)[side]) for side in (0,1)]
            if val:
                require(numeric(val,k)==(a if before else b), f"Stale worksheet formula cache at {k}")
        elif k == origin:
            require(numeric(val,k)==(old if before else new), f"Input mismatch at {k}")
            a,b = old,new
        else:
            a=b=numeric(val,k)
        visiting.remove(k)
        values[k]=(a,b)
        return a,b
    require(pair(target)==tuple(numeric(request[k],k) for k in ("old","new")),
            "Computed old/new point does not match requested values")
    require(dirty<=values.keys(), f"Correction affects other formulas: {dirty-values.keys()}")
    updates = []
    for k in sorted(dirty):
        a,b = values[k]
        cell,part = book.cell(*k)
        formula = cell.findtext("./s:f",namespaces=NS)
        if not before:
            require(numeric(cell_text(cell,book.shared_strings),k)==b, f"Saved cell mismatch at {k}")
        updates.append(dict(sheet=k[0],cell=k[1],part=part,formula=formula,old=number_text(a),new=number_text(b)))
    return updates
