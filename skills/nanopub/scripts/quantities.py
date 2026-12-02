"""Normalize explicitly curated scalars. Preserve authorial notation in the bound quote."""
from decimal import Decimal, InvalidOperation, localcontext
import re


def spaced(text):
    return " ".join(text.split())


SCALAR = r"[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+−-]?\d+)?"
ROW_VALUE = re.compile(r"(?:\s*[:：|=]\s*|\s+(?:(?:was|is|of)\s+)?|\s*\(\s*)"
                       r"(<=|>=|≤|≥|<|>|≈|~)?\s*(" + SCALAR + r")(.*)", re.I)


def compare_value(number, printed, group, index):
    source_value = Decimal(printed.replace("−", "-"))
    if source_value == number:
        return None
    if source_value.as_tuple().exponent < number.as_tuple().exponent:
        with localcontext() as context:
            context.prec = max(len(number.as_tuple().digits), len(source_value.as_tuple().digits)) + 2
            if abs(source_value - number) <= Decimal(5).scaleb(number.as_tuple().exponent - 1):
                return "Check rounding and the precision of the published result."
    raise ValueError(f"quantity value {number} differs from {printed} for {group!r} in evidence {index}")


def finding_review(item, claim, number):
    """Use an already curated finding when it is independently repeated in object and statement."""
    findings = [(i, claim["evidence"][i-1].get("anchors", {}).get("finding"))
                for i in item["evidence"]]
    findings = [(i, text) for i, text in findings if isinstance(text, str)]
    if len(findings) != 1:
        return None
    index, text = findings[0]
    match = re.fullmatch(r"(" + SCALAR + r")\s*([A-Za-zµμ°%‰][\wµμ°%‰./^*-]*)", spaced(text))
    if not match:
        if len(claim["quantities"]) == 1 and item["unit"] in text and len(re.findall(SCALAR, text)) > 1:
            return "Multiple numbers in the finding. Bind the intended group and value in the original."
        return None
    printed, unit = match.groups()
    # Give conditions, uncertainties and other quantities their own row-level binding.
    if len(claim["quantities"]) != 1 or item["operator"] != "=":
        return None
    for field in ("object", "statement"):
        prose = claim.get(field)
        scalar = Decimal(printed.replace("−", "-"))
        term = re.search(r"(" + SCALAR + r")\s*" + re.escape(unit) + r"(?![\w/])", prose or "")
        if (not term or len(re.findall(SCALAR, prose)) != 1
                or Decimal(term[1].replace("−", "-")) != scalar):
            if scalar != number and item["unit"] == unit:
                return "Finding and quantity differ; check their roles and group against the original."
            return None
    if item["unit"] != unit:
        return "Check the scale or unit conversion against the finding and the quantitative statement."
    return compare_value(number, printed, item["applies_to"], index)


