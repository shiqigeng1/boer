"""Compare positioned formula output with three TeX expressions from two real papers."""
import argparse
from hashlib import sha256
from html import unescape
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request


ARCHIVE = "https://raw.githubusercontent.com/scipy-conference/scipy_proceedings_archive/d015f3f70567a517b23c1c3f559c31792e464dfa/scipy2010/papers/"
INPUTS = {
    "seabold.pdf": ("seabold/seabold.pdf", "e1d44df233fca087af63b1736ebd400bb6e10581ab9f2134d1d19e17b7b74054"),
    "seabold.rst": ("seabold/my_paper.rst", "5dc892737baa9ef17ce20ab3b18b9c82f8f000de27c0c1b748c9e11b0af7810b"),
    "reikeras.pdf": ("reikeras/reikeras.pdf", "f64f66db4a48fbeabfa5a11989250c958dbd7278f5a0c97508a6f0571f8d2173"),
    "reikeras.rst": ("reikeras/my_paper.rst", "8310d4178409fbe6919afe3b328713f9457891563aa9be03ff8185443dbef380"),
}
DISPLAY = {"seabold": [(3, "(1)", "eq1"), (4, "(2)", "eq2")],
           "reikeras": [(2, "(1)", "eqn:shapevec")]}


def inputs(cache):
    cache.mkdir(exist_ok=True, parents=True)
    for name, (location, digest) in INPUTS.items():
        path = cache/name
        if not path.exists():
            with urllib.request.urlopen(ARCHIVE + location, timeout=40) as response:
                data = response.read()
            if sha256(data).hexdigest() != digest:
                raise ValueError("publisher bytes differ: " + name)
            path.write_bytes(data)
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("input bytes differ: " + name)


def expected_scripts(source, label):
    eq = re.search(r"^\s*:label: " + re.escape(label) + r"\s*\n\s*([^\n]+)", source, re.M)
    if not eq:
        raise AssertionError("missing author source " + label)
    return [("sup" if symbol == "^" else "sub", value) for symbol, value in
            re.findall(r"([_^])\{(?:\\mathrm\{)?([a-zA-Z0-9]+)\}", eq[1])]


def run(skill, cache, out):
    report = {"displays": [], "stacked_displays": [], "inputs_sha256": {k: v[1] for k,v in INPUTS.items()}}
    start = time.monotonic()
    for paper, tests in DISPLAY.items():
        parsed = out/paper
        proc = [sys.executable, "-B", "-S", "-X", "utf8", str(skill/"scripts/parse_pdf.py"),
                str(cache/(paper+".pdf")), "--id", paper, "--pages", ",".join(str(row[0]) for row in tests),
                "--out", str(parsed), "--preview", "all", "--ocr", "off", "--seconds", "120"]
        subprocess.run(proc, check=True, env={**os.environ, "PYTHONUTF8":"1"})
        src = (cache/(paper+".rst")).read_text(encoding="utf8")
        for number, label, source_label in tests:
            page = json.loads((parsed/f"pages/p{number:04d}.json").read_text(encoding="utf8"))
            block, = [b for b in page["blocks"] if b["kind"] == "equation" and b["text"].endswith(label)]
            line = block["lines"][0]
            raw = line.get("math_markup_candidate", "")
            tags = [(t, unescape(txt)) for t,txt in re.findall(r"<(sup|sub)>([^<]*)</\1>", raw)]
            target = expected_scripts(src, source_label)
            terms = line.get("script_components", [])
            report["displays"].append({"paper":paper, "physical_page":number, "block":block["id"], "label":label,
                "expected":target, "recovered":tags, "match":tags==target,
                "markup_preserves_printed_text":unescape(re.sub(r"</?(?:sup|sub)>","",raw))==block["text"],
                "n_scripts_with_source_boxes":sum(len(s.get("bbox",[]))==4 for s in terms)})
            if paper == "reikeras":
                for n in (2,3,4):
                    item, = [b for b in page["blocks"] if b["kind"] == "equation" and b["text"].endswith(f"({n})")]
                    review = item.get("equation_review", {})
                    report["stacked_displays"].append({"number":n, "requires_review":bool(review),
                            "source_block_count":len(review.get("block_ids",[])), "scope":review.get("bbox"),
                            "emitted_linear_markup":bool(item["lines"][0].get("math_markup_candidate"))})
            if paper == "seabold" and number==4:
                statements = [l for b in page["blocks"] for l in b.get("lines", []) if l["text"].startswith(">>>")]
                report["code_lines_checked"] = len(statements)
                report["code_lines_with_math_markup"] = sum("math_markup_candidate" in l for l in statements)
    report["elapsed_s"] = round(time.monotonic()-start,3)
    report["parser_sha256"] = {p.name:sha256(p.read_bytes()).hexdigest() for p in sorted((skill/"scripts").glob("*.py"))}
    (out/"report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("skill", "inputs", "out"):
        p.add_argument("--"+name, type=Path, required=True)
    args = p.parse_args()
    inputs(args.inputs)
    result = run(args.skill,args.inputs,args.out)
    print(json.dumps({k:v for k,v in result.items() if k not in {"parser_sha256","inputs_sha256"}}, ensure_ascii=False))
