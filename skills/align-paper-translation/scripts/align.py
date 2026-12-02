"""Prepare a source ledger and render an evidence-linked bilingual manuscript."""

import argparse
from collections import Counter
from difflib import SequenceMatcher
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata


class Pairs(list):
    """Keep repeated JSON object keys visible until validation."""


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field {key!r}")
        result[key] = value
    return result


def decode(path):
    return path.read_text(encoding="utf-8-sig")


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
        except BaseException:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def require_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def identifier(value):
    require_text(value, "id")
    if value.strip() != value or "\n" in value or "\r" in value:
        raise ValueError(f"invalid id {value!r}")
    return value


def check_rows(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty array of {id, loc, source} rows")
    seen = set()
    result = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"source row {i} must be an object")
        key = identifier(row.get("id"))
        if key in seen:
            raise ValueError(f"duplicate source id {key!r} at row {i}")
        seen.add(key)
        result.append({"id": key, "loc": require_text(row.get("loc"), f"{key}.loc"),
                       "source": require_text(row.get("source"), f"{key}.source")})
    return result


HEADING = re.compile(r"^ {0,3}#{1,6}(?:\s|$)|^(?:abstract|introduction|methods|results|discussion|conclusions?|references|摘要|引言|方法|结果|讨论|结论|参考文献)\s*$", re.I)
CAPTION = re.compile(r"^(?:(?:supplementary\s+)?(?:fig(?:ure)?\.?|table)|[图表])\s*[Ss]?\d+\w*\s*(?:[.:：、]|\s|$)", re.I)
LIST_ITEM = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s)")


def text_rows(path, raw):
    if raw.startswith(("%PDF-", "PK\x03\x04")) or any(ord(c) < 32 and c not in "\t\r\n\f" for c in raw):
        raise ValueError("input appears binary; extract and verify source rows first")
    rows = []
    for page, page_text in enumerate(raw.split("\f"), 1):
        lines = page_text.split("\n")
        start = None

        def emit(first, end):
            rows.append({"id": f"P{len(rows) + 1:04d}",
                         "loc": f"{path.name}:p{page}:L{first + 1}-L{end}",
                         "source": "\n".join(lines[first:end])})

        for index, line in enumerate(lines):
            stripped = line.strip()
            table_row = stripped.startswith("|") or stripped.count("|") >= 2 or " | " in stripped or "\t" in stripped
            heading = bool(HEADING.match(line))
            starts = heading or table_row or CAPTION.match(stripped) or LIST_ITEM.match(line)
            if (not stripped or starts) and start is not None:
                emit(start, index)
                start = None
            if not stripped:
                continue
            if heading or table_row:
                emit(index, index + 1)
            elif start is None:
                start = index
        if start is not None:
            emit(start, len(lines))
    return rows


def prepare(args):
    path = args.source
    suffix = path.suffix.lower()
    if suffix not in (".txt", ".md", ".json", ".jsonl"):
        raise ValueError("supported source types: .txt .md .json .jsonl; for PDFs/scans verify reading order and transcribe {id, loc, source} rows")
    if path.resolve() == args.out.resolve():
        raise ValueError("output would overwrite the source")
    raw = decode(path)
    if suffix == ".json":
        rows = json.loads(raw, object_pairs_hook=unique_object)
    elif suffix == ".jsonl":
        rows = [json.loads(s, object_pairs_hook=unique_object) for s in raw.splitlines() if s.strip()]
    else:
        rows = text_rows(path, raw)
    ledger = {"input_id": path.name, "segments": check_rows(rows)}
    atomic_write(args.out, json_bytes(ledger))
    print(f"prepared {len(rows)} segments")


def draft_rows(path):
    raw = json.loads(decode(path), object_pairs_hook=Pairs)
    if isinstance(raw, Pairs):
        entries = [(key, unique_object(value) if isinstance(value, Pairs) else value)
                   for key, value in raw]
    elif isinstance(raw, list):
        entries = []
        for row in raw:
            if not isinstance(row, Pairs):
                raise ValueError("draft array entries must be objects")
            item = unique_object(row)
            entries.append((item.pop("id", None), item))
    else:
        raise ValueError("draft must be an object keyed by id, or an array of objects with id")
    result = {}
    counts = Counter()
    for key, value in entries:
        identifier(key)
        if isinstance(value, str):
            value = {"target": value}
        if not isinstance(value, dict) or not isinstance(value.get("target"), str):
            raise ValueError(f"{key}.target must be a string")
        if not isinstance(value.get("reviewed", False), bool):
            raise ValueError(f"{key}.reviewed must be true or false")
        for field in ("note", "uncertainty"):
            if not isinstance(value.get(field, ""), str):
                raise ValueError(f"{key}.{field} must be a string")
        resolutions = value.get("resolutions", {})
        if isinstance(resolutions, Pairs):
            resolutions = unique_object(resolutions)
        if not isinstance(resolutions, dict):
            raise ValueError(f"{key}.resolutions must map check names to explanations")
        for check, explanation in resolutions.items():
            require_text(check, f"{key}.resolutions check")
            require_text(explanation, f"{key}.resolutions.{check}")
        value["resolutions"] = resolutions
        counts[key] += 1
        result[key] = value
    return result, [key for key, count in counts.items() if count > 1]


