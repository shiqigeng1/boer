"""Bind a curated draft, optionally export and query RDF, then deliver the case JSON."""
import argparse
from datetime import datetime, timezone
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from bind import bind
from deliver import deliver, read_json, write_result
from rdf_export import render
from quantities import quantities
from queries import EVIDENCE_QUERY, QUANTITIES_QUERY
from materials import stage_sources
from replay import sha, verify


def rdf_files(bound, directory, creator, fmt):
    directory.mkdir()
    ext = "trig" if fmt == "trig" else "nq"
    issues, graphs = [], {}
    for index, claim in enumerate(bound["claims"], 1):
        path = directory / f"claim-{index:03}.{ext}"
        try:
            graph = render(bound, claim, creator, fmt)
        except (KeyError, TypeError, ValueError) as exc:
            issues.append({"claim_id": claim["id"], "reason": "RDF export: " + str(exc)})
            continue
        path.write_text(graph, encoding="utf-8")
        graphs[path] = claim["id"]
    if not graphs:
        return issues, {}
    (directory / "evidence.rq").write_bytes(EVIDENCE_QUERY.encode("utf-8"))
    try:
        from readback import check
    except ImportError as exc:
        issues.append({"reason": f"RDF written; parser/query unavailable ({exc})."})
        return issues, {}
    rows, checked = [], []
    for graph in graphs:
        try:
            rows.extend(check(graph, bound))
            checked.append(graph)
        except (ValueError, KeyError, TypeError) as exc:
            issues.append({"artifact": graph.name, "claim_id": graphs[graph], "reason": "RDF readback: " + str(exc)})
    write_result(directory / "query-results.json", rows)
    read_ids = {row["id"] for row in rows}
    if any(claim.get("quantities") and claim["id"] in read_ids for claim in bound["claims"]):
        from rdflib import Dataset
        (directory / "quantities.rq").write_bytes(QUANTITIES_QUERY.encode("utf-8"))
        combined = Dataset()
        for graph in checked:
            combined.parse(graph, format=fmt)
        table = combined.query(QUANTITIES_QUERY)
        if not len(table):
            raise ValueError("numeric evidence query returned no bindings")
        (directory / "quantities.srj").write_bytes(table.serialize(format="json"))
    return issues, {graphs[path]: (Path(directory.name) / path.name).as_posix() for path in checked}


