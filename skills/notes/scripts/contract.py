"""Check a reading-note draft against its case and optionally checkpoint its JSON."""

import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import sys
import tempfile


def refuse_constant(value):
    raise ValueError("non-JSON constant: " + value)


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member: " + key)
        result[key] = value
    return result


def read_json(path):
    raw = path.read_text(encoding="utf-8-sig")
    return raw, json.loads(raw, object_pairs_hook=unique_keys, parse_float=Decimal,
                           parse_constant=refuse_constant)


def equivalent(left, right):
    # JSON Schema equates 1 with 1.0 but distinguishes true from 1 at every depth.
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(equivalent(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(equivalent(a, b) for a, b in zip(left, right))
    return isinstance(left, bool) == isinstance(right, bool) and left == right


def member(path, key):
    return path + "/" + str(key).replace("~", "~0").replace("/", "~1")


TYPES = {
    "null": lambda x: x is None,
    "boolean": lambda x: isinstance(x, bool),
    "object": lambda x: isinstance(x, dict),
    "array": lambda x: isinstance(x, list),
    "string": lambda x: isinstance(x, str),
    "number": lambda x: type(x) in (int, Decimal),
    "integer": lambda x: type(x) is int or isinstance(x, Decimal) and x == x.to_integral_value(),
}
ANNOTATIONS = {"$schema", "$id", "$comment", "description", "title", "examples", "default"}
RULES = {"type", "properties", "required", "items", "enum", "const", "additionalProperties"}
OTHER_SCHEMA_KEYS = set((
    "$defs definitions $ref $dynamicRef $anchor $dynamicAnchor $vocabulary $recursiveRef $recursiveAnchor "
    "allOf anyOf oneOf not if then else patternProperties propertyNames dependencies dependentRequired "
    "dependentSchemas unevaluatedProperties minProperties maxProperties minItems maxItems uniqueItems "
    "prefixItems additionalItems contains minContains maxContains unevaluatedItems minLength maxLength "
    "pattern format contentEncoding contentMediaType contentSchema minimum maximum exclusiveMinimum "
    "exclusiveMaximum multipleOf readOnly writeOnly deprecated"
).split())


def schema_check(schema, value, path, errors, review):
    if schema is False:
        errors.append(path + " forbidden by schema")
        return
    if schema is True:
        return
    if not isinstance(schema, dict):
        review.append(path + " unrecognized schema")
        return
    extra = schema.keys() - ANNOTATIONS - RULES
    if extra:
        review.append(path + " review schema keywords: " + ", ".join(sorted(extra)))
    if "$ref" in schema or "$dynamicRef" in schema:
        return
    if "type" in schema:
        kinds = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if kinds and all(isinstance(k, str) and k in TYPES for k in kinds):
            if not any(TYPES[k](value) for k in kinds):
                errors.append(path + " expected " + "|".join(kinds))
                return
        else:
            review.append(path + " unrecognized schema type")
    if "const" in schema and not equivalent(value, schema["const"]):
        errors.append(path + " differs from const")
    if "enum" in schema:
        choices = schema["enum"]
        if not isinstance(choices, list):
            review.append(path + " unrecognized enum")
        elif not any(equivalent(value, choice) for choice in choices):
            errors.append(path + " outside enum")
    if isinstance(value, dict):
        if "required" in schema:
            required = schema["required"]
            if isinstance(required, list) and all(isinstance(k, str) for k in required):
                errors.extend(member(path, k) + " missing" for k in required if k not in value)
            else:
                review.append(path + " unrecognized required declaration")
        props = schema.get("properties", {})
        if not isinstance(props, dict):
            review.append(path + " unrecognized properties")
            return
        for key in value:
            if key in props:
                schema_check(props[key], value[key], member(path, key), errors, review)
            elif "additionalProperties" in schema and "patternProperties" not in schema:
                schema_check(schema["additionalProperties"], value[key], member(path, key), errors, review)
    if isinstance(value, list) and "items" in schema:
        if "prefixItems" in schema or isinstance(schema["items"], list):
            review.append(path + " review positional array schema")
        else:
            for i, item in enumerate(value):
                schema_check(schema["items"], item, member(path, i), errors, review)


def field_list(fields, result, errors, review, explicit=False):
    for f in fields:
        if isinstance(f, str) and (explicit or re.fullmatch(r"[^\W\d][\w.-]*", f)):
            key = f
        elif isinstance(f, dict) and any(isinstance(f.get(k), str) for k in ("name", "field", "key")):
            key = next(f[k] for k in ("name", "field", "key") if isinstance(f.get(k), str))
            if f.get("required") is False or f.get("optional") is True:
                continue
            review.append("review field descriptor for " + key)
        else:
            review.append("review descriptive or unnamed field entry in contract")
            continue
        if key not in result:
            errors.append(member("$", key) + " missing")


def template_check(template, value, path, errors, review):
    # Only follow container prototypes in an explicitly labelled template.
    if isinstance(template, dict):
        if not isinstance(value, dict):
            errors.append(path + " expected object from template")
            return
        for key, item in template.items():
            if key not in value:
                errors.append(member(path, key) + " missing")
            else:
                template_check(item, value[key], member(path, key), errors, review)
    elif isinstance(template, list):
        if not isinstance(value, list):
            errors.append(path + " expected array from template")
        elif len(template) == 1 and isinstance(template[0], (dict, list)):
            for i, item in enumerate(value):
                template_check(template[0], item, member(path, i), errors, review)
        elif template:
            review.append(path + " review example items and allowed alternatives")


def check_contract(contract, result, errors, review):
    if isinstance(contract, list):
        field_list(contract, result, errors, review)
        return "field list"
    if not isinstance(contract, dict) or not contract:
        review.append("read the case contract and task instructions manually")
        return "unspecified or descriptive"
    if set(contract) == {"template"} and isinstance(contract["template"], dict):
        template_check(contract["template"], result, "$", errors, review)
        review.append("confirm template placeholders and empty arrays against instructions")
        return "explicit object template"
    for label in ("schema", "json_schema"):
        if set(contract) == {label} and isinstance(contract[label], (dict, bool)):
            schema_check(contract[label], result, "$", errors, review)
            return "explicit schema subset"
    for label in ("result.json", "result_json"):
        if set(contract) == {label} and isinstance(contract[label], (list, dict)):
            return check_contract(contract[label], result, errors, review)
    if set(contract) <= {"example", "examples", "description"}:
        review.append("example or description only; confirm obligatory fields from task")
        return "example"
    for label in ("required_fields", "required_keys", "fields"):
        if isinstance(contract.get(label), list) and not (set(contract) -
                {label, "optional_fields", "optional_keys", "description", "format", "example", "examples"}):
            field_list(contract[label], result, errors, review, explicit=label.startswith("required"))
            review.append("check any optional fields, examples and artifact instructions")
            return "named field list"
    schema_signals = {"$schema", "$ref", "$dynamicRef", "allOf", "anyOf", "oneOf", "$defs"}
    if (set(contract) & schema_signals or isinstance(contract.get("properties"), dict)
            or isinstance(contract.get("required"), list) or isinstance(contract.get("enum"), list)
            or contract.get("type") == "object" or "additionalProperties" in contract):
        if "$schema" not in contract and set(contract) - ANNOTATIONS - RULES - OTHER_SCHEMA_KEYS:
            review.append("mixed schema keywords and other keys; verify EACH result field in the case manually")
            return "manual (ambiguous schema or field map)"
        schema_check(contract, result, "$", errors, review)
        return "schema subset"
    if set(contract) == {"type"} and isinstance(contract["type"], str) and contract["type"] in TYPES:
        schema_check(contract, result, "$", errors, review)
        return "schema subset"
    if set(contract) & {"required_fields", "required_keys", "fields", "schema", "template",
                        "result.json", "result_json", "format", "json_schema", "$defs", "properties"}:
        review.append("ambiguous contract envelope; match declared outputs manually")
        return "manual"
    for key in contract:
        if key not in result:
            errors.append(member("$", key) + " missing")
    review.append("review nested templates, examples, declared types and prose requirements")
    return "field map (root keys)"


def save(raw, destination, first_only):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="wb", dir=destination.parent, delete=False) as tmp:
        path = Path(tmp.name)
        try:
            tmp.write(raw.encode("utf-8"))
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            path.unlink()
            raise
    try:
        if first_only and os.name == "nt":
            os.rename(path, destination)  # Windows rename refuses an existing destination
        elif first_only:
            os.link(path, destination)  # atomically refuse to replace an existing result
        else:
            os.replace(path, destination)
    finally:
        path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("draft", type=Path)
    parser.add_argument("--save", type=Path, help="atomically publish draft JSON to this path")
    parser.add_argument("--partial", action="store_true",
                        help="first checkpoint only; author must state known scope, gaps and reasons in draft")
    args = parser.parse_args()
    if args.partial and not args.save:
        parser.error("--partial requires --save")
    report = {"errors": [], "manual_review": [], "saved": False}
    try:
        _, case = read_json(args.case)
        raw, result = read_json(args.draft)
        if not isinstance(case, dict) or "case_id" not in case:
            raise ValueError("input case must be an object with case_id")
        if not isinstance(result, dict) or "case_id" not in result or not equivalent(result["case_id"], case["case_id"]):
            raise ValueError("draft must be an object with matching case_id")
        if args.partial and set(result) == {"case_id"}:
            raise ValueError("partial checkpoint needs case content and a description of its limits")
        report["form"] = check_contract(case.get("output_contract"), result, report["errors"], report["manual_review"])
        if args.save and (not report["errors"] or args.partial):
            if args.save.resolve() in (args.case.resolve(), args.draft.resolve()):
                raise ValueError("choose a save destination separate from case and working draft")
            save(raw, args.save, args.partial)
            report["saved"] = True
        code = int(bool(report["errors"]))
    except (ValueError, OSError, RecursionError) as exc:
        report["errors"].append(str(exc))
        code = 2
    report["manual_review"] = list(dict.fromkeys(report["manual_review"]))
    report["scope"] = "structural checks only; verify evidence, claims, completeness and artifacts separately"
    print(json.dumps(report, ensure_ascii=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
