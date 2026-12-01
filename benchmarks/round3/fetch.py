"""Download the two publisher PDFs and verify their previously locked fingerprints."""
from pathlib import Path
from urllib.request import Request, urlopen
import hashlib
import json

ROOT=Path(__file__).resolve().parent
def main():
    expected=json.loads((ROOT/"freeze.json").read_text(encoding="utf8"))["sha256"]
    sources=json.loads((ROOT/"gold.json").read_text(encoding="utf8"))["sources"]
    expected.update(json.loads((ROOT/"final-freeze.json").read_text(encoding="utf8"))["sha256"])
    sources["c"]=json.loads((ROOT/"final-gold.json").read_text(encoding="utf8"))["source"]
    expected.update(json.loads((ROOT/"last-freeze.json").read_text(encoding="utf8"))["sha256"])
    sources["d"]=json.loads((ROOT/"last-gold.json").read_text(encoding="utf8"))["source"]
    for key,url in sources.items():
        p=ROOT/f"paper-{key}.pdf"
        if p.exists():
            data=p.read_bytes()
        else:
            with urlopen(Request(url,headers={"User-Agent":"Local paper reproduction"}),timeout=90) as r:
                data=r.read()
        if hashlib.sha256(data).hexdigest()!=expected[p.name]:
            raise ValueError(f"Source digest differs from locked document: {p.name}")
        if not p.exists():
            p.write_bytes(data)

if __name__=="__main__":
    main()
