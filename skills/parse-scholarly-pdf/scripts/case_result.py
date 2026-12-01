"""Inspect the supplied case and publish a contract-checked result atomically."""
import argparse
import json
import math
from pathlib import Path
import re
import sys
import zipfile
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from find_evidence import condition_pairs, lookup_cells, search_form
from layout import join_words

from parse_pdf import write_json


def load(path):
    def reject_nonfinite(value):
        raise ValueError(f"{path.name} contains a non-JSON number: {value}")
    return json.loads(path.read_text(encoding="utf-8-sig"),parse_constant=reject_nonfinite)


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


def shape(data, schema, path="$", root=None):
    if root is None:
        root=schema
    if schema is False:
        raise ValueError(f"{path} forbidden by schema")
    if not isinstance(schema, dict):
        return
    if "$ref" in schema:
        target=schema["$ref"]
        if not isinstance(target,str) or not target.startswith("#/"):
            raise ValueError("install jsonschema for non-local schema references")
        resolved=root
        for part in target[2:].split("/"):
            resolved=resolved[part.replace("~1","/").replace("~0","~")]
        shape(data,resolved,path,root)
    for branch in schema.get("allOf",[]):
        shape(data,branch,path,root)
    for keyword in ("oneOf","anyOf"):
        if keyword in schema:
            count=0
            for branch in schema[keyword]:
                try:
                    shape(data,branch,path,root)
                except ValueError:
                    continue
                count+=1
            if count==0 or (keyword=="oneOf" and count!=1):
                raise ValueError(f"{path} does not satisfy {keyword}")
    types = schema.get("type", [])
    types = [types] if isinstance(types, str) else types
    actual = ("null" if data is None else "boolean" if isinstance(data,bool) else "integer" if isinstance(data,int)
              else "number" if isinstance(data,float) else "array" if isinstance(data,list)
              else "object" if isinstance(data,dict) else "string")
    if types and actual not in types and not (actual == "integer" and "number" in types):
        raise ValueError(f"{path} must be {types}, got {actual}")
    if "enum" in schema and data not in schema["enum"]:
        raise ValueError(f"{path} outside enumerated values")
    if "const" in schema and data!=schema["const"]:
        raise ValueError(f"{path} differs from constant")
    if isinstance(data,str):
        if not schema.get("minLength",0)<=len(data)<=schema.get("maxLength",len(data)):
            raise ValueError(f"{path} has invalid text length")
        if "pattern" in schema and not re.search(schema["pattern"],data):
            raise ValueError(f"{path} does not match {schema['pattern']}")
    if type(data) in (int,float):
        if data<schema.get("minimum",data) or data>schema.get("maximum",data):
            raise ValueError(f"{path} outside numeric bounds")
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
            shape(data[key], props[key], path+"."+key,root)
        if isinstance(schema.get("additionalProperties"),dict):
            for key in extra:
                shape(data[key],schema["additionalProperties"],path+"."+key,root)
        for pattern, child_schema in patterns.items():
            for key in data:
                if re.search(pattern,key):
                    shape(data[key],child_schema,path+"."+key,root)
    if isinstance(data,list):
        if len(data)<schema.get("minItems",0) or len(data)>schema.get("maxItems",len(data)):
            raise ValueError(f"{path} has an invalid number of items")
        for i,item in enumerate(data):
            shape(item, schema.get("items",{}), f"{path}[{i}]",root)


def contains_quote(quote, text):
    needle=" ".join(quote.split())
    haystack=" ".join(text.split())
    if re.fullmatch(r"[+−-]?\d+(?:[.,]\d+)?",needle):
        return re.search(r"(?<![\d.−+-])"+re.escape(needle)+r"(?!\d|[.,]\d)",haystack) is not None
    return needle in haystack


def quote_in_box(quote, block, box):
    if (not isinstance(box,list) or len(box)!=4 or
            any(type(v) not in (int,float) or not math.isfinite(v) for v in box)):
        return False
    x,y,r,d=box
    if r<=x or d<=y:
        return False
    def includes(raw):
        return raw[0]>=x-.65 and raw[1]>=y-.65 and raw[2]<=r+.65 and raw[3]<=d+.65
    if includes(block["bbox"]) and contains_quote(quote,block.get("text","")):
        return True
    for c in block.get("cells",[]) or [c for row in block.get("unruled_rows_candidate",[]) for c in row]:
        if c.get("bbox") and includes(c["bbox"]) and contains_quote(quote,c.get("text") or ""):
            return True
    fragments=[]
    for line in block.get("lines",block.get("source_lines",[])):
        if includes(line["bbox"]):
            fragments.append(line["text"])
        else:
            words=[w for w in line["words"] if includes(w["bbox"])]
            if words:
                fragments.append(join_words(words))
    return contains_quote(quote," ".join(fragments))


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
                    if not any(contains_quote(item["quote"],t) for t in passages):
                        raise ValueError(f"quoted text absent at the supplied location: {b['id']}")
                    if "bbox" in item and not quote_in_box(item["quote"],b,item["bbox"]):
                        raise ValueError(f"quote differs from text inside the cited coordinates: {b['id']}")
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
        elif (isinstance(value.get("block"),str) and "physical_page" in value and
              isinstance(value.get("quote"),str)):
            yield value
        else:
            for child in value.values():
                yield from embedded_passages(child)
    elif isinstance(value,list):
        for child in value:
            yield from embedded_passages(child)


