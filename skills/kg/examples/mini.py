"""Run a fictional two-source example in an empty working directory (Python 3.8+)."""
import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def save(path, obj):
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(obj, stream)


def run():
    texts = [("A", "The Amber sensor (AS) measured drift."),
             ("B", "The Amber protocol did not measure drift.")]
    corpus = [dict(source_id=s, paragraph_id="p1", text=t) for s, t in texts]
    ev = [[dict(source_id=s, paragraph_id="p1", quote=t)] for s, t in texts]
    nodes = [dict(id="a", label="Amber sensor", type="instrument", aliases=["Amber", "AS"], evidence=ev[0]),
             dict(id="b", label="Amber protocol", type="protocol", aliases=["Amber"], evidence=ev[1]),
             dict(id="d", label="drift", type="quantity", aliases=[], evidence=ev[0] + ev[1])]
    edges = [dict(id="e1", source="a", relation="measured", target="d", polarity="positive",
                  mode="direct", scope="sensor reading", evidence=ev[0]),
             dict(id="e2", source="b", relation="measured", target="d", polarity="negative",
                  mode="direct", scope="protocol measurement", evidence=ev[1])]
    questions = [
        dict(id="1", question="What did AS measure?", start={"name": "AS"}, steps=[{"relation": "measured", "direction": "out"}]),
        dict(id="2", question="Which protocol explicitly omitted a drift measurement?", start={"id": "d"},
             steps=[{"relation": "measured", "direction": "in", "polarity": "negative", "source_id": "B"}]),
        dict(id="3", question="Does paper B document a positive drift measurement by the protocol?", start={"id": "b"},
             steps=[{"relation": "measured", "direction": "out", "source_id": "B"}]),
        dict(id="4", question="Which entity is called Amber?", start={"name": "Amber"}, steps=[])]
    save("paragraphs.json", corpus)
    save("draft.json", dict(nodes=nodes, edges=edges, alignment=[
        dict(mentions=["A/p1 Amber sensor", "B/p1 Amber protocol"], decision="separate", reason="instrument and protocol")]))
    save("questions.json", questions)
    subprocess.run([sys.executable, str(SCRIPTS/"build.py"), "paragraphs.json", "draft.json", "graph.json"], check=True)
    subprocess.run([sys.executable, str(SCRIPTS/"query.py"), "graph.json", "questions.json", "answers.json"], check=True)
    answers = json.loads(Path("answers.json").read_text("utf-8"))["answers"]
    assert [a["status"] for a in answers] == ["ok", "ok", "unknown", "ambiguous"]
    print("Illustrative answers: drift; Amber protocol; no positive claim in B; ambiguous name (two candidates).")


if __name__ == "__main__":
    if any(Path(p).exists() for p in ("paragraphs.json", "draft.json", "questions.json", "graph.json", "answers.json")):
        raise SystemExit("Run the example in a new empty directory")
    run()
