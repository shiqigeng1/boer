"""Compare a live directed edge with a role- and quantity-bound passage."""
from collections import Counter
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re


# Symbol case matters (ms, Ms, mHz, MHz). Decimal scale factors allow exact
# comparisons between decimal notations of the same observed quantity.
UNITS = {}


def unit_group(dimension, factor, names):
    for name in names.split():
        UNITS[name] = (dimension, Decimal(factor))


for dimension, base, title in (("time", "s", "second"), ("length", "m", "meter"),
                               ("frequency", "Hz", "hertz"), ("mass", "g", "gram"),
                               ("power", "W", "watt"), ("energy", "J", "joule"),
                               ("pressure", "Pa", "pascal"), ("voltage", "V", "volt"),
                               ("temperature", "K", "kelvin"), ("force", "N", "newton"),
                               ("current", "A", "ampere"), ("amount", "mol", "mole"),
                               ("volume", "L", "litre"), ("energy_eV", "eV", "electronvolt"),
                               ("flux_density", "Jy", "jansky")):
    for prefix, word, exp in (("p", "pico", -12), ("n", "nano", -9), ("µ", "micro", -6),
                              ("m", "milli", -3), ("c", "centi", -2), ("", "", 0),
                              ("k", "kilo", 3), ("M", "mega", 6), ("G", "giga", 9)):
        names = [prefix + base, word + title, word + title + "s"]
        if prefix == "µ":
            names.extend(["u" + base, "μ" + base])
        if base == "m":
            names.extend([word + "metre", word + "metres"])
        unit_group(dimension, "1e" + str(exp), " ".join(names))
unit_group("time", "1", "sec secs")
unit_group("time", "60", "min mins minute minutes")
unit_group("time", "3600", "h hr hrs hour hours")
unit_group("time", "86400", "d day days")
unit_group("angle_arcsec", "1", "arcsec arcsecond arcseconds")
unit_group("angle_arcsec", "0.001", "mas")
unit_group("angle_arcsec", "60", "arcmin arcminute arcminutes")
unit_group("angle_arcsec", "3600", "° deg degree degrees")
# IAU 2012 B2 and BIPM SI Brochure, Table 8: exact astronomical-unit scale.
unit_group("length", "149597870700", "au AU")
for symbol, factor in (("pc", "1"), ("kpc", "1e3"), ("Mpc", "1e6")):
    unit_group("parsec", factor, symbol)
unit_group("ratio", "0.01", "% percent")
unit_group("ratio", "1", "1 fraction")

NUMBER = r"[+−-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+−-]?\d+)?"
UNCERTAINTY = r"(?:\s*(?:\(\s*(?:" + NUMBER + r"\s*/\s*" + NUMBER + r"|\d+)\s*\)|(?:±|\+/-)\s*" + NUMBER + r"))?"
UNIT = "|".join(re.escape(s) for s in sorted(UNITS, key=len, reverse=True) if s != "1")
QUANTITY = re.compile(r"(?<![\w.:^+−-])(?P<value>" + NUMBER + ")" + UNCERTAINTY +
                      r"\s*(?P<unit>" + UNIT + r")(?![\w/⁻²³^·])"
                      r"(?!\s*(?:[/·]|[a-zA-Zµμ]+\s*[⁻^−-]\d))")


def decimal(value):
    if isinstance(value, bool):
        raise ValueError("boolean supplied for a quantity")
    try:
        result = Decimal(str(value).replace("−", "-"))
    except InvalidOperation as exc:
        raise ValueError("unreadable structured quantity") from exc
    if not result.is_finite() or abs(result.adjusted()) > 500 or len(result.as_tuple().digits) > 500:
        raise ValueError("non-finite or excessively large numeric notation")
    return result


