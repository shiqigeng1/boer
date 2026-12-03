"""Validate a reader's extracted claims against an indexed corpus, then publish JSON atomically."""
import argparse
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from consistency import audit_edge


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
    index = defaultdict(list)
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected an array of original paragraph records")
    for row in rows:
        key = (nonempty(row, "source_id"), nonempty(row, "paragraph_id"))
        text = nonempty(row, "text")
        index[key].append(text)
    return index


def evidence(item, index, field="evidence"):
    spans = item.get(field, [])
    spans = [spans] if isinstance(spans, dict) else spans
    if not isinstance(spans, list) or not spans:
        raise ValueError("expected nonempty evidence")
    located = []
    for span in spans:
        key = (nonempty(span, "source_id"), nonempty(span, "paragraph_id"))
        quote = nonempty(span, "quote")
        excerpts = index.get(key, [])
        hits = [i for i, text in enumerate(excerpts, start=1) if quote in text]
        if not hits:
            raise ValueError("quote or locator mismatch for " + repr(key))
        result = span.copy()
        result.pop("matched_excerpts", None)
        if len(excerpts) > 1:
            if "excerpt_index" in span and span["excerpt_index"] not in hits:
                raise ValueError("quote outside specified excerpt at " + repr(key))
            result["matched_excerpts"] = hits
        located.append(result)
    return located


# Closed set with explicit English inflections. Unrecognized relation vocabularies
# still pass through the normal evidence checks and require semantic reading.
VERBS = {}
for forms in (
    "measure measures measured", "detect detects detected", "observe observes observed",
    "use uses used", "include includes included", "exclude excludes excluded",
    "produce produces produced", "improve improves improved", "reduce reduces reduced",
    "increase increases increased", "outperform outperforms outperformed",
    "support supports supported", "require requires required", "predict predicts predicted",
    "estimate estimates estimated", "evaluate evaluates evaluated", "consider considers considered",
    "exceed exceeds exceeded", "compare compares compared", "report reports reported",
):
    words = forms.split()
    for word in words:
        VERBS[word] = words


def noun(node):
    names = [node["label"]] + node["aliases"]
    return r"(?:the |an? )?(?:" + "|".join(re.escape(n.strip()) for n in names) + ")"


def context_sentences(span, index):
    """Use complete source sentences for the located quote so clipping cannot hide 'not'."""
    texts = index[span["source_id"], span["paragraph_id"]]
    sentences = set()
    for ordinal, text in enumerate(texts, start=1):
        if len(texts) > 1 and "excerpt_index" in span and span["excerpt_index"] != ordinal:
            continue
        quote = span["quote"]
        occurrences = re.finditer(re.escape(quote), text)
        hit = next(occurrences, None)
        for match in re.finditer(r"[^.!?。！？]+", text):
            while hit and hit.end() <= match.start():
                hit = next(occurrences, None)
            if hit is None:
                break
            if hit.start() < match.end():
                sentences.add(" ".join(match.group().split()))
    return sentences


SCOPE_CUES = re.compile(
    r"\b(?:not|never|no evidence|cannot|may|might|could|if|unless|whether|"
    r"hypothesi[sz]e|speculate|suggests?|on the contrary)\b|(?:未能|尚未|可能|无法断定|尚不清楚)", re.I)


def needs_reading(edge):
    if any(SCOPE_CUES.search(s["quote"]) for s in edge["evidence"]):
        return "check who asserts the finding, and the scope of negation, uncertainty or conditions"


