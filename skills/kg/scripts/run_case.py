"""Build, reload, query, and assemble the case-specific result. Python 3.8+, standard library."""
import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from build import build, read, write
from query import Graph, answer
from index_case import publish_files


def unpack_graph(plan, paragraphs, rejected):
    """Expand short, reader-selected citations into actual original source anchors."""
    refs = {}
    total = Counter((r["source_id"], r["paragraph_id"]) for r in paragraphs)
    positions = Counter()
    for row in paragraphs:
        key = (row["source_id"], row["paragraph_id"])
        positions[key] += 1
        if "ref" in row:
            if row["ref"] in refs:
                raise ValueError("duplicate excerpt ref: " + row["ref"])
            refs[row["ref"]] = (row, positions[key] if total[key] > 1 else None)
    anchors = plan.get("anchors", {})
    def expand(value):
        if isinstance(value, list):
            return [expand(v) for v in value]
        if not isinstance(value, dict):
            return value
        if "cite" in value:
            if set(value) - {"cite", "role"}:
                raise ValueError("a compact citation accepts only cite and role")
            entry = anchors[value["cite"]]
            if not isinstance(entry, list) or len(entry) != 2:
                raise ValueError("an anchor must contain [ref, verbatim quote]")
            row, position = refs[entry[0]]
            if not isinstance(entry[1], str) or not entry[1].strip() or entry[1] not in row["text"]:
                raise ValueError("quote not found in selected excerpt: " + value["cite"])
            span = dict(source_id=row["source_id"], paragraph_id=row["paragraph_id"], quote=entry[1])
            if position is not None:
                span["excerpt_index"] = position
            if "role" in value:
                if not isinstance(value["role"], str) or not value["role"].strip():
                    raise ValueError("citation role must be a nonempty string")
                span["role"] = value["role"]
            return span
        return {k:expand(v) for k,v in value.items()}
    result = {}
    for field, value in plan["graph"].items():
        if field not in ("nodes","edges","alignment","uncertainty") or not isinstance(value, list):
            result[field] = expand(value)
            continue
        result[field] = []
        for pos, item in enumerate(value):
            try:
                result[field].append(expand(item))
            except (KeyError, TypeError, ValueError) as exc:
                identifier = item.get("id") if isinstance(item, dict) else None
                rejected.append(dict(kind=field, row=pos, id=identifier, reason="unresolved citation: " + str(exc)))
    return result


def render_result(template, context):
    if isinstance(template, list):
        return [render_result(v, context) for v in template]
    if not isinstance(template, dict):
        return template
    if set(template) == {"$from"}:
        v = context
        try:
            for step in template["$from"].split("."):
                if isinstance(v, list):
                    if not step.isdecimal():
                        raise ValueError("array index must be nonnegative")
                    v = v[int(step)]
                else:
                    v = v[step]
        except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            raise ValueError("invalid result reference: " + repr(template["$from"])) from exc
        return v
    return {k:render_result(v, context) for k,v in template.items()}


TYPES = {"object":dict, "array":list, "string":str, "integer":int, "number":(int,float),
         "boolean":bool, "null":type(None)}


def matches(value, kind):
    if kind == "integer" and isinstance(value, float):
        return value.is_integer()
    return isinstance(value, TYPES[kind]) and not (kind in ("number", "integer") and isinstance(value, bool))


