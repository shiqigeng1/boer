"""Inspect the supplied case and publish a contract-checked result atomically."""
import argparse
import json
from pathlib import Path
import re
import sys
from decimal import Decimal, InvalidOperation
from find_evidence import condition_pairs, lookup_cells, search_form

from parse_pdf import write_json


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def contract(case):
    raw = case.get("output_contract", {})
    if isinstance(raw, list):
        return {}, names(raw)
    if isinstance(raw, str):
        return {}, []
    if not isinstance(raw, dict):
        raise ValueError("unexpected output_contract representation; inspect the original case")
    for key in ("json_schema", "schema", "result_schema"):
        if isinstance(raw.get(key), dict) and ("properties" in raw[key] or "required" in raw[key]):
            return raw[key], names(raw[key].get("required", [])) + names(raw.get("required_fields", []))
    if "properties" in raw or isinstance(raw.get("required"), list):
        return raw, names(raw.get("required", [])) + names(raw.get("required_fields", []))
    required = []
    for key in ("required_fields", "fields", "result_fields", "required_keys"):
        desc = raw.get(key, [])
        required.extend(names(desc))
    if not required and raw and all(isinstance(v, str) for v in raw.values()):
        # Direct field-to-description maps are common. A prose specification still needs to be read.
        annotations = {"format","description","instructions","notes","type","version","path","filename","artifact"}
        required.extend(k for k in raw if k not in annotations)
    return {}, required


def names(items):
    if isinstance(items, dict):
        return [k for k, v in items.items() if not isinstance(v,dict) or v.get("required", True)]
    if not isinstance(items, list):
        return []
    out = []
    for field in items:
        if isinstance(field, str):
            out.append(field)
        elif isinstance(field, dict) and field.get("required", True):
            key = field.get("name") or field.get("field") or field.get("key")
            if isinstance(key, str):
                out.append(key)
    return out


def shape(data, schema, path="$"):
    if not isinstance(schema, dict):
        return
    types = schema.get("type", [])
    types = [types] if isinstance(types, str) else types
    actual = ("null" if data is None else "boolean" if isinstance(data,bool) else "integer" if isinstance(data,int)
              else "number" if isinstance(data,float) else "array" if isinstance(data,list)
              else "object" if isinstance(data,dict) else "string")
    if types and actual not in types and not (actual == "integer" and "number" in types):
        raise ValueError(f"{path} must be {types}, got {actual}")
    if "enum" in schema and data not in schema["enum"]:
        raise ValueError(f"{path} outside enumerated values")
    if isinstance(data,dict):
        missing = set(schema.get("required", []))-data.keys()
        props = schema.get("properties", {})
        if missing:
            raise ValueError(f"{path} missing {sorted(missing)}")
        patterns = schema.get("patternProperties",{})
        extra = {k for k in data if k not in props and not any(re.search(p,k) for p in patterns)}
        if schema.get("additionalProperties") is False and extra:
            raise ValueError(f"{path} has fields outside the schema: {sorted(extra)}")
        for key in data.keys() & props.keys():
            shape(data[key], props[key], path+"."+key)
        for pattern, child_schema in patterns.items():
            for key in data:
                if re.search(pattern,key):
                    shape(data[key],child_schema,path+"."+key)
    if isinstance(data,list):
        if len(data)<schema.get("minItems",0) or len(data)>schema.get("maxItems",len(data)):
            raise ValueError(f"{path} has an invalid number of items")
        for i,item in enumerate(data):
            shape(item, schema.get("items",{}), f"{path}[{i}]")


