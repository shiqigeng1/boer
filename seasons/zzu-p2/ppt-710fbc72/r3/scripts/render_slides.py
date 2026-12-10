#!/usr/bin/env python3
"""Render every PPTX slide to PDF and PNG; create an honest pending review record."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

TOOL_VERSION = "3.0.0"


class RenderError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run_command(command: list[str], timeout: int) -> dict[str, Any]:
    started = time.monotonic()
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    record = {
        "command": command,
        "returncode": completed.returncode,
        "stdout": completed.stdout[-12000:],
        "stderr": completed.stderr[-12000:],
        "seconds": round(time.monotonic() - started, 3),
    }
    if completed.returncode != 0:
        raise RenderError(f"Command failed ({completed.returncode}): {command}\n{completed.stdout}\n{completed.stderr}")
    return record


def power_shell() -> str:
    executable = shutil.which("pwsh") or shutil.which("powershell") or shutil.which("powershell.exe")
    if not executable:
        raise RenderError("PowerPoint engine requested but neither pwsh nor powershell is available")
    return executable


def export_powerpoint(deck: Path, pdf: Path, native_dir: Path | None, timeout: int) -> list[dict[str, Any]]:
    if os.name != "nt":
        raise RenderError("PowerPoint COM export is supported only on Windows")
    native_statement = ""
    native_argument = "[]"
    if native_dir is not None:
        native_dir.mkdir(parents=True, exist_ok=True)
        native_statement = """
$nativeWidth = 1600
$nativeHeight = [int][Math]::Round($nativeWidth * $presentation.PageSetup.SlideHeight / $presentation.PageSetup.SlideWidth)
for ($i = 1; $i -le $presentation.Slides.Count; $i++) {
  $nativePath = Join-Path $NativeDir ("Slide{0}.PNG" -f $i)
  $presentation.Slides.Item($i).Export($nativePath, "PNG", $nativeWidth, $nativeHeight)
}
"""
        native_argument = "[json]$nativeDir"
    script = """
param([string]$Deck, [string]$Pdf, [string]$NativeDir)
$ErrorActionPreference = 'Stop'
$application = $null
$presentation = $null
try {
  $application = New-Object -ComObject PowerPoint.Application
  $presentation = $application.Presentations.Open($Deck, $true, $false, $false)
  $applicationName = $null
  $applicationVersion = $null
  $applicationPath = $null
  try { $applicationName = [string]$application.Name } catch { }
  try { $applicationVersion = [string]$application.Version } catch { }
  try { $applicationPath = [string]$application.Path } catch { }
  $applicationInfo = [ordered]@{ name = $applicationName; version = $applicationVersion; path = $applicationPath }
  Write-Output ("COM_APPLICATION_INFO=" + ($applicationInfo | ConvertTo-Json -Compress))
  $presentation.SaveAs($Pdf, 32)
""" + native_statement + """
  Write-Output ("Exported slides: " + $presentation.Slides.Count)
} finally {
  if ($presentation -ne $null) { $presentation.Close() }
  if ($application -ne $null) { $application.Quit() }
  if ($presentation -ne $null) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($presentation) }
  if ($application -ne $null) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($application) }
  [GC]::Collect()
  [GC]::WaitForPendingFinalizers()
}
"""
    with tempfile.TemporaryDirectory(prefix="pptx-powerpoint-render-") as temporary:
        script_path = Path(temporary) / "export.ps1"
        script_path.write_text(script, encoding="utf-8-sig")
        command = [power_shell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path), "-Deck", str(deck), "-Pdf", str(pdf), "-NativeDir", str(native_dir or "")]
        # native_argument is represented in the manifest to make the selected mode explicit.
        record = run_command(command, timeout)
        match = re.search(r"(?m)^COM_APPLICATION_INFO=(\{.*\})\s*$", record["stdout"])
        if not match:
            raise RenderError("COM renderer did not report its application identity; refusing to label it as a specific Office product")
        record["office_application"] = json.loads(match.group(1))
        record["native_png_mode"] = native_argument
        return [record]


def export_native_grayscale_powerpoint(deck: Path, pdf: Path, timeout: int) -> list[dict[str, Any]]:
    """Export an actual Office grayscale PDF without modifying the delivery PPTX."""
    if os.name != "nt":
        raise RenderError("Native Office grayscale export requires Windows and PrintColorType support")
    original_hash = sha256_file(deck)
    script = """
