# Declarative specification and verification contracts

## 1. Graphical-abstract job

`abstract_tool.py` accepts UTF-8 JSON with `schema_version: editable-graphical-abstract/v1`. Relative source paths are resolved against the job file. The render command copies a normalized reproduce job into the output directory; local source and extracted-text paths are made absolute, the case's output contract is embedded, and the external `case_file` dependency is removed so independent verification and a fresh render can recheck the same inputs.

Required root fields:

| Field | Meaning |
|-|-|
| `case_id` | Exact input case identifier; must match `case_file` when supplied. |
| `title` | Concise visible title. Keep it on one line where possible. |
| `summary` | Structured main-result summary used in SVG description and `result.json`. |
| `canvas` | `width`, `height`, and optional `background`; coordinates are SVG pixels. |
| `panels` | May be empty. Ordered visual panels; reading order should match the scientific argument. |
| `elements` | Visible text and vector primitives with stable IDs. |
| `evidence` | Non-empty source ledger linking claims to element IDs. |
| `probe` | `text_id` and `geometry_id` used for independent edit tests; optional `value_id` and `legend_id` add separate numeric-value and legend text edits. |

Optional root fields include `case_file`, `source_version`, `output_stem`, `subtitle`, `title_size`, `subtitle_size`, `title_role`, `title_evidence`, `subtitle_role`, `subtitle_evidence`, `style`, `export`, `values`, `data_axis`, `toc_text`, `toc_text_max_chars`, `uncertainty`, `changes`, and `contract_values`. Panels likewise accept `title_role` and `title_evidence`; scientific headings must be mapped in both directions like other source-bearing elements. If `case_file` contains an `output_contract`, its fields are carried into `result.json`. Nested objects and value types are preserved. Use `contract_values` to supply actual values for case-specific fields that have no standard alias; blank placeholders, incompatible types, or unresolved fields prevent final `passed` status. Standard result aliases also cover `display_png` (display width image), `toc_text` (journal graphical-abstract text), `values`, and `physical_export`.

The reproduce job preserves the original `{{KEY}}` templates in the title, summary, subtitle, TOC text, element text and bound numeric fields, together with the current value table, so a later `revise` run re-renders every dependent location from one corrected value.

## 2. Canvas, style, and export

```json
{
  "canvas": {"width": 1600, "height": 900, "background": "#F7FAFC"},
  "style": {"font_families": ["Arial", "DejaVu Sans", "Microsoft YaHei"]},
  "export": {
    "dpi": 144,
    "shrink_scale": 0.5,
    "target_width_px": 1200,
    "min_font_px": 24,
    "min_shrink_font_px": 12
  }
}
```

The renderer selects an installed regular (non-condensed) font face where available, selects a matching bold face for bold labels, and records exact font paths and hashes in provenance. Text is measured with the selected face before wrapping, with a small width safety allowance. All visible glyphs are checked. The export DPI is 72–600. `shrink_scale` creates a real downsampled PNG. `target_width_px` (minimum 50) additionally creates `<stem>.target.png` at exactly that width, preserves the aspect ratio, records the width in provenance, and adds an exact pixel-dimension and nonblank check; it is the artifact intended for the independent reader test. min_target_font_px defaults to 9 at this exact width. Font thresholds and exact pixel dimensions are necessary checks, not a substitute for opening the reduced image.

### Physical journal size and real display width

When the target journal specifies a physical graphical-abstract size, declare it instead of guessing a pixel width:

```json
"export": {
  "dpi": 96,
  "shrink_scale": 0.5,
  "min_font_px": 60,
  "min_shrink_font_px": 30,
  "physical": {"width_cm": 8.0, "height_cm": 4.0, "production_dpi": 600, "display_dpi": 96, "min_display_font_px": 9}
}
```

- `<stem>.png` is exported at exactly `width_cm/2.54*production_dpi` by `height_cm/2.54*production_dpi` pixels (8 × 4 cm at 600 dpi → 1890 × 945 px) and carries the production DPI in its metadata; the canvas aspect ratio must match the physical size.
- `<stem>.display.png` is exported at the real display size `width_cm/2.54*display_dpi` (8 cm at 96 dpi → 302 × 151 px) with display DPI metadata. This is the image shown to the independent reader.
- Every text element must satisfy `size * display_width / canvas_width >= min_display_font_px`; the job is rejected before rendering when a label would fall below the floor at the real display width. The check is reported as `display_width_font_floor` in the validation report.
- Provenance records the physical size, production/display DPI and all expected pixel dimensions; `result.json` exposes `display_png` and `physical_export`.