def audit_citations(indexes, quotes):
    valid = set()
    wanted = {}
    pending = []
    spans = []
    locations = {}
    for entry in quotes:
        if isinstance(entry,dict) and "parts" in entry:
            parts = entry["parts"]
            if not isinstance(parts,list) or not parts or any(not isinstance(p,dict) for p in parts):
                raise ValueError("passage needs an array of literal source parts")
            for part in parts:
                pending.append({**part,"document_id":entry.get("document_id",part.get("document_id"))})
            spans.append(parts)
        else:
            pending.append(entry)
    for item in pending:
        if not (isinstance(item, dict) and isinstance(item.get("block"), str)
                and isinstance(item.get("quote"), str) and item["quote"].strip()):
            raise ValueError("each quotation needs a block and a nonempty literal quote")
        wanted.setdefault(item["block"], []).append(item)
    canon = lambda s: " ".join(s.split())
    for index in indexes:
        doc = load(index)
        body_order = 0
        for p in doc["pages"]:
            for b in load(index.parent / p["path"])["blocks"]:
                if b["kind"] not in {"running_header","running_footer","page_number","footnote"}:
                    body_order += 1
                if b["id"] in valid:
                    raise ValueError(f"repeated document/block identifier: {b['id']}")
                valid.add(b["id"])
                if b["id"] in wanted:
                    locations[b["id"]] = (doc["document_id"],p["page"],body_order,len(b.get("lines",[])))
                for item in wanted.get(b["id"], []):
                    if item.get("document_id") is not None and item["document_id"]!=doc["document_id"]:
                        raise ValueError(f"wrong document for {b['id']}")
                    if item.get("physical_page", p["page"]) != p["page"]:
                        raise ValueError(f"wrong physical page for {b['id']}")
                    if "line_first" in item or "line_last" in item:
                        first,last = item.get("line_first"),item.get("line_last")
                        lines = b.get("lines",[])
                        if not (type(first) is int and type(last) is int and 1<=first<=last<=len(lines)):
                            raise ValueError(f"invalid line range at {b['id']}")
                        span = lines[first-1:last]
                        if canon(item["quote"])!=canon("\n".join(l["text"] for l in span)):
                            raise ValueError(f"quote differs from cited lines at {b['id']}")
                        boxes=[l["bbox"] for l in span]
                        box=[min(v[0] for v in boxes),min(v[1] for v in boxes),
                             max(v[2] for v in boxes),max(v[3] for v in boxes)]
                        if "bbox" in item and item["bbox"] != box:
                            raise ValueError(f"wrong line coordinates for {b['id']}")
                        continue
                    elif "row" in item or "col" in item:
                        cells = b.get("cells", []) or [c for row in b.get("unruled_rows_candidate", []) for c in row]
                        passages = [c.get("text") or "" for c in cells
                                    if (c["row"], c["col"]) == (item.get("row"), item.get("col"))]
                    else:
                        passages = [b.get("text", "")]
                    if not any(canon(item["quote"]) in canon(t) for t in passages):
                        raise ValueError(f"quoted text absent at the supplied location: {b['id']}")
    if wanted.keys() - valid:
        raise ValueError(f"unresolved quotation blocks: {sorted(wanted.keys() - valid)}")
    for span in spans:
        for left,right in zip(span,span[1:]):
            ldoc,lp,lo,nlines=locations[left["block"]]
            rdoc,rp,ro,_=locations[right["block"]]
            if not (ldoc==rdoc and rp in (lp,lp+1) and ro==lo+1 and
                    left.get("line_last")==nlines and right.get("line_first")==1):
                raise ValueError("passage parts do not follow adjacent original body lines")
    return valid


def embedded_passages(value):
    """Check verbatim evidence packets in the final answer even if a sidecar is supplied."""
    if isinstance(value,dict):
        if value.get("kind")=="passage" and "check_join_on_page_image" in value and "parts" in value:
            yield value
        else:
            for child in value.values():
                yield from embedded_passages(child)
    elif isinstance(value,list):
        for child in value:
            yield from embedded_passages(child)


