---
name: sourcebound-scientific-figures
description: Create, restyle, relabel, or independently check scientific data charts and source-bound figures from tables, case contracts, papers, or existing SVG while preserving data-to-artist mappings, editable text/vectors, provenance, and real SVG/PNG/PDF previews. Use for grouped bars, lines, scatter plots, heatmaps, figure03/source-value reconstruction, and source-preserving chart edits. Do not use to choose statistical tests, invent significance results, or make purely decorative artwork.
---

# Source-bound scientific figures

Deliver a usable figure and its evidence chain, not merely plotting code. The required chain is: actual source → explicit field/entity mapping → editable artifact → real export → mechanical and visual checks → structured result. Preserve the source's scientific claims and uncertainty; do not infer missing values, units, error meanings, sample sizes, or significance.

## 1. Establish the case contract before drawing

The closest non-trigger is a request for statistical-method selection or an image without any scientific source or editable-output requirement; handle those with the appropriate analysis or illustration workflow instead.

For the Harbor runtime:

1. Read `/input/case.json`, `/input/task.md` (or the actual stated task path), every named attachment, and `environment/resources.yaml` when present. Inspect the real files rather than trusting a domain label or filename.
2. Inventory filenames, formats, versions, hashes, page/sheet/table locations, and the requested output formats. For a PDF, extract actual text and render the relevant page; record page numbers. For office files, inspect the underlying objects rather than treating a preview as the editable source.
3. Copy every key from the case's original `output_contract` into a result checklist, including nested keys and required value types. `case_id` is mandatory. Do not replace the case schema with a personal schema and do not omit a field merely because its value is unresolved.
4. Create `/app/work` and `/app/output`. Write an honest partial `/app/output/result.json` as soon as the contract is known, then update it as artifacts pass checks. A partial result must name the exact missing material, illegible source, unsatisfied requirement, or failed operation.
5. Resolve this Skill's resources from the loaded Skill directory, not the process working directory. In Harbor this is normally `/skills/weekly-skill`; the examples below use `SKILL_DIR` as that directory.

Keep intermediate extraction notes, page renders, and temporary recipes under `/app/work`. Put only actual deliverables, previews, provenance, source mappings, change records, and `result.json` under `/app/output`.

## 2. Bind science to sources

Build a source ledger before styling. For tabular work, record at least:

- source identifier/version/hash and sheet/table/page;
- physical source row or JSON pointer for each used record;
- exact category, x, y, error, series, row/column, and color fields;
- exact entity names and required typography;
- axis quantity, unit, scale, baseline and range when specified;
- error-bar meaning, sample size, significance definition and caption evidence **only when supplied**;
- requested manual changes and any unresolved ambiguity.

For a paper-derived scientific figure, record each critical entity, relation and annotation against the original paper/page/region. Preserve capitalization, Greek letters, subscripts and species/gene/protein/compound spelling from the primary source. Do not turn an unverified OCR reading into a definitive label. If an original figure is only a raster or flattened PDF, describe a rebuilt SVG as a **reconstruction**, not as a source-preserving edit.

Do not aggregate, normalize, impute, smooth, reorder, recompute errors, or add significance marks unless the workorder explicitly requests that operation and its method is supplied. Mapping and rendering do not validate a statistical method.

## 3A. Generate a data chart from source records

`scripts/figure_tool.py` supports `grouped_bar`, `line`, `scatter`, and `heatmap`, using CSV, TSV, JSON records, or inline records. It uses Python, NumPy, and Matplotlib. The full interface fixture is `examples/source_value_chart/job.json`; a reusable style is `assets/style.example.json`.