def json_equal(left, right):
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(json_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(json_equal(left[k], right[k]) for k in left)
    return left == right


def check_fields(value, schema, path, problems):
    """Check the supported structural subset explicitly; flag unknown schema constraints for review."""
    if isinstance(schema, bool):
        if not schema:
            problems.append(path + ": forbidden by contract")
        return
    if not isinstance(schema, dict):
        problems.append(path + ": review this contract manually")
        return
    known = {"$schema","title","description","type","properties","required","items","enum","const",
             "minItems","maxItems","additionalProperties","examples","default","minLength","maxLength"}
    extra = set(schema) - known
    if extra:
        problems.append(path + ": requires manual validation of " + ", ".join(sorted(extra)))
    kind = schema.get("type")
    if kind:
        kinds = kind if isinstance(kind, list) else [kind]
        if not any(k in TYPES and matches(value,k) for k in kinds):
            problems.append(path + ": expected " + str(kind))
            return
    if (("enum" in schema and not any(json_equal(value, x) for x in schema["enum"])) or
            ("const" in schema and not json_equal(value, schema["const"]))):
        problems.append(path + ": value outside contract")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                problems.append(path + "." + k + ": missing")
        for k,v in value.items():
            if k in props:
                check_fields(v, props[k], path+"."+k, problems)
            elif "additionalProperties" in schema:
                check_fields(v, schema["additionalProperties"], path+"."+k, problems)
    if isinstance(value, list):
        if not schema.get("minItems",0) <= len(value) <= schema.get("maxItems", float("inf")):
            problems.append(path + ": array length outside contract")
        if "items" in schema:
            for pos, v in enumerate(value):
                check_fields(v, schema["items"], "%s[%d]" % (path,pos), problems)
    if isinstance(value, str) and not schema.get("minLength",0) <= len(value) <= schema.get("maxLength",float("inf")):
        problems.append(path + ": string length outside contract")


def check_named_fields(result, fields, issues):
    if isinstance(fields, list):
        mapped = {}
        for entry in fields:
            if isinstance(entry, str):
                name, descriptor = entry, ""
            elif isinstance(entry, dict) and isinstance(entry.get("name"), str):
                name = entry["name"]
                descriptor = {k:v for k,v in entry.items() if k != "name"}
            else:
                issues.append("unrecognized output_contract field entry; inspect case.json")
                continue
            if name in mapped:
                issues.append("duplicate output_contract field: " + name)
            mapped[name] = descriptor
        fields = mapped
    if not isinstance(fields, dict):
        issues.append("unrecognized output_contract; inspect its fields and verify manually")
        return
    for name, descriptor in fields.items():
        path = "result." + name
        if name not in result:
            issues.append(path + ": missing")
        elif isinstance(descriptor, str) and descriptor in TYPES and not matches(result[name], descriptor):
            issues.append(path + ": expected " + descriptor)
        elif isinstance(descriptor, dict):
            check_fields(result[name], descriptor, path, issues)
        elif not isinstance(descriptor, str):
            issues.append(path + ": review field description manually")


def contract_errors(case, result):
    c = case.get("output_contract")
    issues = []
    if not c:
        return ["no machine-readable output_contract; inspect task.md"]
    try:
        if (isinstance(c, dict) and isinstance(c.get("fields"), (dict, list)) and
                (len(c) == 1 or any(k in c for k in ("required", "required_fields")))):
            check_named_fields(result, c["fields"], issues)
            for key in ("required", "required_fields"):
                if key in c:
                    check_named_fields(result, c[key], issues)
            extra = set(c) - {"fields", "required", "required_fields", "title", "description"}
            if c.get("type") == "object":
                extra.discard("type")
            if extra:
                issues.append("output_contract wrapper requires manual review of " + ", ".join(sorted(extra)))
        elif isinstance(c, dict) and ("$schema" in c or "properties" in c or c.get("type") == "object"):
            check_fields(result, c, "result", issues)
        else:
            fields = c
            if isinstance(c, dict):
                fields = c.get("required_fields", c.get("required", c))
            check_named_fields(result, fields, issues)
    except (TypeError, ValueError, AttributeError) as exc:
        issues.append("malformed output_contract; inspect case.json: " + str(exc))
    return list(dict.fromkeys(issues))


def assemble(case, rows, plan, output):
    rejected = []
    graph = build(rows, unpack_graph(plan, rows, rejected))
    graph["validation"]["rejected"].extend(rejected)
    write(output/"graph.json", graph)
    # Only serialized claims can contribute to an answer.
    graph = read(output/"graph.json")
    loaded = Graph(graph)
    responses = []
    issues = []
    questions = plan["questions"]
    if not isinstance(questions, list):
        raise ValueError("questions must be a list")
    for q in questions:
        try:
            identifier = q.get("id") if isinstance(q, dict) else None
            if not ((isinstance(identifier, str) and identifier.strip()) or type(identifier) is int):
                raise ValueError("question needs a nonempty string or integer ID")
            if not isinstance(q.get("question"), str) or not q["question"].strip() or not isinstance(q.get("steps"), list):
                raise ValueError("question needs text and a steps array (empty for an entity lookup)")
            responses.append(answer(loaded,q))
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            original = q if isinstance(q, dict) else {}
            responses.append(dict(id=original.get("id"), question=original.get("question"), status="invalid",
                                  matches=[], truncated=False, reason=str(exc)))
    write(output/"queries.json", {"requests":questions,"answers":responses})
    stage_replay(output)
    responses = read(output/"queries.json")["answers"]
    for a in responses:
        if a.get("truncated") or a.get("status") in ("incomplete", "invalid","error","evidence_conflict"):
            issues.append("incomplete query %s: %s" % (a["id"], a.get("reason", "")))
        if a["status"] == "unknown" and not a.get("boundary_notes") and not a.get("opposing_evidence"):
            issues.append("query %s: no source-anchored explanation for the empty result" % a["id"])
    unique = {a["id"] for a in responses if a.get("question") and a.get("status") not in ("invalid","error")}
    if len(unique) < 3 or len(unique) != len(responses):
        issues.append("need at least three distinct executed questions with IDs and question text")
    traversals = {json.dumps([q.get("start"), q.get("steps")], sort_keys=True)
                  for q, a in zip(questions, responses) if a["status"] != "invalid"}
    if len(traversals) < 3:
        issues.append("fewer than three different query traversals")
    coverage = graph["validation"]["coverage"]
    if len(coverage) < 2 or not all(v["nodes"] and v["edges"] for v in coverage.values()):
        issues.append("incomplete two-paper node/edge coverage")
    if graph["validation"]["rejected"]:
        issues.append("rejected graph records; inspect graph.validation.rejected")
    if any(d["status"] == "conflict" for d in graph["validation"]["source_comparisons"]):
        issues.append("disputed graph records; inspect graph.validation.source_comparisons")
    if (not isinstance(plan.get("limitations", []), list) or
            any(not isinstance(x, str) or not x.strip() for x in plan.get("limitations", []))):
        raise ValueError("limitations must be an array of nonempty strings")
    issues.extend(plan.get("limitations", []))
    ctx = dict(case_id=case["case_id"], graph=graph, answers=responses, issues=issues,
               sources=graph.get("sources") or [{"source_id":sid} for sid in coverage],
               uncertainty=graph.get("uncertainty", []),
               alignment=graph.get("alignment", []), changes=graph.get("changes", []),
               artifacts=["graph.json","queries.json"], status="partial" if issues else "success")
    result = render_result(plan["result"], ctx)
    if not isinstance(result, dict):
        raise ValueError("result template must make an object")
    result["case_id"] = ctx["case_id"]
    problems = contract_errors(case,result)
    if problems:
        issues.extend(problems)
        ctx["status"] = "partial"
        result = render_result(plan["result"], ctx)
        result["case_id"] = ctx["case_id"]
    if issues:
        for field in ("status", "run_status", "execution_status"):
            if result.get(field) in ("success","complete"):
                result[field] = "partial"
        if isinstance(result.get("issues"), list):
            result["issues"] = result["issues"] + [x for x in issues if x not in result["issues"]]
    write(output/"result.json", result)
    result = read(output/"result.json")
    if result["case_id"] != case["case_id"]:
        raise ValueError("case_id did not survive serialization")
    check = dict(case_id=result["case_id"], coverage=coverage, executed=sum(a["status"] != "invalid" for a in responses),
                 issues=issues, contract_issues=contract_errors(case,result))
    write(output/"validation.json",check)
    return check


def stage_replay(output):
    # These two standard-library modules form a portable reader for the saved graph.
    for name in ("query.py", "consistency.py"):
        (output/name).write_bytes(Path(__file__).with_name(name).read_bytes())


FILES = ("graph.json", "queries.json", "query.py", "consistency.py", "validation.json", "result.json")


def run(case_path, paragraphs_path, plan_path, output):
    inputs = {p.resolve() for p in (case_path, paragraphs_path, plan_path)}
    if any((output/name).resolve() in inputs for name in FILES):
        raise ValueError("output files must have paths separate from inputs")
    case, rows, plan = read(case_path), read(paragraphs_path), read(plan_path)
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output, prefix=".kg-stage-") as temporary:
        stage = Path(temporary)
        check = assemble(case, rows, plan, stage)
        publish_files(stage, output, FILES, ".kg-publish-lock")
    print(json.dumps(check, ensure_ascii=True))
    return 2 if check["issues"] or check["contract_issues"] else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("case", "paragraphs", "plan", "output"):
        p.add_argument(arg, type=Path)
    args = p.parse_args()
    try:
        raise SystemExit(run(args.case,args.paragraphs,args.plan,args.output))
    except (KeyError, IndexError, AttributeError, ValueError, TypeError, OSError) as exc:
        p.exit(2, "case error: %s\n" % exc)
