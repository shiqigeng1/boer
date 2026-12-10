---
name: sourcebound-scientific-figures
description: Create, restyle, relabel, or independently check scientific data charts and source-bound figures from tables, case contracts, papers, or existing SVG while preserving data-to-artist mappings, editable text/vectors, provenance, and real SVG/PNG/PDF previews. Use for grouped bars, numeric lines, scatter plots, heatmaps, fixed-cadence ISO-date plots that distinguish measured zero, blank and unreported periods, figure03/source-value reconstruction, and source-preserving chart edits. Do not use to choose statistical tests, impute missing measurements, invent significance results, or make purely decorative artwork.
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
- for time series, the requested calendar, evidence distinguishing an explicit blank from an absent source row, original quality attributes, and the original entity/date index used to reconstruct each point;
- requested manual changes and any unresolved ambiguity.

For a paper-derived scientific figure, record each critical entity, relation and annotation against the original paper/page/region. Preserve capitalization, Greek letters, subscripts and species/gene/protein/compound spelling from the primary source. Do not turn an unverified OCR reading into a definitive label. If an original figure is only a raster or flattened PDF, describe a rebuilt SVG as a **reconstruction**, not as a source-preserving edit.

Do not aggregate, normalize, impute, smooth, reorder, recompute errors, or add significance marks unless the workorder explicitly requests that operation and its method is supplied. Mapping and rendering do not validate a statistical method.

## 3A. Generate a data chart from source records

`scripts/figure_tool.py` supports `grouped_bar`, `line`, `scatter`, and `heatmap`, using CSV, TSV, JSON records, or inline records. It uses Python, NumPy, and Matplotlib. The full interface fixture is `examples/source_value_chart/job.json`; a reusable style is `assets/style.example.json`.

1. Copy the example job into `/app/work`, then replace its synthetic content with the actual case identifiers, source paths, fields, labels, export settings and uncertainties. Keep `schema_version` as `sourcebound-scientific-figure-job/v1`.
2. Use `data.path` relative to the job file, or `data.records` for explicit records. Use `style_path` relative to the job file, or an inline `style` object. Each series needs `field` and may set `label` and `color`. For grouped bars, lines and scatter plots, choose one uncertainty representation per series: `error_field` for a symmetric magnitude, or both `low_field` and `high_field` for absolute interval endpoints. Combining both representations, omitting one endpoint, placing the center outside its interval, or using nonpositive interval endpoints on a log scale is an error.
3. Set `chart.error_meaning` from source evidence whenever any error representation is present. The script does not calculate SD, SEM, confidence intervals or p-values. With `low_field`/`high_field`, it calculates only the two plotting distances `center − low` and `high − center` and records both distances and both absolute endpoints. A reported Low–High range is not automatically an SD, SEM or confidence interval; never treat its half-width as a symmetric error or shift it with a revised center.
4. When series order may change, supply `style.series_colors` as an object keyed by exact series fields, for example `{"control": "#0072B2", "treatment": "#D55E00"}`. An explicit per-series `color` takes precedence. Without either, the original positional palette intentionally remains: it is not a guarantee of semantic color stability under reordering.
5. For bars, lines and scatter plots, optional `show_values` displays exact readbacks. An interval produces `value [low–high]`; `show_error_values` adds `value ± error` to a symmetric-error label. Without `value_format`, the source field's parsed text is retained; with it, the explicitly requested format controls display precision without changing the raw mapping. `value_label_margin`, `value_label_offset_pt`, `value_label_size_pt` and alignment options control layout. Set `value_label_position` on the chart or a series to `above` (default) or `below`; with an uncertainty interval these anchor beyond the upper or lower endpoint. Numeric `x_ticks` and matching optional `x_tick_labels` are available for numeric axes. Inspect actual exports for collisions; do not use layout options to alter values. Legacy numeric defaults, symmetric errors and unlabeled rendering remain supported.
6. Run from a shell:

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

