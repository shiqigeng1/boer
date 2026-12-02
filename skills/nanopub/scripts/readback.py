"""Check this exporter’s graph profile and return the joined evidence rows."""
import argparse
import json
from pathlib import Path

from rdflib import Dataset, Namespace, RDF, URIRef

from bind import load, require


def check(path, expected):
    ds = Dataset()
    ds.parse(path, format="trig" if path.suffix == ".trig" else "nquads")
    np = Namespace("http://www.nanopub.org/nschema#")
    heads = list(ds.quads((None, RDF.type, np.Nanopublication, None)))
    require(len(heads) == 1, "expected one nanopublication head")
    pub, _, _, head = heads[0]
    named = {head}
    for p in (np.hasAssertion, np.hasProvenance, np.hasPublicationInfo):
        links = list(ds.graph(head).objects(pub, p))
        require(len(links) == 1 and isinstance(links[0], URIRef), "missing or ambiguous graph role")
        named.add(links[0])
    actual = {g for _, _, _, g in ds.quads((None, None, None, None))}
    require(len(named) == 4 and pub not in named and named == actual, "graph partition mismatch")
    query = Path(__file__).with_name("evidence.rq").read_text("utf-8")
    rows = [{str(k): str(v) for k, v in row.asdict().items()} for row in ds.query(query)]
    require(rows, "no assertion/source/publication join")
    sources = {s["id"]: s for s in expected["sources"]}
    by_id = {c["id"]: c for c in expected["claims"]}
    claim = by_id[rows[0]["id"]]
    require(all(r["id"] == claim["id"] and r["statement"] == claim["statement"] for r in rows),
            "assertion differs from bound claim")
    prov = ds.graph(next(ds.graph(head).objects(pub, np.hasProvenance)))
    def source_id(uri):
        values = list(prov.objects(URIRef(uri), URIRef("http://purl.org/dc/terms/identifier")))
        require(len(values) == 1, "missing or ambiguous source identifier")
        sid = str(values[0])
        require(not sources[sid].get("uri") or sources[sid]["uri"] == uri, "source URI mismatch")
        return sid
    require({(source_id(r["source"]), r["quote"], r["locator"]) for r in rows} ==
            {(e["source_id"], e["quote"], e["locator"]) for e in claim["evidence"]}, "evidence differs")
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
