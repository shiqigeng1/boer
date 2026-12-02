"""Query a serialized evidence graph. Run: python query.py graph.json queries.json answers.json"""

import argparse
import json
import os
import sys
from collections import defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile


MAX_PATHS = 256       # Per traversal depth, per question
MAX_EDGE_CHECKS = 100000  # Per traversal depth, per question
MAX_STEPS = 16
POLARITIES = {"positive", "negative", "unasserted"}
MODES = {"direct", "reported", "hypothesis", "inferred"}


def normalize(text):
    return " ".join(text.casefold().split())


class Graph:
    def __init__(self, data):
        self.nodes = {}
        self.names = defaultdict(list)
        self.adjacent = defaultdict(list)
        self.anchors = defaultdict(set)
        self.boundaries = defaultdict(list)
        self.rejected = defaultdict(list)
        for item in data.get("validation", {}).get("rejected", []):
            if item.get("kind") == "edge":
                for endpoint, direction in (("source", "out"), ("target", "in")):
                    pair = (item.get(endpoint), item.get("relation"))
                    if all(isinstance(k, str) for k in pair):
                        self.rejected[pair[0], pair[1], direction].append(item)
        for record in data.get("uncertainty", []):
            if isinstance(record, dict) and record.get("relation"):
                for endpoint, direction in (("subject", "out"), ("target", "in")):
                    if isinstance(record.get(endpoint), str):
                        self.boundaries[record[endpoint], record["relation"], direction].append(record)
        for node in data["nodes"]:
            key = node["id"]
            if key in self.nodes:
                raise ValueError("duplicate node id: %s" % key)
            self.nodes[key] = node
            names = [node["label"]] + node.get("aliases", [])
            for name in dict.fromkeys(normalize(value) for value in names if value):
                self.names[name].append(key)
        for edge in data["edges"]:
            source, relation, target = edge["source"], edge["relation"], edge["target"]
            if source not in self.nodes or target not in self.nodes:
                raise ValueError("missing endpoint on edge %s" % edge["id"])
            self.adjacent[source, relation, "out"].append((edge, target))
            self.adjacent[target, relation, "in"].append((edge, source))
        for item in data["nodes"] + data["edges"]:
            for ev in item.get("evidence", []):
                self.anchors[ev["source_id"], ev["paragraph_id"]].add(ev["quote"])
        self.sources = sorted({s for s, _ in self.anchors} | set(data.get("validation", {}).get("coverage", {})))

    def resolve(self, start):
        if not isinstance(start, dict) or set(start) - {"id", "name", "type"} or ("id" in start) == ("name" in start):
            raise ValueError("start requires exactly one of id/name and an optional type")
        if any(not isinstance(v, str) or not v.strip() for v in start.values()):
            raise ValueError("start selectors must be nonempty strings")
        if "id" in start:
            candidates = [start["id"]] if start["id"] in self.nodes else []
        else:
            candidates = self.names.get(normalize(start["name"]), ())
        return [key for key in candidates
                if "type" not in start or self.nodes[key]["type"] == start["type"]]

    def boundary_notes(self, node_id, step):
        notes = []
        for row in self.boundaries[node_id, step["relation"], step["direction"]]:
            end_field = "target" if step["direction"] == "out" else "subject"
            if "node_id" in step and row.get(end_field) != step["node_id"]:
                continue
            if "scope" in step and row.get("scope") != step["scope"]:
                continue
            if not row.get("reason") or row.get("status", "unknown") != "unknown":
                continue
            spans = row.get("checked_context", row.get("evidence", []))
            spans = [spans] if isinstance(spans, dict) else spans
            anchored = []
            for ev in spans:
                if not isinstance(ev, dict):
                    continue
                source, pid, quote = ev.get("source_id"), ev.get("paragraph_id"), ev.get("quote")
                if "source_id" in step and source != step["source_id"]:
                    continue
                if not all(isinstance(v, str) and v.strip() for v in (source, pid, quote)):
                    continue
                if row.get("source_checked") is True or any(quote in text for text in self.anchors[source, pid]):
                    anchored.append(ev)
            if anchored:
                notes.append(dict(subject=row.get("subject"), relation=row["relation"], target=row.get("target"),
                                  reason=row["reason"], checked_context=anchored,
                                  context_role="passages inspected for the unresolved claim"))
        return notes


def match_step(edge, step, neighbor):
    mode = step.get("mode", "direct")
    if edge.get("mode") != mode or ("node_id" in step and neighbor != step["node_id"]):
        return None
    if "scope" in step and edge.get("scope") != step["scope"]:
        return None
    evidence = edge["evidence"]
    if "source_id" in step:
        # A multi-paper inference cannot be attributed to just one paper.
        if mode == "inferred" and any(e["source_id"] != step["source_id"] for e in evidence):
            return None
        evidence = [e for e in evidence if e["source_id"] == step["source_id"]]
        if not evidence:
            return None
    return dict(edge, edge_id=edge["id"], direction=step["direction"], evidence=evidence)


def claim_key(hop):
    # Equal endpoints with different study arms or numerical qualifiers are distinct assertions.
    excluded = {"id", "edge_id", "evidence", "direction", "polarity"}
    qualifiers = {key: value for key, value in hop.items() if key not in excluded}
    return json.dumps(qualifiers, ensure_ascii=False, sort_keys=True)


