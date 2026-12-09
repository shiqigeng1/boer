---
name: sourcebound-graphical-abstract
description: Create, edit, render, and independently verify single-page scientific graphical abstracts from papers, case contracts, source tables, or editable SVG. Use when the work must preserve research question, methods, core results, conclusion scope, entity/relation mappings, live text, editable vectors, evidence locators, and real SVG/PNG/PDF previews. Also supports source-bound chart panels and source-preserving SVG relabeling/restyling. Do not use for manuscript writing, choosing statistical tests, inventing results, or decorative artwork without scientific sources and editable-output requirements.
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
- For charts, map values to length, position, or color without unrequested aggregation, normalization, imputation, smoothing, or significance annotations. Define legends and units.
- Do not present decorative nodes/edges as source data. Label a schematic network as schematic when it does not reproduce individual interactions.
- If a PDF or image is flattened, a newly authored SVG is a **reconstruction**, not a source-preserving edit.

For two-column PDFs, check extraction order. If unrelated text is interleaved, use column-aware extraction or shorter contiguous quotes; never fabricate a continuous quotation.

## 3. Choose the appropriate production route

### A. New single-page graphical abstract

Use `scripts/abstract_tool.py` and the full contract in `references/specification.md`. Start from `examples/minimal/spec.json`, but replace all synthetic content with actual case evidence and identifiers.

The declarative job supports named panels, live wrapped text, rectangles, circles, ellipses, lines, arrows, polylines, polygons, custom paths, and proportional horizontal bars. Every source-bearing element has a stable ID and evidence reference. Text and vector layers remain separately editable.

Default to a 1600×900 canvas only when the case does not specify dimensions. Use a concise title, ordered panels, high-contrast labels, and a separate conclusion/scope band. A base font of at least 24 px and a 50% reduced-preview check are the bundled defaults; the case contract takes precedence. Do not crowd the page with details better left in the caption.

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
- `<stem>.provenance.json`: source hashes/locators/quotes, element mapping, font, layout boxes, runtime, changes, and uncertainties;
- `<stem>.validation.json`: mechanical source/export checks;
- `<stem>.editability.json`: text-only and geometry-only edit results;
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
2. Open `<stem>.small.png` at its actual delivered dimensions. Confirm that all critical labels remain readable; if not, simplify text, enlarge type, or change layout rather than only checking source zoom.
3. Rasterize the actual PDF with an available PDF renderer and inspect it independently. Check font substitution, Greek/CJK symbols, page dimensions, and margins.
4. Inspect the text-only and geometry-only probe PNGs. The text probe must leave all geometry unchanged; the geometry probe must leave all text unchanged. Probe files are QA copies, not scientifically valid revisions.
5. For chart/SVG helper routes, open their real previews and compare them with the source as well.

Record the actual review in `/app/work/visual-review.json` using the schema in `references/specification.md`. Set inspection flags true only after viewing the corresponding artifacts, include `edit_probes_inspected`, and record the current main PNG, reduced PNG, and PDF SHA-256 values so the review cannot be reused for a stale export.

Finalize the abstract route:

```bash
python "$SKILL_DIR/scripts/abstract_tool.py" verify \
  --provenance /app/output/graphical_abstract.provenance.json \
  --visual-review /app/work/visual-review.json \
  --out /app/output/graphical_abstract.independent-validation.json \
  --probe-dir /app/work/independent-edit-probes \
  --renderer auto
```

This rebuilds and compares the SVG, repeats source/artifact and exact pixel-dimension checks, reruns both edit probes, and requires a detailed hash-bound visual review before setting `result.json.status` to `passed`. Nested output-contract keys and types are preserved; unresolved or incompatible fields force `partial`.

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

`examples/minimal/example-output.json` shows the illustrative output interface. After actually viewing the PNG, reduced PNG, and PDF render, create the visual-review JSON and run `verify` as above. The example source and expected output must never be substituted for a real case.

A second synthetic example, `examples/source_value_chart/`, demonstrates the source-data chart interface.

## 7. Dependencies, limitations, and failure handling

Required: Python 3.10+, NumPy, Matplotlib, and Pillow. `abstract_tool.py` and `svg_edit.py` use CairoSVG 2.x when installed; otherwise `auto` detects a headless Chromium/Chrome/Edge browser. PDF text/render/OCR/Office tools are discovered from the actual runtime. Install dependencies only when permitted and record actual versions and render engines.

The scripts do not perform scientific inference, OCR, statistical tests, Office object editing, or conversion of a flattened raster/PDF into a genuinely editable source. Use the available official tools for those steps while preserving the same evidence and result contracts.

Preserve partial outputs early. Missing inputs, ambiguous entities, unsupported geometry, missing fonts/glyphs, text overflow, canvas overflow, source-hash mismatch, unverified quotations, existing outputs, renderer failure, and failed probes must produce an honest error or partial state. After two failures with the same strategy, change approach or report the blocker rather than repeatedly retrying.

Skill and bundled `abstract_tool.py` version: 1.0.0. The chart and SVG-editor resources are bundled locally and require no sibling task directory. Maintain the Skill by rerunning both synthetic examples, the negative missing-evidence check, and an independently sourced public-paper rendering before release.
