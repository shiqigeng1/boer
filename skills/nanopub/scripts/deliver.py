"""Project existing JSON values, check simple contract shapes, and write Harbor result.json."""
import argparse
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path


def distinct(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"duplicate JSON key {key!r}")
        value[key] = item
    return value


def finite_number(raw):
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError(f"non-finite JSON number {raw}")
    return value


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct,
                          parse_float=finite_number, parse_constant=finite_number)
    except (UnicodeError, ValueError) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


def pointer(data, path):
    if path == "":
        return data
    if not isinstance(path, str) or not path.startswith("/") or re.search(r"~(?![01])", path):
        raise ValueError(f"invalid JSON Pointer {path!r}")
    for part in path[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(data, dict) and key in data:
            data = data[key]
        elif isinstance(data, list) and re.fullmatch(r"0|[1-9][0-9]*", key) and int(key) < len(data):
            data = data[int(key)]
        else:
            raise ValueError(f"no value at JSON Pointer {path!r}")
    return data


def kind(value):
    return {dict: "object", list: "array", str: "string", int: "integer", float: "number",
            bool: "boolean", type(None): "null"}[type(value)]


def names(value):
    return isinstance(value, list) and all(isinstance(key, str) for key in value)


def same_scalar(left, right):
    if {kind(left), kind(right)} <= {"number", "integer"}:
        return left == right
    return type(left) is type(right) and left == right


def declared_fields(specs, result, notes):
    """Handle descriptive field maps and lists of names or field descriptors."""
    if isinstance(specs, dict):
        specs = [{"name": key, "definition": item} for key, item in specs.items()]
    if not isinstance(specs, list):
        notes.add("Read the field declaration manually.")
        return
    for spec in specs:
        if isinstance(spec, str):
            spec = {"name": spec}
        if not isinstance(spec, dict) or not isinstance(spec.get("name", spec.get("field")), str):
            notes.add("Review unrecognized field-list entries manually.")
            continue
        key = spec.get("name", spec.get("field"))
        definition = spec.get("definition", spec)
        detail = definition if isinstance(definition, dict) else {}
        if key not in result:
            if detail.get("required") is False:
                continue
            raise ValueError(f"missing result field {key!r}")
        if isinstance(definition, str) and definition in JSON_TYPES:
            detail = {"type": definition}
        check_shape(detail, result[key], f"$.{key}", notes, field=True)


JSON_TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}


def check_shape(shape, value, pos, notes, field=False):
    if not isinstance(shape, dict):
        notes.add(f"Review schema at {pos} manually.")
        return
    supported = {"type", "enum", "properties", "required", "items", "minItems", "maxItems", "additionalProperties",
                 "title", "description", "$schema", "$comment"}
    if field:
        supported.update({"name", "field", "definition"})
    for key in sorted(set(shape) - supported):
        notes.add(f"Review schema keyword {key!r} manually.")
    if "enum" in shape:
        choices = shape["enum"]
        if not isinstance(choices, list) or any(isinstance(item, (dict, list)) for item in choices):
            notes.add(f"Review enum at {pos} manually.")
        elif not any(same_scalar(value, item) for item in choices):
            raise ValueError(f"{pos}: value outside declared enum")
    declared = shape.get("type")
    if declared is not None:
        allowed = [declared] if isinstance(declared, str) else declared
        if not names(allowed) or not allowed or any(t not in JSON_TYPES for t in allowed):
            notes.add(f"Review declared type at {pos} manually.")
        else:
            observed = kind(value)
            compatible = {observed}
            if observed == "integer":
                compatible.add("number")
            if observed == "number" and value.is_integer():
                compatible.add("integer")
            if compatible.isdisjoint(allowed):
                raise ValueError(f"{pos}: expected {allowed}, got {observed}")
    if isinstance(value, dict):
        required = shape.get("required", [])
        if names(required):
            missing = [key for key in required if key not in value]
            if missing:
                raise ValueError(f"{pos}: missing required fields {missing!r}")
        elif not (field and isinstance(required, bool)):
            notes.add(f"Review required fields at {pos} manually.")
        props = shape.get("properties", {})
        if isinstance(props, dict):
            extras = set(value) - set(props)
            if shape.get("additionalProperties") is False and extras and "patternProperties" not in shape:
                raise ValueError(f"{pos}: extra fields {sorted(extras)!r}")
            if isinstance(shape.get("additionalProperties"), dict):
                notes.add(f"Review additionalProperties schema at {pos} manually.")
            for key in props.keys() & value.keys():
                check_shape(props[key], value[key], f"{pos}.{key}", notes)
        else:
            notes.add(f"Review malformed properties at {pos} manually.")
    if isinstance(value, list):
        for key in ("minItems", "maxItems"):
            if key not in shape:
                continue
            size = shape[key]
            if type(size) is not int or size < 0:
                notes.add(f"Review {key} at {pos} manually.")
            elif (key == "minItems" and len(value) < size) or (key == "maxItems" and len(value) > size):
                raise ValueError(f"{pos}: {len(value)} items violates {key}={size}")
        if "items" in shape and "prefixItems" not in shape:
            for index, item in enumerate(value):
                check_shape(shape["items"], item, f"{pos}[{index}]", notes)


