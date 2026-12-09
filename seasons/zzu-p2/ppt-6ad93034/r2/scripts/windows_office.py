"""Native, optional Windows backend. The Linux workflow uses python-pptx and LibreOffice."""
import argparse
import json
from pathlib import Path


def fill(shape, name, value):
    shape.Name = name
    shape.TextFrame.TextRange.Text = value


def create(application, plan_path, destination):
    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    if not plan.get("slides"):
        raise ValueError("Page plan must include at least one slide")
    presentation = application.Presentations.Add(0)
    try:
        presentation.PageSetup.SlideWidth = 960
        presentation.PageSetup.SlideHeight = 540
        for index, spec in enumerate(plan["slides"], start=1):
            title_page = spec.get("role") == "title"
            slide = presentation.Slides.Add(index, 1 if title_page else 2)
            fill(slide.Shapes.Placeholders.Item(1), "SlideClaim", spec["claim"])
            body = slide.Shapes.Placeholders.Item(2)
            fill(body, "PresentationSubtitle" if title_page else "SupportingPoints",
                 "\r".join(spec.get("bullets", [])))
            if spec.get("evidence"):
                locator = slide.Shapes.AddTextbox(1, 36, 492, 888, 28)
                fill(locator, "EvidenceLocator", spec["evidence"])
                locator.TextFrame.TextRange.Font.Size = 9
            if spec.get("figure"):
                figure = spec["figure"]
                image = (plan_path.parent / figure["path"]).resolve(strict=True)
                left, top, width, height = figure["position_inches"]
                picture = slide.Shapes.AddPicture(str(image), 0, -1, left * 72, top * 72,
                                                  width * 72 if width else -1, height * 72 if height else -1)
                picture.Name = "SourceFigure"
            if spec.get("speaker_notes"):
                note_body = next(shape for shape in slide.NotesPage.Shapes
                                 if shape.Type == 14 and shape.PlaceholderFormat.Type == 2)
                note_body.TextFrame.TextRange.Text = spec["speaker_notes"]
        presentation.SaveAs(str(destination), 24)
    finally:
        presentation.Saved = True
        presentation.Close()


def render(application, source, output_dir):
    presentation = application.Presentations.Open(str(source), -1, 0, 0)
    try:
        height = round(1600 * presentation.PageSetup.SlideHeight / presentation.PageSetup.SlideWidth)
        for index in range(1, presentation.Slides.Count + 1):
            picture = output_dir / f"slide-{index:03}.png"
            presentation.Slides.Item(index).Export(str(picture), "PNG", 1600, height)
        presentation.SaveAs(str(output_dir / (source.stem + ".pdf")), 32)
    finally:
        presentation.Close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("create", "render"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        from pywintypes import com_error
        from win32com.client import DispatchEx
    except ImportError:
        parser.exit(2, "Install pywin32 in the Windows Python runtime, or use python-pptx and LibreOffice.\n")
    app = DispatchEx("PowerPoint.Application")
    try:
        app.DisplayAlerts = 1
        app.AutomationSecurity = 3
        if args.operation == "create":
            create(app, args.source.resolve(), args.destination.resolve())
        else:
            render(app, args.source.resolve(), args.destination.resolve())
    finally:
        # An Office installation can reuse an existing application across COM clients.
        try:
            if app.Presentations.Count == 0:
                app.Quit()
        except com_error as exc:
            # Closing the last hidden document can release the application automatically.
            if exc.hresult != -2147417848:  # RPC_E_DISCONNECTED
                raise