def verify_table_fields(draft, indexes, claims):
    """Check the actual draft field at a JSON pointer against a unique source cell."""
    if not isinstance(claims,list) or not claims:
        raise ValueError("--claims expects a nonempty array of table-field checks")
    tables = []
    for index in indexes:
        doc = load(index)
        if doc.get("tables", {}).get("json"):
            tables.extend(load(index.parent / doc["tables"]["json"])["tables"])
    for item in claims:
        if not isinstance(item,dict):
            raise ValueError("invalid table claim")
        ptr, columns = item.get("field"), item.get("columns")
        if (not isinstance(ptr,str) or not ptr.startswith("/") or not isinstance(columns,list) or not columns
                or not all(isinstance(s,str) and s.strip() for s in columns)
                or not all(isinstance(item.get(k),str) and item[k].strip() for k in ("table","row"))):
            raise ValueError("table claim needs field, table, row, and columns")
        actual = draft
        for raw in ptr[1:].split("/"):
            key = raw.replace("~1","/").replace("~0","~")
            if isinstance(actual,list) and re.fullmatch(r"0|[1-9]\d*",key):
                actual = actual[int(key)]
            elif isinstance(actual,dict) and key in actual:
                actual = actual[key]
            else:
                raise ValueError(f"{ptr} absent in draft")
        where = item.get("where",[])
        if not isinstance(where,list):
            raise ValueError("claim where must be an array of column=value strings")
        matches = list(lookup_cells(tables,search_form(item["row"]),[search_form(s) for s in columns],
                                    item["table"],condition_pairs(where)))
        if len(matches)!=1:
            raise ValueError(f"{ptr}: {len(matches)} matching cells; specify the table block and full header path")
        cell = matches[0]["cell"]
        if cell["status"] != "observed" or not cell["sources"]:
            raise ValueError(f"{ptr}: no observed value in the cell")
        if "physical_page" in item and item["physical_page"] not in {s["physical_page"] for s in cell["sources"]}:
            raise ValueError(f"{ptr}: physical page differs from indexed cell")
        printed = cell["text"].strip()
        if type(actual) in (int,float):
            try:
                equal = Decimal(str(actual)) == Decimal(printed.replace("−","-"))
            except InvalidOperation:
                equal = False
        else:
            equal = isinstance(actual,str) and " ".join(actual.split())==" ".join(printed.split())
        if not equal:
            raise ValueError(f"{ptr}: answer differs from printed cell at {matches[0]['table']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inspect", "start", "publish"))
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--result", type=Path, default=Path("/app/output/result.json"))
    parser.add_argument("--draft", type=Path)
    parser.add_argument("--document", type=Path, action="append", default=[])
    parser.add_argument("--quotes", type=Path, help="optional JSON array of literal source quotations to check")
    parser.add_argument("--claims", type=Path, help="check draft fields against named rows and column paths")
    args = parser.parse_args()
    case = load(args.case)
    case_id = case["case_id"]
    schema, required = contract(case)
    required = sorted(set(["case_id", *required]))
    if args.action == "inspect":
        # Keep the actual request visible, including variant case-specific keys.
        task = {}
        for k,v in case.items():
            if k not in {"case_id","output_contract"}:
                encoded = json.dumps(v,ensure_ascii=False)
                task[k] = v if len(encoded)<=6000 else {"preview":encoded[:6000],
                          "total_characters":len(encoded),"source":"read the full field in --case"}
        print(json.dumps({"case_id": case_id, "case_keys": list(case), "required_fields_detected": required,
                          "case_fields": task,
                          "output_contract_as_received": case.get("output_contract"),
                          "files_beside_case": sorted(str(p.relative_to(args.case.parent)) for p in
                             args.case.parent.rglob("*") if p.is_file())}, ensure_ascii=False, indent=2))
        return
    if args.action == "start":
        if args.result.exists():
            if load(args.result).get("case_id") != case_id:
                raise ValueError("output contains a different case; choose a separate case directory")
            print("Existing checkpoint retained")
            return
        seed = {"case_id": case_id, "status":"partial", "sources": [],
                "uncertainty":["Processing started; the case answers have not been verified."], "changes":[]}
        if schema.get("additionalProperties") is False:
            seed = {k:v for k,v in seed.items() if k in schema.get("properties", {}) or k == "case_id"}
        allowed = schema.get("properties",{}).get("status",{}).get("enum",[])
        if allowed and seed.get("status") not in allowed:
            fallback = next((s for s in allowed if s in ("partial","partial_success","incomplete","部分完成","部分成功")), None)
            if fallback:
                seed["status"] = fallback
            else:
                seed.pop("status",None)
        write_json(args.result,seed)
        print("Partial checkpoint written")
        return
    if args.draft is None:
        parser.error("publish needs --draft")
    draft = load(args.draft)
    if not isinstance(draft,dict) or draft.get("case_id") != case_id:
        raise ValueError("case_id differs from the original case or result is not an object")
    missing = set(required)-draft.keys()
    if missing:
        raise ValueError(f"missing output_contract fields: {sorted(missing)}")
    if schema:
        try:
            import jsonschema
        except ImportError:
            shape(draft,schema)
        else:
            jsonschema.validate(draft,schema)
    if (args.quotes or args.claims) and not args.document:
        parser.error("evidence checks need at least one --document")
    if args.claims:
        verify_table_fields(draft, args.document, load(args.claims))
    if args.document:
        quotes = []
        if args.quotes:
            raw = args.quotes.read_text(encoding="utf-8-sig")
            try:
                quotes = json.loads(raw)
            except json.JSONDecodeError:
                quotes = [json.loads(s) for s in raw.splitlines() if s.strip()]
            if isinstance(quotes,dict):
                quotes = [quotes]
        if not isinstance(quotes, list):
            raise ValueError("--quotes must contain a JSON array")
        cited = set(re.findall(r"[A-Za-z0-9_-]+:p\d{4,}:b\d{4,}", json.dumps(draft,ensure_ascii=False)))
        dangling = cited - audit_citations(args.document, [*quotes, *embedded_passages(draft)])
        if dangling:
            raise ValueError(f"unresolved block ids: {sorted(dangling)}")
    write_json(args.result,draft)
    print(f"Published {args.result}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"case_result: {exc}")