def field_value(draft, ptr):
    if not isinstance(ptr,str) or not ptr.startswith("/"):
        raise ValueError("claim field must be an absolute JSON pointer")
    current=draft
    for raw in ptr[1:].split("/"):
        key=raw.replace("~1","/").replace("~0","~")
        if isinstance(current,list) and re.fullmatch(r"0|[1-9]\d*",key) and int(key)<len(current):
            current=current[int(key)]
        elif isinstance(current,dict) and key in current:
            current=current[key]
        else:
            raise ValueError(f"{ptr} absent in draft")
    return current


def check_artifacts(draft, pointers, directory, result_path):
    """Verify the actual files named by a case's answer fields before publication."""
    directory=directory.resolve()
    office={".docx":"word/document.xml",".pptx":"ppt/presentation.xml",".xlsx":"xl/workbook.xml"}
    for ptr in pointers:
        value=field_value(draft,ptr)
        paths=value if isinstance(value,list) else [value]
        if not paths or not all(isinstance(v,str) and v.strip() for v in paths):
            raise ValueError(f"{ptr} must give a file path or nonempty path list")
        for filename in paths:
            path=(directory/filename).resolve()
            if not path.is_relative_to(directory) or path==result_path.resolve():
                raise ValueError(f"{ptr} must identify a separate deliverable inside the result directory")
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f"{ptr}: missing or empty deliverable {filename}")
            suffix=path.suffix.lower()
            if suffix in office:
                with zipfile.ZipFile(path) as z:
                    if not {"[Content_Types].xml",office[suffix]}<=set(z.namelist()) or z.testzip():
                        raise ValueError(f"{ptr}: incomplete Office document {filename}")
            elif suffix in {".pdf",".png"}:
                signature=b"%PDF-" if suffix==".pdf" else b"\x89PNG\r\n\x1a\n"
                with path.open("rb") as src:
                    if src.read(len(signature))!=signature:
                        raise ValueError(f"{ptr}: unexpected {suffix} file header {filename}")
            elif suffix==".json":
                load(path)


def printed_field(item, doc_tables, *, empty=False):
    if not isinstance(item,dict):
        raise ValueError("expected table source with table, row and columns")
    columns=item.get("columns")
    if (not isinstance(columns,list) or not columns or not all(isinstance(s,str) and s.strip() for s in columns)
            or not all(isinstance(item.get(k),str) and item[k].strip() for k in ("table","row"))):
        raise ValueError("table source needs table, row, and columns")
    where=item.get("where",[])
    if not isinstance(where,list):
        raise ValueError("claim where must be an array of column=value strings")
    tables=[t for doc,ts in doc_tables if not item.get("document_id") or item["document_id"]==doc for t in ts]
    matches=list(lookup_cells(tables,search_form(item["row"]),[search_form(s) for s in columns],
                              item["table"],condition_pairs(where),item.get("row_group")))
    if len(matches)!=1:
        raise ValueError(f"{len(matches)} matching cells; specify document, table, row and full header path")
    hit=matches[0];cell=hit["cell"]
    if empty:
        region=cell.get("region") or {}
        if (cell["status"]!="no_observed_text" or cell["text"] is not None or not region.get("bbox")
                or not hit["row_label"]["sources"] or not all(h.get("sources") for h in hit["column_labels"])
                or ("physical_page" in item and region.get("physical_page")!=item["physical_page"])):
            raise ValueError("blank field has no unique positioned empty metric slot")
        return None,hit
    if cell["status"]!="observed" or not cell["sources"]:
        raise ValueError("no observed value in the cell")
    if "physical_page" in item and item["physical_page"] not in {s["physical_page"] for s in cell["sources"]}:
        raise ValueError("physical page differs from indexed cell")
    value=cell["text"].strip()
    component=item.get("component")
    if component is not None:
        pair=re.fullmatch(r"\s*([^±]+?)\s*±\s*([^±]+?)\s*",value)
        if not pair or component not in {"estimate","uncertainty"}:
            raise ValueError("estimate/uncertainty needs a unique explicit ± pair in print")
        value=pair[1 if component=="estimate" else 2]
    return value, hit


def as_number(value):
    if type(value) not in (str,int,float):
        raise ValueError("comparison needs numeric fields")
    normalized=str(value).strip().replace("−","-")
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?",normalized):
        raise ValueError(f"not a single reported number: {value}")
    return Decimal(normalized)