# Scales for a gram, litre, Jy and eV relative to the chosen base units.
# Named SI derived units expand to the same powers as their written products.
BASES = {
    "time": {"s": 1}, "length": {"m": 1}, "mass": {"kg": 1},
    "current": {"A": 1}, "temperature": {"K": 1}, "amount": {"mol": 1},
    "frequency": {"s": -1}, "force": {"kg": 1, "m": 1, "s": -2},
    "energy": {"kg": 1, "m": 2, "s": -2}, "power": {"kg": 1, "m": 2, "s": -3},
    "pressure": {"kg": 1, "m": -1, "s": -2},
    "voltage": {"kg": 1, "m": 2, "s": -3, "A": -1},
    "volume": {"m": 3}, "flux_density": {"kg": 1, "s": -2},
    "angle_arcsec": {"arcsec": 1}, "parsec": {"pc": 1}, "ratio": {},
}
BASES["energy_eV"] = BASES["energy"]
BASE_SCALE = {"mass": Fraction(1, 1000), "volume": Fraction(1, 1000),
              "flux_density": Fraction("1e-26"), "energy_eV": Fraction("1.602176634e-19")}
SUPERSCRIPT = str.maketrans("⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹", "+-0123456789")
TOKEN = re.compile(r"([a-zA-Zµμ%°]+|1)(?:\^?([+-]?\d+))?")
POWERS = re.compile(r"[⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+")


def unit_info(unit):
    """Parse unambiguous products, powers, and a single solidus."""
    if not isinstance(unit, str) or not unit.strip() or len(unit) > 100:
        raise ValueError("missing or excessively long unit")
    expr = POWERS.sub(lambda m: "^" + m.group().translate(SUPERSCRIPT), unit.strip())
    expr = expr.replace("−", "-").replace("⋅", "*").replace("·", "*")
    expr = re.sub(r"\s+per\s+", "/", expr)
    groups = expr.split("/")
    if len(groups) > 2:
        raise ValueError("ambiguous chained division: " + unit)
    axes = Counter()
    factor = Fraction(1)
    for group_no, group in enumerate(groups):
        is_group = group.strip().startswith("(") and group.strip().endswith(")")
        if is_group:
            group = group.strip()[1:-1]
        if not group.strip() or group.strip().startswith("*") or group.strip().endswith("*"):
            raise ValueError("missing unit factor: " + unit)
        tokens = re.split(r"\s*\*\s*|\s+", group.strip())
        if group_no and len(tokens) > 1 and not is_group:
            raise ValueError("parenthesize denominator product: " + unit)
        for text in tokens:
            m = TOKEN.fullmatch(text)
            if not m:
                raise ValueError("unsupported unit syntax: " + unit)
            atom, power = m.groups()
            entry = UNITS.get(atom)
            # Full names may start a sentence with a capital; symbols preserve case.
            if entry is None and len(atom) > 4 and atom.istitle():
                entry = UNITS.get(atom.lower())
            if entry is None:
                raise ValueError("unsupported unit: " + atom)
            axis, scale = entry
            exponent = int(power or "1") * (-1 if group_no else 1)
            if abs(exponent) > 12:
                raise ValueError("unit exponent out of range")
            factor *= (Fraction(scale) * BASE_SCALE.get(axis, 1)) ** exponent
            for base, degree in BASES[axis].items():
                axes[base] += degree * exponent
    return {k: v for k, v in axes.items() if v}, factor


def unit_label(axes):
    return " ".join(k if n == 1 else k + "^" + str(n) for k, n in sorted(axes.items())) or "1"


COUNT_NOUNS = set(("observations exposures spectra nights samples trials counts events sources "
                   "detectors measurements runs pixels objects stars images frames participants "
                   "subjects records galaxies cells pulses epochs orbits stations sensors cycles").split())
MODIFIERS = set(("distinct independent consecutive separate individual total additional observing "
                 "observed detected recorded valid usable unique high-resolution low-resolution").split())


