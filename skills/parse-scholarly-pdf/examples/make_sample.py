"""Generate a two-page typesetting specimen, not a competition case."""
import argparse
from pathlib import Path
from reportlab.pdfgen import canvas


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    opts = parser.parse_args()
    opts.output.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(opts.output), pagesize=(480, 560), invariant=True)
    c.setTitle("Layout specimen")
    c.setAuthor("Typesetting example")
    for page in (1, 2):
        c.setFont("Helvetica", 8)
        c.drawString(38, 543, "Typesetting specimen")
        c.drawCentredString(240, 18, str(page))
        c.setFont("Helvetica-Bold", 18)
        c.drawString(36, 492, "Layout specimen" if page == 1 else "Continuation")
        c.setFont("Helvetica", 11)
        # Paint alternating at each baseline; the intended order is down each column.
        for line in range(1, 7):
            y = 443 - 17*line
            c.drawString(38, y, f"Left passage L{page}.{line} keeps its line.")
            c.drawString(258, y, f"Right passage R{page}.{line} stays here.")
        if page == 1:
            c.setFont("Helvetica-Bold", 11)
            c.drawString(38, 288, "Table 1. Alignment specimen")
            c.setFont("Helvetica", 11)
            for y in (275, 248, 221):
                c.line(38, y, 326, y)
            for x in (38, 326):
                c.line(x, 221, x, 275)
            c.line(176, 221, 176, 248)
            c.drawString(45, 258, "Merged heading")
            c.drawString(45, 231, "A1")
            c.drawString(184, 231, "B1")
        else:
            c.drawString(38, 286, "The following line checks script positioning.")
            c.drawString(118, 235, "z = x")
            c.setFont("Helvetica", 7)
            c.drawString(142, 241, "2")
            c.setFont("Helvetica", 11)
            c.drawString(308, 235, "(1)")
        c.showPage()
    c.save()


if __name__ == "__main__":
    main()