def observed_labels(item,doc_tables):
    name=item.get("table")
    col=item.get("label_column")
    contains=item.get("contains","")
    if not name or type(col)!=int or col<=0 or not isinstance(contains,str):
        raise ValueError("row_labels needs a table, a 1-based label_column and optional literal contains")
    tables=[t for doc,ts in doc_tables if not item.get("document_id") or item["document_id"]==doc
            for t in ts if name in (t["id"],t.get("label"))]
    if len(tables)!=1:
        raise ValueError("row_labels needs exactly one indexed table")
    t=tables[0]
    if item.get("physical_page") is not None and {x["page"] for x in t["parts"]}!={item["physical_page"]}:
        raise ValueError("row_labels scope differs from the table's physical pages")
    labels=[];seen=set()
    for row in t["rows"][t["header_rows"]:]:
        for c in row:
            if not c["col"]<=col<c["col"]+c["colspan"]:
                continue
            if c["status"]!="observed" or not c.get("sources"):
                raise ValueError("unobserved row label in table scope; inspect the original")
            seen.update(range(c["row"],c["row"]+c["rowspan"]))
            if search_form(contains) in search_form(c["text"]):
                labels.append(c["text"])
    if not labels or seen!=set(range(t["header_rows"]+1,t["nrows"]+1)):
        raise ValueError("insufficient observed label coverage to verify this table scope")
    return labels


def verify_table_fields(draft, indexes, claims):
    """Check the actual draft field at a JSON pointer against a unique source cell."""
    if not isinstance(claims,list) or not claims:
        raise ValueError("--claims expects a nonempty array of table-field checks")
    doc_tables = []
    for index in indexes:
        doc = load(index)
        if doc.get("tables", {}).get("json"):
            doc_tables.append((doc["document_id"],load(index.parent / doc["tables"]["json"])["tables"]))
    for item in claims:
        if not isinstance(item,dict):
            raise ValueError("invalid table claim")
        ptr=item.get("field")
        actual=field_value(draft,ptr)
        op=item.get("operation","printed")
        if op=="empty_cell":
            printed_field(item,doc_tables,empty=True)
            if actual is not None:
                raise ValueError(f"{ptr}: empty metric cell requires null")
            continue
        if op in {"row_labels","missing_row"}:
            labels=observed_labels(item,doc_tables)
            listed=actual if op=="row_labels" else field_value(draft,item.get("observed_field"))
            if listed!=labels:
                raise ValueError(f"{ptr}: listed labels differ from the complete indexed table scope")
            if op=="missing_row":
                target=item.get("target_label")
                canon=lambda label:re.sub(r"\s*([=()])\s*",r"\1",search_form(label))
                if not isinstance(target,str) or not target.strip() or not item.get("contains") or canon(item["contains"]) not in canon(target):
                    raise ValueError(f"{ptr}: target_label must fall within the explicit contains scope")
                if canon(target) in {canon(label) for label in labels} or actual is not None:
                    raise ValueError(f"{ptr}: missing_row requires a null value and an absent literal row label")
            continue
        if op!="printed":
            if op not in {"difference","ratio","relative_change_pct"}:
                raise ValueError(f"{ptr}: unsupported operation {op}")
            a=as_number(printed_field(item.get("left"),doc_tables)[0])
            b=as_number(printed_field(item.get("right"),doc_tables)[0])
            if op=="difference":
                result=a-b
            else:
                if b==0:
                    raise ValueError(f"{ptr}: right-hand denominator is zero")
                result=a/b if op=="ratio" else (a-b)*100/b
            if "decimals" in item:
                d=item["decimals"]
                if type(d)!=int or not 0<=d<=12:
                    raise ValueError(f"{ptr}: decimals must be between 0 and 12")
                result=result.quantize(Decimal(1).scaleb(-d),rounding=ROUND_HALF_UP)
            if as_number(actual)!=result:
                raise ValueError(f"{ptr}: answer differs from {op} of the two printed operands")
            continue
        printed,hit=printed_field(item,doc_tables)
        if type(actual) in (int,float):
            try:
                equal = Decimal(str(actual)) == Decimal(printed.replace("−","-"))
            except InvalidOperation:
                equal = False
        else:
            equal = isinstance(actual,str) and " ".join(actual.split())==" ".join(printed.split())
        if not equal:
            raise ValueError(f"{ptr}: answer differs from printed cell at {hit['table']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inspect", "start", "publish"))
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--result", type=Path, default=Path("/app/output/result.json"))
    parser.add_argument("--draft", type=Path)
    parser.add_argument("--document", type=Path, action="append", default=[])
    parser.add_argument("--quotes", type=Path, help="optional JSON array of literal source quotations to check")
    parser.add_argument("--claims", type=Path, help="check draft fields against named rows and column paths")
    parser.add_argument("--artifact", action="append", default=[], metavar="JSON_POINTER",
                        help="check files named by a draft field, relative to the final result directory; repeat as needed")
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
    check_artifacts(draft,args.artifact,args.result.parent,args.result)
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
