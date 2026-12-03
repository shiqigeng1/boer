"""Verify a transferred source index. Run this delivered script with --rdf to replay the queries."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys


def sha(data):
    return hashlib.sha256(data).hexdigest()


def decoded(data):
    return data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def member(root, name):
    target = (root / name).resolve()
    require(target.is_relative_to(root) and target.is_file(), f"Missing or external artifact: {name}")
    return target


def rows_key(rows):
    return Counter(tuple(sorted(row.items())) for row in rows)


def replay_rdf(root, index):
    from rdflib import Dataset, URIRef
    package = index["rdf"]
    coverage = index.get("rdf_coverage") or {}
    verified = coverage.get("verified_graphs") or {}
    require(verified and "evidence_results" in package,
            f"No verified RDF rows to replay; coverage: {coverage}")
    ds = Dataset()
    for name in verified.values():
        ds.parse(member(root, name), format="trig" if name.endswith(".trig") else "nquads")
    sources = {}
    for s, _, sid, graph in ds.quads((None, URIRef("http://purl.org/dc/terms/identifier"), None, None)):
        sources[str(s)] = str(sid)
    report = {}
    for key in ("evidence", "quantity"):
        if key + "_query" not in package:
            continue
        saved = json.loads(member(root, package[key + "_results"]).read_bytes())
        if key == "quantity":
            saved = [{k: v["value"] for k, v in row.items()} for row in saved["results"]["bindings"]]
        table = ds.query(member(root, package[key + "_query"]).read_text("utf-8"))
        found = [{str(k): str(v) for k, v in row.asdict().items()} for row in table]
        require(rows_key(found) == rows_key(saved), f"{key} SELECT differs from saved results")
        if key == "evidence":
            actual = Counter((r["id"], r["statement"], sources.get(r["edition"]), r["quote"],
                             r["locator"], int(r["start"]), int(r["end"])) for r in found)
            expected = Counter((r["claim_id"], r["statement"], str(source["source_id"]), r["quote"],
                               r["locator"], r["start"], r["end"])
                               for source in index["sources"] for r in source["evidence"] if r["claim_id"] in verified)
            require(actual == expected, "Graph evidence and the transferred source index disagree")
        report[key] = found
    return report


def verify(index_path, with_rdf=False):
    directory = index_path.resolve().parent
    raw = index_path.read_bytes()
    require(sha(raw) == member(directory, "index-sha256.txt").read_text("ascii").strip(),
            "Source index digest mismatch")
    index = json.loads(raw)
    root = directory.parent
    for path, digest in index["delivery_sha256"].items():
        require(sha(member(root, path).read_bytes()) == digest, f"Delivery digest mismatch: {path}")
    checks = []
    require(index["sources"], "No referenced sources in this index")
    for source in index["sources"]:
        require(source["evidence"], "No evidence spans for indexed source")
        documents = {}
        for segment in source["segments"]:
            raw = member(directory, segment["file"]).read_bytes()
            require(sha(raw) == segment["sha256"], f"Segment digest mismatch: {segment['file']}")
            if source["mode"] == "full-text":
                require(sha(raw) == source["raw_sha256"] and len(raw) == source["raw_bytes"] and segment["start"] == 0,
                        "Full material digest or bounds mismatch")
            text = decoded(raw) if source["mode"] == "full-text" else raw.decode("utf-8")
            require(len(text) == segment["end"] - segment["start"], "Segment bounds differ")
            documents[segment["file"]] = (segment["start"], text)
        for ref in source["evidence"]:
            base, text = documents[ref["segment"]]
            left, right = ref["start"] - base, ref["end"] - base
            require(0 <= left < right <= len(text) and text[left:right] == ref["quote"],
                    f"Quote or span mismatch: {ref['claim_id']} at {ref['locator']}")
            checks.append({"claim": ref["claim_id"], "source": source["source_id"], "mode": source["mode"],
                           "locator": ref["locator"], "segment": ref["segment"], "quote": ref["quote"]})
    report = {"case_id": index["case_id"], "verified_evidence": checks}
    if "rdf_coverage" in index:
        report["rdf_coverage"] = index["rdf_coverage"]
    if with_rdf:
        report["query_rows"] = replay_rdf(root, index)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rdf", action="store_true", help="also rerun the delivered queries; requires RDFLib 7.x")
    args = parser.parse_args()
    try:
        print(json.dumps(verify(Path(__file__).with_name("source-index.json"), args.rdf), ensure_ascii=True, indent=2))
    except (OSError, ValueError, KeyError, TypeError, ImportError) as exc:
        print(f"Evidence replay incomplete: {exc}", file=sys.stderr)
        sys.exit(1)