NUMBER = re.compile(r"(?P<prefix>百分之\s*)?(?P<value>(?:[+−±-][ \t]*)?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?)"
                    r"(?:[ \t]*(?P<scale>percentage[ -]+points?(?![a-z])|(?:个\s*)?百分点|per[ -]?cent(?![a-z])|[%‰]))?", re.I)
CITATION = re.compile(r"\[\s*\d+(?:\s*[,;–—−-]\s*\d+)*\s*\]|\\cite\w*\{[^}]+\}")
FORMULA = re.compile(r"\$\$[\s\S]*?\$\$|(?<![\\$])\$(?!\$)[^$\n]+?\$|\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]|\\begin\{(equation\*?|align\*?)\}[\s\S]*?\\end\{\1\}")
# Recognize plain-text equations occupying a whole line. Prose and complex layout require review.
EQUATION_LINE = re.compile(r"\s*(?=[^\n]*[=≈≡])[\wΑ-Ωα-ω \t.,:()\[\]+*/×÷^_−±=≈≡≤≥<>-]+\s*", re.ASCII)
BOUND = re.compile(r"(?:<=|>=|<|>|≤|≥)\s*(?:[+−-]\s*)?(?:\d+(?:\.\d+)?|\.\d+)")
# Scope unit recognition to a number followed by a common scientific unit.
UNIT = re.compile(r"(?P<num>\d)\s*(?P<unit>°[CF]|(?:[fpnumkMGTµμ]?)(?:mol|g|m|L|l|s|V|A|Hz|Pa|W|J|K|M)(?:[²³]|\^?[23])?(?:\s*/\s*(?:[numkMµμ]?(?:mol|g|m|L|l|s)|min|h)(?:[²³]|\^?[23])?)?|min|h|d[Bb]|eV|ppm)(?![a-zA-Z])")
FIGURE = re.compile(r"(?:\b(?P<en>Fig(?:ure)?\.?|Table|Eq(?:uation)?\.?)\s*|(?P<zh>[图表式])\s*)\(?\s*(?P<label>[Ss]?\d+(?:[.\-]\d+)*[A-Za-z]?)\)?", re.I)
CUE = re.compile(r"\b(?:no|never|not|only|unless|except|without|may|might|could|although|however|whereas|respectively|associated|correlated|caused|suggests?)\b|未能|仅当|除非|相关|不能|可能|然而|分别", re.I)
PENDING = re.compile(r"^\s*[\[【(（]?\s*(?:待译|未译|无法辨认|原文不清|TODO|TBD|untranslated|illegible|translation pending)\s*[\]】)）.!。]?\s*$", re.I)


def canonical(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).replace("−", "-")


# Interpret number words only inside an explicit percentage expression. Other
# cardinal words (including names and identifiers) keep their original form.
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
EN_DIGITS = {name: i for i, name in enumerate(ONES)}
EN_DIGITS.update({name: i * 10 for i, name in enumerate(TENS, 2)})
EN_UNIT_WORD = "(?:" + "|".join(ONES[1:10]) + ")"
EN_FRACTION_DIGIT = "(?:" + "|".join(ONES[:10]) + ")"
EN_SMALL = "(?:" + "|".join(ONES) + "|(?:" + "|".join(TENS) + ")(?:[ -]" + EN_UNIT_WORD + ")?)"
EN_INTEGER = rf"(?:{EN_UNIT_WORD}\s+hundred(?:\s+(?:and\s+)?{EN_SMALL})?|{EN_SMALL})"
EN_WORD_PERCENT = re.compile(rf"\b(?P<sign>minus |negative )?(?P<int>{EN_INTEGER})"
                             rf"(?:\s+point\s+(?P<frac>{EN_FRACTION_DIGIT}(?:\s+{EN_FRACTION_DIGIT})*))?"
                             r"[\s-]*(?P<scale>percentage[ -]+points?\b|per[ -]?cent\b|%)", re.I)
ZH_DIGITS = {ch: i for i, ch in enumerate("零一二三四五六七八九")}
ZH_DIGITS.update({"〇": 0, "两": 2})
ZH_DIGIT_CLASS = "".join(ZH_DIGITS)
ZH_INTEGER = (r"(?:[" + ZH_DIGIT_CLASS + r"]百(?:零?[" + ZH_DIGIT_CLASS + r"]?十[" + ZH_DIGIT_CLASS +
              r"]?|零[" + ZH_DIGIT_CLASS + r"])?|[" + ZH_DIGIT_CLASS + r"]?十[" + ZH_DIGIT_CLASS + r"]?|[" + ZH_DIGIT_CLASS + r"]+)")