def semantic_check(edge, nodes, index):
    """Isolate only clear complete-clause disagreements on both arguments and predicate."""
    if edge["mode"] != "direct":
        return
    forms = VERBS.get(edge["relation"].lower())
    if not forms:
        return needs_reading(edge)
    subject = noun(nodes[edge["source"]])
    target = noun(nodes[edge["target"]])
    base, _, past = forms
    # Capture voice too: in the passive form the textual object comes first.
    active_verb = "(?:" + "|".join(forms) + ")"
    verbs = [
        ("positive", subject, active_verb, target),
        ("negative", subject, "(?:do|does|did) (?:not|never) " + base, target),
        ("hedged", subject, "(?:may|might|could) (?:not )?" + base, target),
        ("positive", target, "(?:is|are|was|were) " + past + " by", subject),
        ("negative", target, "(?:is|are|was|were) not " + past + " by", subject),
    ]
    # A denied reporting act is compatible with either truth value of its embedded claim.
    withheld = r"(?:we (?:do not|did not|cannot|could not) (?:claim|assert|conclude|establish)|we found no evidence) that "
    verbs.append(("hedged", withheld + subject, active_verb, target))
    verbs.append(("hedged", withheld + subject, "(?:do|does|did) not " + base, target))
    # Conditional claims can be legitimate qualified edges. Only quarantine a
    # conditional presented as an unconditional fact with no attached qualifiers.
    basic = {"id", "source", "relation", "target", "mode", "polarity", "evidence", "scope"}
    if not edge.get("scope") and set(edge) <= basic:
        verbs.append(("conditional", r"if [^,;:]+, " + subject, r"(?:will |would |may )?" + active_verb, target))
    if base in {"measure", "use", "require", "produce", "predict", "outperform", "exceed"}:
        if subject != target:
            verbs.append(("reversed", target, active_verb, subject))
    contexts = set()
    for span in edge["evidence"]:
        contexts.update(context_sentences(span, index))
    labels = set()
    for sentence in contexts:
        for label, first, verb, last in verbs:
            if re.fullmatch(first + " " + verb + " " + last, sentence, re.IGNORECASE):
                labels.add(label)
                break
        else:
            # A different/complex sentence might independently support the claim.
            return needs_reading(edge)
    if len(labels) > 1:
        return "cited clauses differ in polarity or assertion status; separate the applicable scopes"
    if len(labels) == 1 and edge["polarity"] != next(iter(labels)):
        label = next(iter(labels))
        # Withheld assertions can legitimately document a hypothesis.
        if label in ("hedged", "conditional") and edge["polarity"] == "unasserted":
            return
        raise ValueError("direct assertion disagrees with the source clause (" + label +
                         "); review endpoints, predicate, polarity and mode: " + min(contexts))


def verified(items, index, kind, nodes, rejected, review):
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
                try:
                    reason = semantic_check(item, nodes, index)
                except ValueError as exc:
                    if "(reversed)" not in str(exc) or not any(d["status"] == "conflict" for d in audit_edge(item, nodes)):
                        raise
                    reason = "Direction conflict is retained for source comparison and excluded from traversal."
                if reason:
                    review.append({"id": identifier, "reason": reason})
            accepted.append(item)
        except (TypeError, ValueError, AttributeError) as exc:
            entry = {"kind": kind, "row": pos, "id": identifier, "reason": str(exc)}
            if kind == "edge" and isinstance(original, dict):
                entry.update({k: original[k] for k in ("source", "relation", "target", "polarity") if k in original})
            rejected.append(entry)
    return accepted


def checked_notes(draft, index, rejected):
    """Verify optional anchors on uncertainty and alignment records from the *original* corpus."""
    notes = {}
    for key in ("uncertainty", "alignment"):
        if key not in draft or not isinstance(draft[key], list):
            continue
        notes[key] = []
        for pos, row in enumerate(draft[key]):
            if not isinstance(row, dict):
                notes[key].append(row)
                continue
            item = row.copy()
            item["source_checked"] = False
            try:
                for field in ("evidence", "checked_context"):
                    if field in row:
                        item[field] = evidence(item, index, field)
                        item["source_checked"] = True
                notes[key].append(item)
            except (TypeError, ValueError, AttributeError) as exc:
                rejected.append({"kind": key, "row": pos, "reason": str(exc)})
    return notes


INSTANCE_TYPES = {
    "sample", "specimen", "cohort", "sample_instance", "study_cohort", "study_sample",
    "model_instance", "trained_model_instance", "training_run", "experimental_run",
}


def local_instance(node):
    def token(value):
        return re.sub(r"[\s-]+", "_", str(value).strip().casefold())
    return token(node.get("identity_scope")) == "paper_local" or token(node["type"]) in INSTANCE_TYPES


def documented_identity(node_id, sources, alignments):
    """Check that the reader supplies an identity basis and anchors in every participating paper."""
    for record in alignments:
        if not isinstance(record, dict) or not record.get("source_checked") or record.get("decision") != "merge":
            continue
        ids = record.get("ids", [])
        if not isinstance(ids, list) or node_id not in ids or not str(record.get("reason") or "").strip():
            continue
        spans = record.get("evidence", [])
        if not sources.issubset({s["source_id"] for s in spans}):
            continue
        basis = record.get("identity_basis")
        if basis == "shared_identifier":
            value = record.get("shared_identifier")
            namespace = record.get("identifier_namespace")
            if isinstance(value, str) and value.strip() and isinstance(namespace, str) and namespace.strip():
                # Match the full accession; e.g. ACC:48 is not ACC:489.
                pattern = r"(?<!\w)" + re.escape(value) + r"(?!\w)"
                hits = {s["source_id"] for s in spans if re.search(pattern, s["quote"])
                        and namespace.casefold() in s["quote"].casefold()}
                if sources.issubset(hits):
                    return True
        elif basis == "explicit_cross_reference":
            origin = record.get("origin_source_id")
            references = {s["source_id"] for s in spans if s.get("role") == "cross_reference"}
            if isinstance(origin, str) and origin in sources and (sources - {origin}) <= references:
                return True
    return False