1. Copy the example job into `/app/work`, then replace its synthetic content with the actual case identifiers, source paths, fields, labels, export settings and uncertainties. Keep `schema_version` as `sourcebound-scientific-figure-job/v1`.
2. Use `data.path` relative to the job file, or `data.records` for explicit records. Use `style_path` relative to the job file, or an inline `style` object. Each series needs `field` and may set `label` and `color`. For grouped bars, lines and scatter plots, choose one uncertainty representation per series: `error_field` for a symmetric magnitude, or both `low_field` and `high_field` for absolute interval endpoints. Combining both representations, omitting one endpoint, placing the center outside its interval, or using nonpositive interval endpoints on a log scale is an error. The interval representation is available for reported Low–High ranges of any justified kind; do not relabel one as SD, SEM or a confidence interval.
3. Set `chart.error_meaning` from source evidence whenever any error representation is present. The script does not calculate SD, SEM, confidence intervals or p-values; with `low_field`/`high_field`, it calculates only the two plotting distances `center − low` and `high − center` and records both distances and both absolute endpoints.
4. When series order may change, supply `style.series_colors` as an object keyed by series field, for example `{"female": "#0072B2", "male": "#D55E00"}`. This preserves semantic colors rather than assigning palette positions to whichever series comes first. An explicit per-series `color` remains supported and takes precedence. For bars/lines/scatter, optional `show_values` creates visible value labels; an interval produces `value [low–high]`, and `show_error_values` adds `value ± error` to a symmetric-error label. Without `value_format`, these labels use source-field text as read by the input parser; with `value_format`, they use the explicitly requested display precision, while raw values remain in provenance. `value_label_margin`, `value_label_offset_pt`, `value_label_size_pt` and value-label alignment options control layout. Set `value_label_position` on the chart or an individual series to `above` (the default) or `below`; in the presence of an error representation, these anchor above the upper endpoint or below the lower endpoint, respectively. Inspect actual exports for labels that collide with other text, points, connectors or axes; placement options must not alter the underlying data. Numeric `x_ticks` and matching optional `x_tick_labels` are available for explicit axis ticks. Keep these additions out of a job when exact legacy behavior is required; the symmetric-error, positional-palette and unlabeled defaults remain unchanged.
5. Run from a shell:

```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/figure_tool.py" render \
  --job /app/work/figure.job.json \
  --out /app/output
```

The default output stem is `figure`; set `output_stem` when another name is required. Existing outputs cause a nonzero exit unless `--overwrite` is explicitly appropriate for replacing the current work product.

Generated artifacts are:

- `<stem>.svg`: editable vector primitives, groups and live `<text>`; no raster substitute is inserted;
- `<stem>.png`: real raster export at the requested DPI;
- `<stem>.pdf`: real PDF export with TrueType font output;
- `<stem>.provenance.json`: source hash/version, runtime and font, export settings, element-to-field/row mappings, expected IDs/text, warnings and manual changes;
- `<stem>.render_report.json`: deterministic artifact checks, not a claim of scientific correctness;
- `<stem>.reproduce.job.json`: self-contained job with inline records and inline style for rerunning without the original input path.

Every bar, point, heatmap cell and error association has a stable SVG `id`. A line's connecting path additionally maps to all of its source points and preserves input row order. Legend handles and labels use `legend-swatch-<field>` and `legend-label-<field>` when a grouped-bar/line/scatter legend is shown; their mappings include field, label, color and actual legend index. Optional value labels have `value-label-rNNNNNN-<field>` IDs and their display text is checked in every generated export. For example, an ID such as `bar-r000002-control` leads to a provenance entry containing the original source locator, field names, raw values and actual bar geometry. Use this map in both directions: source row → element ID, and SVG element ID → source row.

The selected font is discovered from the actual runtime. CJK missing glyphs, missing fields, blank/non-finite values, duplicate heatmap cells, ambiguous duplicate bar categories, negative error magnitudes, nonpositive log values, unavailable fonts, existing outputs and failed export checks produce nonzero exits rather than silent substitutions. RGB is recorded; the tool does not claim CMYK conversion.

## 3B. Edit an existing SVG without breaking its source

Use `scripts/svg_edit.py` when the task requests relabeling or restyling an existing editable SVG. It edits only SVG `text`/`tspan` content and a constrained set of visual style attributes. It refuses geometry changes, changed element IDs, selector count mismatches, new raster substitutions, unsupported operations and undocumented edits.

Create an operations JSON with this structure:

```json
{
  "case_id": "actual-case-id",
  "source_version": "actual-source-version",
  "operations": [
    {
      "op": "set_text",
      "match": {"id": "actual-text-id"},
      "value": "Source-verified replacement",
      "source_ref": {"document": "actual-source.pdf", "locator": "page 3, figure 3"},
      "reason": "Correct the label to match the primary source."
    },
    {
      "op": "set_style",
      "match": {"id": "actual-artist-id"},
      "properties": {"fill": "#0072B2", "font-size": "8"},
      "source_ref": {"document": "case.json", "locator": "/style"},
      "reason": "Apply the requested accessible series color and font size."
    }
  ],
  "uncertainty": []
}
```