def binding_review(item, claim, number):
    binding = item.get("binding")
    if "binding" not in item:
        return finding_review(item, claim, number)
    if not isinstance(binding, dict) or not all(isinstance(binding.get(k), str) and binding[k].strip()
                                               for k in ("label", "text")):
        raise ValueError("quantity.binding requires label and text copied from its evidence")
    index = binding.get("evidence")
    if type(index) is not int or index not in item["evidence"]:
        raise ValueError("quantity.binding.evidence must select one of this quantity's evidence indices")
    mode = binding.get("mode", "as_printed")
    if mode not in {"as_printed", "converted"}:
        raise ValueError("quantity.binding.mode must be as_printed or converted")
    quote = claim["evidence"][index - 1]["quote"]
    phrase, label = spaced(binding["text"]), spaced(binding["label"])
    expr = r"\s+".join(re.escape(w) for w in phrase.split())
    if phrase[0].isascii() and phrase[0].isalnum():
        expr = r"(?<![A-Za-z0-9_])" + expr
    if phrase[-1].isascii() and phrase[-1].isalnum():
        expr += r"(?![A-Za-z0-9_])"
    pattern = re.compile(expr)
    found = pattern.search(quote)
    if found is None or pattern.search(quote, found.start() + 1) is not None:
        raise ValueError(f"quantity.binding.text must match once in evidence {index}")
    if label not in phrase:
        raise ValueError(f"quantity.binding.label {label!r} is missing from its bound phrase")
    group = spaced(item["applies_to"]).casefold()
    if group != label.casefold():
        other_groups = {spaced(q["applies_to"]).casefold() for q in claim["quantities"]
                        if isinstance(q, dict) and isinstance(q.get("applies_to"), str)}
        if label.casefold() in other_groups:
            raise ValueError(f"quantity group {item['applies_to']!r} points to another declared group {label!r}")
        return "Resolve the group label or alias against the original."
    if mode == "converted":
        return "Verify the conversion, original scale, unit and rounding."
    if not phrase.startswith(label):
        return "Inspect the label-to-value relation; the fragment is not a simple labelled value."
    match = ROW_VALUE.fullmatch(phrase[len(label):])
    if not match:
        return "Inspect the label-to-value relation; the fragment is not a simple labelled value."
    op, printed, suffix = match.groups()
    unit = suffix.strip().removesuffix(")").strip() if phrase[len(label):].lstrip().startswith("(") else suffix.strip()
    # Only compare simple labelled scalars. Do not assign a column, CI, error, exponent or unit by guess.
    if re.search(r"[|\t±\x00-\x1f]|\s\d|^\d|^[.,]\d|[×²³]\s*10", unit):
        return "Multiple cells, uncertainty or compound number in the fragment. Check the original row and headers."
    nearby = quote[found.end():].split("\n", 1)[0]
    if re.match(r"(?:[.,]\d|\s*(?:[|\t±\x00-\x1f%‰]|[–—−/-]\s*\d|[×x]\s*10|\d))", nearby):
        return "The fragment ends inside a number or multi-value row. Check the full row and headers."
    if not unit and re.match(r"\s*[A-Za-zµμ°/]", nearby):
        return "The numeric fragment omits following text. Check the original unit or header."
    if unit != item["unit"].strip() and not (not unit and item["unit"] == "1"):
        return "Printed unit or scale differs or is unavailable. Check the header or document the conversion."
    if op is not None:
        operator = {"≤": "<=", "≥": ">=", "~": "≈"}.get(op, op)
        if operator != item["operator"]:
            raise ValueError(f"quantity operator {item['operator']} conflicts with printed {op} for {label!r}")
    elif item["operator"] != "=":
        return "Confirm the comparison operator in the result or header."
    return compare_value(number, printed, label, index)


def quantities(claim, review_flags=None):
    specs = claim.get("quantities", [])
    if not isinstance(specs, list):
        raise ValueError("quantities must be an array")
    for item in specs:
        if not isinstance(item, dict) or any(not isinstance(item.get(k), str) or not item[k].strip()
                                             for k in ("role", "applies_to", "unit")):
            raise ValueError("quantity requires role, applies_to, and unit (use '1' for dimensionless)")
        if "metric" in item and not (isinstance(item["metric"], str) and item["metric"].strip()):
            raise ValueError("quantity.metric must name the measured property or score")
        try:
            number = Decimal(str(item.get("value")))
        except InvalidOperation:
            raise ValueError("quantity.value must be a numeric scalar") from None
        if not number.is_finite() or abs(number.adjusted()) > 1000 or abs(number.as_tuple().exponent) > 2000:
            raise ValueError("unrepresentable decimal quantity")
        if item.get("operator") not in {"=", "≈", "<", ">", "<=", ">="}:
            raise ValueError("quantity.operator requires a supported comparison")
        refs = item.get("evidence")
        if not isinstance(refs, list) or not refs or not all(type(i) is int and 1 <= i <= len(claim["evidence"]) for i in refs):
            raise ValueError("quantity.evidence needs one-based indices into this claim's evidence")
        warning = binding_review(item, claim, number)
        if warning and review_flags is not None:
            review_flags.append(f"Quantity {item['role']} ({item['applies_to']}): {warning}")
        yield item, format(number, "f")


def quantity_review_flags(claim):
    flags = []
    list(quantities(claim, flags))
    return flags
