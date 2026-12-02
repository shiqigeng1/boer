"""Publish case-specific JSON with checked links or inline render artifacts."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
from align import atomic_write, decode, json_bytes, unique_object


def read(path):
    value = json.loads(decode(path), object_pairs_hook=unique_object)
    json.dumps(value, allow_nan=False)
    return value


def expand(value, output):
    if isinstance(value, list):
        return [expand(item, output) for item in value]
    if not isinstance(value, dict):
        return value
    if set(value) in ({"$link"}, {"$read"}, {"$read", "key"}):
        link = "$link" in value
        name = value["$link" if link else "$read"]
        if not isinstance(name, str) or not name or Path(name).is_absolute():
            raise ValueError("artifact path must be relative")
        file = (output / name).resolve()
        if output not in file.parents or file == output / "result.json" or not file.is_file():
            raise ValueError(f"invalid or missing artifact: {name}")
        if link:
            if file.suffix.lower() == ".json":
                read(file)
            elif file.suffix.lower() in (".txt", ".md", ".csv"):
                decode(file)
            return file.relative_to(output).as_posix()
        data = read(file) if file.suffix.lower() == ".json" else decode(file)
        if "key" in value:
            if not isinstance(data, dict) or value["key"] not in data:
                raise ValueError(f"missing key in {name}")
            data = data[value["key"]]
        return data
    return {k: expand(v, output) for k, v in value.items()}


def contract_fields(contract):
    if isinstance(contract, list):
        props = {r["name"]: r for r in contract if isinstance(r, dict)}
        names = {r for r in contract if isinstance(r, str)}
        return names | {k for k, r in props.items() if r.get("required", True)}, props
    if isinstance(contract, dict):
        props = contract.get("properties")
        if isinstance(props, dict):
            return set(contract.get("required", [])), props
        if isinstance(contract.get("fields"), list):
            return contract_fields(contract["fields"])
        return set(contract), {k:v for k,v in contract.items() if isinstance(v, dict)}
    raise ValueError("read the case's prose contract and assemble its fields directly")


def json_equal(a, b):
    if type(a) is bool or type(b) is bool:
        return type(a) is type(b) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(json_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(json_equal(x, y) for x, y in zip(a, b))
    return a == b


def check_value(value, schema, path):
    if not isinstance(schema, dict):
        return
    if "enum" in schema and not any(json_equal(value, item) for item in schema["enum"]):
        raise ValueError(f"value outside enum for {path}")
    if "const" in schema and not json_equal(value, schema["const"]):
        raise ValueError(f"value differs from const for {path}")
    types = {str:"string", list:"array", dict:"object", bool:"boolean",
             int:"integer", float:"number", type(None):"null"}
    allowed = schema.get("type")
    if isinstance(allowed, str):
        allowed = [allowed]
    actual = types[type(value)]
    if actual == "number" and value.is_integer():
        actual = "integer"
    if allowed and actual not in allowed and not (actual == "integer" and "number" in allowed):
        raise ValueError(f"unexpected type for {path}: {actual}")
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            check_value(item, schema["items"], f"{path}[{i}]")
    if isinstance(value, dict):
        required = schema.get("required", [])
        if isinstance(required, list):
            missing = set(required) - value.keys()
            if missing:
                raise ValueError(f"missing required fields in {path}: {sorted(missing)}")
        for k, prop in schema.get("properties", {}).items():
            if k in value:
                check_value(value[k], prop, f"{path}.{k}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case", type=Path)
    p.add_argument("fields", type=Path)
    p.add_argument("--out-dir", type=Path, required=True)
    args = p.parse_args()
    try:
        case, fields = read(args.case), read(args.fields)
        folder = args.out_dir.resolve()
        dest = folder / "result.json"
        if args.case.resolve() == dest or args.fields.resolve() == dest:
            raise ValueError("result.json cannot also be an input")
        result = expand(fields, folder)
        if not isinstance(result, dict):
            raise ValueError("fields must be a JSON object")
        if result.get("case_id", case["case_id"]) != case["case_id"]:
            raise ValueError("case_id mismatch")
        result["case_id"] = case["case_id"]
        required, props = contract_fields(case["output_contract"])
        missing = required - result.keys()
        if missing:
            raise ValueError("missing required fields: " + ", ".join(sorted(missing)))
        for key, description in props.items():
            if key in result:
                check_value(result[key], description, key)
        atomic_write(dest, json_bytes(result))
        print(f"saved {dest.name} with {len(result)} fields")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        p.exit(2, f"deliver: {exc}\n")


if __name__ == "__main__":
    main()