ZH_CARDINAL = ZH_INTEGER + r"(?:点[" + ZH_DIGIT_CLASS + r"]+)?"
ZH_WORD_PERCENT = re.compile(r"(?P<prefix>负?百分之负?)(?P<pct>" + ZH_CARDINAL +
                             r")(?![十百千万亿" + ZH_DIGIT_CLASS + r"])|(?<![十百千万亿" + ZH_DIGIT_CLASS +
                             r"])(?P<sign>负?)(?P<pp>" + ZH_CARDINAL + r")\s*(?:个\s*)?百分点")


def scaled_english(match):
    # Do not read the tail of an unsupported larger or fractional expression
    # as its entire value (e.g. "two thousand and six percent").
    if re.search(r"\b(?:thousand|million|billion|point)(?:[\s,-]+and)?[\s,-]+$",
                 match.string[max(0, match.start()-30):match.start()], re.I):
        return match.group()
    words = re.split(r"[\s-]+", match["int"].lower())
    value = 0
    for word in words:
        if word == "hundred":
            value *= 100
        elif word != "and":
            value += EN_DIGITS[word]
    fraction = "." + "".join(str(EN_DIGITS[d]) for d in match["frac"].lower().split()) if match["frac"] else ""
    return ("-" if match["sign"] else "") + str(value) + fraction + " " + match["scale"]


def scaled_chinese(match):
    integer, _, fraction = (match["pct"] or match["pp"]).partition("点")
    if "十" in integer or "百" in integer:
        total = digit = 0
        for ch in integer:
            if ch in ZH_DIGITS:
                digit = ZH_DIGITS[ch]
            else:
                total += (digit or 1) * (100 if ch == "百" else 10)
                digit = 0
        value = str(total + digit)
    else:
        value = "".join(str(ZH_DIGITS[c]) for c in integer)
    if fraction:
        value += "." + "".join(str(ZH_DIGITS[c]) for c in fraction)
    negative = "负" in (match["prefix"] or match["sign"] or "")
    return ("-" if negative else "") + value + ("%" if match["pct"] else "个百分点")


def quantities(text, with_units=False):
    text = EN_WORD_PERCENT.sub(scaled_english, text)
    text = ZH_WORD_PERCENT.sub(scaled_chinese, text)
    values = []
    for match in NUMBER.finditer(text):
        scale = (match["scale"] or "").lower()
        if "point" in scale or "百分点" in scale:
            unit = " pp"
        elif scale == "‰":
            unit = "‰"
        else:
            unit = "%" if scale or match["prefix"] else ""
        if with_units and not unit:
            scientific = UNIT.match(text, match.end("value") - 1)
            if scientific:
                unit = " " + canonical(scientific["unit"]).replace("μ", "µ")
        values.append(canonical(match["value"]).replace(",", "") + unit)
    return values


def markers(text):
    nfkc = unicodedata.normalize("NFKC", text)
    math_text = [re.sub(r"\s+", "", m.group()) for m in FORMULA.finditer(text)]
    for line in FORMULA.sub("", text).splitlines():
        if EQUATION_LINE.fullmatch(line) and len(line.split()) <= 12 and not re.search(r"[a-zA-Z]{5,}", line):
            math_text.append(re.sub(r"\s+", "", line))
    result = {"numbers": quantities(nfkc),
              "citations": [canonical(m.group()).replace("–", "-").replace("—", "-")
                            for m in CITATION.finditer(nfkc)],
              "formulas": math_text,
              "comparisons": [canonical(m.group()).replace("<=", "≤").replace(">=", "≥") for m in BOUND.finditer(nfkc)],
              "units": [canonical(m["unit"]).replace("μ", "µ") for m in UNIT.finditer(nfkc)],
              "figure_table_equation_labels": []}
    for match in FIGURE.finditer(nfkc):
        kind = (match["en"] or match["zh"]).lower()
        label = "Fig" if kind.startswith(("f", "图")) else "Table" if kind.startswith(("t", "表")) else "Eq"
        result["figure_table_equation_labels"].append(label + " " + match["label"])
    return result


def literal_term(term):
    start = r"(?<![a-zA-Z0-9_])" if term[0].isascii() and term[0].isalnum() else ""
    end = r"(?![a-zA-Z0-9_])" if term[-1].isascii() and term[-1].isalnum() else ""
    body = r"\s+".join(re.escape(piece) for piece in term.split())
    return start + body + end


def source_term(term, explicit):
    # Expand a singular final English word forward; never infer a singular from a plural.
    match = re.search(r"(?<![A-Za-z])([A-Za-z]{3,})$", term)
    alternatives = [literal_term(term)]
    if match and not match[1].isupper():
        word = match[1].lower()
        if re.search(r"[^aeiou]y$", word):
            plural = word[:-1] + "ies"
        elif word.endswith(("ss", "sh", "ch", "x", "z")):
            plural = word + "es"
        elif word.endswith("s"):
            plural = None
        else:
            plural = word + "s"
        if plural:
            variant = term[:match.start(1)] + plural
            if variant.casefold() not in explicit:
                alternatives.append(literal_term(variant))
    return re.compile("|".join(alternatives), 0 if term.isupper() else re.I)


