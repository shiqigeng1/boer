#!/usr/bin/env python3
"""Generate a fresh synthetic template/deck/figure fixture; never a final answer."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageDraw, ImageFont
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import PP_PLACEHOLDER
    from pptx.util import Inches, Pt
except ImportError as exc:
    print("Fixture requires python-pptx and Pillow in an authorized work-local environment.", file=sys.stderr)
    raise SystemExit(3) from exc

SYNTHETIC_DISCLAIMER = "SYNTHETIC SOFTWARE FIXTURE - no empirical claims"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def font(size: int, bold: bool = False) -> Any:
    candidates = ["DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", "arialbd.ttf" if bold else "arial.ttf"]
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def make_figure(path: Path) -> None:
    width, height = 1600, 1050
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    # At the planned display size, 48 source pixels is approximately 14 pt.
    title_font = font(60, bold=True)
    label_font = font(50)
    tick_font = font(48)
    legend_font = font(48)
    draw.text((80, 28), "Synthetic fixed values - illustrative only", fill="#172B4D", font=title_font)
    left, top, right, bottom = 190, 150, 1190, 820
    minimum, maximum = 0.8, 1.8
    for tick in range(8, 19, 2):
        value = tick / 10
        y = bottom - (value - minimum) / (maximum - minimum) * (bottom - top)
        draw.line((left, y, right, y), fill="#D9E1EA", width=2)
        draw.text((65, y - 27), f"{value:.1f}", fill="#334155", font=tick_font)
    for cycle in range(4):
        x = left + cycle / 3 * (right - left)
        draw.line((x, top, x, bottom), fill="#EEF2F6", width=2)
        draw.text((x - 13, bottom + 20), str(cycle), fill="#334155", font=tick_font)
    draw.line((left, top, left, bottom), fill="#334155", width=4)
    draw.line((left, bottom, right, bottom), fill="#334155", width=4)
    draw.text(((left + right) // 2 - 55, 925), "Cycle", fill="#172B4D", font=label_font)
    y_label = Image.new("RGBA", (680, 80), (255, 255, 255, 0))
    y_draw = ImageDraw.Draw(y_label)
    y_draw.text((0, 3), "Synthetic endpoint (a.u.)", fill="#172B4D", font=label_font)
    y_label = y_label.rotate(90, expand=True)
    image.paste(y_label, (15, 280), y_label)
    draw.rounded_rectangle((245, 140, 730, 355), radius=12, outline="#94A3B8", width=2)
    control = [1.00, 1.02, 1.01, 1.03]
    treatment = [1.00, 1.12, 1.36, 1.58]
    series = [("Control", control, "#2A6F97"), ("Treatment", treatment, "#B3523D")]
    for series_index, (name, values, color) in enumerate(series):
        points = []
        for cycle, value in enumerate(values):
            x = left + cycle / 3 * (right - left)
            y = bottom - (value - minimum) / (maximum - minimum) * (bottom - top)
            points.append((x, y))
        draw.line(points, fill=color, width=8)
        for x, y in points:
            draw.ellipse((x - 10, y - 10, x + 10, y + 10), fill=color, outline="white", width=3)
        draw.text((390, 175 + series_index * 90), name, fill=color, font=legend_font)
        draw.line((280, 205 + series_index * 90, 350, 205 + series_index * 90), fill=color, width=8)
    draw.text((875, 385), "No variance defined", fill="#475569", font=font(38))
    draw.text((80, 990), SYNTHETIC_DISCLAIMER, fill="#6B7280", font=font(32, bold=True))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, dpi=(180, 180))


def set_layout_placeholder(layout: Any, types: set[Any], box: tuple[float, float, float, float], font_size: float) -> None:
    for shape in layout.placeholders:
        if shape.placeholder_format.type in types:
            shape.left, shape.top, shape.width, shape.height = [Inches(value) for value in box]
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(font_size)
                    run.font.color.rgb = RGBColor(0x17, 0x2B, 0x4D)


def make_template(path: Path) -> None:
    presentation = Presentation()
    presentation.slide_width = Inches(13.333333)
    presentation.slide_height = Inches(7.5)
    title_layout = presentation.slide_layouts[0]
    content_layout = presentation.slide_layouts[1]
    set_layout_placeholder(title_layout, {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE}, (0.65, 0.55, 12.0, 2.35), 30)
    set_layout_placeholder(title_layout, {PP_PLACEHOLDER.SUBTITLE}, (0.75, 3.15, 11.8, 0.9), 20)
    set_layout_placeholder(content_layout, {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE}, (0.55, 0.30, 12.2, 1.20), 28)
    set_layout_placeholder(content_layout, {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT}, (0.65, 1.75, 12.0, 4.65), 20)
    slide = presentation.slides.add_slide(title_layout)
    slide.shapes.title.text = "TARGET TEMPLATE — fixture example slide to be removed"
    slide.notes_slide.notes_text_frame.text = "Template example only."
    presentation.core_properties.title = "Synthetic constrained academic target template"
    presentation.core_properties.subject = SYNTHETIC_DISCLAIMER
    presentation.save(path)


def make_starting_deck(path: Path, source_text: str) -> None:
    presentation = Presentation()
    presentation.slide_width = Inches(10)
    presentation.slide_height = Inches(7.5)
    source_lines = source_text.splitlines()
    formal_heading = source_lines.index("## Formal title")
    title = next(line.strip() for line in source_lines[formal_heading + 1 :] if line.strip())
    slide = presentation.slides.add_slide(presentation.slide_layouts[0])
    slide.shapes.title.text = title
    slide.placeholders[1].text = "Old 4:3 starting deck; synthetic content only"
    slide.notes_slide.notes_text_frame.text = "Synthetic starting-deck note."
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Old workflow and results slide"
    slide.placeholders[1].text = "Control: 1.00, 1.02, 1.01, 1.03\nTreatment: 1.00, 1.12, 1.36, 1.58\nNo statistical or clinical interpretation is defined."
    slide.notes_slide.notes_text_frame.text = "Source: source.md, Fixed chart values."
    presentation.core_properties.title = "Synthetic 4:3 starting deck"
    presentation.save(path)


def replace_tokens(value: Any, fixture_dir: Path) -> Any:
    root = fixture_dir.as_posix()
    if isinstance(value, str):
        return value.replace("__FIXTURE_DIR__", root)
    if isinstance(value, list):
        return [replace_tokens(item, fixture_dir) for item in value]
    if isinstance(value, dict):
        return {key: replace_tokens(item, fixture_dir) for key, item in value.items()}
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    output = args.output_dir.expanduser().resolve()
    if output.exists() and any(output.iterdir()):
        print(f"Refusing to overwrite a nonempty fixture directory: {output}", file=sys.stderr)
        return 2
    output.mkdir(parents=True, exist_ok=True)
    resource_dir = Path(__file__).resolve().parent
    for name in ("case.json", "task.md", "source.md"):
        shutil.copy2(resource_dir / name, output / name)
    source_text = (output / "source.md").read_text(encoding="utf-8")
    make_template(output / "target-template.pptx")
    make_starting_deck(output / "starting-deck.pptx", source_text)
    make_figure(output / "figure.png")
    plan = json.loads((resource_dir / "slide-plan.template.json").read_text(encoding="utf-8"))
    plan = replace_tokens(plan, output)
    (output / "slide-plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    files = ["case.json", "task.md", "source.md", "target-template.pptx", "starting-deck.pptx", "figure.png", "slide-plan.json"]
    manifest = {
        "synthetic": True,
        "formal_organizer_case": False,
        "files": {name: {"bytes": (output / name).stat().st_size, "sha256": sha256_file(output / name)} for name in files},
        "note": "Inputs only. No final presentation, render, score, or benchmark answer is included.",
    }
    (output / "fixture-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "pass", "output_dir": str(output), "files": files}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