`match` must contain exactly one selector: `id` or `text_exact`. `expected_count` defaults to 1 and can be set deliberately for a repeated element. Each operation requires a concrete `source_ref` and `reason`. Style edits cannot modify coordinates, paths, transforms, dimensions or viewBox.

Run:

```bash
python "$SKILL_DIR/scripts/svg_edit.py" \
  --source /input/actual-editable.svg \
  --operations /app/work/edit.operations.json \
  --out /app/output \
  --stem edited \
  --renderer auto \
  --dpi 300
```

The editor retains `<stem>.svg`, `<stem>.edit_provenance.json`, and `<stem>.edit_report.json`, and produces real PNG/PDF previews when a renderer is available. `auto` uses CairoSVG when installed, otherwise a detected headless Chromium/Chrome/Edge installation. CairoSVG is the preferred predictable exporter; a browser preview must still be checked for page margins and dimensions. `--renderer none` is only a partial delivery because no rendered preview was checked. If neither renderer works, retain the honest partial report and use an available official renderer; never claim that a preview exists.

For PPTX, DOCX or another Office source, this SVG editor is not sufficient. Copy the original, edit object/text/style properties with the available Office library or XML tools, and render the edited document to PDF/PNG. Do not replace the source document with a flat image. Record object/slide identifiers and every manual modification.

## 4. Verify independently, including what is visible

Mechanical checks and scientific/visual review are separate obligations.

1. Recheck retained chart artifacts independently:

```bash
python "$SKILL_DIR/scripts/figure_tool.py" verify \
  --provenance /app/output/figure.provenance.json \
  --out /app/work/independent.render_report.json
```

Compare the independent report with the render-time report. Confirm source hash, required IDs, live SVG text, absence of a raster substitute, PNG dimensions/DPI/nonblank content and PDF signature. Re-run the self-contained reproduce job in a separate work directory when reproducibility is questioned; compare mapped values and geometry rather than relying on timestamps.

For a two-series line/scatter revision that reorders series, edits selected centers and must preserve exact Low/High bounds, also use `scripts/revision_audit.py`. Prepare the answer key independently of the jobs and generated provenance; `assets/revision-answer-key.example.json` is a synthetic schema fixture, not scientific data or a completed case. Its fields are:

- `series`: one entry per exact y-field key, with visible `label`, expected `color`, `value_field`, `low_field` and `high_field`;
- `before_series_order` and `after_series_order`: the requested field order, including a deliberate reordering when applicable;
- `before_records`: independently read numeric center/low/high values indexed by x/year;
- `value_overrides`: every allowed center change, with `year`, `series`, `before`, `after` and the fixed-bound or other declared revision intent;
- `readback_format`: the explicit Python format specification used by the job's `value_format`, such as `.1f`.

The audit rechecks source input differences, center values, both interval endpoints, point/error colors, actual SVG legend order, stable legend IDs/colors, and visible `value [low–high]` readback text. It separately enumerates intended center changes, unintended center changes and any absolute-bound changes. For WHO GHO `WHOSIS_000001` records only, the optional source check accepts a filtered JSON array of records with `TimeDim`, `Dim1`, `NumericValue`, `Low` and `High`; add each series's exact `source_dimension` (for example `SEX_FMLE`) to the answer key. Omitting `--who-source` skips only that primary-record identity comparison and does not invent source evidence.

```bash
python "$SKILL_DIR/scripts/revision_audit.py" \
  --before-job /app/work/before.job.json \
  --after-job /app/work/after.job.json \
  --before-provenance /app/work/before/figure.provenance.json \
  --after-provenance /app/work/after/figure.provenance.json \
  --answer-key /app/work/independent-answer-key.json \
  --out /app/work/revision-audit.json
```

The command returns zero only when both phases and the change-scope check pass. This is a mechanical audit against a key, not a substitute for inspecting actual figures or an automatic proof that the primary source interpretation is correct.

