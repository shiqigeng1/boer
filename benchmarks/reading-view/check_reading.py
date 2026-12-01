"""Check BERT physical page 7 in the end-user reading view against print."""
import argparse
from collections import Counter
from html import unescape
from html.parser import HTMLParser
import json
from pathlib import Path
import re


# Copy row labels, dashes and numbers from ACL paper N19-1423, printed page 4177.
# The vertical bars below preserve the empty Dev/F1 cell of SLQA+.
PRINT_ROWS = [
    """Human|-|-|82.3|91.2
#1 Ensemble - nlnet|-|-|86.0|91.7
#2 Ensemble - QANet|-|-|84.5|90.5
BiDAF+ELMo (Single)|-|85.6|-|85.8
R.M. Reader (Ensemble)|81.2|87.9|82.3|88.5
BERTBASE (Single)|80.8|88.5|-|-
BERTLARGE (Single)|84.1|90.9|-|-
BERTLARGE (Ensemble)|85.8|91.8|-|-
BERTLARGE (Sgl.+TriviaQA)|84.2|91.1|85.1|91.8
BERTLARGE (Ens.+TriviaQA)|86.2|92.2|87.4|93.2""",
    """Human|86.3|89.0|86.9|89.5
#1 Single - MIR-MRC (F-Net)|-|-|74.8|78.0
#2 Single - nlnet|-|-|74.2|77.1
unet (Ensemble)|-|-|71.4|74.9
SLQA+ (Single)|-||71.4|74.4
BERTLARGE (Single)|78.7|81.9|80.0|83.1""",
    """ESIM+GloVe|51.9|52.7
ESIM+ELMo|59.1|59.2
OpenAI GPT|-|78.0
BERTBASE|81.6|-
BERTLARGE|86.6|86.3
Human (expert)†|-|85.0
Human (5 annotations)†|-|88.0""",
]


class TableCells(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self.cell = None

    def handle_starttag(self, name, attrs):
        if name == "table":
            self.tables.append([])
        elif name == "tr":
            self.tables[-1].append([])
        elif name in ("th", "td"):
            self.cell = []
            self.tables[-1][-1].append((name, dict(attrs), self.cell))

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, name):
        if name in ("th", "td"):
            self.cell = None


def check(directory):
    md = (directory/"document.md").read_text(encoding="utf8")
    guide = (directory/"reading-guide.md").read_text(encoding="utf8")
    meta = json.loads((directory/"pages/p0007.json").read_text(encoding="utf8"))
    parser = TableCells()
    parser.feed(md)
    assert len(parser.tables) == 3
    rows_checked = fields_checked = 0
    lens = []
    for index, (gold, table) in enumerate(zip(PRINT_ROWS, parser.tables)):
        observed = [["".join(value) for _,_,value in row] for row in table]
        assert observed[0] == ["System", "Dev", "Test"]
        if index < 2:
            assert [attrs.get("colspan") for _,attrs,_ in table[0]] == ["1","2","2"]
            assert observed[1] == ["","EM","F1","EM","F1"]
            groups = [row[0] for row in observed if len(row) == 1]
            assert groups == ["Top Leaderboard Systems (Dec 10th, 2018)", "Published", "Ours"]
        expected = [row.split("|") for row in gold.splitlines()]
        observed = [row for row in observed[(2 if index < 2 else 1):] if len(row) > 1]
        for row in observed:
            row[0] = re.sub(r"BERT (BASE|LARGE)", r"BERT\1", row[0])
        assert observed == expected, (index, observed, expected)
        rows_checked += len(expected)
        fields_checked += sum(len(row)-1 for row in expected)
        lens.append(len(table))
    ids = Counter(re.findall(r'\bid="([^"]+)"', md))
    assert max(ids.values()) == 1
    links = re.findall(r'\]\(([^()]+)\)', guide)
    for link in links:
        path, _, fragment = link.partition("#")
        assert (directory/path).is_file() and (not fragment or fragment in ids), link
    landmarks = ["Table 2: SQuAD 1.1 results.", "Table 3: SQuAD 2.0 results.",
                 "tuning data, we only lose", "4.3 SQuAD v2.0", "The SQuAD 2.0 task extends",
                 "We use a simple approach", "Table 4: SWAG Dev and Test accuracies.",
                 "We did not use TriviaQA", "The results compared to prior leaderboard",
                 "4.4 SWAG", "The Situations With Adversarial Generations", "When fine-tuning on the SWAG",
                 "We fine-tune the model for 3 epochs", "5 Ablation Studies", "In this section, we perform",
                 "12 The TriviaQA data we used consists of paragraphs from"]
    assert all(md.count(s) == 1 for s in landmarks)
    positions = [md.index(s) for s in landmarks]
    assert positions == sorted(positions)
    assert all(x in guide for x in ("4.3 SQuAD v2.0", "4.4 SWAG", "5 Ablation Studies"))
    assert all(x in md for x in ("wide margin.12", "shown in Table 3", "presented in Table 4",
                                 "the SWAG paper.", "that contain at least one of the provided possible answers."))
    math_lines = [line for block in meta["blocks"] for line in block.get("lines", [])
                  if line["text"].startswith(("compare the score", "answer when"))]
    assert len(math_lines) == 2
    for ln in math_lines:
        raw = ln.get("math_markup_candidate", "")
        assert raw in md and "<sub>null</sub>" in raw
        assert unescape(re.sub(r"</?(?:sub|sup)>", "", raw)) == ln["text"]
    return dict(data_rows=rows_checked, data_fields=fields_checked, physical_table_rows=lens,
                unique_and_ordered_text_landmarks=len(landmarks), reference_links_resolved=len(links),
                headings_in_index=3, inline_math_word_boundaries=2)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    print(json.dumps(check(p.parse_args().folder), indent=2))