The RSC table-of-contents/graphical-abstract format (maximum 8 cm wide × 4 cm high, TIFF at 600 dpi or greater, 1–2 sentences of text with a 250-character limit) is the reference case for this contract. PNG/PDF are produced; TIFF conversion and CMYK conversion are not claimed.

Panels require `id`, `x`, `y`, `width`, and `height`. Optional fields are `title`, `accent`, `fill`, `rx`, `stroke_width`, `title_size`, `title_pad`, and `title_y`. Panel rectangles and titles receive stable IDs such as `panel-method` and `panel-title-method`.

## 3. Elements

Every element requires a unique XML-safe `id` and a supported `type`. Common optional fields are `layer`, `role`, `evidence`, `fill`, `stroke`, `stroke_width`, and `opacity`. Source-bearing roles are `claim`, `data`, `entity`, `relation`, `method`, and `limit`; these require evidence IDs. Use `role: decorative` only when an element makes no scientific claim.

| Type | Required geometry/content | Notes |
|-|-|-|
| `text` | `x`, `y`, `width`, `size`, `text` | `y` is the top of the text box. Supports `anchor`, `weight`, `style`, `line_height`, `max_lines`, and `max_height`. |
| `rect` | `x`, `y`, `width`, `height` | Optional corner radius `rx`. |
| `circle` | `cx`, `cy`, `r` | Editable vector circle. |
| `ellipse` | `cx`, `cy`, `rx`, `ry` | Editable vector ellipse. |
| `line` | `x1`, `y1`, `x2`, `y2` | Relation lines need source evidence unless decorative. |
| `arrow` | Same as `line` | Adds a marker; direction must match the source. |
| `polyline`, `polygon` | `points: [[x,y], ...]` | At least two points. |
| `path` | SVG `d` and explicit `bbox` | Use for source-checked custom silhouettes. |
| `bar` | `x`, `y`, `width`, `height`, `value`, `max_value` | Horizontal length is proportional to `value/max_value`; units and source must be stated in labels/evidence. |

Text is emitted as live SVG `<text>` with one `<tspan>` per wrapped line. IDs have the form `<text-id>-line-1`, `<text-id>-line-2`, and so on. When using `svg_edit.py`, target the specific `tspan` ID for a single-line label change. Replacing a parent `<text>` containing positioned `tspan` children would remove line geometry and is intentionally rejected by the source-preservation guard.

Layers are named SVG/Inkscape groups. Text and geometry can be edited independently; no raster image is inserted into the generated SVG.

### 3.1 Source-bound values and data-positioned markers

Declare each reported or derived number once, then reference it wherever it appears:

```json
"values": {
  "OBSERVED": {"value": 8.1, "format": "{:.1f}", "evidence": "E-MEAN"},
  "WHO": {"value": 5, "format": "{:g}", "evidence": "E-MEAN"},
  "RATIO": {"derive": ["ratio","OBSERVED","WHO"], "format": "{:.2f}", "evidence": "E-MEAN"}
},
"data_axis": {"value_min": 0, "value_max": 10, "pixel_min": 80, "pixel_max": 780}
```

- `{{KEY}}` placeholders are substituted in the title, subtitle, summary, `toc_text`, panel titles and element `text`. Unknown keys are an error.
- `bar` elements accept `"value": "{{KEY}}"` and `"max_value": "{{KEY}}"`; the bar length therefore follows the same value table as the labels.
- `line`, `arrow` and `circle` elements accept `x1_data`, `x2_data` or `cx_data` with a `{{KEY}}` placeholder (or a plain number). `data_axis` maps data values to canvas pixels and rejects values outside its range, so a reference line or ratio marker is positioned by the source value rather than by a hand-computed coordinate.
- `toc_text` is the journal's accompanying graphical-abstract text; `toc_text_max_chars` enforces the journal limit (250 for RSC) after substitution, and the resolved text is returned in `result.json`.
- Provenance records the resolved value table and a `value_bindings` map from each key to every driven location, including the SVG `figure-title` and `figure-description` accessibility nodes.

## 4. Evidence ledger

Each evidence item requires:

```json
{
  "id": "E1",
  "claim": "Exact, scoped statement supported by the source.",
  "source": {
    "document": "../actual-source.pdf",
    "version": "Publisher/version/date or dataset version",
    "url": "Optional public source URL",
    "sha256": "Optional expected SHA-256"
  },
  "text_file": "../actual-source.txt",
  "locator": "Page, section, figure/table, row or JSON pointer",
  "quote": "Contiguous source text supporting the claim",
  "element_ids": ["method-count", "method-label"],
  "claim_type": "reported_result"
}
```