def glossary(path):
    if path is None:
        return []
    terms = json.loads(decode(path), object_pairs_hook=unique_object)
    if not isinstance(terms, dict):
        raise ValueError("glossary must map source terms to required target text")
    result = []
    explicit = {source.casefold() for source in terms}
    for source, target in terms.items():
        require_text(source, "glossary source")
        require_text(target, "glossary target")
        result.append((source, source_term(source, explicit), target, re.compile(literal_term(target))))
    return result


# The patterns below identify lexical evidence. A matching cue does not prove
# that both propositions are logically equivalent. Match longer idioms first.
EN_CUES = [
    ("additive", r"not\s+(?:only|just|merely)"),
    ("upper_bound", r"(?:no|not)\s+more\s+than|at\s+most"),
    ("lower_bound", r"(?:no|not)\s+(?:less|fewer)\s+than|at\s+least"),
    ("restriction", r"only(?!\s+(?:if|when)\b)|solely|exclusively|restricted\s+to|limited\s+to"),
    ("exception", r"unless|except(?:\s+for)?|other\s+than"),
    ("negative", r"no\s+longer|neither|never|without|no|not|cannot|can['’]t|(?:did|does|do|was|were|is|are|could|would|has|have|had)n['’]t|fail(?:ed|s)?\s+to|absence\s+of|lack(?:ed|s|ing)?|unchanged|unaffected|absent|insignificant|non[- ]?(?:significant|negligible)"),
]
ZH_CUES = [
    ("additive", r"不(?:仅仅?|但|只|光|单(?:单)?|止)|并非仅|既(?=.{1,40}(?:又|也))"),
    ("upper_bound", r"不(?:超过|多于|高于|大于)|至多|最多|最高为"),
    ("lower_bound", r"不(?:低于|少于|小于)|至少|最少|最低为"),
    ("restriction", r"只有|仅(?:限于?|仅|当|在|有|为|靠|凭|由)?|(?<![一二三四五六七八九十两几数\d])只(?!身|数)|限于|局限(?:于)?|唯(?:一|有)|才"),
    ("exception", r"除非|除了|除(?=.{1,50}(?:以外|之外|以?外))|以外|之外"),
    ("negative", r"没有|并非|从未|从不|未能|未(?!来)|无法|无(?!线|机)|难以|不可行|不(?!确定[度性]|同|断|少|仅|只|光|单|止)|勿|缺(?:乏|失)|否认|保持不变"),
]


def cue_pattern(rules, english):
    pieces = [f"(?P<{name}>{pattern})" for name, pattern in rules]
    body = "(?:" + "|".join(pieces) + ")"
    return re.compile(r"\b" + body + r"\b" if english else body, re.I)


EN_CUE = cue_pattern(EN_CUES, True)
ZH_CUE = cue_pattern(ZH_CUES, False)
SHARED_TOKEN = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)*(?![A-Za-z0-9_])")
NON_SUBJECT = set("and or the in of at to by for as vs et al figure fig table eq p n m s h ms mm cm nm kg mg ml hz khz mhz ppm db v mv k w kw pa kpa ev mol mmol min l g a.u.".split())


def anchors_for(source, target, terms):
    groups = [(name, p, q) for name, p, _, q in terms if p.search(source)]
    for name in dict.fromkeys(SHARED_TOKEN.findall(source)):
        if name.casefold() in NON_SUBJECT or (len(name) == 1 and not name.isupper()):
            continue
        p = re.compile(literal_term(name))
        if p.search(target) and all(name != explicit for explicit, _, _ in groups):
            groups.append((name, p, p))
    return groups


def clause_info(text, groups, english):
    hits = []
    for name, p, q in groups:
        hits.extend((m.start(), m.end(), name) for m in (p if english else q).finditer(text))
    # Prefer the longest phrase when a locked term contains a shared symbol.
    used = set()
    names = []
    for a, b, name in sorted(hits, key=lambda h: (h[0], h[0] - h[1])):
        if a in used:
            continue
        used.update(range(a, b))
        names.append(name)
    masked = "".join(" " if i in used else ch for i, ch in enumerate(text))
    for pattern in (FORMULA, CITATION, FIGURE):
        masked = pattern.sub(" ", masked)
    return {"text": text, "anchors": sorted(set(names)),
            "quantities": quantities(unicodedata.normalize("NFKC", masked), with_units=True),
            "cues": [{"kind": m.lastgroup, "text": m.group()} for m in
                     (EN_CUE if english else ZH_CUE).finditer(text)]}