def answer(graph, query):
    steps = query["steps"]
    if not isinstance(steps, list):
        raise ValueError("steps must be an array")
    for step in steps:
        if not isinstance(step, dict) or set(step) - {"direction", "relation", "polarity", "mode", "scope", "source_id", "node_id"}:
            raise ValueError("invalid query step or unsupported filter")
        if step["direction"] not in ("in", "out"):
            raise ValueError("direction must be in or out")
        if any(not isinstance(v, str) for v in step.values()) or not step.get("relation", "").strip():
            raise ValueError("relation and all step filters must be strings; relation cannot be empty")
        if step.get("polarity", "positive") not in POLARITIES or step.get("mode", "direct") not in MODES:
            raise ValueError("unknown polarity or evidence mode")
    result = dict(id=query["id"], question=query.get("question", ""), status="unknown",
                  candidates=[], matches=[], truncated=False, truncation_reasons=[],
                  search=dict(start=query["start"], steps=steps, graph_source_ids=graph.sources, traversal=[]),
                  reason="", boundary_notes=[], opposing_evidence=[], excluded_records=[])
    starts = graph.resolve(query["start"])
    if len(starts) > 1:
        result.update(status="ambiguous", candidates=[graph.nodes[k] for k in starts],
                      reason="Multiple node IDs match the starting name and type.")
        return result
    if not starts:
        result["reason"] = "No exported node matches the starting selector."
        return result
    if len(steps) > MAX_STEPS:
        result.update(status="incomplete", reason="Query exceeds the supported path length.",
                      truncated=True, truncation_reasons=["step limit (%s)" % MAX_STEPS])
        return result

    frontier = [(starts[0], [])]
    opposing_keys = set()
    for depth, step in enumerate(steps, 1):
        paths = []
        checks = 0
        reason = None
        examined = set()
        opposing_ids = set()
        desired = step.get("polarity", "positive")
        for node_id, path in frontier:
            examined.add(node_id)
            edges = graph.adjacent.get((node_id, step["relation"], step["direction"]), ())
            for edge, neighbor in edges:
                if checks == MAX_EDGE_CHECKS:
                    reason = "edge check limit (%s)" % MAX_EDGE_CHECKS
                    break
                checks += 1
                hop = match_step(edge, step, neighbor)
                if hop is None:
                    continue
                if hop["polarity"] != desired:
                    if {desired, hop["polarity"]} == {"positive", "negative"} and edge["id"] not in opposing_ids:
                        if len(result["opposing_evidence"]) >= MAX_PATHS:
                            reason = "opposing evidence limit (%s)" % MAX_PATHS
                            break
                        opposing_keys.add((depth, claim_key(hop)))
                        opposing_ids.add(edge["id"])
                        result["opposing_evidence"].append(dict(step=depth, edge=hop))
                    continue
                if len(paths) == MAX_PATHS:
                    reason = "path limit (%s)" % MAX_PATHS
                    break
                paths.append((neighbor, path + [hop]))
            if reason:
                break
        if reason:
            result["truncated"] = True
            result["truncation_reasons"].append("step %s: %s" % (depth, reason))
        result["search"]["traversal"].append(dict(step=depth, nodes_examined=sorted(examined), edge_checks=checks,
                                                 matching_paths=len(paths), opposite_assertions=len(opposing_ids)))
        frontier = paths
        if not frontier:
            result["reason"] = "No matching %s %s assertion at step %s in the exported graph." % (
                step.get("mode","direct"), desired, depth)
            for key in sorted(examined):
                result["boundary_notes"].extend(graph.boundary_notes(key, step))
                if {"mode", "source_id", "scope"}.intersection(step):
                    continue  # Rejections may lack these fields; do not attribute them to a selected source.
                end_field = "target" if step["direction"] == "out" else "source"
                for record in graph.rejected[key, step["relation"], step["direction"]]:
                    if ("node_id" not in step or step["node_id"] == record.get(end_field)) and desired == record.get("polarity"):
                        result["excluded_records"].append({"id": record.get("id"), "reason": record.get("reason")})
            if len(steps) == 1 and "node_id" in step and opposing_ids:
                result.update(status="opposite_only", reason="Only opposite-polarity assertions matched the specified endpoints and filters.")
            break

    matches = {}
    for node_id, path in frontier:
        if node_id not in matches:
            matches[node_id] = dict(node=graph.nodes[node_id], paths=[])
        matches[node_id]["paths"].append(path)
    if matches:
        result.update(status="ok", matches=list(matches.values()), reason="Matching records recovered from the exported graph.")
        if opposing_keys and any((d, claim_key(hop)) in opposing_keys
                                 for _, path in frontier for d, hop in enumerate(path, 1)):
            result.update(status="mixed_evidence", reason="Both signs occur for a returned directed claim with matching recorded qualifiers. Compare the cited contexts.")
    if result["truncated"]:
        result.update(status="incomplete", reason="Traversal reached a limit; returned paths are partial.")
    return result


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("graph", "queries", "answers"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.answers.resolve() in (args.graph.resolve(), args.queries.resolve()):
        parser.error("answers must have its own path")
    try:
        graph = Graph(read_json(args.graph))
        queries = read_json(args.queries)
        if not isinstance(queries, list):
            raise ValueError("queries must be an array")
        rows = []
        for query in queries:
            try:
                rows.append(answer(graph, query))
            except (KeyError, TypeError, ValueError, AttributeError) as error:
                identifier = query.get("id") if isinstance(query, dict) else None
                rows.append(dict(id=identifier, status="invalid", reason=str(error), matches=[], truncated=False))
        results = {"answers": rows}
        args.answers.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile("w", dir=args.answers.parent, encoding="utf-8", delete=False) as out:
            json.dump(results, out, indent=2, ensure_ascii=False)
            out.write("\n")
            temp = out.name
        os.replace(temp, args.answers)
        if any(row["status"] == "invalid" for row in rows):
            parser.exit(2, "Some queries were invalid; other answers are available.\n")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(2, "query error: %s\n" % error)


if __name__ == "__main__":
    sys.exit(main())
