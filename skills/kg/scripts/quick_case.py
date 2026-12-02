"""Publish a real graph and query checkpoint from an appendable JSONL reading journal."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from build import build, read, write
from index_case import collect, publish_files
from passages import browse
from query import Graph, answer
from run_case import FILES, contract_errors, render_result


def citations(at, rows):
    if not isinstance(at, list) or not at:
        raise ValueError("at needs [ref,quote], [source_id,paragraph_id,quote], or a list of these")
    if isinstance(at[0], list):
        return [span for spec in at for span in citations(spec, rows)]
    if len(at) == 2:
        candidates = [r for r in rows if r.get("ref") == at[0]]
    elif len(at) == 3:
        candidates = [r for r in rows if (r["source_id"],r["paragraph_id"]) == tuple(at[:2])]
    else:
        raise ValueError("invalid citation length")
    quote = at[-1]
    if not isinstance(quote,str) or not quote.strip():
        raise ValueError("supply the original words as a nonempty quotation")
    for r in candidates:
        if quote in r["text"]:
            return [dict(source_id=r["source_id"], paragraph_id=r["paragraph_id"],quote=quote)]
    raise ValueError("quote does not occur in a single indicated excerpt: " + repr(at[:-1]))


def endpoint(spec, nodes, spans):
    if isinstance(spec,str):
        if spec not in nodes:
            raise ValueError("define node first: "+spec)
        return spec
    if not isinstance(spec,list) or len(spec) not in (3,4):
        raise ValueError("define an endpoint as [id,label,type,optional aliases]")
    key,label,kind = spec[:3]
    if not all(isinstance(s,str) and s.strip() for s in (key,label,kind)):
        raise ValueError("id, label, and type must be nonempty strings")
    names = spec[3] if len(spec)==4 else []
    if not isinstance(names,list) or any(not isinstance(x,str) for x in names):
        raise ValueError("aliases must be an array of names")
    previous = nodes.setdefault(key,dict(id=key,label=label,type=kind,aliases=[],evidence=[]))
    if previous["label"] != label or previous["type"] != kind:
        raise ValueError("conflicting definition for "+key)
    for field,values in (("aliases",names), ("evidence",spans)):
        for v in values:
            if v not in previous[field]:
                previous[field].append(v)
    return key


def add_branch(row, groups):
    qid = str(row["q"])
    start = row["start"]
    if isinstance(start,str):
        start = {"id":start}
    if "steps" in row:
        if "rel" in row:
            raise ValueError("choose rel or steps")
        allowed = {"q","start","steps","question"}
        steps = row["steps"]
    else:
        filters = ("direction","polarity","mode","source_id","scope","node_id")
        allowed = {"q","start","rel","question",*filters}
        steps = [dict(relation=row["rel"], direction="out")]
        steps[0].update({k:row[k] for k in filters if k in row})
    if set(row)-allowed:
        raise ValueError("unsupported query fields: "+str(sorted(set(row)-allowed)))
    branch = dict(id=qid, question=row.get("question",""),start=start,steps=steps)
    if branch not in groups[qid]:
        groups[qid].append(branch)


def journal(path, rows, sources):
    nodes, edges = {}, []
    draft = dict(alignment=[],uncertainty=[],sources=sources,changes=[])
    groups = defaultdict(list)
    template = None
    for line,raw in enumerate(path.read_text("utf-8-sig").splitlines(),1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
            if not isinstance(row,dict):
                raise ValueError("expected object")
            if "s" in row or "node" in row:
                spans = citations(row["at"],rows)
                if "node" in row:
                    if set(row) != {"node","at"}:
                        raise ValueError("node record expects node and at")
                    endpoint(row["node"],nodes,spans)
                    continue
                subject = endpoint(row["s"],nodes,spans)
                target = endpoint(row["t"],nodes,spans)
                if "extra" in row and not isinstance(row["extra"],dict):
                    raise ValueError("extra must be an object of scientific qualifiers")
                extra = row.get("extra",{})
                allowed = {"s","r","t","at","id","polarity","mode","scope","extra","for"}
                if set(row)-allowed or set(extra) & {"id","evidence","source","target","relation","mode","polarity","scope"}:
                    raise ValueError("unexpected fact field or qualifier overwrites claim structure")
                edge = dict(extra,id=row.get("id","e"+str(line)),source=subject,relation=row["r"],target=target,
                            polarity=row.get("polarity","positive"),mode=row.get("mode","direct"),
                            scope=row.get("scope",""),evidence=spans)
                edges.append(edge)
                qids = row.get("for",[])
                for qid in qids if isinstance(qids,list) else [qids]:
                    query = dict(q=qid,start=subject,rel=row["r"],polarity=edge["polarity"],mode=edge["mode"],scope=edge["scope"])
                    source_ids = {s["source_id"] for s in spans}
                    if len(source_ids)==1:
                        query["source_id"] = next(iter(source_ids))
                    add_branch(query,groups)
            elif "q" in row:
                add_branch(row,groups)
            elif set(row) == {"unknown"} or set(row) == {"alignment"}:
                unknown = "unknown" in row
                item = dict(row["unknown" if unknown else "alignment"])
                if "at" in item:
                    item["checked_context" if unknown else "evidence"] = citations(item.pop("at"),rows)
                if unknown:
                    item["status"] = "unknown"
                    item["sources_checked"] = sorted({e["source_id"] for e in item.get("checked_context",[])})
                draft["uncertainty" if unknown else "alignment"].append(item)
            elif set(row) == {"result"}:
                template = row["result"]
            else:
                raise ValueError("unrecognized journal row")
        except (TypeError,KeyError,ValueError) as exc:
            raise ValueError("journal line %d: %s" % (line,exc)) from exc
    if not nodes:
        raise ValueError("record at least one sourced scientific node to publish a checkpoint")
    return dict(draft,nodes=list(nodes.values()),edges=edges), groups,template


def supported(branch):
    if branch["status"] in ("ok","ambiguous","opposite_only","mixed_evidence"):
        return True
    return branch["status"]=="unknown" and bool(branch["boundary_notes"])


def facts(branches, graph):
    """Create readable answer rows only from nodes and hops actually returned by the graph."""
    found = {}
    def describe(n):
        return {k:n[k] for k in ("id","label","type")}
    def add(hop,role):
        key = (role,hop["edge_id"])
        found[key] = dict(hop,source_label=graph.nodes[hop["source"]]["label"],
                          target_label=graph.nodes[hop["target"]]["label"],role=role)
    for b in branches:
        for m in b["matches"]:
            for path in m["paths"]:
                if not path:
                    n=m["node"]
                    found["node",n["id"]] = dict(describe(n),evidence=n["evidence"])
                for hop in path:
                    add(hop,"returned claim")
        for n in b.get("candidates",[]):
            found["candidate",n["id"]] = dict(describe(n),role="ambiguous candidate",evidence=n["evidence"])
        for other in b.get("opposing_evidence",[]):
            add(other["edge"],"opposite assertion")
        for note in b.get("boundary_notes",[]):
            found["boundary",json.dumps(note,sort_keys=True)] = note
    return list(found.values())


def get_questions(case, groups):
    known = {}
    for pos,q in enumerate(case.get("questions",[]),1):
        if isinstance(q,str):
            known["Q"+str(pos)] = q
        elif isinstance(q,dict):
            key = str(q.get("id",q.get("question_id","Q"+str(pos))))
            if key in known:
                raise ValueError("duplicate case question "+key)
            known[key] = q.get("question") or q.get("text") or ""
    for qid,branches in groups.items():
        known.setdefault(qid,branches[0].get("question") or qid)
    return known


def summary(items):
    lines = []
    for item in items:
        if "target_label" in item:
            extras = [item["polarity"],item["mode"]]
            if item.get("scope"):
                extras.append(item["scope"])
            if item["role"] == "opposite assertion":
                extras.append(item["role"])
            structure = {"id","edge_id","source","source_label","relation","target","target_label","direction",
                         "mode","polarity","scope","role","evidence"}
            for key,value in item.items():
                if key not in structure:
                    extras.append(key+"="+json.dumps(value,ensure_ascii=False))
            lines.append("%s — %s → %s (%s)" % (item["source_label"],item["relation"],item["target_label"],", ".join(extras)))
        elif "reason" in item:
            lines.append(item["reason"])
        elif "label" in item:
            lines.append(item["label"]+" ("+item["type"]+")")
    return lines


def execute(case, groups, data, issues):
    graph = Graph(data)
    results = []
    for qid,text in get_questions(case,groups).items():
        branches = []
        for q in groups.get(qid,[]):
            try:
                b = answer(graph,dict(q,question=text))
            except (ValueError,TypeError,KeyError,AttributeError) as exc:
                b = dict(id=qid,question=text,status="invalid",reason=str(exc),matches=[],truncated=False)
            branches.append(b)
        if not branches:
            state = "pending"
        elif not all(supported(b) for b in branches):
            state = "incomplete"
        elif len(branches)==1:
            state = branches[0]["status"]
        elif all(b["status"]=="unknown" for b in branches):
            state = "unknown"
        else:
            state = "answered"
        if state in ("pending","incomplete"):
            issues.append(qid+": "+state)
        values = facts(branches,graph)
        results.append(dict(id=qid,question=text,status=state,summary=summary(values),answer=values,branches=branches))
    if sum(bool(r["branches"]) for r in results)<3:
        issues.append("fewer than three distinct scientific questions executed")
    return results


def default_result(schema, ctx):
    """Bind recognizable fields by name. Leave unsupported fields for explicit mapping."""
    aliases = {"graph_file":"graph_file","queries_file":"queries_file","case_id":"case_id","status":"status",
               "answers":"answers","queries":"answers","sources":"sources","provenance":"sources",
               "uncertainties":"uncertainty","uncertainty":"uncertainty","alignment":"alignment",
               "alignments":"alignment","changes":"changes","issues":"issues","limitations":"issues",
               "nodes":"nodes","edges":"edges","graph":"graph","artifacts":"artifacts"}
    def bind(fields):
        output = {}
        for key,desc in fields.items():
            if isinstance(desc,dict) and "properties" in desc and key not in ("graph",):
                output[key] = bind(desc["properties"])
            elif key in aliases:
                output[key] = ctx[aliases[key]]
        return output
    if isinstance(schema,dict):
        props = schema.get("properties",schema.get("fields",schema.get("required_fields",schema.get("required",schema))))
    else:
        props = schema
    if isinstance(props,list):
        props = {k:{} for k in props if isinstance(k,str)}
    output = bind(props) if isinstance(props,dict) else {}
    if not output:
        output=dict(status=ctx["status"], answers=ctx["answers"],sources=ctx["sources"],issues=ctx["issues"])
    return output


def publish(inp, log, dest, final):
    rows, meta = collect(inp)
    case = read(inp/"case.json")
    draft, groups, template = journal(log,rows,meta["sources"])
    dest.mkdir(parents=True,exist_ok=True)
    if any((dest/n).resolve() == log.resolve() for n in FILES):
        raise ValueError("journal and outputs must be separate")
    with TemporaryDirectory(dir=dest,prefix=".kg-quick-") as tmp:
        stage = Path(tmp)
        graph = build(rows,draft)
        write(stage/"graph.json",graph)
        data = read(stage/"graph.json")
        issues = []
        if data["validation"]["rejected"]:
            issues.append("check graph.validation.rejected")
        coverage = data["validation"]["coverage"]
        if len(coverage)<2 or not all(c["nodes"] and c["edges"] for c in coverage.values()):
            issues.append("need supported nodes and edges from both papers")
        results = execute(case,groups,data,issues)
        write(stage/"queries.json",{"answers":results})
        if not final:
            issues.append("checkpoint; review all requested branches before running --final")
        schema = case.get("output_contract",{})
        props = schema.get("properties",{}) if isinstance(schema,dict) else {}
        desc = props.get("status",{})
        statuses = desc.get("enum",[]) if isinstance(desc,dict) else []
        success = "complete" if "complete" in statuses else "success"
        ctx = dict(case_id=case["case_id"],graph=data,nodes=data["nodes"],edges=data["edges"],sources=data["sources"],
                   answers=results,alignment=data["alignment"],uncertainty=data["uncertainty"],changes=data["changes"],
                   issues=issues,graph_file="graph.json",queries_file="queries.json",artifacts=["graph.json","queries.json"])
        def mapped():
            ctx["status"] = "partial" if issues else success
            obj = default_result(schema,ctx) if template is None else render_result(template,ctx)
            obj["case_id"] = ctx["case_id"]
            if issues and obj.get("status") in ("success","complete"):
                obj["status"] = "partial"
            return obj
        result = mapped()
        errors = contract_errors(case,result)
        if errors:
            issues.extend(errors)
            if template is None:
                issues.append("add a result mapping row for unresolved contract fields")
            result = mapped()
        write(stage/"result.json",result)
        check = dict(case_id=case["case_id"],status=ctx["status"],issues=issues,
                     contract_issues=contract_errors(case,read(stage/"result.json")),
                     executed=sum(bool(r["branches"]) for r in results),questions=len(results),
                     graph_file="graph.json",queries_file="queries.json",source_warnings=meta["warnings"])
        write(stage/"validation.json",check)
        publish_files(stage,dest,FILES,".kg-publish-lock")
    print(json.dumps(check,ensure_ascii=True))
    return 2 if issues else 0


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("input_dir",type=Path)
    p.add_argument("journal",type=Path,nargs="?")
    p.add_argument("output_dir",type=Path,nargs="?")
    p.add_argument("--list",action="store_true",help="print indexed refs, IDs and original passages")
    p.add_argument("--terms",nargs="+",default=[],help="rank listed passages by term matches")
    p.add_argument("--source",help="list only one paper")
    p.add_argument("--limit",type=int,default=12,help="maximum excerpts listed per paper")
    p.add_argument("--final",action="store_true",help="request a final status after checking question coverage")
    a=p.parse_args()
    try:
        if a.list:
            rows,meta=collect(a.input_dir)
            if a.limit < 1:
                p.error("--limit must be positive")
            print(json.dumps(browse(rows,a.terms,a.source,a.limit,0),ensure_ascii=False,indent=2))
        elif a.journal and a.output_dir:
            raise SystemExit(publish(a.input_dir,a.journal,a.output_dir,a.final))
        else:
            p.error("supply journal and output directory, or use --list")
    except (ValueError,KeyError,AttributeError,TypeError,IndexError,OSError) as exc:
        p.exit(2, "quick case error: %s\n" % exc)