2. Open the actual PNG with an image viewer/tool. Rasterize the actual PDF separately when PDF is a target artifact. Inspect at delivery size, not only in zoomed source view. Check:
   - scientific entity spelling, source-defined relationships and all requested panels;
   - point/bar/cell values against an independent read of source rows;
   - axis quantity/unit/magnitude/scale, tick extent, baseline, legend-to-series correspondence;
   - error meaning, sample size and significance annotations against supplied evidence;
   - CJK/Greek/subscript rendering, missing glyphs, clipped or overlapping text, panel alignment and color discriminability;
   - required dimensions, resolution, transparency and color-space settings without claiming an unperformed conversion.
3. Inspect the SVG/XML after editing. Confirm that the intended text is still text, source IDs and geometric elements remain present, and no new `<image>` replaced editable content. For Office outputs, reopen the edited file and inspect object editability as well as the rendered preview.
4. Record actual checks, render engine, runtime versions, failures, warnings and manual confirmations. A visually polished figure does not override a source mismatch; a filename or JSON declaration does not prove that a file rendered.

Available scientific Python/PDF/OCR/font/browser/Office tools may differ by runtime. Discover and record the actual tool and version. Never invent an installed dependency, font, resource ID, benchmark score, or successful check.

## 5. Finish `result.json` against the original contract

Populate **all original `output_contract` fields** and `case_id`, using actual relative paths and the required types. Ensure referenced files exist in `/app/output`. In the contract's source/evidence fields, include source identifiers, versions/hashes and precise locators. In change fields, distinguish generated content from source-preserving edits and list manual changes. In status/uncertainty fields, separate:

- **missing material**: a required input was not supplied;
- **unresolved source ambiguity**: material exists but its value or meaning cannot be established reliably;
- **operation/render failure**: a concrete attempted operation failed;
- **completed with checks**: both required artifacts and actual inspections are complete.

Use `partial` whenever a required editable artifact, export, preview, source mapping or scientific check is unresolved. Do not fabricate a value to make the result schema look complete. Include output limitations where the contract permits, and keep detailed diagnostics in provenance/render reports.

## 6. Minimal synthetic calling example

The directory `examples/source_value_chart/` is a synthetic interface example, **not an organizer case or experimental result**. It supplies `case.json`, `task.md`, `data.csv`, and `job.json`. From the Skill directory, run:

```bash
python scripts/figure_tool.py render \
  --job examples/source_value_chart/job.json \
  --out /tmp/sourcebound-example
python scripts/figure_tool.py verify \
  --provenance /tmp/sourcebound-example/figure.provenance.json \
  --out /tmp/sourcebound-example/independent.render_report.json
```

An illustrative successful `result.json` for this synthetic example is:

```json
{
  "case_id": "example-synthetic-001",
  "status": "passed",
  "figure_svg": "figure.svg",
  "figure_png": "figure.png",
  "figure_pdf": "figure.pdf",
  "provenance": "figure.provenance.json",
  "render_report": "figure.render_report.json",
  "sources": [
    {
      "id": "data.csv",
      "version": "synthetic-v1",
      "locators": ["line:2", "line:3"]
    }
  ],
  "uncertainty": [
    "Sample size and experimental meaning are unspecified; no significance test was performed."
  ],
  "change_records": [
    "Generated the example chart from the two supplied synthetic records; no manual source edits."
  ]
}
```

This JSON illustrates the interface only. Real cases must use their own contract and actual hashes, sources, outputs, inspection results and uncertainties.

## 7. Dependencies, scope, and failure handling

Required for chart generation: Python 3.10+, NumPy, and Matplotlib. The source editor additionally uses Matplotlib's PNG reader through `figure_tool.py`. CairoSVG 2.x is optional but recommended for existing-SVG export; a headless Chromium-family browser is the fallback. Install dependencies only when the runtime permits. No internet source, private path, preinstalled personal font, hidden answer, or prepared formal-case output is required by these text resources.

The scripts do not choose statistical methods, infer unprovided captions/sample sizes, perform OCR, or edit flattened raster/PDF content into a genuinely editable source. Those steps require the actual runtime tools and explicit evidence. For unsupported chart types or Office object editing, use the supplied environment tools while retaining the same source ledger, independent render inspection and result contract.

Preserve partial outputs early. When a renderer or dependency is unavailable, report that limitation rather than repeatedly retrying the same failed strategy. When the source is ambiguous or missing, mark the affected result fields and do not silently substitute plausible scientific content.