def compare_quantities(a, b, descriptor, clause):
    va, vb = Fraction(decimal(a["value"])), Fraction(decimal(b["value"]))
    graph_unit, paper_unit = a["unit"], b["unit"]
    if not isinstance(graph_unit, str) or not isinstance(paper_unit, str):
        raise ValueError("unit must be text")
    words = paper_unit.split()
    # Exact noun equality, an integer count and a restricted modifier list.
    # A reader can designate an additional count noun in the evidence binding.
    noun = words[-1] if words else ""
    if (noun in COUNT_NOUNS or (descriptor.get("kind") == "count" and
                                descriptor.get("noun") == noun and re.fullmatch(r"[a-z]+", noun))):
        if graph_unit != noun or not all(x in MODIFIERS for x in words[:-1]):
            raise ValueError("count units or count phrase cannot be safely matched")
        if any(v < 0 or v.denominator != 1 for v in (va, vb)):
            raise ValueError("count must be a nonnegative integer")
        ga = pa = {noun: 1}
        gs = ps = Fraction(1)
        method = "same_count_noun"
    elif graph_unit == paper_unit and paper_unit in {"°C", "°F", "degC", "degF"}:
        ga = pa = {paper_unit: 1}
        gs = ps = Fraction(1)
        method = "same_temperature_scale"
    else:
        if ("AU" in (graph_unit, paper_unit) and graph_unit != paper_unit and
                not re.search(r"\b(?:astronomical|planet\w*|orbit\w*|stellar|solar|comet\w*|"
                              r"asteroid\w*|star|stars|heliocentric|barycentric|au)\b",
                              clause.replace("AU", ""), re.I)):
            raise ValueError("AU abbreviation needs astronomical context for conversion")
        ga, gs = unit_info(graph_unit)
        pa, ps = unit_info(paper_unit)
        if ga != pa and ("pc" in ga or "pc" in pa):
            raise ValueError("parsec conversion outside the registered exact scales")
        method = "exact_unit_scales"
    vg, vp = va * gs, vb * ps
    result = dict(method=method, structured_factor=str(gs), paper_factor=str(ps),
                  structured_normalized=str(vg), paper_normalized=str(vp),
                  structured_base=unit_label(ga), paper_base=unit_label(pa))
    if ga == pa:
        result["canonical_unit"] = unit_label(pa)
    result["equivalent"] = ga == pa and vg == vp
    return result


def at_path(obj, path):
    if not isinstance(path, str) or not path:
        raise ValueError("numeric field path is missing")
    for key in path.split("."):
        if not isinstance(obj, dict) or key not in obj:
            raise ValueError("missing graph field " + path)
        obj = obj[key]
    return obj


def side(source, rel, target, nodes):
    labels = [nodes.get(k, {}).get("label", k) if isinstance(k, str) else None for k in (source, target)]
    return dict(source=source, source_label=labels[0], relation=rel, target=target, target_label=labels[1])


BEFORE = {"before", "precedes", "leads", "earlier_than", "arrives_before", "received_signal_before"}
AFTER = {"after", "follows", "lags", "later_than", "arrives_after", "received_signal_after"}


def same_direction(graph, paper):
    """Recognise inverse representations as equivalent when both roles swap."""
    inverse = ((BEFORE, AFTER), ({"greater_than", "exceeds"}, {"less_than"}),
               ({"higher_than"}, {"lower_than"}), ({"longer_than"}, {"shorter_than"}),
               ({"larger_than"}, {"smaller_than"}))
    def normal(s):
        a, r, b = s["source"], s["relation"], s["target"]
        for group, (forward, backward) in enumerate(inverse):
            if r in forward:
                return a, group, b
            if r in backward:
                return b, group, a
        return a, r, b
    return normal(graph) == normal(paper)


def names(node):
    return [s for s in [node.get("label"), *node.get("aliases", [])] if isinstance(s, str) and s]


def mention_spans(node, mention, clause):
    if not isinstance(mention, str) or not mention or not any(
            mention.casefold() == name.casefold() for name in names(node)):
        return []
    rx = r"(?<!\w)" + re.escape(mention) + r"(?!\w)"
    return [match.span() for match in re.finditer(rx, clause)]


def endpoint_matches(node, clause):
    aliases = sorted(names(node), key=len, reverse=True)
    if not aliases:
        return []
    rx = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, aliases)) + r")(?!\w)", re.I)
    return list(rx.finditer(clause))


