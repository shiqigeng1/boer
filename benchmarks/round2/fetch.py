"""Fetch authors' public files, verify their frozen bytes and render local PDF previews."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import urllib.request


HERE = Path(__file__).resolve().parent
ARCHIVE = "https://raw.githubusercontent.com/scipy-conference/scipy_proceedings_archive/d015f3f70567a517b23c1c3f559c31792e464dfa/scipy2010/papers"


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("group", choices=["first","reserve"])
    args=parser.parse_args()
    if args.group=="first":
        root=HERE
        gold=json.loads((root/"gold.json").read_text(encoding="utf8"))["inputs"]
        urls={"positive.pdf":gold["positive"]["pdf"],"positive.xml":gold["positive"]["source"],
              "compiler.pdf":gold["compiler"]["pdf"],"compiler.rst":gold["compiler"]["source"]}
        renders=[("positive.pdf",5,1400,"positive-p5"),("compiler.pdf",2,1200,"compiler-p2")]
    else:
        root=HERE/"reserve"
        num=json.loads((root/"gold.json").read_text(encoding="utf8"))["numerical_paper"]
        urls={"residual.pdf":num["pdf"],"residual-src.bin":num["tex_archive"],
              "article.pdf":ARCHIVE+"/floehr/floehr.pdf","forecast.rst":ARCHIVE+"/floehr/my_paper.rst"}
        renders=[("residual.pdf",6,1000,"res-p6"),("article.pdf",1,1000,"weather-p1")]
    hashes=json.loads((root/"freeze.json").read_text(encoding="utf8"))["sha256"]
    for name,url in urls.items():
        file=root/name
        if file.exists():
            data=file.read_bytes()
        else:
            request=urllib.request.Request(url,headers={"User-Agent":"Open research layout verification/1.0"})
            with urllib.request.urlopen(request,timeout=60) as reply:
                data=reply.read()
        if hashlib.sha256(data).hexdigest()!=hashes[name]:
            raise ValueError("Publisher bytes differ from frozen source: "+name)
        if not file.exists():
            file.write_bytes(data)
    if args.group=="reserve":
        with tarfile.open(root/"residual-src.bin") as tar:
            member=tar.getmember("residual_v1_arxiv_release.tex")
            assert member.isfile()
            data=tar.extractfile(member).read()
        assert hashlib.sha256(data).hexdigest()==hashes["residual.tex"]
        (root/"residual.tex").write_bytes(data)
    for name,page,scale,prefix in renders:
        subprocess.run(["pdftoppm","-f",str(page),"-l",str(page),"-singlefile","-scale-to",str(scale),"-png",
                        str(root/name),str(root/prefix)],check=True)

if __name__=="__main__":
    main()
