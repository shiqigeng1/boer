---
name: sourcebound-graphical-abstract
description: Create, edit, render, and independently verify single-page scientific graphical abstracts from papers, case contracts, source tables, or editable SVG. Use when the work must preserve research question, methods, core results, conclusion scope, entity/relation mappings, live text, editable vectors, evidence locators, real SVG/PNG/PDF previews, and a reduced-size independent-reader check that the research object, main findings and applicability conditions are conveyed correctly. Also supports source-bound chart panels and source-preserving SVG relabeling/restyling. Do not use for manuscript writing, choosing statistical tests, inventing results, or decorative artwork without scientific sources and editable-output requirements.
---

# Source-bound graphical abstracts

Deliver a usable single-page figure and its evidence chain: actual sources → explicit scientific/visual mapping → editable artifact → real exports → reduced-size and separate-edit checks → structured result. A polished appearance does not compensate for an unsupported claim or a flattened source.

## 1. Read the case and establish the output contract

For Harbor, read `/input/case.json`, `/input/task.md`, every named attachment, and `environment/resources.yaml` when present. Inspect actual files rather than trusting filenames or domain labels. Keep work in `/app/work` and actual deliverables in `/app/output`.

1. Inventory input formats, versions, hashes, pages, sheets, tables, and requested target formats. Extract PDF text and render relevant pages; inspect tables and editable source objects directly.
2. Copy every original `output_contract` key into a result checklist, preserving nested keys and value types. `case_id` is mandatory. Do not omit unresolved fields.
3. Resolve Skill resources from the loaded Skill directory, normally `/skills/weekly-skill`; do not rely on the process working directory or another task's files.
4. Write an honest partial `/app/output/result.json` early. Distinguish missing material, unresolved source ambiguity, and operation/render failure.
5. Keep extraction notes, page images, jobs, and edit probes under `/app/work`. Put the final editable source, exports, provenance, validation, change records, and `result.json` under `/app/output`.

The closest non-trigger is statistical analysis or general scientific writing. Use the appropriate analysis/writing workflow for those requests.

## 2. Bind the science before styling

Create a source ledger before laying out the figure. For each critical entity, relation, value, and conclusion record the source document/version/hash, precise locator, contiguous quote or source row, target element IDs, and claim type.

- Organize the page as **research question → method → core result → conclusion**, while following any case-specified order or panel design.
- Preserve entity names, direction of arrows, activation/inhibition meaning, spatial hierarchy, experimental conditions, units, and source qualifiers.
- Distinguish reported observations from interpretation and scope limits. Do not turn cell or animal findings into patient benefit, or predictions into measured interactions.
- Calibrate comparative wording to the analysis actually reported. Claims such as "depends on", "moderates", "differs between" or "stronger than" require a direct statistical comparison in the source. If the source fits separate models or reports one significant and one non-significant estimate without a direct contrast, state the separate results and annotate that no direct test is reported; significance in one group and non-significance in another is not itself a test of their difference.
- Expand every non-standard abbreviation that carries the research object or main finding (model names, design acronyms, exposure names) at least once on the page, including at the delivered reduced size. Standard statistical notation may remain abbreviated; record that choice instead of silently assuming the reader knows it.
- Label moderator/subgroup p-values as tests of the moderator or subgroup difference, never as per-category p-values, and do not invent per-category intervals or significance statements that the source does not give.
- For charts, map values to length, position, or color without unrequested aggregation, normalization, imputation, smoothing, or significance annotations. Define legends and units.
- Do not present decorative nodes/edges as source data. Label a schematic network as schematic when it does not reproduce individual interactions.
- If a PDF or image is flattened, a newly authored SVG is a **reconstruction**, not a source-preserving edit.

For two-column PDFs, check extraction order. If unrelated text is interleaved, use column-aware extraction or shorter contiguous quotes; never fabricate a continuous quotation.

## 3. Choose the appropriate production route

### A. New single-page graphical abstract

Use `scripts/abstract_tool.py` and the full contract in `references/specification.md`. Start from `examples/minimal/spec.json`, but replace all synthetic content with actual case evidence and identifiers.

The declarative job supports named panels, live wrapped text, rectangles, circles, ellipses, lines, arrows, polylines, polygons, custom paths, and proportional horizontal bars. Every source-bearing element has a stable ID and evidence reference. Text and vector layers remain separately editable.

Default to a 1600×900 canvas only when the case does not specify dimensions. Use a concise title, ordered panels, high-contrast labels, and a separate conclusion/scope band. A base font of at least 24 px and a 50% reduced-preview check are the bundled defaults; the case contract takes precedence. Do not crowd the page with details better left in the caption.