def timing_order(clause, ids, nodes):
    """Bounded legacy recovery of the explicit earlier/later relation."""
    if re.search(r"\b(?:not|nor|if|possibly|might|could|hypothetical)\b", clause, re.I):
        return None
    left, right = (endpoint_matches(nodes.get(k, {}), clause) for k in ids)
    if len(left) != 1 or len(right) != 1:
        return None
    a, b = left[0], right[0]
    if a.start() > b.start():
        a, b = b, a
        ids = ids[::-1]
    if a.end() > b.start():
        return None
    middle = clause[a.end():b.start()].lower()
    if re.search(r"\b(?:preceded|led|followed|lagged)\s+by\b", middle):
        if re.search(r"\b(?:preceded|led)\s+by\b", middle):
            return ids[::-1]
        return ids
    if re.search(r"\b(?:later at|later in|earlier than|preceded|precedes|leads|led|before)\b", middle):
        return ids
    if re.search(r"\b(?:earlier at|earlier in|later than|lagged|lags|followed|follows|after)\b", middle):
        return ids[::-1]
    return None


def parsed_measurement(match):
    return dict(value=match.group("value").replace("−", "-"), unit=match.group("unit"), span=match.group())


def bound_measurement(clause, span):
    """Read exactly the unique evidence span, retaining unfamiliar unit text."""
    if not isinstance(span, str) or not span or clause.count(span) != 1:
        raise ValueError("bound quantity must be an exact unique span within the clause")
    start = clause.index(span)
    prefix, suffix = clause[:start], clause[start + len(span):]
    next_atom = re.match(r"\s+([a-zA-Zµμ]+)\b", suffix)
    if (re.search(r"[\w.:^+−-]$|\d,$", prefix) or re.match(r"[\w/⁻²³^·]", suffix) or
            re.match(r"\s*(?:[/·⋅*]|[A-Za-zµμ]+\s*(?:\^?[+−-]?\d|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]))", suffix) or
            (next_atom and next_atom.group(1) in UNITS)):
        raise ValueError("bound span cuts through a numeric or unit token")
    match = re.fullmatch(r"(?P<value>" + NUMBER + ")" + UNCERTAINTY +
                         r"(?:\s*[×x]\s*10\s*\^\s*(?P<exponent>[+−-]?\d+))?\s*"
                         r"(?P<unit>[A-Za-zµμ%°][A-Za-zµμ%°⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹0-9/ ·⋅*^+−()\-]*|1)", span)
    if not match:
        raise ValueError("bound span must identify one central value and a unit or count noun")
    value = match.group("value").replace("−", "-")
    if match.group("exponent"):
        if "e" in value.lower():
            raise ValueError("ambiguous repeated exponent")
        value += "e" + match.group("exponent").replace("−", "-")
    return dict(value=value, unit=match.group("unit").strip(), span=span)


def structured_quantity(edge, descriptor):
    field = descriptor.get("field")
    value = at_path(edge, field)
    if descriptor.get("unit_field"):
        unit = at_path(edge, descriptor["unit_field"])
    else:
        unit = field.rsplit("_", 1)[-1]
    return dict(field=field, value=value, unit=unit)


# Scan a complete English list rather than looking for any number in the citation.
# A comma followed by three unspaced digits can be a thousands separator.
LIST_SEP = r"(?:,\s+(?:and\s+)?|\s+and\s+)"
NUMBER_LIST = re.compile(r"(?<![\w.,:+^−-])" + NUMBER + "(?:" + LIST_SEP + NUMBER +
                         r")+(?![\w^+−-])", re.I)
UNIT_WORD = re.compile(r"(?:[a-zA-Zµμ%°]+|1)(?:[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+|\^?[+−-]?\d+)?")
SERIES_STOP = {"were", "was", "are", "is", "had", "at", "for", "and", "with", "of", "in", "by"}