CLAUSE_BREAK = re.compile(r"[。；;！!?？\n]+|(?<!\d)[,，]|[,，](?!\d)|(?<!\bFig)(?<!\bEq)(?<!\bvs)(?<!\bet al)\.(?=\s+[A-Z]|$)|\b(?:whereas|while|but)\b|然而|但是|反之", re.I)
CONJUNCTION = re.compile(r"\band\b|而|并且|且|和|及|与", re.I)


def clauses(text, groups, english):
    chunks = []
    for part in CLAUSE_BREAK.split(text):
        start = 0
        for cut in CONJUNCTION.finditer(part):
            left = part[start:cut.start()].strip()
            right = part[cut.end():].strip()
            a = clause_info(left, groups, english)
            b = clause_info(right, groups, english)
            if (a["anchors"] and b["anchors"] and
                    set(a["anchors"]) != set(b["anchors"]) and
                    (a["quantities"] or a["cues"]) and (b["quantities"] or b["cues"])):
                chunks.append(a)
                start = cut.end()
        tail = part[start:].strip()
        if tail:
            chunks.append(clause_info(tail, groups, english))
    return chunks


def cue_forms(clause):
    return {c["kind"] for c in clause["cues"]}


EN_CONDITION = cue_pattern([
    ("both", r"if\s+and\s+only\s+if|(?:necessary\s+and\s+sufficient|sufficient\s+and\s+necessary)(?:\s+condition)?"),
    ("necessary", r"only\s+(?:if|when)|necessary\s+(?:condition|for)|required\s+for|prerequisite\s+for"),
    ("sufficient", r"if|sufficient\s+(?:condition|for)|suffices\s+for"),
], True)
ZH_CONDITION = cue_pattern([
    ("both", r"当且仅当|充(?:分)?(?:且|又|和|与)必要(?:条件)?|充要(?:条件)?|必要(?:且|又|和|与)充分(?:条件)?"),
    ("necessary", r"只有|仅(?:当|在)|唯(?:有|独)|必要条件|前提条件|必需条件"),
    ("sufficient", r"只要|如果|假(?:如|若)|若(?!干)|充分条件|足以"),
], False)
SENTENCE_END = re.compile(r"[。；;！!?？\n]+|(?<!\bFig)(?<!\bEq)(?<!\bvs)\.(?=\s+[A-Z]|$)")
PERSISTENCE_NEG = re.compile(r"\b(?:not|never|no longer|didn['’]t|couldn['’]t|failed to)\s+(?:persist|last|continue|endure|remain)(?:ed|s)?\b", re.I)
CESSATION = re.compile(r"消失|消退|消散|停止|终止|结束|短暂|一过性")


def conditional_roles(sentence, cue, english):
    """Return text denoting the condition and text denoting its consequence."""
    before = sentence[:cue.start()].strip(" ,，")
    after = sentence[cue.end():].strip(" ,，")
    if english and re.search(r"condition|necessary|sufficient|prerequisite|required|suffices", cue.group(), re.I):
        return before, re.sub(r"^(?:for|of)\s+", "", after, flags=re.I)
    if not english and "条件" in cue.group():
        noun_form = re.search(r"(.+?)(?:是|为|构成)(.+?)的?$", before)
        return (noun_form[1], noun_form[2]) if noun_form else ("", "")
    if not english:
        # In 只有 A，B 才成立 the comma or correlative divides condition/result.
        parts = re.split(r"[,，]|(?:那么|则|才|便|就)(?!是)", after, maxsplit=1)
        if len(parts) == 2:
            return parts[0], before + " " + parts[1]
    if before:
        return after, before
    parts = re.split(r"[,，]|\bthen\b", after, maxsplit=1, flags=re.I)
    return (parts[0], parts[1]) if len(parts) == 2 else ("", "")


def condition_review(source, target, groups):
    def observations(text, pattern, english):
        result = []
        for sentence in (s.strip() for s in SENTENCE_END.split(text) if s.strip()):
            for cue in pattern.finditer(sentence):
                # "as if", "even if", and embedded yes/no questions have
                # different semantics from a sufficient-condition statement.
                if english and cue.group().lower() == "if" and re.search(
                    r"\b(?:as|even|whether|ask(?:ed)?|check(?:ed)?|test(?:ed)?|determine(?:d)?|unclear)\s+$",
                    sentence[:cue.start()], re.I
                ):
                    continue
                condition, effect = conditional_roles(sentence, cue, english)
                def names(fragment):
                    return {name for name, p, q in groups if (p if english else q).search(fragment)}
                first, second = names(condition), names(effect)
                if cue.lastgroup == "necessary":
                    first, second = second, first
                result.append({"kind": cue.lastgroup, "cue": cue.group(), "sentence": sentence,
                               "from": sorted(first - second), "to": sorted(second - first)})
        return result

    left = observations(source, EN_CONDITION, True)
    if not left:
        return []
    right = observations(target, ZH_CONDITION, False)
    if len(left) != 1 or len(right) != 1:
        # Repeated connectives, ellipsis and bare temporal 才 need a human
        # reading. Retain the observed forms without inferring their relation.
        missing = (len(left) == 1 and left[0]["kind"] in ("necessary", "both") and not right
                   and not re.search(r"才|仅|只|必须|须|需要|前提|方可|方能|条件|时|依赖", target))
        return [{"check": "condition_direction", "level": "review" if missing else "advisory",
                 "outcome": "no_target_condition" if missing else "direction_ambiguous",
                 "source_conditions": left, "target_conditions": right}]
    a, b = left[0], right[0]
    def overlaps(key, other):
        return bool(set(a[key]) & set(b[other]))
    aligned = overlaps("from", "from") and overlaps("to", "to")
    reversed_roles = overlaps("from", "to") and overlaps("to", "from")
    same_kind = a["kind"] == b["kind"]
    if "both" in (a["kind"], b["kind"]):
        mismatch = not same_kind
    elif aligned or reversed_roles:
        mismatch = reversed_roles and not aligned
    else:
        mismatch = not same_kind
    level = "review" if mismatch else "matched"
    if mismatch and ("negative" in {m.lastgroup for m in EN_CUE.finditer(a["sentence"])} or
                     "negative" in {m.lastgroup for m in ZH_CUE.finditer(b["sentence"])}):
        level = "advisory"  # A contrapositive can reverse both roles and polarities.
    return [{"check": "condition_direction", "level": level,
             "outcome": "direction_review" if mismatch else "matched",
             "source_conditions": left, "target_conditions": right}]