def check_contract(contract, result, notes):
    if isinstance(contract, list):
        declared_fields(contract, result, notes)
    elif not isinstance(contract, dict) or not contract:
        notes.add("Review the missing, prose, or unstructured output contract manually.")
    elif any(isinstance(contract.get(key), dict) for key in ("schema", "json_schema", "output_schema")):
        schema_key = next(key for key in ("schema", "json_schema", "output_schema") if isinstance(contract.get(key), dict))
        check_contract(contract[schema_key], result, notes)
        if len(contract) > 1:
            notes.add("Review instructions accompanying the schema manually.")
    elif (any(key in contract for key in ("$schema", "$ref", "allOf", "anyOf", "oneOf"))
          or isinstance(contract.get("properties"), dict)
          or names(contract.get("required")) or contract.get("type") == "object"):
        check_shape(contract, result, "$", notes)
    elif any(isinstance(contract.get(key), (dict, list)) for key in ("fields", "required_fields")):
        for key in ("fields", "required_fields"):
            if key in contract:
                declared_fields(contract[key], result, notes)
        if set(contract) - {"fields", "required_fields"}:
            notes.add("Review instructions accompanying the field declaration manually.")
    else:
        declared_fields(contract, result, notes)


def check_artifacts(result, root, paths):
    for path in paths:
        value = pointer(result, path)
        files = value if isinstance(value, list) else [value]
        if not files:
            raise ValueError(f"{path}: expected one or more artifact paths")
        for item in files:
            if not isinstance(item, str) or not item:
                raise ValueError(f"{path}: expected artifact path string")
            target = (root / item).resolve()
            if not target.is_relative_to(root) or not target.is_file():
                raise ValueError(f"{path}: missing file inside output directory: {item!r}")


def write_result(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as tmp:
            temp_path = Path(tmp.name)
            tmp.write((raw + "\n").encode("utf-8"))
        read_json(temp_path)
        os.replace(temp_path, path)
    finally:
        if temp_path:
            temp_path.unlink(missing_ok=True)


def deliver(args):
    case = read_json(args.case)
    if not isinstance(case, dict) or case.get("case_id") in (None, ""):
        raise ValueError("case.json must supply its case_id")
    payload = read_json(args.payload)
    if args.check_only and (args.map or args.output):
        raise ValueError("--check-only reads the existing result; omit --map and --output")
    case_id = case["case_id"]
    if isinstance(payload, dict) and "case_id" in payload and (
            type(payload["case_id"]) is not type(case_id) or payload["case_id"] != case_id):
        raise ValueError("payload case_id differs from input case_id")
    if args.map:
        mapping = read_json(args.map)
        if not isinstance(mapping, dict):
            raise ValueError("--map expects {output_key: JSON Pointer into payload}")
        result = {key: pointer(payload, path) for key, path in mapping.items()}
    else:
        result = payload
    if not isinstance(result, dict):
        raise ValueError("final result must be a JSON object")
    if "case_id" not in result and not args.check_only:
        result["case_id"] = case_id
    if type(result.get("case_id")) is not type(case_id) or result.get("case_id") != case_id:
        raise ValueError("result is missing the original case_id or has a different value")
    notes = set()
    check_contract(case.get("output_contract"), result, notes)
    path = args.payload if args.check_only else args.output or Path("/app/output/result.json")
    check_artifacts(result, path.parent.resolve(), args.artifact)
    if not args.check_only:
        protected = [args.case] + ([args.map] if args.map else [])
        if path.resolve() in [item.resolve() for item in protected]:
            raise ValueError("choose an output distinct from case.json and the mapping file")
        write_result(path, result)
    return {"result": str(path), "mode": "checked" if args.check_only else "written",
            "manual_review": sorted(notes), "scope": "JSON structure and explicitly named artifact files only"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("payload", type=Path, help="shaped payload, mapping source, or existing result for --check-only")
    parser.add_argument("--output", type=Path, help="default /app/output/result.json")
    parser.add_argument("--map", type=Path, help="JSON object mapping result keys to JSON Pointers into payload")
    parser.add_argument("--artifact", action="append", default=[], help="result JSON Pointer to file path(s) inside output")
    parser.add_argument("--check-only", action="store_true", help="read back payload as the final file, without changing it")
    args = parser.parse_args()
    try:
        print(json.dumps(deliver(args), ensure_ascii=True))
    except (OSError, ValueError, RecursionError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
