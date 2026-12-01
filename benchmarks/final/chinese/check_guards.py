"""Synthetic controls for CJK font-run joining, separate from the paper benchmark."""
import argparse
from copy import deepcopy
from pathlib import Path
import sys


def main():
    p=argparse.ArgumentParser()
    p.add_argument("skill",type=Path)
    args=p.parse_args()
    sys.path.insert(0,str(args.skill.resolve()/"scripts"))
    from layout import merge_cjk_font_runs
    def fragment(text,box,parent=0):
        return {"text":text,"bbox":box,"words":[{"text":text,"bbox":box}],"parent":parent}
    source=[fragment("字符", [10,10,29,20]),fragment("CNN",[27,10,40,20])]
    assert len(merge_cjk_font_runs(deepcopy(source)))==1
    for guard in ["different parent","large gutter","different baseline","mathematical glyphs","only English"]:
        first,second=deepcopy(source)
        if guard=="different parent":second["parent"]=2
        if guard=="large gutter":second=fragment("CNN",[50,10,64,20])
        if guard=="different baseline":second=fragment("CNN",[27,22,40,32])
        if guard=="mathematical glyphs":second["glyphs"]=[{"text":"x"}]
        if guard=="only English":first=fragment("model",[10,10,29,20])
        assert len(merge_cjk_font_runs([first,second]))==2,guard
    print("Five negative synthetic controls passed.")


if __name__=="__main__":
    main()