Every bar, point, heatmap cell and error association has a stable SVG `id`. A legacy numeric line connector preserves input row order. Legend handles and labels use `legend-swatch-<field>` and `legend-label-<field>` when a grouped-bar/line/scatter legend is shown; their mappings include field, label, color and actual legend index. Optional value labels have `value-label-rNNNNNN-<field>` IDs. For example, `bar-r000002-control` has a provenance entry containing the original source locator, field names, raw values and actual geometry. Use this map in both directions: source row → element ID, and SVG element ID → source row.

The selected font is discovered from the actual runtime. CJK missing glyphs, missing fields, blank/non-finite values, duplicate heatmap cells, ambiguous duplicate bar categories, negative error magnitudes, nonpositive log values, unavailable fonts, existing outputs and failed export checks produce nonzero exits rather than silent substitutions. RGB is recorded; the tool does not claim CMYK conversion.

### Fixed-cadence temporal extension

For `line` or `scatter` only, set `chart.x_type` to `date` and declare an ISO-date calendar. Numeric zero is an observation with a main-axis point. `null`, an empty CSV value or a whitespace-only field is an explicit blank; it is neither zero nor connected across. An entire source row absent within the requested calendar is **unreported in this source window**, not proof of zero, instrument failure or any physical cause. The default `missing_data_policy` is `error`, not silent interpolation or zero-filling; select `gap` only when a source-aware job explicitly requests line breaks. A temporal figure still requires at least one finite ordinary numeric observation; an entirely nonnumeric status table must not be presented as a quantitative chart.

Add the following configuration fragment to the job's existing `chart` and `style`; it is a schema example, not observational data.

```json
{
  "chart": {
    "kind": "line",
    "x_type": "date",
    "x_field": "date",
    "calendar": {"start": "2020-04-01", "end": "2020-04-14", "step_days": 1},
    "missing_data_policy": "gap",
    "show_source_status": true,
    "x_label": "Date (YYYY-MM-DD)",
    "y_label": "Daily precipitation (mm)",
    "x_ticks": ["2020-04-01", "2020-04-07", "2020-04-14"],
    "x_date_format": "%m-%d",
    "series": [
      {"field": "site_a", "label": "Site A", "presence_field": "site_a_present", "quality_field": "site_a_attributes", "trace_flags": ["T"]},
      {"field": "site_b", "label": "Site B", "presence_field": "site_b_present"}
    ]
  },
  "style": {
    "series_colors": {"site_a": "#0072B2", "site_b": "#D55E00"}
  }
}
```

Calendar rules are deliberately explicit:

- `start` and `end` are inclusive `YYYY-MM-DD` boundaries. `step_days` is a positive integer, `end − start` must be an exact multiple of the step, and at most 5000 periods are allowed. `x_ticks`, if supplied, is a list of ISO dates within the calendar. `x_date_format` is a `datetime.strftime` format, with optional `x_tick_rotation`. Use an integer `x_padding_days` for full-day calendar padding.
- A date outside the requested calendar, a duplicated date, an invalid timestamp, an invalid endpoint grid or an explicit `x_scale: "log"` is rejected. No variable-month approximation, fuzzy parsing, silent resampling or replacement of real intervals with equally spaced category indices occurs.
- In this optional branch, true zeros remain visible at a zero baseline (`clip_on=False` for main numeric markers). Nonnumeric states break the line; they do not acquire fabricated numeric coordinates.

Binding a wide records table back to sparse primary records requires metadata when necessary:

- `presence_field` must contain JSON booleans. With a valid blank numeric field, `true` means that a source record explicitly carries a null; `false` means that no source record exists for that entity/period. A present flag of `false` combined with an apparently numeric value is contradictory and is rejected. The flag can be `null` only when the entire date row is absent.
- If each wide row has one physical source record and every series is represented in that record, it is present. If the same date row was fabricated by pivoting sparse long data, the physical presence of another station's record cannot establish this series' presence. Derive one boolean per entity/period from the original long records, and retain original array indices separately in the working copy/source audit. Never infer presence from an empty value in a neighboring field.
- Without `presence_field`, a missing numeric value in an existing date row is treated as an explicit null. A date row entirely absent from the input but within the declared calendar becomes unreported. Do not use this inference for an ambiguous wide table; supply the per-series presence flags instead.
- A `quality_field` may be retained as raw source text. Only an explicitly declared first comma-separated token in `trace_flags` is treated as a documented nonnumeric Trace event; its numeric field remains unchanged but is not plotted as an ordinary measured zero. Do not interpret `T` as Trace without source-specific documentation. Other unrecognized or sentinel strings must not be silently turned into observed zeros or missing values.

