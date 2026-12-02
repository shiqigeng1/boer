"""Fictional two-paper example. Run in an empty directory. Outputs include result.json and the queries."""
import json
from pathlib import Path
import subprocess
import sys

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def put(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)


def invoke(script, *paths):
    subprocess.run([sys.executable, "-B", str(SCRIPTS / script)] + [str(p) for p in paths], check=True)


def run():
    src, work, out = map(Path, ("input", "work", "output"))
    for p in (src,work,out):
        if p.exists():
            raise ValueError("start in an empty directory")
    src.mkdir()
    texts = ["The Amber sensor (AS) measured drift.", "The Amber protocol did not measure drift."]
    papers = []
    for name, source, txt in zip(("primary-material.json","secondary-material.json"), ("A","B"), texts):
        paper = {"file":name,"source_id":source,"title":"Illustration " + source}
        papers.append(paper)
        put(src/name, dict(paper, paragraphs=[{"paragraph_id":"p1", "text":txt}]))
    put(src/"corpus-manifest.json", {"papers":papers})
    put(src/"case.json", {"case_id":"fictional-demo","questions":[
        {"id":"q1","question":"What did AS measure?"},
        {"id":"q2","question":"Which protocol omitted drift measurement?"},
        {"id":"q3","question":"Which entities are called Amber?"}],"output_contract":{
        "type":"object","required":["case_id","status","findings","issues"],
        "properties":{"findings":{"type":"object","required":["nodes","edges","answers"],
                      "properties":{k:{"type":"array"} for k in ("nodes","edges","answers")}},
                      "status":{"enum":["success","partial"]}, "issues":{"type":"array"}}}})
    invoke("index_case.py",src,work)
    rows = json.loads((work/"paragraphs.json").read_text("utf-8"))
    keys = {r["source_id"]:r["ref"] for r in rows}
    anchors = {k:[keys[k],t] for k,t in zip(("A","B"), texts)}
    a,b = {"cite":"A"},{"cite":"B"}
    nodes = [
        dict(id="instrument",type="instrument",label="Amber sensor",aliases=["AS","Amber"],evidence=[a]),
        dict(id="protocol",type="protocol",label="Amber protocol",aliases=["Amber"],evidence=[b]),
        dict(id="drift",type="quantity",label="drift",aliases=[],evidence=[a,b])]
    edges = [dict(id="a1",source="instrument",relation="measured",target="drift",scope="sensor",
                  polarity="positive",mode="direct",evidence=[a]),
             dict(id="b1",source="protocol",relation="measured",target="drift",scope="protocol",
                  polarity="negative",mode="direct",evidence=[b])]
    questions = [
        dict(id="q1", question="What did AS measure?",start={"name":"AS"},steps=[{"relation":"measured","direction":"out"}]),
        dict(id="q2", question="Which protocol omitted drift measurement?",start={"id":"drift"},
             steps=[{"relation":"measured","direction":"in","polarity":"negative","source_id":"B"}]),
        dict(id="q3", question="Which entities are called Amber?",start={"name":"Amber"},steps=[])]
    graph = dict(nodes=nodes, edges=edges, sources=papers, uncertainty=[], changes=["initial extraction"],
                 alignment=[dict(ids=["instrument","protocol"],decision="separate",
                                 reason="instrument in A and protocol in B",evidence=[a,b])])
    template = {"status":{"$from":"status"},"issues":{"$from":"issues"},"findings":{
        "nodes":{"$from":"graph.nodes"}, "edges":{"$from":"graph.edges"}, "answers":{"$from":"answers"}}}
    put(work/"plan.json", dict(anchors=anchors,graph=graph,questions=questions,result=template))
    invoke("run_case.py",src/"case.json",work/"paragraphs.json",work/"plan.json",out)
    result = json.loads((out/"result.json").read_text("utf-8"))
    answers = result["findings"]["answers"]
    assert result["case_id"] == "fictional-demo" and result["status"] == "success"
    assert [a["status"] for a in answers] == ["ok","ok","ambiguous"]
    assert [a["matches"][0]["node"]["id"] for a in answers[:2]] == ["drift","protocol"]
    assert {n["id"] for n in answers[2]["candidates"]} == {"instrument","protocol"}
    # Same case via the incremental entry point. First export one real answer immediately.
    quick = Path("quick-output")
    log = work/"claims.jsonl"
    def append(*rows):
        with log.open("a",encoding="utf-8") as stream:
            for row in rows:
                stream.write(json.dumps(row)+"\n")
    append({"s":["instrument","Amber sensor","instrument",["AS","Amber"]],"r":"measured",
            "t":["drift","drift","quantity"],"at":["A","p1",texts[0]],"for":"q1"})
    command = [sys.executable,"-B",str(SCRIPTS/"quick_case.py"),str(src),str(log),str(quick)]
    assert subprocess.run(command).returncode == 2
    initial=json.loads((quick/"queries.json").read_text("utf-8"))["answers"]
    assert [r["status"] for r in initial] == ["ok","pending","pending"]
    append({"s":["protocol","Amber protocol","protocol",["Amber"]],"r":"measured","t":"drift",
            "polarity":"negative","at":["B","p1",texts[1]]},
           {"q":"q2","start":"drift","rel":"measured","polarity":"negative","direction":"in"},
           {"q":"q3","start":{"name":"Amber"},"steps":[]},
           {"alignment":{"ids":["instrument","protocol"],"decision":"separate",
            "reason":"instrument and protocol","at":[["A","p1",texts[0]],["B","p1",texts[1]]]}})
    subprocess.run(command+["--final"],check=True)
    checked=json.loads((quick/"result.json").read_text("utf-8"))
    assert checked["status"]=="success" and len(checked["findings"]["answers"])==3
    print("Illustrative results: drift; Amber protocol; ambiguous name (two entities).")


if __name__ == "__main__":
    if Path("quick-output").exists():
        raise SystemExit("start in an empty directory")
    run()