def numeric_columns(clause):
    columns = []
    for match in NUMBER_LIST.finditer(clause):
        tail = clause[match.end():]
        first = re.match(r"\s*", tail).end()
        atom = UNIT_WORD.match(tail, first)
        unit, end = "", match.end()
        if atom and atom.group().lower() not in SERIES_STOP:
            unit = atom.group()
            stop = atom.end()
            # Extend only over complete dimensional unit factors.
            while stop < len(tail):
                sep = re.match(r"(?:\s*[/·⋅*]\s*|\s+)", tail[stop:])
                if not sep:
                    break
                token = UNIT_WORD.match(tail, stop + sep.end())
                if not token:
                    break
                tentative = tail[first:token.end()]
                try:
                    unit_info(tentative)
                except ValueError:
                    break
                unit, stop = tentative, token.end()
            end = match.end() + stop
        entries = []
        for item in re.finditer(NUMBER, match.group()):
            entries.append({"value": item.group().replace("−", "-"), "unit": unit,
                            "start": match.start() + item.start(), "end": match.start() + item.end()})
        prefix = clause[:match.start()]
        partial_start = re.search(NUMBER + r"(?:\s*[\wµμ°%⁻]+)?\s*,\s*(?:(?:and|or)\s+)?[<>≤≥~≈]?\s*$",
                                  prefix)
        partial_end = re.match(r"(?:,\s*(?:and\s+)?|\s+(?:and|or)\s+)[<>≤≥~≈]?\s*" + NUMBER,
                               clause[end:])
        qualifier = re.search(r"(?:[<>≤≥~≈]|\b(?:less than|more than|at most|at least|"
                              r"approximately|about|around|up to))\s*$", prefix, re.I)
        columns.append({"text": clause[match.start():end], "start": match.start(), "end": end,
                        "entries": entries, "unit": unit, "partial": bool(partial_start or partial_end),
                        "qualifier": qualifier.group().strip().lower() if qualifier else None})
    return columns


def categorical_column(text, clause):
    if not isinstance(text, str) or not text or clause.count(text) != 1:
        raise ValueError("categorical condition_list must occur exactly once in the bound clause")
    parts = re.split(LIST_SEP, text)
    if len(parts) < 2 or not all(re.fullmatch(r"[\w]+(?:[ -][\w]+)*", p) for p in parts):
        raise ValueError("categorical conditions need an unambiguous comma/and list")
    start = clause.index(text)
    return dict(text=text, start=start, end=start + len(text), unit=None,
                entries=[dict(value=p, unit=None) for p in parts])


