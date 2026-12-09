"""Export one read-only presentation using the registered Windows Office provider."""
import json
from pathlib import Path
import sys


def export_pdf(progid, source, target):
    from comtypes.client import CreateObject

    office = CreateObject(progid, dynamic=True)
    presentations = office.Presentations
    initially_empty = presentations.Count == 0
    deck = None
    try:
        identity = {"prog_id": progid, "application_name": str(office.Name),
                    "application_path": str(office.Path), "automation_version": str(office.Version)}
        deck = presentations.Open(str(source), -1, 0, 0)
        deck.SaveAs(str(target), 32)
        return identity
    finally:
        if deck is not None:
            deck.Close()
        if initially_empty and presentations.Count == 0:
            office.Quit()


if __name__ == "__main__":
    prog_id, input_path, pdf_path = sys.argv[1:]
    print(json.dumps(export_pdf(prog_id, Path(input_path).resolve(), Path(pdf_path).resolve())))