Set `export.target_width_px` to the actual delivery width (for example 1200 px for a 2400 px export). This writes `<stem>.target.png` at exactly that size, which is the image used for the independent reader test. Use the real placement size of the target journal or platform when it is known, and record the chosen size in the review.

When the journal specifies a **physical** size, prefer `export.physical`: `{"width_cm": 8.0, "height_cm": 4.0, "production_dpi": 600, "display_dpi": 96, "min_display_font_px": 9}` for the RSC table-of-contents format. The main PNG then has exact production dimensions (1890×945 px at 600 dpi), and `<stem>.display.png` reproduces the real reading size (302×151 px at 8 cm). Any label that would fall below `min_display_font_px` at that width stops the render, so unreadable small text is caught before the reader test. Put the object, main finding, comparison baseline, units and one important limitation where a reader naturally looks, and keep the journal's accompanying text in `toc_text` with `toc_text_max_chars` (250 for RSC).

Declare the numbers behind the figure once in `values` and reference them as `{{KEY}}` in the title, labels, legend, bar `value`, `cx_data`/`x1_data` marker positions and `toc_text`. `data_axis` maps data values to pixels so a WHO reference line or a ratio marker is placed by the source value, not by a hand-computed coordinate. This makes a later correction a single-value change instead of a search-and-replace across the page.

For a source-supported correction or an author rounding request, use the revision route rather than editing labels by hand:

```bash
python "$SKILL_DIR/scripts/abstract_tool.py" revise \
  --provenance /app/output/graphical_abstract.provenance.json \
  --corrections /app/work/corrections.json \
  --out /app/output-revised \
  --probe-dir /app/work/revised-probes \
  --renderer auto
```

`revise` checks the correction quotation against the cited source text, refuses unknown or unbound value keys, re-renders every bound title, label, bar, marker, legend and TOC sentence from the corrected value, and verifies node by node that every unrelated element is unchanged. It writes `<stem>.revision.json`; an already-correct value (no rendered change) is reported instead of silently rewriting the figure. The revised figure still needs the visual and independent-reader reviews below.

Run:

```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/abstract_tool.py" render \
  --spec /app/work/abstract.json \
  --out /app/output \
  --probe-dir /app/work/edit-probes \
  --renderer auto
```

The default output stem is `graphical_abstract`; set `output_stem` when required. Existing outputs cause a nonzero exit unless `--overwrite` is appropriate for replacing the current work product.

Generated artifacts:

- `<stem>.svg`: named layers, live `<text>`/`<tspan>`, and editable vector primitives; no raster substitute;
- `<stem>.png` and `<stem>.pdf`: real exports at the recorded settings;
- `<stem>.small.png`: actual reduced-resolution preview;
- `<stem>.target.png`: exact target-size preview when `export.target_width_px` is set;
- `<stem>.display.png`: real display-width preview when `export.physical` is set;
- `<stem>.revision.json`: after `revise`, the old/new values, affected locations and unchanged-element verification;
- `<stem>.provenance.json`: source hashes/locators/quotes, element mapping, font, layout boxes, runtime, changes, and uncertainties;
- `<stem>.validation.json`: mechanical source/export checks, including exact target-image dimensions;
- `<stem>.editability.json`: text-only and geometry-only edit results, plus separate numeric-value and legend text-only edits when `probe.value_id` and `probe.legend_id` are set;
- `<stem>.reproduce.json` and `result.json`.

A mechanically successful render returns `awaiting_visual_review`, not final success.

### B. Chart-dominant case or standalone source-data panel

Use `scripts/figure_tool.py` for grouped bars, lines, scatter plots, and heatmaps when its output is the requested figure or a separately retained source-data artifact. It maps source rows and fields to stable SVG artists.

```bash
python "$SKILL_DIR/scripts/figure_tool.py" render \
  --job /app/work/figure.job.json \
  --out /app/output
python "$SKILL_DIR/scripts/figure_tool.py" verify \
  --provenance /app/output/figure.provenance.json \
  --out /app/work/independent.render_report.json
```

See `examples/source_value_chart/job.json` and `assets/style.example.json`. Error bars require source-defined meaning. For a multi-panel abstract, either encode simple proportional bars directly in the abstract job or retain the chart as a separate editable artifact; do not flatten it into the main SVG.

### C. Edit an existing editable SVG

Use `scripts/svg_edit.py` for auditable text/style changes. Every operation requires an exact selector, source reference, and reason. The editor rejects geometry changes, ID changes, raster substitutions, and unsupported edits.