def run(args):
    started = datetime.now(timezone.utc)
    clock = time.monotonic()
    case = read_json(args.case)
    draft = read_json(args.draft)
    if type(draft.get("case_id")) != type(case["case_id"]) or draft["case_id"] != case["case_id"]:
        raise ValueError("draft has the wrong case_id")
    args.work.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="nanopub-", dir=args.work))
    print(f"Working files: {work}", file=sys.stderr)
    bound = bind(args.draft)
    kept = []
    for claim in bound["claims"]:
        try:
            list(quantities(claim, claim["review_flags"]))
            kept.append(claim)
        except ValueError as exc:
            bound["issues"].append({"id": claim["id"], "reason": str(exc)})
    bound["claims"] = kept
    if bound["issues"]:
        bound["binding_status"] = "partial" if kept else "no_verified_claims"
    write_result(work / "bound.json", bound)
    issues = list(bound["issues"])
    coverage = draft.get("targets", [])
    if not isinstance(coverage, list):
        raise ValueError("draft.targets must be a list")
    present = {claim["id"] for claim in bound["claims"]}
    for target in coverage:
        if not isinstance(target, dict) or not isinstance(target.get("target"), str):
            raise ValueError("each targets entry needs a target description")
        ids = target.get("claim_ids", [])
        if not isinstance(ids, list) or not all(isinstance(cid, str) for cid in ids):
            raise ValueError("target.claim_ids must be an array of claim IDs")
        if not ids or not set(ids) <= present:
            issues.append({"target": target["target"], "reason": target.get("reason") or
                           "Requested finding has no complete set of bound claims."})
    evidence = []
    for claim in bound["claims"]:
        review = claim.get("review")
        if claim.get("review_flags") and not (isinstance(review, str) and review.strip()):
            issues.append({"claim_id": claim["id"], "review_needed": claim["review_flags"]})
        evidence.extend({**ref, "claim_id": claim["id"]} for ref in claim["evidence"])
    if not bound["claims"] and not issues:
        issues.append({"reason": "No supported claims in the draft."})
    uncertainties = draft.get("uncertainty", [])
    if not isinstance(uncertainties, list):
        raise ValueError("draft.uncertainty must be a list")
    assets = []
    queried = {}
    rdf_issues = []
    changes = ["Bound curated statements to material-file quotations and character spans."]
    if args.rdf and bound["claims"]:
        name = work.name + "-rdf"
        directory = work / name
        rdf_issues, queried = rdf_files(bound, directory, args.creator, args.rdf)
        issues.extend(rdf_issues)
        changes.append("Attempted named-graph export for each supported assertion.")
        if queried:
            changes.append("Parsed exported datasets and executed the evidence SELECT; see issues for exceptions.")
        assets = [f"{name}/{p.name}" for p in sorted(directory.iterdir())]
    rdf_assets = assets
    confirmed = []
    source_index = None
    if evidence:
        source_dir = work / (work.name + "-sources")
        confirmed, source_index = stage_sources(bound, args.draft.parent, source_dir, getattr(args, "source_mode", "auto"))
        source_path = source_dir / "source-index.json"
        assets = rdf_assets + [source_path.relative_to(work).as_posix()]
        changes.append("Bundled source texts or located context windows with raw-byte digests for offline replay.")
    default = {"case_id": case["case_id"], "status": "partial" if issues else "success",
               "assertions": bound["claims"], "sources": confirmed, "evidence": evidence,
               "uncertainty": uncertainties + issues, "changes": changes, "artifacts": assets}
    if coverage:
        default["coverage"] = coverage
    by_name = {Path(rel).name: rel for rel in rdf_assets}
    files = {"graphs": [p for p in rdf_assets if Path(p).suffix in {".trig", ".nq"}]}
    for key, filename in [("evidence_query", "evidence.rq"), ("evidence_results", "query-results.json"),
                          ("quantity_query", "quantities.rq"), ("quantity_results", "quantities.srj")]:
        if filename in by_name:
            files[key] = by_name[filename]
    mapping = args.map
    if mapping is None and "output_map" in draft:
        mapping = work / "output-map.json"
        write_result(mapping, draft["output_map"])
    if mapping:
        # Case-specific decisions are supplied by the reader; the engine never infers
        # an answer from a field label. Only keys selected by the projection are delivered.
        default["case_fields"] = draft.get("case_fields", {})
        if not isinstance(default["case_fields"], dict):
            raise ValueError("case_fields must be an object with case-specific answers")
        default["files"] = dict(files)
        if source_index is not None:
            default["source_index"] = source_path.relative_to(work).as_posix()
        if args.method_log:
            default["files"]["method_log"] = "method-log.md"
    write_result(work / "payload.json", default)
    staging = work / "result.json"
    inspection = deliver(argparse.Namespace(case=args.case, payload=work / "payload.json", map=mapping,
                         output=staging, check_only=False, artifact=[]))
    if args.method_log:
        end = datetime.now(timezone.utc)
        lines = ["# Local extraction log", "",
                 f"Case ID: {case['case_id']}", f"Program start (UTC): {started.isoformat()}",
                 f"Workspace result written (UTC): {end.isoformat()}", f"Program seconds: {time.monotonic()-clock:.3f}",
                 f"Supported assertions: {len(bound['claims'])}", f"Output status: {default['status']}",
                 f"Generated RDF-related artifacts: {len(rdf_assets)}", "", "## Reader-supplied session information", ""]
        details = draft.get("method", {})
        for field in ("first_input_read", "commands_before_generation", "self_checks", "retries", "human_repairs"):
            value = details.get(field) if isinstance(details, dict) else None
            lines.append(f"- {field}: {json.dumps(value, ensure_ascii=False) if value is not None else 'not recorded'}")
        (work / "method-log.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if source_index is not None:
        source_index["rdf"] = files
        if args.rdf:
            source_index["rdf_coverage"] = {"verified_graphs": queried,
                "bound_claims_missing_verified_rdf": sorted(present - queried.keys()), "issues": rdf_issues}
        source_index["delivery_sha256"] = {rel: sha((work / rel).read_bytes()) for rel in ["result.json", *rdf_assets]}
        write_result(source_path, source_index)
        (source_dir / "index-sha256.txt").write_text(sha(source_path.read_bytes()) + "\n", encoding="ascii")
        verify(source_path)
    args.output.mkdir(parents=True, exist_ok=True)
    final = args.output / "result.json"
    if final.exists():
        old = read_json(final)
        if old.get("case_id") != case["case_id"]:
            raise ValueError(f"Output belongs to another case. This run is available at {staging}.")
        status_fields = {"status", "run_status"}
        if mapping:
            status_fields.update(k for k, pointer in read_json(mapping).items() if pointer == "/status")
        if any(old.get(key) == "success" for key in status_fields) and issues and not args.replace_with_partial:
            raise ValueError(f"Partial retry retained at {staging}; previous successful result preserved. "
                             "Use --replace-with-partial if the previous result needs correction.")
    if rdf_assets:
        shutil.copytree(directory, args.output / name)
    if source_index is not None:
        shutil.copytree(source_dir, args.output / source_dir.name)
    if args.method_log:
        temp_log = args.output / (work.name + ".log.tmp")
        shutil.copyfile(work / "method-log.md", temp_log)
        temp_log.replace(args.output / "method-log.md")
    write_result(final, read_json(staging))
    print(json.dumps({"result": str(final), "status": default["status"], "claims": len(bound["claims"]),
                      "issues": issues, "contract_review": inspection["manual_review"],
                      "bound": str(work / "bound.json"),
                      "source_index": str(args.output / source_path.relative_to(work)) if source_index is not None else None},
                     ensure_ascii=True))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case", type=Path)
    p.add_argument("draft", type=Path)
    p.add_argument("--work", type=Path, default=Path("/app/work"))
    p.add_argument("--output", type=Path, default=Path("/app/output"), help="delivery directory")
    p.add_argument("--map", type=Path, help="optional top-level field projection; see deliver.py")
    p.add_argument("--rdf", choices=["trig", "nquads"], help="also deliver named graphs, query and bindings")
    p.add_argument("--creator", help="actual nanopublication curator, required for RDF")
    p.add_argument("--replace-with-partial", action="store_true", help="replace a prior success with this reviewed partial result")
    p.add_argument("--method-log", action="store_true", help="write measured program timing and reader-supplied method details")
    p.add_argument("--source-mode", choices=["auto", "full", "excerpts"], default="auto",
                   help="auto keeps UTF-8 working texts up to 16 KiB whole and transfers larger texts as context windows")
    args = p.parse_args()
    if args.rdf and not (args.creator or "").strip():
        p.error("--rdf requires --creator")
    try:
        run(args)
    except (ValueError, KeyError, TypeError, OSError) as err:
        p.exit(1, f"Delivery incomplete: {err}\n")