def local_review(source, target, terms):
    groups = anchors_for(source, target, terms)
    left = clauses(source, groups, True)
    right = clauses(target, groups, False)
    target_forms_all = {cue for c in right for cue in cue_forms(c)}
    evidence = condition_review(source, target, groups)
    warnings = [e for e in evidence if e["level"] == "review"]
    matched = set()
    used_targets = set()
    for i, a in enumerate(left):
        scopes = cue_forms(a)
        # Prefer a known entity over a coincidentally equal number. Do not use
        # the expected cue itself as the criterion for pairing evidence.
        ranks = [(len(set(a["anchors"]) & set(b["anchors"])),
                  len(set(a["quantities"]) & set(b["quantities"]))) for b in right]
        top = max(ranks, default=(0, 0))
        choices = [j for j, score in enumerate(ranks) if score == top and any(top)]
        if not choices and len(left) == len(right):
            choices = [i]
        j = choices[0] if len(choices) == 1 else None
        b = right[j] if j is not None else None
        def record(check, outcome, **details):
            item = {"check": check, "outcome": outcome, "source_clause": a["text"],
                    "target_clause": b["text"] if b else None, **details}
            item["level"] = ("matched" if outcome == "matched" else "advisory" if outcome.endswith("_ambiguous")
                             else "review")
            if b is None:
                item["target_candidates"] = [right[k]["text"] for k in choices] or [x["text"] for x in right]
            evidence.append(item)
            if item["level"] == "review":
                warnings.append(item)

        target_cues = list(b["cues"]) if b else []
        target_forms = cue_forms(b) if b else set()
        equivalent_anywhere = False
        if "negative" in scopes and PERSISTENCE_NEG.search(a["text"]):
            equivalent_anywhere = bool(CESSATION.search(target))
            cessation = CESSATION.search(b["text"]) if b else None
            if cessation:
                negated = re.search(r"(?:未(?:能|曾)?|没有|从未|不曾|不会|并非|不)(?:完全|明显)?\s*$",
                                    b["text"][:cessation.start()])
                target_cues.append({"kind": "persistence" if negated else "negative", "text": cessation.group(),
                                    "basis": "negated cessation" if negated else "cessation wording"})
                if negated:
                    target_forms.discard("negative")
                else:
                    target_forms.add("negative")
        if scopes or (b and "negative" in target_forms and (any(top) or len(left) == len(right) == 1)):
            missing = sorted(scopes - target_forms)
            added_negative = "negative" in target_forms and "negative" not in scopes
            if (missing or added_negative) and b and (any(top) or len(left) == len(right) == 1):
                outcome = "check_wording"
            elif set(missing) - target_forms_all - ({"negative"} if equivalent_anywhere else set()):
                outcome = "no_target_cue"
            else:
                outcome = "clause_ambiguous" if not b or missing or added_negative else "matched"
            record("scope_cue", outcome,
                   source_cues=a["cues"], target_cues=target_cues, missing=missing,
                   added=["negative"] if added_negative else [])
        if not a["anchors"] or not a["quantities"]:
            continue
        shared = set(a["anchors"]) & set(b["anchors"]) if b else set()
        same_values = b is not None and Counter(a["quantities"]) == Counter(b["quantities"])
        # Several co-mentioned entities and values cannot be independently
        # attributed by a lexical match, including "respectively" constructions.
        ambiguous = (len(a["anchors"]) > 1 and len(a["quantities"]) > 1 or
                     b and len(b["anchors"]) > 1 and len(b["quantities"]) > 1)
        if not shared or ambiguous:
            outcome = "attribution_ambiguous"
        elif not same_values:
            outcome = "value_mismatch"
        elif a["quantities"] != b["quantities"]:
            outcome = "value_order_review"
        else:
            outcome = "matched"
            if j not in used_targets:
                matched.add(i)
                used_targets.add(j)
        record("entity_quantity", outcome, source_anchors=a["anchors"], target_anchors=b["anchors"] if b else [],
               source_values=a["quantities"], target_values=b["quantities"] if b else [])
    # Suppress order-only alerts only when every quantitative clause has a
    # distinct, verified counterpart and the literal order changed between them.
    reordered = (len(matched) >= 2 and matched == {i for i,c in enumerate(left) if c["quantities"]}
                 and used_targets == {j for j,c in enumerate(right) if c["quantities"]})
    return warnings, evidence, reordered