```bash
python "$SKILL_DIR/scripts/svg_edit.py" \
  --source /input/actual-editable.svg \
  --operations /app/work/edit.operations.json \
  --out /app/output \
  --stem edited \
  --renderer auto \
  --dpi 144
```

For SVG produced by `abstract_tool.py`, select the specific `<tspan>` line ID when changing one line; replacing a parent text object with positioned line children would alter line geometry and is correctly rejected. For requested geometry changes, use a targeted XML/vector editing method with source hash, stable IDs, changed-node records, and a new render; do not claim the restricted style editor performed the move.

For PPTX, DOCX, or other Office sources, edit actual objects with available Office/XML tools and render the edited document. Do not replace the source with a bitmap.

## 4. Inspect what was actually rendered

Mechanical checks and scientific/visual review are separate obligations.

1. Open the main PNG and inspect entity spelling, arrow direction, spatial relationships, values, legends, units, conclusion strength, clipping, and overlap.
2. Open `<stem>.small.png` and `<stem>.target.png` at their actual delivered dimensions. Confirm that all critical labels remain readable and that no text crosses a panel edge; if not, simplify text, enlarge type, or change layout rather than only checking source zoom.
3. Rasterize the actual PDF with an available PDF renderer and inspect it independently. Check font substitution, Greek/CJK symbols, page dimensions, and margins.
4. Inspect every probe PNG: the label, numeric-value and legend text probes must each change only their own text while leaving all geometry unchanged, and the geometry probe must leave all text unchanged. Probe files are QA copies, not scientifically valid revisions.
5. For chart/SVG helper routes, open their real previews and compare them with the source as well.

### Independent reduced-size reader test

A figure that passes mechanical and expert review can still mislead a reader who sees only the reduced image. Before finalizing, give a reader who has not seen the paper nothing but `<stem>.display.png` (real journal display width), or `<stem>.target.png` / `<stem>.small.png` when no physical size is configured, and ask for the research object, the main findings with the numbers they can read, and the applicability conditions or limits. For a result presented against a reference, control or guideline, require explicit answers to three questions: **compared to what** (baseline), **by how much** (difference or ratio with units), and **what limits the claim**. Then compare those answers with the source text and its key figures/tables.

- Use a genuinely independent reader: a fresh colleague, or a fresh agent context that is forbidden from opening the source, the job JSON or any other file. Record who or what the reader was; do not describe your own inspection as an independent reader test.
- Ask specifically whether comparative wording implies a direct statistical test that the source does not report, and which abbreviations the reader could not expand.
- Revise information order or evidence annotation for each item the reader actually missed or misread, re-render, and repeat the test with a fresh reader. Keep the earlier answers and the revisions as change records.
- Do not invent a reader, their answers, or a comprehension improvement. If no independent reader is available, record that limitation and keep the result `partial`.

Write `/app/work/reader-review.json` using the schema in `references/specification.md`: the reader's research object, main findings and applicability conditions, the comparison baseline, the difference with units, the stated limitation, the comparison with the source, the observed misread, the revision made, the post-revision recheck, the terminology check, the claim-calibration check, and the SHA-256 of the exact reduced image that was shown. `verify` requires this file and fails when it is incomplete, when the hash does not match the delivered reduced image, or when the reduced image was never exported.

Record the actual review in `/app/work/visual-review.json` using the schema in `references/specification.md`. Set inspection flags true only after viewing the corresponding artifacts, include `edit_probes_inspected`, and record the current main PNG, reduced PNG, and PDF SHA-256 values so the review cannot be reused for a stale export.

Finalize the abstract route:

```bash
python "$SKILL_DIR/scripts/abstract_tool.py" verify \
  --provenance /app/output/graphical_abstract.provenance.json \
  --visual-review /app/work/visual-review.json \
  --reader-review /app/work/reader-review.json \
  --out /app/output/graphical_abstract.independent-validation.json \
  --probe-dir /app/work/independent-edit-probes \
  --renderer auto
```

This rebuilds and compares the SVG, repeats source/artifact and exact pixel-dimension checks, reruns every configured edit probe, and requires both a detailed hash-bound visual review and a hash-bound independent-reader review before setting `result.json.status` to `passed`. Nested output-contract keys and types are preserved; unresolved or incompatible fields force `partial`. The result also carries `reader_review` and `comprehension_status`.

## 5. Finish the original result contract

Populate all original `output_contract` fields and `case_id` with actual relative paths and required types. Ensure every referenced file exists in `/app/output`. Include source/version/hash and precise locators, main results, export settings, validation, uncertainties, and manual changes. For case-specific fields without a standard alias, provide their actual values through the abstract job's `contract_values` object; do not leave placeholders or replace a nested object with a flat list.

