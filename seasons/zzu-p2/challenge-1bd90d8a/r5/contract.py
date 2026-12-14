"""Report contract omissions. Never manufacture scientific results or approval."""

import argparse
from pathlib import Path

from source import load, require


def check(spec, data, path):
    if isinstance(spec, list):
        if len(spec) == 1 and isinstance(spec[0], dict) and isinstance(data, list):
            for i, item in enumerate(data):
                check(spec[0], item, path + "/" + str(i))
        if (
            spec
            and all(isinstance(v, str) and v.isidentifier() for v in spec)
            and isinstance(data, dict)
        ):
            for key in spec:
                require(key in data, path + " missing " + key)
        return
    if isinstance(spec, str):
        t = spec.lower().strip()
        if t in ("integer", "number", "string", "object", "boolean", "array"):
            check({"type": t}, data, path)
        return
    if not isinstance(spec, dict):
        return
    schema = "properties" in spec or (
        isinstance(spec.get("type"), str)
        and spec["type"]
        in ("string", "array", "integer", "number", "object", "boolean")
    )
    if schema:
        t = spec.get("type", "object")
        if isinstance(t, str):
            cls = {
                "string": str,
                "array": list,
                "integer": int,
                "number": (float, int),
                "object": dict,
                "boolean": bool,
            }.get(t)
            if cls:
                require(
                    isinstance(data, cls)
                    and not (t in ("integer", "number") and isinstance(data, bool)),
                    path + " expected " + t,
                )
        if isinstance(data, list):
            for i, r in enumerate(data):
                check(spec.get("items"), r, path + f"/{i}")
        if "enum" in spec:
            require(data in spec["enum"], path + " not in enum")
        fields = spec.get("properties", {})
        needed = spec.get("required", list(fields))
        if isinstance(needed, list):
            for name in needed:
                require(
                    isinstance(data, dict) and name in data, path + " missing " + name
                )
    else:
        fields = spec
        for name in fields:
            require(isinstance(data, dict) and name in data, path + " missing " + name)
    for name, v in fields.items():
        if isinstance(data, dict) and name in data:
            check(v, data[name], path + "/" + name)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--result", default="/app/output/result.json")
    p.add_argument(
        "--files",
        nargs="+",
        default=[],
        help="Slash-separated keys in result linking to required delivery files",
    )
    a = p.parse_args()
    case = load(a.case)
    result = load(a.result)
    require(
        "case_id" in case and result.get("case_id") == case["case_id"],
        "case_id mismatch",
    )
    require("output_contract" in case, "Locate the actual output contract in the task")
    check(case["output_contract"], result, "result")
    folder = Path(a.result).resolve().parent
    for key in a.files:
        value = result
        for part in key.strip("/").split("/"):
            value = value[int(part)] if isinstance(value, list) else value[part]
        for ref in value if isinstance(value, list) else [value]:
            file = (folder / ref).resolve()
            require(
                file.is_relative_to(folder)
                and file.is_file()
                and file.stat().st_size > 0,
                "Missing output " + ref,
            )
            print(key, file.name, file.stat().st_size)
    print(
        "Basic case ID and structural checks complete. Manually verify prose, nested schemas, files and evidence."
    )
