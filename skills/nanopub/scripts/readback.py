"""Parse a local export, compare its RDF terms to the bound record and query the four graphs."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import uuid

from rdflib import Dataset, RDF, URIRef, XSD
from rdflib.namespace import DCTERMS

from bind import load, require
from rdf_export import NS, render


def only(values, description):
    terms = list(values)
    require(len(terms) == 1, f"expected exactly one {description}; found {len(terms)}")
    return terms[0]


def check(path, expected):
    ds = Dataset()
    ds.parse(path, format="trig" if path.suffix == ".trig" else "nquads")
    def np(name):
        return URIRef(NS["np"] + name)
    pub, _, _, head = only(ds.quads((None, RDF.type, np("Nanopublication"), None)), "nanopublication")
    require(str(pub).startswith("urn:uuid:"), "expected exporter-local UUID")
    uuid.UUID(str(pub)[9:])
    hg = ds.graph(head)
    a, p, i = [only(hg.objects(pub, np(role)), role) for role in
               ("hasAssertion", "hasProvenance", "hasPublicationInfo")]
    roles = {head, a, p, i}
    actual = set(ds.quads((None, None, None, None)))
    require(len(roles) == 4 and roles == {g for _, _, _, g in actual}, "graph partition differs")
    ag = ds.graph(a)
    node = only(ag.subjects(RDF.type, RDF.Statement), "reified claim")
    cid = str(only(ag.objects(node, DCTERMS.identifier), "claim id"))
    claim = only((c for c in expected["claims"] if c["id"] == cid), "matching bound claim")
    info = ds.graph(i)
    curator = only(info.objects(pub, DCTERMS.creator), "curator")
    stamp = only(info.objects(pub, DCTERMS.created), "creation time")
    require(str(curator).strip() and stamp.datatype == XSD.dateTime and
            isinstance(stamp.toPython(), datetime) and stamp.toPython().tzinfo is not None,
            "invalid curator or timestamp")
    # Hold edition identity and publication metadata constant. Compare RDF terms, independent
    # of serialization, whitespace and triple order, including terms outside the SELECT.
    reference = Dataset()
    reference.parse(data=render(expected, claim, str(curator), "nquads", root=str(pub), created=str(stamp)),
                    format="nquads")
    required = set(reference.quads((None, None, None, None)))
    require(actual == required, f"RDF differs from bound record: missing {len(required-actual)}, extra {len(actual-required)} quads")
    query = Path(__file__).with_name("evidence.rq").read_text("utf-8")
    rows = [{str(k): str(v) for k, v in row.asdict().items()} for row in ds.query(query)]
    require(len(rows) == len(claim["evidence"]), "expected one joined row per evidence anchor")
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bound", type=Path)
    p.add_argument("directory", type=Path)
    args = p.parse_args()
    expected = load(args.bound)
    files = sorted(f for f in args.directory.iterdir() if f.suffix in {".trig", ".nq"})
    rows = [row for f in files for row in check(f, expected)]
    require(len(files) == len(expected["claims"]) and {r["id"] for r in rows} == {c["id"] for c in expected["claims"]},
            "claim file coverage mismatch")
    print(json.dumps(rows, ensure_ascii=False, indent=2))
