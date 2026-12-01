"""Fetch pinned publisher inputs, run a Skill, then score six selected pages."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PAGES = {"mckinney": "1,2", "seabold": "2,4", "wilson": "2,3"}


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def fetch(inputs):
    inputs.mkdir(parents=True, exist_ok=True)
    for item in json.loads((ROOT / "sources.json").read_text(encoding="utf8")):
        dest = inputs / item["file"]
        if dest.is_file():
            if digest(dest) != item["sha256"]:
                raise ValueError(f"Checksum mismatch in existing {dest}")
            continue
        req = urllib.request.Request(item["url"], headers={"User-Agent": "Open-paper-benchmark/1.0"})
        with tempfile.NamedTemporaryFile(dir=inputs, delete=False) as temp:
            tmp = Path(temp.name)
        try:
            with urllib.request.urlopen(req, timeout=45) as res, tmp.open("wb") as out:
                while chunk := res.read(65536):
                    out.write(chunk)
            if digest(tmp) != item["sha256"]:
                raise ValueError(f"Publisher bytes changed for {dest.name}")
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--skill", required=True, type=Path, help="directory containing scripts/parse_pdf.py")
    ap.add_argument("--inputs", required=True, type=Path, help="local source cache (download on first use)")
    ap.add_argument("--out", required=True, type=Path, help="new, empty evaluation directory")
    ap.add_argument("--stdlib-only", action="store_true", help="run parser with Python -S, disabling site-packages")
    args = ap.parse_args()
    parser = args.skill / "scripts" / "parse_pdf.py"
    if not parser.is_file():
        ap.error(f"Missing parser {parser}")
    if args.out.exists() and any(args.out.iterdir()):
        ap.error("Choose a new or empty output directory")
    fetch(args.inputs)
    args.out.mkdir(parents=True, exist_ok=True)
    for paper, pages in PAGES.items():
        cmd = [sys.executable, "-B", "-X", "utf8"]
        if args.stdlib_only:
            cmd.append("-S")
        cmd += [str(parser), str(args.inputs / (paper + ".pdf")), "--pages", pages, "--out",
                str(args.out / paper), "--id", paper, "--preview", "all", "--seconds", "120"]
        subprocess.run(cmd, check=True)
    subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "evaluate.py"),
                    str(args.out), str(args.out / "report.json"), "--inputs", str(args.inputs)], check=True)
    identity = {p.name: digest(p) for p in sorted((args.skill / "scripts").glob("*.py"))}
    (args.out / "parser-sha256.json").write_text(json.dumps(identity, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