def series_reading(clause, span, condition, descriptor):
    """Return the source row for a selected item, or None for an ordinary scalar."""
    if not isinstance(span, str) or not span:
        return None
    numeric = numeric_columns(clause)
    selections = []
    for col in numeric:
        if span == col["text"]:
            selections.append((col, None))
            continue
        for i, entry in enumerate(col["entries"]):
            forms = {clause[entry["start"]:entry["end"]]}
            if i == len(col["entries"]) - 1:
                forms.add(clause[entry["start"]:col["end"]])
            if span in forms:
                selections.append((col, i))
    if not selections:
        if condition is not None and re.search(r"\brespectively\b", clause, re.I):
            raise ValueError("bound span is not a complete matched item in the corresponding columns")
        return None
    if len(selections) != 1:
        raise ValueError("bound series value identifies multiple rows or columns")
    token_pattern = r"(?<![\w.+−-])" + re.escape(span) + r"(?!\w|\.\d)"
    if len(re.findall(token_pattern, clause)) != 1:
        raise ValueError("bound series span also occurs elsewhere in the clause")
    if len(re.findall(r"\brespectively\b", clause, re.I)) != 1:
        raise ValueError("series needs a single explicit respectively correspondence")
    # Multiple independent sentences/claims can contain unrelated lists.
    if re.search(r"[;!?]|(?<=[a-zA-Z])\.\s+[A-Z]|\b(?:however|whereas)\b", clause, re.I):
        raise ValueError("multiple propositions in the series binding; narrow the cited clause")
    measured, bound_index = selections[0]
    others = [c for c in numeric if c is not measured]
    if "condition_list" in descriptor:
        exact = descriptor["condition_list"]
        if not others:
            others.append(categorical_column(exact, clause))
        elif len(others) != 1 or others[0]["text"] != exact:
            raise ValueError("declared condition_list differs from the other numeric column")
    if len(others) != 1:
        raise ValueError("expected two unambiguous aligned columns; for category names bind condition_list")
    selector = others[0]
    if not (selector["end"] <= measured["start"] or measured["end"] <= selector["start"]):
        raise ValueError("condition and measurement columns overlap")
    values, levels = measured["entries"], selector["entries"]
    if len(values) != len(levels):
        raise ValueError("condition and measurement columns have different lengths")
    if not measured["unit"] or selector["unit"] == "":
        raise ValueError("a shared numeric-column unit is missing")
    if any(c.get("partial") for c in (measured, selector)):
        raise ValueError("incomplete or mixed list syntax; cannot match only a suffix")
    if any(c.get("qualifier") in {"<", ">", "≤", "≥", "less than", "more than", "at most", "at least", "up to"}
           for c in (measured, selector)):
        raise ValueError("a bound is not a measured central value")
    if not isinstance(condition, dict) or "value" not in condition:
        raise ValueError("series comparison requires the structured condition.value")
    if selector["unit"] is None:
        keys = [c["value"] for c in levels]
    else:
        keys = [decimal(c["value"]) for c in levels]
    if len(set(keys)) != len(keys):
        raise ValueError("repeated condition levels cannot uniquely select a row")
    comparator = []
    for item in levels:
        if selector["unit"] is None:
            equivalent = isinstance(condition["value"], str) and condition["value"] == item["value"]
            comparator.append(dict(method="exact_categorical_label", equivalent=equivalent))
        else:
            comparator.append(compare_quantities(condition, item, {}, clause))
    selected = [i for i, c in enumerate(comparator) if c["equivalent"]]
    if bound_index is None:
        if len(selected) != 1:
            raise ValueError("whole-column binding does not identify a unique measured row")
        bound_index = selected[0]
    def row(index):
        return dict(position=index + 1, condition={k: levels[index][k] for k in ("value", "unit")},
                    quantity={k: values[index][k] for k in ("value", "unit")})
    bound = row(bound_index)
    basis = dict(method="respectively", condition_column=selector["text"], quantity_column=measured["text"],
                 length=len(values), bound_row=bound, condition_comparison=comparator[bound_index],
                 row_for_structured_condition=row(selected[0]) if len(selected) == 1 else None)
    for c, role in ((selector, "condition"), (measured, "quantity")):
        if c.get("qualifier"):
            basis[role + "_qualifier"] = c["qualifier"]
            bound[role]["qualifier"] = c["qualifier"]
    return dict(bound["quantity"], span=span), basis


def legacy_binding(edge, nodes):
    # Older graphs did not retain an independent role binding. Recover one
    # only when a time-qualified relation, both names, their order, and a
    # single delay in that clause can be located directly in the quotation.
    if edge.get("relation") not in BEFORE | AFTER or edge.get("polarity") != "positive":
        return None
    values = []
    for key in edge:
        stem, _, suffix = key.rpartition("_")
        if stem in {"delay", "lag", "lead", "offset", "time_delay"} and suffix in UNITS and UNITS[suffix][0] == "time":
            values.append(dict(field=key))
    if len(values) != 1:
        return None
    candidates = []
    for ev in edge.get("evidence", []):
        clause = ev["quote"]
        role_ids = timing_order(clause, [edge.get("source"), edge.get("target")], nodes)
        if not role_ids:
            continue
        matches = [m for m in QUANTITY.finditer(clause) if UNITS[m.group("unit")][0] == "time"]
        if len(matches) == 1:
            candidates.append((ev, role_ids, matches[0]))
    if len(candidates) != 1:
        return None
    ev, role_ids, match = candidates[0]
    # Keep the original relation vocabulary when it has the same orientation
    # as "before"; otherwise the evidence-side predicate describes that order.
    rel = edge["relation"] if edge["relation"] in BEFORE else "before"
    return ev, side(role_ids[0], rel, role_ids[1], nodes), parsed_measurement(match), values[0]


