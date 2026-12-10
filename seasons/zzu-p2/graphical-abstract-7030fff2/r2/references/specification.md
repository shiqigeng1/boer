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
| `panels` | Ordered visual panels; reading order should match the scientific argument. |
| `elements` | Visible text and vector primitives with stable IDs. |
| `evidence` | Non-empty source ledger linking claims to element IDs. |
| `probe` | `text_id` and `geometry_id` used for independent edit tests; optional `value_id` and `legend_id` add separate numeric-value and legend text edits. |

Optional root fields include `case_file`, `source_version`, `output_stem`, `subtitle`, `title_size`, `subtitle_size`, `title_role`, `title_evidence`, `subtitle_role`, `subtitle_evidence`, `style`, `export`, `uncertainty`, `changes`, and `contract_values`. Panels likewise accept `title_role` and `title_evidence`; scientific headings must be mapped in both directions like other source-bearing elements. If `case_file` contains an `output_contract`, its fields are carried into `result.json`. Nested objects and value types are preserved. Use `contract_values` to supply actual values for case-specific fields that have no standard alias; blank placeholders, incompatible types, or unresolved fields prevent final `passed` status.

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

The renderer selects an installed regular (non-condensed) font face where available, selects a matching bold face for bold labels, and records exact font paths and hashes in provenance. Text is measured with the selected face before wrapping, with a small width safety allowance. Required CJK glyphs are checked. The export DPI is 72–600. `shrink_scale` creates a real downsampled PNG. `target_width_px` (50–6000) additionally creates `<stem>.target.png` at exactly that width, preserves the aspect ratio, records the width in provenance, and adds an exact pixel-dimension and nonblank check; it is the artifact intended for the independent reader test. Font thresholds and exact pixel dimensions are necessary checks, not a substitute for opening the reduced image.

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

## 6. Visual review and final status

A render that passes mechanical checks returns `awaiting_visual_review`. Open the main PNG, reduced PNG, target-size PNG when configured, a rasterization of the actual PDF, and every edit-probe PNG. Record an honest JSON review with current artifact hashes:

```json
{
  "passed": true,
  "reviewer": "Agent or human who actually inspected the renders",
  "main_png_inspected": true,
  "small_png_inspected": true,
  "pdf_render_inspected": true,
  "edit_probes_inspected": true,
  "inspected_files": ["actual-main.png", "actual-small.png", "actual-pdf-preview.png", "text-probe.png", "geometry-probe.png"],
  "artifact_sha256": {
    "png": "SHA-256 of the inspected main PNG",
    "small_png": "SHA-256 of the inspected reduced PNG",
    "pdf": "SHA-256 of the inspected PDF"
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

`verify` rebuilds the canonical SVG from the reproduce job and compares all nodes/attributes/text; repeats source, live-text, exact pixel-dimension, PNG, and PDF checks; reruns every configured edit probe into a new persistent `--probe-dir`; and requires the detailed visual review, the independent reader review below, and matching artifact hashes. Blank reviewers, missing check entries, stale probes, altered SVG, incorrectly sized images, and unresolved output-contract fields fail verification. `passed` is valid only when all required inspections pass. Otherwise use `partial` and state the unresolved item.

## 6.1 Independent reduced-size reader review

`verify --reader-review` is required for the abstract route. The file documents a reader who saw only the reduced image and then had their answers compared with the source:

```json
{
  "schema_version": "graphical-abstract-reader-review/v1",
  "passed": true,
  "reviewer": "Who the independent reader was and what they were allowed to see",
  "independent_reader": true,
  "only_reduced_image": true,
  "target_png_inspected": true,
  "reduced_artifact": "target_png",
  "artifact_sha256": {"target_png": "SHA-256 of the exact image shown to the reader"},
  "research_object": "Reader's statement of the research object",
  "main_findings": ["Reader's findings with the numbers they read"],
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

`reduced_artifact` is `target_png` or `small_png`; its hash must match the delivered artifact, and selecting `target_png` when no target image was exported fails verification. All listed narrative fields must be non-empty. The program cannot perform the reading itself: it enforces the completeness and artifact binding of the record, while the Agent is responsible for the reader's independence and for the truth of the recorded answers. A fabricated reader or fabricated improvement is a contract violation, not a pass.

## 7. Chart and existing-SVG helper contracts

`figure_tool.py` accepts `sourcebound-scientific-figure-job/v1`; see `examples/source_value_chart/job.json`. It supports `grouped_bar`, `line`, `scatter`, and `heatmap`, with CSV, TSV, JSON records, or inline records. Source rows/JSON pointers and field names are mapped to stable SVG artist IDs. It never infers error-bar meaning, sample size, significance, aggregation, or missing values.

`svg_edit.py` accepts an operations object with `case_id`, `source_version`, `operations`, and `uncertainty`. Each operation is `set_text` or `set_style`, uses exactly one selector (`id` or `text_exact`), and requires `source_ref.document`, `source_ref.locator`, and `reason`. It preserves geometry, element IDs, and raster-node count. It is not an Office editor and does not make a flattened PDF genuinely editable.

For both helpers, merge actual artifact paths, provenance, source locators, uncertainty, and change records into the case's own `result.json` contract.
