"""Validate a reader's extracted claims against an indexed corpus, then publish JSON atomically."""
import argparse
import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as out:
        json.dump(value, out, ensure_ascii=False, indent=2)
        out.write("\n")
        temp = out.name
    os.replace(temp, path)


def nonempty(obj, key):
    val = obj.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ValueError("missing or invalid " + key)
    return val


def corpus_index(rows):
    index = {}
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected an array of original paragraph records")
    for row in rows:
        key = (nonempty(row, "source_id"), nonempty(row, "paragraph_id"))
        text = nonempty(row, "text")
        if key in index and index[key] != text:
            raise ValueError("conflicting texts for " + repr(key))
        index[key] = text
    return index


def evidence(item, index):
    spans = item.get("evidence", [])
    spans = [spans] if isinstance(spans, dict) else spans
    if not isinstance(spans, list) or not spans:
        raise ValueError("expected nonempty evidence")
    for span in spans:
        key = (nonempty(span, "source_id"), nonempty(span, "paragraph_id"))
        quote = nonempty(span, "quote")
        if key not in index or quote not in index[key]:
            raise ValueError("quote or locator mismatch for " + repr(key))
    return spans


def verified(items, index, kind, nodes, rejected):
    accepted = []
    counts = Counter(x.get("id") for x in items if isinstance(x, dict) and isinstance(x.get("id"), str))
    for pos, original in enumerate(items):
        identifier = original.get("id") if isinstance(original, dict) else None
        try:
            if not isinstance(original, dict):
                raise ValueError("expected an object")
            item = original.copy()
            nonempty(item, "id")
            if counts[identifier] != 1:
                raise ValueError("duplicate id; choose distinct stable IDs")
            spans = evidence(item, index)
            item["evidence"] = spans
            if kind == "node":
                nonempty(item, "label")
                nonempty(item, "type")
                names = item.setdefault("aliases", [])
                if not isinstance(names, list) or any(not isinstance(n, str) or not n.strip() for n in names):
                    raise ValueError("aliases must be a list of names")
            else:
                for key in ("source", "target"):
                    if nonempty(item, key) not in nodes:
                        raise ValueError("unknown or rejected node at " + key)
                nonempty(item, "relation")
                if item.get("polarity") not in ("positive", "negative", "unasserted"):
                    raise ValueError("expected positive, negative or unasserted polarity")
                if item.get("mode") not in ("direct", "reported", "hypothesis", "inferred"):
                    raise ValueError("missing or unknown evidential mode")
                if item["mode"] == "direct" and len({s["source_id"] for s in spans}) > 1:
                    raise ValueError("split direct claims by paper or mark a joint inference")
                if item.get("scope") is not None and not isinstance(item["scope"], str):
                    raise ValueError("scope must be a string")
            accepted.append(item)
        except (TypeError, ValueError, AttributeError) as exc:
            rejected.append({"kind": kind, "row": pos, "id": identifier, "reason": str(exc)})
    return accepted


def build(paragraphs, draft):
    index = corpus_index(paragraphs)
    rejected = []
    for field in ("nodes", "edges"):
        if not isinstance(draft.get(field), list):
            raise ValueError("draft requires array " + field)
    nodes = verified(draft["nodes"], index, "node", set(), rejected)
    edges = verified(draft["edges"], index, "edge", {n["id"] for n in nodes}, rejected)
    aliases = defaultdict(set)
    for node in nodes:
        for name in [node["label"]] + node["aliases"]:
            aliases[name.strip().casefold()].add(node["id"])
    collisions = {k: sorted(v) for k, v in aliases.items() if len(v) > 1}
    sources = sorted({s for s, _ in index})
    coverage = {}
    for source in sources:
        def has_source(item):
            return any(span["source_id"] == source for span in item["evidence"])
        coverage[source] = {"nodes": sum(map(has_source, nodes)), "edges": sum(map(has_source, edges))}
    return dict(draft, nodes=nodes, edges=edges, validation={
        "rejected": rejected, "ambiguous_names": collisions, "coverage": coverage,
        "checks": "locator, verbatim span, endpoint, ID, mode and polarity; semantic support reviewed by reader"})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("paragraphs", "draft", "graph"):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    if args.graph.resolve() in (args.paragraphs.resolve(), args.draft.resolve()):
        p.error("graph must have its own path")
    graph = build(read(args.paragraphs), read(args.draft))
    write(args.graph, graph)
    print(json.dumps(graph["validation"], ensure_ascii=True))
    return 2 if graph["validation"]["rejected"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
