"""Windows creation/rendering and actual native chart readback through COM."""
import argparse
import hashlib
import json
from decimal import Decimal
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


def native_json_value(value):
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [native_json_value(item) for item in value]
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return number if Decimal(str(number)).is_finite() else str(value)


def equal_native_number(value, expected):
    try:
        actual_decimal = Decimal(str(value))
        expected_decimal = Decimal(str(expected))
    except Exception:
        return False
    return actual_decimal.is_finite() and expected_decimal.is_finite() and actual_decimal == expected_decimal


def native_chart_proof(application, source, destination, args):
    """Read the actual native chart; observation-only is not final-label evidence."""
    source = source.resolve()
    destination = destination.resolve()
    if destination.exists() or destination == source:
        raise ValueError("Native chart report must be new and distinct from the source PPTX")
    if args.point_index < 0:
        raise ValueError("--point-index is the zero-based cache index found by inspection")
    report = {
        "schema_version": "pptx-guard-native-chart-proof-v2", "status": "failed",
        "source": str(source), "source_sha256_before_read": hashlib.sha256(source.read_bytes()).hexdigest(),
        "slide": args.slide, "chart_title": args.chart_title, "series": args.series,
        "point_index": args.point_index, "worksheet": args.worksheet, "cell": args.cell,
        "expected_value": args.new_value, "expected_label": args.expected_label,
        "observation_only": bool(args.observe_only),
        "label_check": "observed_only" if args.observe_only else "exact_text" if args.expected_label is not None else "numeric_equivalence",
        "fresh_process_readonly_reopen": True,
        "method": "A fresh invocation of this CLI opens the saved PPTX read-only, activates its embedded workbook, reads native series values, categories and DataLabel.Text, closes without saving, and verifies file bytes.",
    }
    presentation = None
    workbook = None
    try:
        presentation = application.Presentations.Open(str(source), -1, 0, 0)
        report["presentation_application"] = {"name": application.Name, "version": application.Version}
        charts = [shape.Chart for shape in presentation.Slides.Item(args.slide).Shapes
                  if shape.HasChart and shape.Chart.HasTitle and shape.Chart.ChartTitle.Text == args.chart_title]
        if len(charts) != 1:
            raise ValueError(f"Native chart-title selection produced {len(charts)} matches")
        chart = charts[0]
        chart.ChartData.Activate()
        workbook = chart.ChartData.Workbook
        report["workbook_application"] = {"name": workbook.Application.Name, "version": workbook.Application.Version}
        report["workbook_read_only"] = bool(workbook.ReadOnly)
        report["worksheet_value"] = workbook.Worksheets.Item(args.worksheet).Range(args.cell).Value2
        series_snapshots = []
        for number in range(1, chart.SeriesCollection().Count + 1):
            series = chart.SeriesCollection(number)
            values = [native_json_value(value) for value in list(series.Values)]
            try:
                categories = [native_json_value(value) for value in list(series.XValues)]
            except Exception as error:
                categories = None
                category_error = f"{type(error).__name__}: {error}"
            else:
                category_error = None
            labels = [str(series.Points(index).DataLabel.Text) for index in range(1, len(values) + 1)]
            series_snapshots.append({
                "name": series.Name, "values": values, "categories": categories,
                "categories_readable": categories is not None and len(categories) == len(values),
                "categories_read_error": category_error, "labels": labels,
            })
        selected = [record for record in series_snapshots if record["name"] == args.series]
        if len(selected) != 1:
            raise ValueError(f"Native series-label selection produced {len(selected)} matches")
        selected = selected[0]
        if not 0 <= args.point_index < len(selected["values"]):
            raise ValueError("Point index exceeds the native series value count")
        report["series_snapshots"] = series_snapshots
        report["series_values"] = selected["values"]
        report["selected_categories"] = selected["categories"]
        report["selected_categories_readable"] = selected["categories_readable"]
        report["display_label"] = selected["labels"][args.point_index]
        if args.observe_only:
            label_match = None
        elif args.expected_label is not None:
            label_match = report["display_label"] == args.expected_label
        else:
            label_match = equal_native_number(report["display_label"], args.new_value)
        checks = {
            "worksheet_value_matches": equal_native_number(report["worksheet_value"], args.new_value),
            "cache_value_matches": equal_native_number(selected["values"][args.point_index], args.new_value),
            "display_label_matches": label_match,
            "display_label_observed": isinstance(report["display_label"], str),
            "categories_readable": all(record["categories_readable"] for record in series_snapshots),
        }
        report["checks"] = checks
        report["status"] = "passed" if all(
            value for key, value in checks.items()
            if key != "display_label_matches" or not args.observe_only
        ) else "failed"
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
    finally:
        if workbook is not None:
            try:
                editor = workbook.Application
                workbook.Close(False)
                if editor.Workbooks.Count == 0:
                    editor.Quit()
            except Exception as error:
                report["workbook_close_error"] = str(error)
                report["status"] = "failed"
        if presentation is not None:
            try:
                presentation.Saved = True
                presentation.Close()
            except Exception as error:
                report["presentation_close_error"] = str(error)
                report["status"] = "failed"
    report["source_sha256_after_read"] = hashlib.sha256(source.read_bytes()).hexdigest()
    report["source_unchanged_after_reopen"] = report["source_sha256_before_read"] == report["source_sha256_after_read"]
    report.setdefault("checks", {})["native_source_readback_passed"] = report["status"] == "passed" and report["source_unchanged_after_reopen"]
    if not report["checks"]["native_source_readback_passed"]:
        report["status"] = "failed"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    if report["status"] != "passed":
        raise RuntimeError(f"Native chart readback failed; inspect {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("create", "render", "chart-check"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--slide", type=int)
    parser.add_argument("--chart-title")
    parser.add_argument("--series")
    parser.add_argument("--worksheet")
    parser.add_argument("--cell")
    parser.add_argument("--point-index", type=int, help="Zero-based index returned by inspect/edit, not a pre-fed object ID")
    parser.add_argument("--new-value")
    parser.add_argument("--expected-label", help="Exact formatted label for the final target; must match expected_label in the instruction")
    parser.add_argument("--observe-only", action="store_true", help="Before-source snapshot: record old values/categories/labels without claiming a new numeric label; final verification rejects this mode")
    args = parser.parse_args()
    if args.operation == "chart-check":
        required = ("slide", "chart_title", "series", "worksheet", "cell", "point_index", "new_value")
        if any(getattr(args, name) is None for name in required):
            parser.exit(2, "chart-check requires --slide, --chart-title, --series, --worksheet, --cell, --point-index and --new-value\n")
        if args.observe_only and args.expected_label is not None:
            parser.exit(2, "--observe-only records the source state and does not accept --expected-label; use the exact new label only for final verification\n")
        source = args.source.resolve()
        destination = args.destination.resolve()
        try:
            source_alias = destination == source or (destination.exists() and destination.samefile(source))
        except OSError as error:
            parser.exit(2, f"Cannot verify source/proof file identity safely: {error}\n")
        if source_alias:
            parser.exit(2, "Refusing to use the source PPTX as the native-proof report destination\n")
    try:
        from pywintypes import com_error
        from win32com.client import DispatchEx
    except ImportError:
        parser.exit(2, "Install pywin32 in the Windows Python runtime, or use python-pptx and LibreOffice for create/render. Native chart verification requires real compatible COM applications.\n")
    app = DispatchEx("PowerPoint.Application")
    try:
        app.DisplayAlerts = 1
        app.AutomationSecurity = 3
        if args.operation == "create":
            create(app, args.source.resolve(), args.destination.resolve())
        elif args.operation == "render":
            args.destination.resolve().mkdir(parents=True, exist_ok=True)
            render(app, args.source.resolve(), args.destination.resolve())
        else:
            try:
                native_chart_proof(app, args.source, args.destination, args)
            except RuntimeError as error:
                parser.exit(2, f"{error}\n")
    finally:
        # An Office installation can reuse an existing application across COM clients.
        try:
            if app.Presentations.Count == 0:
                app.Quit()
        except com_error as exc:
            if exc.hresult != -2147417848:  # RPC_E_DISCONNECTED
                raise