def inspect_pair(source, target, terms, evidence=None):
    warnings = []
    local, details, reordered = local_review(source, target, terms)
    if evidence is not None:
        evidence.extend(details)
    before, after = markers(source), markers(target)
    for kind, tokens in before.items():
        left, right = Counter(tokens), Counter(after[kind])
        if left != right:
            warnings.append({"check": kind, "missing": list((left - right).elements()),
                             "added": list((right - left).elements())})
        elif (len(set(tokens)) > 1 and tokens != after[kind]
              and not (reordered and kind in ("numbers", "units"))):
            warnings.append({"check": kind + "_order", "source": tokens, "target": after[kind]})
    for name, pattern, locked, target_pattern in terms:
        occurrences = len(pattern.findall(source))
        found = len(target_pattern.findall(target))
        if found < occurrences:
            warnings.append({"check": "glossary", "source_term": name, "expected": locked,
                             "source_count": occurrences, "target_count": found})
    if source.strip() == target.strip() and re.search(r"[A-Za-z]{3,}\s+[A-Za-z]{3,}|[\u3400-\u9fff]{4}", source):
        warnings.append({"check": "source_copy", "detail": "verify that leaving this text unchanged is intentional"})
    return warnings + local


def quoted(text):
    return "\n".join("> " + line for line in text.split("\n"))


def compare_drafts(previous, target, source, terms):
    if previous is None:
        return {"state": "no_previous_segment", "previous_target": None, "current_target": target,
                "edits": [], "previous_warnings": None}
    old = previous["target"]
    edits = []
    if old != target:
        for tag, i, j, a, b in SequenceMatcher(None, old, target).get_opcodes():
            if tag != "equal":
                edits.append({"operation": tag, "old_span": [i, j], "new_span": [a, b],
                              "old_text": old[i:j], "new_text": target[a:b]})
    return {"state": "changed" if edits else "unchanged", "previous_target": old,
            "current_target": target, "edits": edits, "previous_warnings": inspect_pair(source, old, terms)}


