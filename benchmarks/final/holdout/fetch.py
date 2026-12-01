"""Fetch the two public papers from the locked publisher URLs, then render the tested pages."""
import hashlib
import json
from pathlib import Path
import subprocess
from urllib.request import Request, urlopen

here=Path(__file__).resolve().parent
protocol=json.loads((here/"protocol.json").read_text("utf8"))
hashes=json.loads((here/"freeze.json").read_text("utf8"))["sha256"]
protocol["sources"]["c"]=json.loads((here/"reserve-gold.json").read_text("utf8"))["source"]
hashes.update(json.loads((here/"reserve-freeze.json").read_text("utf8"))["sha256"])
for key,url in protocol["sources"].items():
    path=here/f"{key}.pdf"
    if not path.is_file():
        with urlopen(Request(url,headers={"User-Agent":"PDF reproduction"}),timeout=60) as r:
            data=r.read()
        assert hashlib.sha256(data).hexdigest()==hashes[path.name],"PDF fingerprint differs"
        path.write_bytes(data)
    assert hashlib.sha256(path.read_bytes()).hexdigest()==hashes[path.name]
for key,n,size,dst in [("a",9,1350,"a-page"),("b",6,1350,"b-page"),("b",1,1150,"b-fig"),("c",15,1260,"c-page")]:
    subprocess.run(["pdftoppm","-f",str(n),"-l",str(n),"-scale-to",str(size),"-singlefile","-png",
                    str(here/f"{key}.pdf"),str(here/dst)],check=True)