For local documents, the script verifies the SHA-256 when supplied and records the measured hash. If `text_file` is present, `quote` must occur after Unicode normalization, whitespace collapsing, and dehyphenation of line-wrapped words. This check does not establish scientific sufficiency; the Agent must read surrounding context.

Two-column PDF extraction can interleave unrelated passages. Use page/column-aware extraction or split evidence into shorter contiguous quotes. Never delete intervening source text, combine disjoint fragments into a fake quotation, or disable the check to force a pass. For figures, images, and tables without a textual quote, omit `text_file`, give a precise visual/table locator, and record `quote_check: not_mechanically_checked` in provenance.

Evidence must map in both directions: an element's `evidence` list must contain the evidence ID, and that evidence item must list the element in `element_ids`.

## 5. Separate editability probes

`probe.text_id` must identify one live SVG text element. `probe.geometry_id` must identify one vector shape. The renderer creates QA copies, not revised scientific deliverables:

- text-only probe: appends `[edited]` to the first text line and requires every geometry snapshot to remain unchanged;
- value-only probe (`probe.value_id`): the same text-only edit applied to a numeric result label, so a value can be changed without touching CI/bar geometry;
- legend-only probe (`probe.legend_id`): the same text-only edit applied to a legend label, so legend wording remains independently editable;
- geometry-only probe: adds `translate(9 0)` to the target shape and requires every text snapshot to remain unchanged;
- every probe SVG is actually rendered to a nonblank PNG in `--probe-dir`;
- `<stem>.editability.json` records all targets, render engines, paths, and results, including `value_target` and `legend_target`.

The intentionally edited probe text can overflow. That does not invalidate the unmodified main figure and must not be presented as a corrected scientific result.

### 5.1 Evidence-bound value revision (`revise`)

Use derive with difference or ratio and two earlier operand keys. Never store a second hard-coded value on a derived key. Geometry uses unrounded numbers. Changes to the operands propagate automatically to declared derivatives. Rounding a derived label takes only a format change. Check citations manually for every revision. Use contrast.py for identity changes.

Apply a source-supported correction or an author rounding request through the value table, not by hand-editing individual labels:

```bash
python scripts/abstract_tool.py revise \
  --provenance /app/output/graphical_abstract.provenance.json \
  --corrections /app/work/corrections.json \
  --out /app/output-revised \
  --probe-dir /app/work/revised-probes \
  --renderer auto
```

```json
{
  "case_id": "must match the figure",
  "reason": "Author request or source corrigendum that justifies the change",
  "source": {"document": "...", "locator": "page/section"},
  "text_file": "path to supporting text, required",
  "quote": "contiguous quotation that must occur in text_file",
  "changes": [{"key": "RATIO", "format": "{:.1f}"}]
}
```

Behaviour and guards:

- Only keys already declared in `values` and actually bound to at least one location can be changed; unknown or unbound keys fail before rendering.
- When `text_file` is supplied, the quotation must be found verbatim after the same normalization as the evidence ledger; a fabricated or mismatched quotation aborts the revision before any output is written.
- All bound locations — visible title, SVG title/description, labels, bar lengths, data-positioned markers, legend and `toc_text` — are re-rendered from the corrected value in one run, so a label cannot disagree with its marker.
- Every unrelated SVG element is compared node by node against the original and must be identical; the count is reported as `unrelated_elements_verified_unchanged`.
- A correction that leaves the rendered text unchanged (an already-correct figure) is reported as a failure instead of silently rewriting artifacts, and stale old values in any affected element fail the run.
- `<stem>.revision.json` records old/new text per key, affected locations, unrelated-element count, failures and the before/after SVG hashes. The revised figure still requires the normal visual and independent-reader reviews before `passed`.

## 6. Visual review and final status

A render that passes mechanical checks returns `awaiting_visual_review`. Open the main PNG, reduced PNG, target-size PNG when configured, a rasterization of the actual PDF, and every edit-probe PNG. Record an honest JSON review with current artifact hashes:

