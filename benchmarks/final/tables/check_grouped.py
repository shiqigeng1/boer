"""Audit grouped measurements on public ICML papers and exercise provenance guards."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def read(path):
    return json.loads(path.read_text("utf8"))


def cli(*args):
    return subprocess.run([sys.executable,"-B","-X","utf8",*map(str,args)],capture_output=True,
                          check=True,encoding="utf8",timeout=90).stdout


def main():
    ap=argparse.ArgumentParser()
    for arg in ("skill","gal","gehring","out"):
        ap.add_argument("--"+arg,type=Path,required=True)
    a=ap.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    assert hashlib.sha256(a.gal.read_bytes()).hexdigest()=="bce8ef24a1ccd970cdf741c37872c0941d879ea0c0b8f30c05efb2b4c346dd28"
    assert hashlib.sha256(a.gehring.read_bytes()).hexdigest()=="3b511482fa3379d0a675d4a0c2f7ab0a3bd7726700b6b5e1474243b3ae7d7290"
    sc=a.skill.resolve()/"scripts"
    sys.path.insert(0,str(sc))
    from table_series import parts_from_page
    from horizontal_tables import band_words, caption_measurements
    from table_series import captions
    def lookup(which,label,row,*head):
        flags=[]
        for h in head:flags+=["--column",h]
        out=cli(sc/"find_evidence.py",a.out/which/"document.json","--table",label,"--row",row,*flags)
        return [json.loads(line) for line in out.splitlines()]
    for pdf,name in [(a.gal,"gal"),(a.gehring,"gehring")]:
        cli(sc/"parse_pdf.py",pdf,"--pages","7","--id",name,"--out",a.out/name,"--ocr","off","--preview","all")
    table,=read(a.out/"gal/tables/index.json")["tables"]
    first=table["rows"][0]
    assert (table["header_rows"],table["nrows"],table["ncols"])==(2,12,7)
    assert [(c["col"],c["colspan"]) for c in first]==[(1,1),(2,3),(5,3)]
    green="Avg. Test RMSE and Std. Errors"
    blue="Avg. Test LL and Std. Errors"
    checked=[]
    for row,head,col,estimate,spread in [
        ("Yacht Hydrodynamics",green,"PBP","1.02","0.05"),
        ("Yacht Hydrodynamics",green,"Dropout","1.11","0.38"),
        ("Year Prediction MSD",blue,"Dropout","-3.588","NA")]:
        hit,=lookup("gal","1",row,head,col)
        assert hit["cell"]["measurement"]=={"estimate":estimate,"separator":"±","spread":spread}
        for cell in [hit["row_label"],*hit["column_labels"],hit["cell"]]:
            assert cell["sources"] and all(s["physical_page"]==7 and s["block_id"] and len(s["bbox"])==4 for s in cell["sources"])
        checked.append({"row":row,"header":[head,col],"value":hit["cell"]["text"]})
    assert len(lookup("gal","1","Yacht Hydrodynamics","Dropout"))==2
    assert not lookup("gal","1","Yacht Hydrodynamics","No such group","Dropout")
    p=read(a.out/"gal/pages/p0007.json")
    cap,=captions(p)
    data=read(a.out/"gehring/tables/index.json")["tables"]
    assert sum(t["label"]=="5" for t in data)==1
    assert lookup("gehring","5","1,2,3,4","BLEU")[0]["cell"]["text"]=="21.54"
    p2=deepcopy(p);p2.pop("horizontal_rules_y_x0_x1")
    n,=[part for part in parts_from_page(p2) if part["method"]=="grouped_measurement_columns"]
    assert n["boundary_evidence"] and len(n["cells"])==80
    # Displace the first parent over its neighbor: a misleading duplicate name
    # must never bypass the source geometry.
    p3=deepcopy(p)
    for b in p3["blocks"]:
        for line in b.get("lines",[]):
            for w in line["words"]:
                x0,y0,x1,y1=w["bbox"]
                if 65<y0<74 and 200<x0<340:
                    w["bbox"]=[x0+78,y0,x1+78,y1]
    assert not caption_measurements(p3,cap,[cap])
    p4=deepcopy(p)
    for b in p4["blocks"]:
        for line in b.get("lines",[]):
            line["words"]=[w for w in line["words"] if not (65<w["bbox"][1]<74 and w["bbox"][0]>200)]
    assert not caption_measurements(p4,cap,[cap])
    assert len([c for r in table["rows"][2:] for c in r if c.get("measurement")])==60
    result={"development_source":"https://proceedings.mlr.press/v48/gal16.html","printed_measurement_pairs":60,
            "tested_fields":checked,"unqualified_method_candidates":2,"absent_group_candidates":0,
            "misaligned_parent_rejected":True,"absent_parent_rejected":True,
            "same_words_rules_removed_accepted":True,"gehring_table5_verified_value":"21.54"}
    (a.out/"checked.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":
    main()
