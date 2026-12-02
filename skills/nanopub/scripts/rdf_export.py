"""Write one unsigned, local four-graph dataset per bound claim (stdlib only)."""
import argparse
import json
import re
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote as url_quote, urlsplit

from bind import doi_value, load
from quantities import quantities


NS = dict(np="http://www.nanopub.org/nschema#", rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#",
          rdfs="http://www.w3.org/2000/01/rdf-schema#", prov="http://www.w3.org/ns/prov#",
          dct="http://purl.org/dc/terms/", oa="http://www.w3.org/ns/oa#", xsd="http://www.w3.org/2001/XMLSchema#",
          c="urn:nanopub-skill:v1:", schema="https://schema.org/")


def term(qname):
    ns, name = qname.split(":", 1)
    return "<" + NS[ns] + name + ">"


def lit(value):
    return json.dumps(str(value), ensure_ascii=False)


def render(case, claim, creator, fmt, root=None, created=None):
    # Fresh local publication identity for this generated edition. No registry claim.
    root = root or "urn:uuid:" + str(uuid.uuid4())
    created = created or datetime.now(timezone.utc).isoformat()
    def local(name):
        return "<" + root + ("#" + name if name else "") + ">"
    graphs = defaultdict(list)
    def add(graph, subject, predicate, obj):
        graphs[local(graph)].append((subject, term(predicate), obj))
    n, a, c = local(""), local("assertion"), local("claim")
    add("head", n, "rdf:type", term("np:Nanopublication"))
    for pred, graph in [("np:hasAssertion", "assertion"), ("np:hasProvenance", "provenance"), ("np:hasPublicationInfo", "pubinfo")]:
        add("head", n, pred, local(graph))
    add("assertion", c, "rdf:type", term("rdf:Statement"))
    add("assertion", c, "rdf:subject", local("subject"))
    add("assertion", c, "rdf:predicate", term("c:" + claim["relation"]))
    add("assertion", c, "rdf:object", local("object"))
    for role in ("subject", "object"):
        add("assertion", local(role), "rdfs:label", lit(claim[role]))
    for index, (quantity, decimal) in enumerate(quantities(claim), 1):
        node = local("quantity-" + str(index))
        add("assertion", c, "c:quantity", node)
        add("assertion", node, "rdf:value", lit(decimal) + "^^" + term("xsd:decimal"))
        for key in ("role", "operator", "unit", "applies_to"):
            add("assertion", node, "c:" + key, lit(quantity[key]))
        if quantity.get("metric"):
            add("assertion", node, "c:metric", lit(quantity["metric"]))
        for ev in quantity["evidence"]:
            add("provenance", node, "prov:wasDerivedFrom", local("evidence-" + str(ev)))
    add("assertion", c, "rdf:value", lit(claim["statement"]))
    add("assertion", c, "dct:identifier", lit(claim["id"]))
    add("pubinfo", n, "c:caseId", lit(case["case_id"]))
    for field in ("force", "basis", "conditions", "uncertainty", "polarity", "predicate"):
        if field in claim and claim[field] is not None:
            value = claim[field]
            if isinstance(value, (list, dict)):
                value = json.dumps(value, ensure_ascii=False)
            add("assertion", c, "c:" + field, lit(value))
    sources = {s["id"]: s for s in case["sources"]}
    for i, ref in enumerate(claim["evidence"], 1):
        src = sources[ref["source_id"]]
        s = local("source-" + str(list(sources).index(src["id"])))
        doi = doi_value(src.get("doi"))
        if doi:
            add("provenance", s, "schema:identifier", lit(doi))
        uri = src.get("uri") or ("https://doi.org/" + url_quote(doi, safe="/:;()") if doi else None)
        if uri:
            if not (urlsplit(uri).scheme in {"https", "http"} and urlsplit(uri).netloc and
                    not re.search(r'[\x00-\x20<>"{}|^\\`]', uri)):
                raise ValueError("Invalid verified source URL: " + uri)
            # Each material version retains its own identity, even for a shared DOI.
            add("provenance", s, "dct:source", "<" + uri + ">")
        anchor = local("evidence-" + str(i))
        quote = local("quote-" + str(i))
        position = local("position-" + str(i))
        text = local("text-" + str(list(sources).index(src["id"])))
        add("provenance", a, "prov:wasDerivedFrom", s)
        add("provenance", c, "prov:wasDerivedFrom", anchor)
        add("provenance", text, "prov:wasDerivedFrom", s)
        add("provenance", text, "c:text_sha256", lit(ref["text_sha256"]))
        add("provenance", anchor, "rdf:type", term("oa:SpecificResource"))
        add("provenance", anchor, "oa:hasSource", text)
        add("provenance", anchor, "oa:hasSelector", quote)
        add("provenance", quote, "rdf:type", term("oa:TextQuoteSelector"))
        add("provenance", quote, "oa:exact", lit(ref["quote"]))
        add("provenance", anchor, "oa:hasSelector", position)
        add("provenance", position, "rdf:type", term("oa:TextPositionSelector"))
        for field in ("start", "end"):
            add("provenance", position, "oa:" + field, lit(ref[field]) + "^^" + term("xsd:nonNegativeInteger"))
        if ref.get("role"):
            add("provenance", anchor, "c:role", lit(ref["role"]))
        add("provenance", anchor, "dct:description", lit(ref["locator"]))
        for key, pred in (("title", "dct:title"), ("year", "dct:issued"), ("authors", "dct:creator"),
                          ("version", "schema:version"), ("id", "dct:identifier")):
            values = src.get(key)
            for val in values if isinstance(values, list) else [values]:
                if val is not None:
                    add("provenance", s, pred, lit(val))
    add("pubinfo", n, "dct:creator", lit(creator))
    add("pubinfo", n, "dct:created", lit(created) + "^^" + term("xsd:dateTime"))
    chunks = []
    for graph, triples in graphs.items():
        if fmt == "trig":
            chunks.append(graph + " {")
        for triple in dict.fromkeys(triples):
            chunks.append(" ".join(triple if fmt == "trig" else (*triple, graph)) + " .")
        if fmt == "trig":
            chunks.append("}")
    return "\n".join(chunks) + "\n"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bound", type=Path)
    p.add_argument("directory", type=Path, help="new output directory")
    p.add_argument("--creator", required=True, help="actual curator of this local artifact")
    p.add_argument("--format", choices=["trig", "nquads"], default="trig")
    args = p.parse_args()
    case = load(args.bound)
    if not case["claims"]:
        p.error("No evidence-bound claims to serialize")
    texts = [render(case, claim, args.creator, args.format) for claim in case["claims"]]
    args.directory.mkdir(parents=True, exist_ok=False)
    ext = "trig" if args.format == "trig" else "nq"
    for i, output in enumerate(texts, 1):
        (args.directory / f"claim-{i:03}.{ext}").write_text(output, encoding="utf-8")