```json
{
  "passed": true,
  "reviewer": "Agent or human who actually inspected the renders",
  "main_png_inspected": true,
  "target_png_inspected": true,
  "small_png_inspected": true,
  "pdf_render_inspected": true,
  "edit_probes_inspected": true,
  "display_png_inspected": true,
  "inspected_files": ["actual-main.png", "actual-small.png", "actual-display.png", "actual-pdf-preview.png", "text-probe.png", "geometry-probe.png"],
  "artifact_sha256": {
    "png": "SHA-256 of the inspected main PNG",
    "target_png": "actual target hash when exported",
    "small_png": "SHA-256 of the inspected reduced PNG",
    "pdf": "SHA-256 of the inspected PDF",
    "display_png": "SHA-256 of the inspected display-width PNG (required when export.physical is set)"
  },
  "checks": {
    "scientific_content": "Case-specific source review",
    "small_label_readability": "Target dimensions and result",
    "clipping_and_overlap": "Result",
    "pdf_appearance": "Result",
    "separate_editability": "Text/geometry separation and actual probe-render result"
  }
}
```

`verify` rebuilds the canonical SVG from the reproduce job and compares all nodes/attributes/text; repeats source, live-text, exact pixel-dimension, PNG, and PDF checks; reruns every configured edit probe into a new persistent `--probe-dir`; and requires the detailed visual review, the independent reader review below when available, and matching artifact hashes. Blank reviewers, missing check entries, stale probes, altered SVG, incorrectly sized images, and unresolved output-contract fields fail verification. `passed` is valid only when all required inspections pass. Otherwise use `partial` and state the unresolved item.

## 6.1 Independent reduced-size reader review

`verify --reader-review` is required for an independent comprehension pass. The file documents a reader who saw only the reduced image and then had their answers compared with the source:

```json
{
  "schema_version": "graphical-abstract-reader-review/v1",
  "passed": true,
  "reviewer": "Who the independent reader was and what they were allowed to see",
  "independent_reader": true,
  "only_reduced_image": true,
  "reduced_image_inspected": true,
  "reduced_artifact": "display_png",
  "artifact_sha256": {"display_png": "SHA-256 of the exact image shown to the reader"},
  "research_object": "Reader's statement of the research object",
  "main_findings": ["Reader's findings with the numbers they read"],
  "comparison_baseline": "Compared to what: the reference, control or guideline the reader identifies",
  "difference_and_units": "By how much: the difference/ratio the reader read, with units",
  "stated_limitation": "The limitation or boundary condition the reader can state",
  "applicability_conditions": ["Reader's statement of conditions and limits"],
  "source_comparison": "Item-by-item comparison with the source text and key figures/tables",
  "observed_misread": "What the reader actually missed or misread, including over-claimed comparisons",
  "revision_made": "Information-order or evidence-annotation change made in response",
  "post_revision_recheck": "Result of repeating the test with a fresh reader on the revised image",
  "terminology_check": "Which abbreviations the reader could not expand and what is now defined",
  "claim_calibration_check": "Whether comparative wording matches the statistical comparisons reported",
  "residual_limitations": "Optional remaining gaps that were not resolved"
}
```

`reduced_artifact` is `display_png` (real journal display width), `target_png` or `small_png`; its hash must match the delivered artifact, and selecting an artifact that was never exported fails verification. `reduced_image_inspected` must be true (the legacy `target_png_inspected` flag is still accepted). All listed narrative fields must be non-empty, including the three comprehension questions: comparison baseline, difference with units, and stated limitation. The program cannot perform the reading itself: it enforces the completeness and artifact binding of the record, while the Agent is responsible for the reader's independence and for the truth of the recorded answers. A fabricated reader or fabricated improvement is a contract violation, not a pass.

## 7. Chart and existing-SVG helper contracts

`figure_tool.py` accepts `sourcebound-scientific-figure-job/v1`; see `examples/source_value_chart/job.json`. It supports `grouped_bar`, `line`, `scatter`, and `heatmap`, with CSV, TSV, JSON records, or inline records. Source rows/JSON pointers and field names are mapped to stable SVG artist IDs. It never infers error-bar meaning, sample size, significance, aggregation, or missing values.

`svg_edit.py` accepts an operations object with `case_id`, `source_version`, `operations`, and `uncertainty`. Each operation is `set_text` or `set_style`, uses exactly one selector (`id` or `text_exact`), and requires `source_ref.document`, `source_ref.locator`, and `reason`. It preserves geometry, element IDs, and raster-node count. It is not an Office editor and does not make a flattened PDF genuinely editable.

For both helpers, merge actual artifact paths, provenance, source locators, uncertainty, and change records into the case's own `result.json` contract.


## Review and source edits in 1.3

In the absence of an independent reader omit --reader-review. A documented visual check can yield reviewed with comprehension untested. It cannot certify an independent pass. With a reader supply all fields above. Use set_style with scope target (default) to preserve descendant overrides. Use subtree only for explicitly authorized recursive changes. The PDF page tracks physical dimensions with renderer rounding. Measure the resulting page and confirm print tolerances independently.