With `show_source_status: true`, a separate **categorical** strip distinguishes a numeric report (including zero), explicit blank, whole-period absence and Trace. These status markers are not values on the numeric y-axis and are not millimetres or any other numeric unit. `source_status_note` can replace the neutral explanatory footer. The strip does not license an uncertainty or causality interpretation that the source does not supply.

Temporal IDs are `point-YYYY-MM-DD-<field>`, `status-YYYY-MM-DD-<field>` and `line-series-<field>`; the title ID is `chart-title`. A connector's `temporal_numeric_segments` mapping lists only observed adjacent segments and their source locators. The `temporal` provenance records requested calendar, input dates, presence markers, raw states and status counts. These are evidence for checking, not independent proof: compare them with the primary records and actual SVG coordinates as described below.

## 3B. Edit an existing SVG without changing its source geometry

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

`match` must contain exactly one selector: `id` or `text_exact`. `expected_count` defaults to 1 and is placed at the operation level; it can be set deliberately for a repeated element. Each operation requires a concrete `source_ref` and `reason`. Style edits cannot modify coordinates, paths, transforms, dimensions or viewBox. Matplotlib may assign a text GID to an outer group: `set_text` may resolve it only when that group has exactly one direct `text`/`tspan` child. It then edits only that child, preserves all original IDs, and records the original target in `target_id`. Groups with multiple direct text children and nontext point/marker groups are rejected; never replace an entire data group to change a label.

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

The editor retains `<stem>.svg`, `<stem>.edit_provenance.json`, and `<stem>.edit_report.json`, and produces real PNG/PDF previews when a renderer is available. It records allowed text/style changes, source hash, original `target_id` values, tool version, render engine, requested DPI and any render error. `auto` uses CairoSVG when installed, otherwise a detected headless Chromium/Chrome/Edge installation. CairoSVG is the preferred predictable exporter; a browser preview must still be checked for page margins and dimensions. Browser output may lack PNG DPI metadata even when a pixel scale was requested, so requested scale is not verified DPI. `--renderer none` is a partial delivery because no rendered preview was checked. If neither renderer works, retain the honest partial report and use an available official renderer; never claim that a preview exists.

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

For a legacy two-series numeric-year line/scatter revision that reorders series, changes selected centers and preserves absolute Low/High endpoints, also use `scripts/revision_audit.py`. Prepare the answer key independently of the jobs and generated provenance; `assets/revision-answer-key.example.json` is a synthetic schema fixture, not scientific data or a completed case. It specifies exact field keys, labels, colors, source dimension when applicable, orders, independently read center/endpoint values and the visible `readback_format`. `value_overrides` enumerates every allowed center change.

The audit checks source input differences, centers, both absolute endpoints, point/error colors, actual SVG legend order, stable legend IDs/colors and exact `value [low–high]` text. It distinguishes intended center changes, unintended center changes and bound changes. For WHO GHO `WHOSIS_000001` records only, the optional `--who-source` accepts an independently saved JSON array containing `TimeDim`, `Dim1`, `NumericValue`, `Low` and `High`; include each series definition's `source_dimension` in the answer key. The lookup compares `TimeDim`, `Dim1` and the three numeric fields; separately retain and verify country, indicator, original record IDs and retrieval provenance. Omitting that argument skips only this primary-record comparison; it does not establish missing source evidence.

```bash
python "$SKILL_DIR/scripts/revision_audit.py" \
  --before-job /app/work/before.job.json \
  --after-job /app/work/after.job.json \
  --before-provenance /app/work/before/figure.provenance.json \
  --after-provenance /app/work/after/figure.provenance.json \
  --answer-key /app/work/independent-answer-key.json \
  --out /app/work/revision-audit.json
```

For the fixed-calendar branch, use `scripts/timeseries_audit.py` with a source specification derived directly from the primary table, not from the figure's own provenance. The specification has this form; replace each illustrative schema value with independently recorded evidence.