def check_identities(nodes, edges, notes, rejected):
    # A one-source node can still bridge two papers through its incident claims.
    local_sources = {n["id"]: {s["source_id"] for s in n["evidence"]} for n in nodes if local_instance(n)}
    for edge in edges:
        if edge["mode"] == "direct":
            for endpoint in (edge["source"], edge["target"]):
                if endpoint in local_sources:
                    local_sources[endpoint].update(s["source_id"] for s in edge["evidence"])

    blocked = set()
    for node_id, sources in local_sources.items():
        if len(sources) > 1 and not documented_identity(node_id, sources, notes.get("alignment", [])):
            blocked.add(node_id)
            rejected.append(dict(kind="node", id=node_id, sources=sorted(sources),
                reason="paper-local instance spans multiple sources; split the IDs or document shared identity"))
    if not blocked:
        return nodes, edges
    kept_edges = []
    for edge in edges:
        if edge["source"] in blocked or edge["target"] in blocked:
            rejected.append(dict(kind="edge", id=edge["id"], source=edge["source"],
                relation=edge["relation"], target=edge["target"],
                reason="incident to quarantined cross-paper instance"))
        else:
            kept_edges.append(edge)
    return [n for n in nodes if n["id"] not in blocked], kept_edges


def author_aliases(nodes, sources):
    """Resolve an author-initial pair only within the cited paper's own roster."""
    if not isinstance(sources, list):
        return []
    rosters = {}
    for record in sources:
        if not isinstance(record, dict) or not isinstance(record.get("authors"), list):
            continue
        names = [v for v in record["authors"] if isinstance(v, str) and v.strip()]
        rosters[record.get("source_id")] = names
    decisions = []
    for node in nodes:
        if node["type"].casefold() not in ("author","researcher","person"):
            continue
        pair = re.fullmatch(r"([^()]+?)\s+\(([A-Z]{2,6})\)",node["label"])
        if not pair:
            continue
        name, initials = pair.groups()
        cited = [ev for ev in node["evidence"]
                 if re.search(r"(?<!\w)"+initials+r"(?!\w)",ev["quote"])]
        if not cited:
            continue
        checked = []
        for sid in sorted({ev["source_id"] for ev in cited}):
            matches = {n for n in rosters.get(sid,[])
                       if "".join(w[0].upper() for w in n.split()) == initials}
            if matches != {name}:
                break
            checked.append(sid)
        else:
            additions = [s for s in (name,initials) if s not in node["aliases"]]
            if additions:
                node["aliases"] = node["aliases"] + additions
                decisions.append(dict(node=node["id"],added=additions,source_ids=checked,
                                      basis="combined author label; initials in cited text and unique matching original author name in that paper",
                                      evidence=cited))
    return decisions


def build(paragraphs, draft):
    index = corpus_index(paragraphs)
    rejected = []
    review = []
    for field in ("nodes", "edges"):
        if not isinstance(draft.get(field), list):
            raise ValueError("draft requires array " + field)
    nodes = verified(draft["nodes"], index, "node", set(), rejected, review)
    edges = verified(draft["edges"], index, "edge", {n["id"]: n for n in nodes}, rejected, review)
    notes = checked_notes(draft, index, rejected)
    nodes, edges = check_identities(nodes, edges, notes, rejected)
    resolved_authors = author_aliases(nodes, draft.get("sources", []))
    by_id = {node["id"]:node for node in nodes}
    diagnostics = [d for edge in edges for d in audit_edge(edge, by_id)]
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
    return dict(draft, **notes, nodes=nodes, edges=edges, validation={
        "rejected": rejected, "review": review, "author_alias_decisions": resolved_authors,
        "source_comparisons": diagnostics,
        "ambiguous_names": collisions, "coverage": coverage,
        "checks": "per-excerpt locator and verbatim quote, endpoints, IDs, evidential mode, "
                  "paper-local instance identity, polarity and simple direct-clause disagreements; "
                  "full entailment and identity evidence need reader review"})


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
