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


def normalize(text):
    return " ".join(text.casefold().split())


class Graph:
    def __init__(self, data):
        self.nodes = {}
        self.names = defaultdict(list)
        self.adjacent = defaultdict(list)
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

    def resolve(self, start):
        if "id" in start:
            return [start["id"]] if start["id"] in self.nodes else []
        candidates = self.names.get(normalize(start["name"]), ())
        return [key for key in candidates
                if "type" not in start or self.nodes[key]["type"] == start["type"]]


def match_step(edge, step):
    polarity = step.get("polarity", "positive")
    mode = step.get("mode", "direct")
    if edge.get("polarity") != polarity or edge.get("mode") != mode:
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


def answer(graph, query):
    steps = query["steps"]
    if not isinstance(steps, list):
        raise ValueError("steps must be an array")
    for step in steps:
        if step["direction"] not in ("in", "out"):
            raise ValueError("direction must be in or out")
        if not isinstance(step["relation"], str):
            raise ValueError("relation must be a string")
    result = dict(id=query["id"], question=query.get("question", ""), status="unknown",
                  candidates=[], matches=[], truncated=False, truncation_reasons=[])
    starts = graph.resolve(query["start"])
    if len(starts) > 1:
        result.update(status="ambiguous", candidates=[graph.nodes[k] for k in starts])
        return result
    if not starts:
        return result
    if len(steps) > MAX_STEPS:
        result.update(truncated=True, truncation_reasons=["step limit (%s)" % MAX_STEPS])
        return result

    frontier = [(starts[0], [])]
    for depth, step in enumerate(steps, 1):
        paths = []
        checks = 0
        reason = None
        for node_id, path in frontier:
            edges = graph.adjacent.get((node_id, step["relation"], step["direction"]), ())
            for edge, neighbor in edges:
                if checks == MAX_EDGE_CHECKS:
                    reason = "edge check limit (%s)" % MAX_EDGE_CHECKS
                    break
                checks += 1
                hop = match_step(edge, step)
                if hop is None:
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
        frontier = paths
        if not frontier:
            break

    matches = {}
    for node_id, path in frontier:
        if node_id not in matches:
            matches[node_id] = dict(node=graph.nodes[node_id], paths=[])
        matches[node_id]["paths"].append(path)
    if matches:
        result.update(status="ok", matches=list(matches.values()))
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
        results = {"answers": [answer(graph, query) for query in queries]}
        args.answers.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile("w", dir=args.answers.parent, encoding="utf-8", delete=False) as out:
            json.dump(results, out, indent=2, ensure_ascii=False)
            out.write("\n")
            temp = out.name
        os.replace(temp, args.answers)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(2, "query error: %s\n" % error)


if __name__ == "__main__":
    sys.exit(main())