def render(args):
    inputs = [p for p in (args.ledger, args.draft, args.glossary, args.previous) if p]
    outputs = [args.out_dir / name for name in ("bilingual.md", "alignment.json", "qa.json")]
    if {p.resolve() for p in inputs} & {p.resolve() for p in outputs}:
        raise ValueError("a rendered output would overwrite an input")
    ledger = json.loads(decode(args.ledger), object_pairs_hook=unique_object)
    if not isinstance(ledger, dict):
        raise ValueError("ledger must be the output of prepare")
    input_id = require_text(ledger.get("input_id"), "input_id")
    segments = check_rows(ledger.get("segments"))
    draft, duplicates = draft_rows(args.draft)
    terms = glossary(args.glossary)
    ids = [row["id"] for row in segments]
    known = set(ids)
    previous = None
    if args.previous:
        previous, repeated = draft_rows(args.previous)
        if repeated or previous.keys() - known:
            raise ValueError(f"ambiguous previous draft IDs: duplicates={repeated}; extras={sorted(previous.keys() - known)}")
    present = [key for key in draft if key in known]
    expected_order = [key for key in ids if key in draft]
    structure = {"missing_ids": [key for key in ids if key not in draft],
                 "extra_ids": [key for key in draft if key not in known], "duplicate_ids": duplicates,
                 "out_of_order": [] if present == expected_order else
                 [{"expected": a, "observed": b} for a, b in zip(expected_order, present) if a != b]}
    report = {"input_id": input_id, **structure, "untranslated_ids": [], "unreviewed_ids": [],
              "checks": [], "unresolved": [], "uncertainties": [],
              "scope": "Literal markers, local cue forms and clause-level entity/quantity comparisons support manual review. Advisory evidence identifies uncertain attribution. Review flags and explanations are author assertions. A changed target records an actual text edit, not proof of a correction."}
    aligned = []
    if previous is not None:
        report["revision_summary"] = {"previous_file": args.previous.name, "changed_ids": [],
                                      "unchanged_ids": [], "no_previous_segment_ids": []}
    human = ["# Bilingual alignment", "", f"Source inventory: {input_id}", ""]
    partial = any(structure.values())
    for row in segments:
        key, source = row["id"], row["source"]
        value = draft.get(key, {})
        if key in duplicates:
            value = {}
        target = value.get("target", "")
        note = value.get("note", "").strip()
        uncertainty = value.get("uncertainty", "").strip()
        resolutions = value.get("resolutions", {})
        reviewed = value.get("reviewed", False)
        available = bool(target.strip()) and not PENDING.fullmatch(target)
        if not available:
            report["untranslated_ids"].append(key)
        if not reviewed:
            report["unreviewed_ids"].append(key)
        evidence = []
        warnings = inspect_pair(source, target, terms, evidence) if available else []
        unresolved = set()
        for item in warnings:
            signature = json_bytes([key, source, target, item])
            item["fingerprint"] = "sha256:" + hashlib.sha256(signature).hexdigest()
            explanation = resolutions.get(item["fingerprint"])
            if previous is None and item["check"] not in ("entity_quantity", "scope_cue", "condition_direction"):
                explanation = explanation or resolutions.get(item["check"])
            if explanation:
                item["review_explanation"] = explanation
            else:
                unresolved.add(item["check"])
        unresolved = sorted(unresolved)
        if unresolved:
            report["unresolved"].append({"id": key, "loc": row["loc"], "checks": unresolved})
        cues = list(dict.fromkeys(m.group() for m in CUE.finditer(source)))
        before, after = markers(source), markers(target)
        literal_evidence = {k: {"source": v, "target": after[k]} for k, v in before.items() if v or after[k]}
        checked = {"id": key, "loc": row["loc"], "warnings": warnings, "source_cues": cues,
                   "resolutions": resolutions, "unresolved": unresolved, "available": available,
                   "literal_evidence": literal_evidence, "local_evidence": evidence}
        report["checks"].append(checked)
        if uncertainty:
            report["uncertainties"].append({"id": key, "loc": row["loc"], "text": uncertainty})
        partial |= not available or not reviewed or bool(uncertainty) or bool(unresolved)
        status = "untranslated" if not available else ("reviewed" if reviewed else "draft")
        aligned.append({**row, "target": target, "note": note, "uncertainty": uncertainty,
                        "reviewed": reviewed, "resolutions": resolutions, "status": status})
        human.extend([f"## {key} · {row['loc']}", "", "**原文 / Source**", "", quoted(source), "",
                      "**译文 / Translation**", "", quoted(target or "[待译 / untranslated]"), ""])
        if previous is not None:
            revision = compare_drafts(previous.get(key), target, source, terms)
            aligned[-1]["revision"] = revision
            report["revision_summary"][revision["state"] + "_ids"].append(key)
            checked["revision_state"] = revision["state"]
            human.extend(["**旧译 / Previous translation**", "",
                          quoted(revision["previous_target"] if key in previous else "[无此段旧译]"), ""])
            human.extend([f"文本变动 · {revision['state']}", ""])
            for edit in revision["edits"]:
                human.extend([f"- {edit['operation']} · {json.dumps(edit['old_text'], ensure_ascii=False)} → "
                              f"{json.dumps(edit['new_text'], ensure_ascii=False)}"])
            if revision["edits"]:
                human.append("")
        if unresolved:
            human.extend(["**待核 / Current checks**", "", ", ".join(unresolved), ""])
        if note:
            human.extend(["**复核说明 / Note**", "", quoted(note), ""])
        if uncertainty:
            human.extend(["**待确认 / Uncertainty**", "", quoted(uncertainty), ""])
    status = "partial" if partial else "success"
    human.insert(4, f"Status: {status}\n")
    report["status"] = status
    data = json_bytes({"input_id": input_id, "status": status, "segments": aligned})
    markdown = ("\n".join(human) + "\n").encode("utf-8")
    # Publish QA last. Its hashes allow the reader to detect a partial or concurrent rerender.
    report["artifact_sha256"] = {outputs[0].name: hashlib.sha256(markdown).hexdigest(),
                                 outputs[1].name: hashlib.sha256(data).hexdigest()}
    for filename, content in zip(outputs, [markdown, data, json_bytes(report)]):
        atomic_write(filename, content)
    print(f"rendered {len(aligned)} segments; status={status}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    pre = sub.add_parser("prepare", help="make a ledger from UTF-8 text, Markdown, JSON or JSONL")
    pre.add_argument("source", type=Path)
    pre.add_argument("--out", required=True, type=Path)
    build = sub.add_parser("render", help="render a cumulative JSON draft and check against its source ledger")
    build.add_argument("ledger", type=Path)
    build.add_argument("draft", type=Path)
    build.add_argument("--out-dir", required=True, type=Path)
    build.add_argument("--glossary", type=Path)
    build.add_argument("--previous", type=Path, help="compare current target text against an earlier draft with the same ID format")
    args = parser.parse_args()
    try:
        (prepare if args.command == "prepare" else render)(args)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"align: {exc}\n")


if __name__ == "__main__":
    main()