```json
{
  "schema_version": "sourcebound-temporal-audit-spec/v1",
  "source": {"path": "/app/work/primary-records.json", "sha256": "actual-64-hex-digest"},
  "fields": {"date": "DATE", "entity": "STATION", "value": "PRCP", "quality": "PRCP_ATTRIBUTES", "unit": "mm", "low": null, "high": null},
  "series": {
    "site_a": {"entity": "SOURCE_SITE_A", "source_index_field": "site_a_source_index", "expected_label": "Site A"},
    "site_b": {"entity": "SOURCE_SITE_B", "source_index_field": "site_b_source_index", "expected_label": "Site B"}
  },
  "one_value_edit": {"field": "site_a", "date": "2020-04-07", "after": "0.5"},
  "require_observed_zero": true,
  "require_event_kinds": ["explicit_null", "unreported_period"]
}
```

The indexed `source_index_field` in each wide job record must identify the corresponding record in the original flat JSON array for the exact entity/date, while preserving its raw numeric field and quality text. Keep an original index only if verified during the long-to-wide conversion. `source.sha256` is independently recomputed; `fields.unit` states the actual unit rather than predicting a value. `low`/`high` name primary absolute endpoint fields **only if supplied**. Two `null` values mean that no numeric uncertainty interval is claimed; the audit then demands no error-bar map. `require_observed_zero` must match the independently read source; event-kind requirements should name only genuinely present source states. Artificially injected missingness is a labelled unit test, never observational evidence.

```bash
python "$SKILL_DIR/scripts/timeseries_audit.py" \
  --source-spec /app/work/source-spec.json \
  --before-job /app/work/before.job.json \
  --after-job /app/work/after.job.json \
  --reordered-job /app/work/after-reordered.job.json \
  --before-provenance /app/work/before/stem.provenance.json \
  --after-provenance /app/work/after/stem.provenance.json \
  --reordered-provenance /app/work/reordered/stem.provenance.json \
  --out /app/work/temporal-audit.json
```

`before` and `after` differ only at the one explicitly declared nonempty numeric edit; source identity, presence, quality, optional interval endpoints and all unrelated values remain unchanged. `reordered` also reverses series order so same-field point, legend and readback colors can be checked. If only one number was requested to change, do not conceal another source correction in this job: report it separately. Whenever an auto-scaled axis is suspected of moving unrelated points, inspect that effect rather than declaring it a data-value error. A fixed, source-supported y-range is permitted when justified and documented, not a way to hide an outlier.

The audit resolves actual SVG `<use>` positions, checks x-distance per calendar day, and, when at least three distinct numeric values are available, fits an independent linear affine mapping from value to y-coordinate. Counts, traceback state, identities, point/source values, segment-to-point maps, legend identity and actual series colors are checked separately. The connectivity check is not a general SVG path-topology analysis; inspect the actual SVG/export for unintended path joins. **The time audit requires fixed-step dates and a linear numeric y-axis; logarithmic-y geometry is unsupported, not approximated. With fewer than three distinct values, the y-affine fit is not claimed; use the other reported checks and source-based visual inspection.** Optional numeric readback text in a temporal figure requires source-based visual/text inspection; the exact endpoint/readback auditor is specifically the numeric-year revision audit described above. Value mismatches in the before table fail the audit; they are never reclassified as legitimate manual edits.

After exactly one source-preserving `chart-title` edit, supply both `--edited-svg /app/work/edited.svg` and `--edit-provenance /app/work/edited.edit_provenance.json`, alongside all required arguments above. This optional post-export audit recovers expected original values from its primary source, not edited provenance, and verifies that SVG IDs, geometry and raster-image counts are unchanged. It accepts only that single-title case; for other text/style actions, retain the SVG editor's preservation report and independently inspect source mappings, XML geometry and actual previews instead. Neither option replaces inspection of the edited PNG/PDF.

Both audit commands return zero only when their applicable phases pass. They are mechanical checks against independently prepared source evidence, not automatic proof of a source interpretation, visual correctness or scientific conclusion. Record observed source cases, scripted unit fixtures, requested test modifications and actual manual corrections as different categories.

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