def audit_edge(edge, nodes_by_id, *, include_verified=False):
    """Return JSON-safe diagnostics. Empty means no confirmed disagreement.

    For annotated edges the independent role/quantity reading must be anchored
    in one source quotation. Unsupported annotations request review; absence of
    a binding does not certify an unchecked scientific statement as correct.
    """
    graph = side(edge.get("source"), edge.get("relation"), edge.get("target"), nodes_by_id)
    paper = {}
    evidence = None
    reasons = []
    problem = None
    comparison = {}
    try:
        if "source_binding" in edge:
            bind = edge["source_binding"]
            if not isinstance(bind, dict):
                raise ValueError("source_binding must be an object")
            clause = bind.get("clause")
            if not isinstance(clause, str) or not clause.strip():
                raise ValueError("empty bound clause")
            evidence = next((ev for ev in edge.get("evidence", []) if
                             ev.get("source_id") == bind.get("source_id") and
                             ev.get("paragraph_id") == bind.get("paragraph_id") and
                             clause in ev.get("quote", "")), None)
            if evidence is None:
                raise ValueError("bound clause absent from the specified source and paragraph")
            source, target, rel = (bind.get(k) for k in ("source", "target", "relation"))
            paper = side(source, rel, target, nodes_by_id)
            if not all(isinstance(k, str) and k for k in (source, target, rel)):
                raise ValueError("source role, target role, or predicate missing")
            left, right = (mention_spans(nodes_by_id.get(i, {}), bind.get(role + "_mention"), clause)
                           for role, i in (("source", source), ("target", target)))
            if not left or not right:
                raise ValueError("bound endpoint mentions must occur in the clause and name their nodes")
            if source != target and (bind["source_mention"].casefold() == bind["target_mention"].casefold()
                                     or not any(b <= c or d <= a for a, b in left for c, d in right)):
                raise ValueError("the two endpoint mentions are indistinguishable")
            if rel in BEFORE | AFTER and edge.get("polarity") == "positive":
                order = timing_order(clause, [source, target], nodes_by_id)
                if order:
                    a, b = order if rel in BEFORE else order[::-1]
                    paper = side(a, rel, b, nodes_by_id)
            paper["clause"] = clause
            descriptor = bind.get("quantity")
            reading = None
        else:
            recovered = legacy_binding(edge, nodes_by_id)
            if recovered is None:
                return []
            evidence, paper, reading, descriptor = recovered
        agrees = same_direction(graph, paper)
        comparison["direction"] = "independent_binding_agrees" if agrees else "independent_binding_differs"
        if not agrees:
            reasons.append("directed_relation")
        if descriptor is not None:
            if not isinstance(descriptor, dict):
                raise ValueError("quantity binding must be an object")
            graph["quantity"] = structured_quantity(edge, descriptor)
            if reading is None:
                paper["quantity"] = {"span": descriptor.get("span")}
                condition = edge.get("condition")
                series = series_reading(paper["clause"], descriptor.get("span"), condition, descriptor)
                if series is None:
                    reading = bound_measurement(paper["clause"], descriptor.get("span"))
                else:
                    reading, comparison["series"] = series
                    graph["condition"] = condition
                    paper["condition"] = comparison["series"]["bound_row"]["condition"]
                    if not comparison["series"]["condition_comparison"]["equivalent"]:
                        reasons.append("condition_alignment")
            paper["quantity"] = reading
            comparison["quantity"] = compare_quantities(graph["quantity"], reading, descriptor, evidence["quote"])
            if not comparison["quantity"]["equivalent"]:
                reasons.append("quantity")
        elif isinstance(edge.get("measurement"), dict) and "value" in edge["measurement"]:
            raise ValueError("structured measurement has no source quantity binding")
    except (ValueError, TypeError, AttributeError, KeyError) as exc:
        problem = str(exc)
    if not (reasons or problem or include_verified):
        return []
    return [dict(edge_id=edge.get("id"), status="conflict" if reasons else ("unverified" if problem else "verified"),
                 reasons=reasons + ([problem] if problem else []), structured=graph,
                 paper=paper, evidence=evidence, comparison=comparison)]