Use `partial` when an editable source, required export, source mapping, scientific check, reduced-size inspection, or render remains unresolved. Never claim an unperformed CMYK conversion, font embedding check, OCR reading, statistical test, or visual inspection. Do not invent benchmark scores or hidden-case results.

## 6. Minimal synthetic calling example

`examples/minimal/` is an entirely synthetic interface fixture, not an organizer case or experimental result. From the Skill directory:

```bash
python scripts/abstract_tool.py render \
  --spec examples/minimal/spec.json \
  --out /tmp/graphical-abstract-example \
  --probe-dir /tmp/graphical-abstract-example-probes \
  --renderer auto
```

`examples/minimal/example-output.json` shows the illustrative output interface, and `examples/minimal/reader-review.example.json` shows the reader-review schema with explicitly synthetic content. After actually viewing the PNG, reduced PNG, and PDF render and running a real independent reader test, create the visual-review and reader-review JSON files and run `verify` as above. The example source, example reader answers and expected output must never be substituted for a real case or a real reader.

A second synthetic example, `examples/source_value_chart/`, demonstrates the source-data chart interface. A third, `examples/physical_revision/`, demonstrates the RSC-size physical export, source-bound `{{KEY}}` values and the `revise` correction route:

```bash
python scripts/abstract_tool.py render \
  --spec examples/physical_revision/spec.json \
  --out /tmp/physical-example \
  --probe-dir /tmp/physical-example-probes \
  --renderer auto
python scripts/abstract_tool.py revise \
  --provenance /tmp/physical-example/graphical_abstract.provenance.json \
  --corrections examples/physical_revision/corrections.json \
  --out /tmp/physical-example-revised \
  --probe-dir /tmp/physical-example-revised-probes \
  --renderer auto
```

## 7. Dependencies, limitations, and failure handling

Required: Python 3.10+, NumPy, Matplotlib, and Pillow. `abstract_tool.py` and `svg_edit.py` use CairoSVG 2.x when installed; otherwise `auto` detects a headless Chromium/Chrome/Edge browser. PDF text/render/OCR/Office tools are discovered from the actual runtime. Install dependencies only when permitted and record actual versions and render engines.

The scripts do not perform scientific inference, OCR, statistical tests, Office object editing, or conversion of a flattened raster/PDF into a genuinely editable source. Use the available official tools for those steps while preserving the same evidence and result contracts.

Preserve partial outputs early. Missing inputs, ambiguous entities, unsupported geometry, missing fonts/glyphs, text overflow, canvas overflow, source-hash mismatch, unverified quotations, existing outputs, renderer failure, and failed probes must produce an honest error or partial state. After two failures with the same strategy, change approach or report the blocker rather than repeatedly retrying.

Skill and bundled `abstract_tool.py` version: 1.2.0. The chart and SVG-editor resources are bundled locally and require no sibling task directory. Maintain the Skill by rerunning all three synthetic examples, the `physical_revision` correction, the negative missing-evidence, missing-reader-review, fabricated-quotation, unknown-value-key and no-op-correction checks, and an independently sourced public-paper rendering with a fresh reduced-size reader test before release.

Changes in 1.2.0, each motivated by the third-round development on a public environmental-observation paper:

- `export.physical` exports a production raster at the journal's physical size and DPI and a `<stem>.display.png` at the real display width, and rejects labels below `min_display_font_px` at that width.
- `values`, `{{KEY}}` templates and `data_axis` bind titles, labels, bar lengths, marker positions, legends and the journal TOC text to one source-value table.
- `revise` applies an evidence-checked correction once and re-renders every dependent location, verifies that all unrelated elements are unchanged, and writes `<stem>.revision.json`; fabricated quotations, unknown keys and no-op corrections fail.
- The independent reader gate now also requires the comparison baseline, the difference with units and the stated limitation, and accepts the real display-width image as the reduced artifact.

Changes in 1.1.0, each motivated by an observed reader error on a public-paper abstract:

- `export.target_width_px` exports an exact target-size PNG and checks its pixel dimensions.
- `probe.value_id` and `probe.legend_id` add separately rendered text-only edits for a numeric value and a legend label, so labels, values and legends are all demonstrably editable.
- `verify --reader-review` adds a mandatory, hash-bound independent reduced-size reader gate covering research object, main findings and applicability conditions.
- Source-binding rules now require abbreviation expansion and calibration of comparative wording to the statistical comparisons actually reported.