param([string]$Deck, [string]$Pdf)
$ErrorActionPreference = 'Stop'
$application = $null
$presentation = $null
try {
  $application = New-Object -ComObject PowerPoint.Application
  $presentation = $application.Presentations.Open($Deck, $false, $false, $false)
  $info = [ordered]@{ name=[string]$application.Name; version=[string]$application.Version; path=[string]$application.Path }
  $printTypeBefore = [int]$presentation.PrintOptions.PrintColorType
  $presentation.PrintOptions.PrintColorType = 2
  $printTypeAfter = [int]$presentation.PrintOptions.PrintColorType
  if ($printTypeAfter -ne 2) { throw "Office did not honor PrintColorType=2; readback=$printTypeAfter" }
  $executableVersion = $null
  $executablePath = $null
  foreach ($leaf in @('wpp.exe','POWERPNT.EXE')) {
    $candidate = Join-Path ([string]$application.Path) $leaf
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
      $executablePath = $candidate
      $executableVersion = [string](Get-Item -LiteralPath $candidate).VersionInfo.FileVersion
      break
    }
  }
  Write-Output ("COM_APPLICATION_INFO=" + ($info | ConvertTo-Json -Compress))
  Write-Output ("GRAYSCALE_PRINT_SETTINGS=" + ([ordered]@{before=$printTypeBefore; requested_and_readback=$printTypeAfter; executable_path=$executablePath; executable_version=$executableVersion} | ConvertTo-Json -Compress))
  $presentation.SaveAs($Pdf, 32)
} finally {
  try { if ($presentation -ne $null) { $presentation.Close() } } catch { }
  try { if ($application -ne $null) { $application.Quit() } } catch { }
  try { if ($presentation -ne $null) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($presentation) } } catch { }
  try { if ($application -ne $null) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($application) } } catch { }
  [GC]::Collect()
  [GC]::WaitForPendingFinalizers()
}
"""
    with tempfile.TemporaryDirectory(prefix="pptx-native-grayscale-") as temporary:
        temporary_copy = Path(temporary) / "print-copy.pptx"
        shutil.copyfile(deck, temporary_copy)
        if sha256_file(temporary_copy) != original_hash:
            raise RenderError("The temporary grayscale print copy does not match the source PPTX")
        script_path = Path(temporary) / "grayscale.ps1"
        script_path.write_text(script, encoding="utf-8-sig")
        pdf.parent.mkdir(parents=True, exist_ok=True)
        record = run_command([power_shell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path), "-Deck", str(temporary_copy), "-Pdf", str(pdf)], timeout)
        info = re.search(r"(?m)^COM_APPLICATION_INFO=(\{.*\})\s*$", record["stdout"])
        settings = re.search(r"(?m)^GRAYSCALE_PRINT_SETTINGS=(\{.*\})\s*$", record["stdout"])
        if not info or not settings:
            raise RenderError("Native grayscale renderer did not report application identity and print settings")
        record["office_application"] = json.loads(info.group(1))
        record["grayscale_settings"] = json.loads(settings.group(1))
        record["print_copy_sha256"] = sha256_file(temporary_copy)
    if sha256_file(deck) != original_hash:
        raise RenderError("The source PPTX changed during grayscale export; do not retain it as an unchanged final artifact")
    record["source_sha256"] = original_hash
    record["source_unchanged"] = True
    return [record]


def validate_monochrome_pages(pages: list[Path]) -> list[dict[str, Any]]:
    try:
        from PIL import Image
    except ImportError as exc:
        raise RenderError("Native grayscale verification requires Pillow; do not mark PDF monochrome from an unexamined filename") from exc
    results = []
    for page in pages:
        nonmonochromatic = 0
        with Image.open(page) as image:
            rgb = image.convert("RGB")
            for red, green, blue in rgb.get_flattened_data():
                if red != green or green != blue:
                    nonmonochromatic += 1
        results.append({"png": str(page), "sha256": sha256_file(page), "nonmonochromatic_pixels": nonmonochromatic})
    if any(item["nonmonochromatic_pixels"] for item in results):
        raise RenderError("Office grayscale PDF export produced chromatic pixels; inspect PDF/support rather than calling it a verified monochrome preview")
    return results


def export_soffice(deck: Path, pdf: Path, executable: str, timeout: int) -> list[dict[str, Any]]:
    with tempfile.TemporaryDirectory(prefix="pptx-soffice-render-") as temporary:
        temporary_path = Path(temporary)
        isolated_profile = temporary_path / "libreoffice-profile"
        isolated_profile.mkdir()
        command = [executable, f"-env:UserInstallation={isolated_profile.as_uri()}", "--headless", "--convert-to", "pdf:impress_pdf_Export", "--outdir", str(temporary_path), str(deck)]
        record = run_command(command, timeout)
        generated = temporary_path / f"{deck.stem}.pdf"
        if not generated.is_file():
            candidates = list(temporary_path.glob("*.pdf"))
            if len(candidates) != 1:
                raise RenderError(f"LibreOffice did not produce exactly one PDF in {temporary_path}")
            generated = candidates[0]
        pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(generated, pdf)
        return [record]


def numerical_page(path: Path) -> int:
    match = re.search(r"-(\d+)(?:\.png)$", path.name, flags=re.IGNORECASE)
    if not match:
        raise RenderError(f"Unexpected pdftoppm output name: {path.name}")
    return int(match.group(1))


def rasterize_pdf(pdf: Path, output_dir: Path, executable: str, dpi: int, timeout: int) -> tuple[list[Path], dict[str, Any]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pptx-pdf-pages-") as temporary:
        prefix = Path(temporary) / "page"
        record = run_command([executable, "-png", "-r", str(dpi), str(pdf), str(prefix)], timeout)
        pages = sorted(Path(temporary).glob("page-*.png"), key=numerical_page)
        if not pages:
            raise RenderError("pdftoppm produced no PNG pages")
        for old_page in output_dir.glob("slide-*.png"):
            if re.fullmatch(r"slide-\d+\.png", old_page.name):
                old_page.unlink()
        final_pages = []
        for index, source in enumerate(pages, start=1):
            target = output_dir / f"slide-{index:02d}.png"
            shutil.copy2(source, target)
            final_pages.append(target)
        return final_pages, record


def image_dimensions(paths: list[Path]) -> list[list[int] | None]:
    try:
        from PIL import Image
    except ImportError:
        return [None for _ in paths]
    dimensions = []
    for path in paths:
        with Image.open(path) as image:
            dimensions.append([image.width, image.height])
    return dimensions


def make_contact_sheet(paths: list[Path], destination: Path) -> str | None:
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    if not paths:
        return None
    columns = 2
    thumb_width = 640
    label_height = 34
    thumbnails = []
    for path in paths:
        with Image.open(path) as source:
            image = source.convert("RGB")
            height = round(thumb_width * image.height / image.width)
            image.thumbnail((thumb_width, height), Image.Resampling.LANCZOS)
            thumbnails.append(image.copy())
    cell_height = max(image.height for image in thumbnails) + label_height
    rows = (len(thumbnails) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * thumb_width, rows * cell_height), "#D9DEE7")
    draw = ImageDraw.Draw(sheet)
    for index, image in enumerate(thumbnails):
        x = (index % columns) * thumb_width
        y = (index // columns) * cell_height
        draw.text((x + 12, y + 9), f"Slide {index + 1}", fill="#111827")
        sheet.paste(image, (x, y + label_height))
    sheet.save(destination)
    return "Pillow contact sheet generated"


def natural_native(path: Path) -> int:
    match = re.search(r"(\d+)", path.stem)
    return int(match.group(1)) if match else 0


def write_pending_review(path: Path, deck: Path, pdf: Path, pages: list[Path], output_dir: Path, native_pages: list[Path]) -> None:
    lines = [
        "# Render review — PENDING",
        "",
        "Visual review has not yet been performed. Replace every PENDING with observations after opening each full-size PNG. Do not mark this file passed from the manifest alone.",
        "",
        f"- Deck: `{deck}`",
        f"- PDF: `{pdf}`",
        f"- PDF SHA-256: `{sha256_file(pdf)}`",
        "- visual_status: PENDING",
        "",
        "| Page | PDF-derived PNG | Native Office PNG (if any) | Overflow/clipping | Occlusion | Fonts | Figure/legend/caption | Notes readback | Observations |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for index, page in enumerate(pages, start=1):
        native = str(native_pages[index - 1]) if index <= len(native_pages) else "Not exported"
        lines.append(f"| {index} | `{page}` | `{native}` | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |")
    lines.extend(
        [
            "",
            "## Cross-slide consistency — PENDING",
            "",
            "Check title/footer positions, font hierarchy, spacing, figure scale, page order, and intentional overlap/crop. Record affected page numbers and the corrective action for every failure. Rerender after correction.",
            "",
            f"Contact sheet: `{output_dir / 'contact-sheet.png'}` (navigation aid only; review each page separately).",
            "",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def render(args: argparse.Namespace) -> dict[str, Any]:
    deck = args.deck.expanduser().resolve()
    if not deck.is_file():
        raise RenderError(f"Deck not found: {deck}")
    if deck.suffix.lower() != ".pptx":
        raise RenderError(f"Expected .pptx input, got {deck.suffix}")
    pdf = args.pdf.expanduser().resolve()
    output_dir = args.output_dir.expanduser().resolve()
    pdf.parent.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    grayscale_requested = bool(args.native_grayscale or args.grayscale_pdf is not None)
    grayscale_pdf = args.grayscale_pdf.expanduser().resolve() if args.grayscale_pdf else pdf.with_name(f"{pdf.stem}-grayscale.pdf")
    grayscale_dir = args.grayscale_output_dir.expanduser().resolve() if args.grayscale_output_dir else output_dir / "grayscale-native"
    if grayscale_requested and grayscale_pdf.resolve() == pdf:
        raise RenderError("Grayscale PDF must differ from the color PDF; neither rendering may overwrite the other")
    if grayscale_requested and grayscale_dir.resolve() == output_dir.resolve():
        raise RenderError("Grayscale PNG directory must differ from --output-dir to preserve the color page images")
    if grayscale_requested and grayscale_pdf.suffix.lower() != ".pdf":
        raise RenderError("Grayscale output must be a .pdf path")
    if grayscale_requested and args.engine == "soffice":
        raise RenderError("--native-grayscale requires a PowerPoint-compatible engine and supported PrintColorType, not a post-hoc recolor")
    if pdf.exists():
        pdf.unlink()  # A stale PDF must never satisfy a failed new export.
    selected = args.engine
    soffice = args.soffice or shutil.which("soffice") or shutil.which("libreoffice")
    if selected == "auto":
        if grayscale_requested and os.name == "nt":
            selected = "powerpoint"
        else:
            selected = "soffice" if soffice else ("powerpoint" if os.name == "nt" else "soffice")
    records: list[dict[str, Any]] = []
    native_pages: list[Path] = []
    native_dir = output_dir / "native-office" if args.native_png else None
    if native_dir and native_dir.is_dir():
        for stale_page in native_dir.iterdir():
            if stale_page.is_file() and re.fullmatch(r"Slide\d+\.png", stale_page.name, flags=re.IGNORECASE):
                stale_page.unlink()
    if selected == "soffice":
        if not soffice:
            raise RenderError("No soffice/libreoffice executable found; use --soffice PATH or select another available renderer")
        records.extend(export_soffice(deck, pdf, soffice, args.timeout))
        engine_detail = str(soffice)
    elif selected == "powerpoint":
        if grayscale_requested and grayscale_pdf.is_file():
            grayscale_pdf.unlink()  # Never let a stale grayscale PDF satisfy a failed new export.
        records.extend(export_powerpoint(deck, pdf, native_dir, args.timeout))
        engine_detail = "PowerPoint.Application-compatible COM renderer"
    else:
        raise RenderError(f"Unsupported engine {selected}")
    if not pdf.is_file() or pdf.stat().st_size == 0:
        raise RenderError(f"Renderer did not create a nonempty PDF: {pdf}")
    pdftoppm = args.pdftoppm or shutil.which("pdftoppm")
    if not pdftoppm:
        raise RenderError("pdftoppm is required for per-page PNG review; PDF is preserved at " + str(pdf))
    pages, raster_record = rasterize_pdf(pdf, output_dir, pdftoppm, args.dpi, args.timeout)
    records.append(raster_record)
    review_path = args.review.expanduser().resolve() if args.review else output_dir / "render-review.pending.md"
    write_pending_review(review_path, deck, pdf, pages, output_dir, native_pages)
    grayscale_info = None
    if grayscale_requested:
        gray_commands = export_native_grayscale_powerpoint(deck, grayscale_pdf, args.timeout)
        if not grayscale_pdf.is_file() or grayscale_pdf.stat().st_size == 0:
            raise RenderError("Native grayscale export did not create a nonempty PDF")
        gray_pages, gray_raster_record = rasterize_pdf(grayscale_pdf, grayscale_dir, pdftoppm, args.dpi, args.timeout)
        gray_commands.append(gray_raster_record)
        if len(gray_pages) != len(pages):
            raise RenderError(f"Color/grayscale page count mismatch: {len(pages)} versus {len(gray_pages)}")
        gray_checks = validate_monochrome_pages(gray_pages)
        grayscale_review = args.grayscale_review.expanduser().resolve() if args.grayscale_review else grayscale_dir / "render-review.pending.md"
        write_pending_review(grayscale_review, deck, grayscale_pdf, gray_pages, grayscale_dir, [])
        grayscale_info = {
            "enabled": True,
            "method": "PowerPoint-compatible PrintOptions.PrintColorType=2; PDF saved from a temporary copy of the original PPTX",
            "source_deck_sha256": sha256_file(deck),
            "source_deck_unchanged": True,
            "pdf": str(grayscale_pdf),
            "pdf_sha256": sha256_file(grayscale_pdf),
            "pages": gray_checks,
            "page_count": len(gray_pages),
            "all_pages_monochromatic": True,
            "review_status": "pending",
            "reviewed_pages": [],
            "review_file": str(grayscale_review),
            "commands": gray_commands,
            "verification": "All page pixels have equal RGB channels; this verifies exported monochromaticity, not contrast, glyph readability, or physical ink coverage",
        }
    if native_dir and native_dir.is_dir():
        native_candidates = sorted(native_dir.glob("*.PNG"), key=natural_native) + sorted(native_dir.glob("*.png"), key=natural_native)
        # Avoid duplicates on case-insensitive filesystems.
        seen = set()
        for candidate in native_candidates:
            resolved = str(candidate.resolve()).lower()
            if resolved not in seen:
                seen.add(resolved)
                native_pages.append(candidate)
    dimensions = image_dimensions(pages)
    contact_status = make_contact_sheet(pages, output_dir / "contact-sheet.png")
    write_pending_review(review_path, deck, pdf, pages, output_dir, native_pages)
    manifest = {
        "schema_version": "academic-slide-render/v1",
        "tool_version": TOOL_VERSION,
        "status": "rendered",
        "render_status": "pass",
        "review_status": "pending",
        "reviewed_pages": [],
        "deck": str(deck),
        "deck_sha256": sha256_file(deck),
        "pdf": str(pdf),
        "pdf_sha256": sha256_file(pdf),
        "pdf_bytes": pdf.stat().st_size,
        "engine": selected,
        "engine_detail": engine_detail,
        "office_application": records[0].get("office_application") if selected == "powerpoint" else {"name": "LibreOffice", "executable": engine_detail},
        "dpi": args.dpi,
        "page_count": len(pages),
        "pages": [{"slide_number": index, "png": str(page), "sha256": sha256_file(page), "pixels": dimensions[index - 1]} for index, page in enumerate(pages, start=1)],
        "native_office_png_independent_export": bool(native_pages),
        "native_pages": [str(page) for page in native_pages],
        "contact_sheet": str(output_dir / "contact-sheet.png") if contact_status else None,
        "contact_sheet_status": contact_status or "Pillow unavailable; individual PNGs remain authoritative",
        "grayscale": grayscale_info,
        "review_file": str(review_path),
        "commands": records,
        "runtime": {"python": platform.python_version(), "platform": platform.platform()},
        "warning": "Rendered is not visually approved. Open every full-size PNG and update the review record.",
    }
    manifest_path = args.manifest.expanduser().resolve()
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deck", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True, help="Directory for slide-01.png, slide-02.png, ...")
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--review", type=Path, help="Pending review Markdown to create; existing review is intentionally reset on rerender")
    parser.add_argument("--engine", choices=("auto", "soffice", "powerpoint"), default="auto")
    parser.add_argument("--soffice", help="Explicit LibreOffice executable")
    parser.add_argument("--pdftoppm", help="Explicit pdftoppm executable")
    parser.add_argument("--native-png", action="store_true", help="Also export native PNGs from PowerPoint for an independent visual view")
    parser.add_argument("--native-grayscale", action="store_true", help="Export and verify an actual Office grayscale PDF and PNG pages from an unchanged temporary PPTX copy")
    parser.add_argument("--grayscale-pdf", type=Path, help="Explicit native grayscale PDF path; also enables native grayscale")
    parser.add_argument("--grayscale-output-dir", type=Path, help="Directory for grayscale page PNGs; must not be the color output directory")
    parser.add_argument("--grayscale-review", type=Path, help="Pending review Markdown for grayscale page verification")
    parser.add_argument("--dpi", type=int, default=144)
    parser.add_argument("--timeout", type=int, default=180, help="Timeout per renderer command in seconds")
    parser.add_argument("--version", action="version", version=f"%(prog)s {TOOL_VERSION}")
    args = parser.parse_args(argv)
    if args.dpi < 72 or args.dpi > 300:
        parser.error("--dpi must be between 72 and 300")
    if args.timeout < 10:
        parser.error("--timeout must be at least 10 seconds")
    try:
        result = render(args)
        print(json.dumps({"status": result["status"], "review_status": result["review_status"], "page_count": result["page_count"], "pdf": result["pdf"], "manifest": str(args.manifest.resolve())}, ensure_ascii=False))
        return 0
    except (RenderError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
