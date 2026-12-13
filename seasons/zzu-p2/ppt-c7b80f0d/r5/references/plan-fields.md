# `paper-deck-plan/v1` field guide

Store this plan as UTF-8 JSON, not YAML or an executable script. Strings are inserted as text, never evaluated. The example files demonstrate a minimal cover only.

## Top-level fields

| Field | Required | Meaning |
|---|---|---|
| `schema_version` | yes | Exactly `paper-deck-plan/v1`. |
| `case_id` | yes | Exact identifier from the actual case. |
| `base_mode` | yes | `template`, `edit`, or `plain`. Use `plain` only if the task genuinely supplies no required template/starting deck. |
| `base_source_id` | template/edit | Manifest source ID of the actual PPTX/POTX template or PPTX starting deck. Omit in `plain` mode. |
| `slide_count_limit` | yes | Actual maximum. `len(slides)` may not exceed it; an edited deck may not gain unplanned excess pages. |
| `timing_plan` | when timed | `{"limit_seconds": 600, "allocations": {"s01": 35, ...}}`, with one allocation per planned slide and a total no greater than the limit. |
| `design` | no | `font_family`, `title_font_size` (default 28, minimum 24), `body_font_size` (default 20, minimum 18), `caption_font_size` (default 12), `citation_font_size` (default 9.5). Omit `font_family` to inherit template fonts for generated text. |
| `outputs` | no | The helper currently fixes its four checkpoint names to `presentation.pptx`, `evidence_map.json`, `speaker_notes.md`, and `deck_plan_snapshot.json`; if provided, use the same names. Contract-specific field values are mapped by `result_fields` to actual outputs. |
| `result_fields` | when contracted | Explicit values replacing keys in a copied `output_contract`; file paths must point to real artifacts under the output directory. Do not invent fields on behalf of a schema you have not read. |
| `result_metadata` | no | Optional `sources`, `uncertainties`, `change_records`, and `status_extra`. These must describe actual work and unresolved limitations. |
| `slides` | yes | Ordered page specifications below. |

For a multi-master template, `layout_name` matches any exact name across masters. `layout_index` refers to the consistent zero-based layout index reported by discovery. Prefer `layout_name` and read its placeholders before using it.

## Slide fields

| Field | Meaning |
|---|---|
| `slide_id` | Unique stable page ID, e.g. `s03`. |
| `layout_name` / `layout_index` | Exact template layout for new pages; one is required except on an existing `edit` page. |
| `base_slide` | One-based source-slide number in `edit` mode. Do not reuse the same source page twice. To append, use the next actual position. |
| `title` | Short page identifier/cover title. For non-cover pages with a nonempty `claim`, the rendered title comes from `claim`. |
| `claim_id`, `claim` | A stable ID and the main source-supported conclusion. Cover metadata may leave `claim` empty. |
| `bullets` | Optional strings or objects `{"text": ..., "level": 0, "evidence_ids": ["e..."]}`. A maximum of six and at most 240 characters each trigger a readability warning, not an entitlement to that density. |
| `evidence` | Ordered source records described below. Non-cover slides need at least one and their content needs meaningful evidence links. |
| `citations` | Array of visible source lines. Keep each line concise enough to fit without clipping; the builder positions these at the bottom of the slide. |
| `elements` | Ordered native `text`, `image`, or `table` objects below. |
| `notes` | Real speaker notes: emphasis, interpretation conditions, transitions, and supporting detail not already visible. Required on every planned slide. |

Cover titles and arbitrary author information still need genuine metadata sources. Do not insert an invented presenter, date, venue, or logo.

### Evidence item

```json
{
  "evidence_id": "e03",
  "source_id": "src_02_paper",
  "pdf_page": 7,
  "locator": "Table 2",
  "locator_kind": "table",
  "role": "result",
  "quote": "Verbatim text preserved from the source",
  "verification_mode": "mixed"
}
```

`locator_kind` values are `figure`, `table`, `section`, `page`, `equation`, and `dataset`. `verification_mode` values are `text`, `visual`, and `mixed`. An optional `printed_page` may be included when actually read; it does not replace `pdf_page`. An optional supplementary `locators` array may retain related printed locators when tested by the verifier.

Use the real section number and optional exact heading, e.g. `Section 2, Network Architecture` or the exact `§3.1` heading. For a paragraph without a printed heading, `Section 4` plus the verbatim quote is more accurate than inventing a title such as `Section 4, My preferred topic`. The scientific review still verifies what the paragraph establishes.

`visual`/`mixed` means that the original source image needs inspection; it does not allow a missing/unreadable PDF text layer to pass automatically. Quotes must be real snippets from the material, not rewritten slide text placed in the quote field. Avoid unrelated web supplementation unless the task asks for it and it becomes a separately identified source.

Citation example: `paper.pdf, PDF p. 7, Table 2 (reported IOU); paper.pdf, PDF p. 7, §4 (training-image counts).` This is visible slide text, not only a hidden property.

### Text element

```json
{
  "kind": "text", "element_id": "condition_1",
  "x": 0.7, "y": 1.5, "w": 5.8, "h": 1.1,
  "text": "Condition: 35 partially annotated images",
  "font_size": 20, "bold": false, "color": "1F4E79",
  "role": "text", "evidence_ids": ["e06"]
}
```

Coordinates are inches on the actual canvas, with the origin at the upper left. `role` is `text`, `label`, or `citation`. Text is a native editable shape. Text-frame defaults have wrapping enabled and fixed-size layout; automatic infinite shrinking is not an overflow remedy.

### PDF image element

```json
{
  "kind": "image", "element_id": "network_figure",
  "x": 0.6, "y": 1.5, "w": 8.0, "h": 4.9,
  "source_id": "src_02_paper", "pdf_page": 2,
  "bbox_normalized": [0.19, 0.135, 0.81, 0.435],
  "locator": "Fig. 1",
  "caption": "Original Fig. 1 crop; copied features follow the original legend.",
  "caption_font_size": 12,
  "evidence_ids": ["e02"]
}
```

The builder uses Poppler at 180 DPI and real pixel bounds. Images scale proportionally within their declared content box; they are not stretched to fill it. `direct_path` may reference a real PNG under the declared work/input root when needed, while still retaining `source_id`, `pdf_page`, and the linked evidence. Include `locator` explicitly if it cannot be inferred from a linked evidence record. Captions are **new explanatory text**; if a verbatim source caption must be preserved, include it in the crop or explicitly say it is quoted.

### Multi-panel source views

Opt in with `panel_views` when a dense multi-panel figure needs both complete context and one or more identifiable enlarged panels. Use real source panels only; this facility crops the original PDF and does not digitize curves, detect legends, infer uncertainty, or create editable vectors.

At least two views are required, including an `overview` and a `detail`; a `legend` role is also available for a genuinely independent source legend. Every `view_id` is unique within the image. A view has `role`, `bbox_normalized`, display `x`, `y`, `w`, `h`, a new explanatory `caption`, and optional `source_id`, `pdf_page`, `locator`, `caption_font_size`, and `render_dpi`. Child source/page values otherwise inherit from the image. The intended view geometry, not a nominal DPI, determines whether the source label becomes larger on the projected slide.

The following is a structural illustrative fragment, not a measured example or a prepared paper answer:

```json
{
  "kind": "image", "element_id": "result-panels",
  "source_id": "src_02_paper", "pdf_page": 4,
  "x": 0.6, "y": 1.5, "w": 12.0, "h": 5.0,
  "locator": "Example Fig. 4", "evidence_ids": ["e-figure", "e-conditions"],
  "context_evidence_ids": ["e-figure", "e-conditions"],
  "panel_views": [
    {"view_id": "whole", "role": "overview", "bbox_normalized": [0.10, 0.08, 0.92, 0.40],
     "x": 0.6, "y": 1.5, "w": 5.4, "h": 2.0, "caption": "Complete source context, including its original caption."},
    {"view_id": "panel-a-focus", "role": "detail", "bbox_normalized": [0.11, 0.09, 0.42, 0.25],
     "x": 6.3, "y": 1.5, "w": 6.3, "h": 3.0, "caption": "Enlarged source panel A; same plotted data, not a redraw."}
  ],
  "readout_bindings": {
    "series": "read-series", "axes": "read-axes", "direction": "read-direction",
    "uncertainty": "read-uncertainty", "comparison_scope": "read-scope", "source_context": "read-context"
  },
  "panel_readback": {
    "series": "Inspect and name the actual groups and line styles.",
    "axes": "Inspect both axes, scale and physical or explicit dimensionless units.",
    "direction": "State the actual panel-to-panel pattern and any exception.",
    "uncertainty": "State whether this figure displays error bars, bands or intervals.",
    "comparison_scope": "Distinguish an aggregate curve from an experimental control.",
    "source_context": "State the actual full figure, page, panel names and sampling conditions."
  }
}
```

Each of the six `readout_bindings` values must identify a distinct, nonempty native `kind: "text"` element on the same slide. Their content is actual visible scientific explanation, not merely metadata. `panel_readback` must contain the same six keys and nonempty strings; its visible-to-notes correspondence remains an author-declared map, not automatic semantic verification. Every `context_evidence_ids` entry must be registered on that slide and included in the image's own `evidence_ids`.

Do not put a root `bbox_normalized`, `direct_path`, or root `caption` on a panel-view container. Ordinary images retain 180 DPI by default; panel views default to 240 DPI. An image or view override must be an integer from 120 through 360. The root container still uses the common image identity/source/geometry fields, but its children define the actual placed pictures. Generated `work/panel_view_audit.json` records each crop hash, original source/page, normalized and pixel boxes, display inches, and explicit visual-review requirement. `run_case.py verify` rechecks declared mapping, crop integrity and bound visible text; those checks do not prove that the chosen group/direction/uncertainty interpretation is scientifically correct.

### Native table element

```json
{
  "kind": "table", "element_id": "comparison",
  "x": 0.7, "y": 2.2, "w": 8.2, "h": 3.1,
  "rows": [["Group", "Error"], ["A", "0.10"], ["B", "0.12"]],
  "col_widths": [0.65, 0.35], "font_size": 16,
  "caption": "Editable reconstruction of Table N; source units retained.",
  "evidence_ids": ["e06"]
}
```

Use rows of text (finite numeric JSON values are also accepted but lose intentional display formatting). Preserve leading zeroes, precision, units, and missing marks as strings. Rows must be rectangular. `col_widths` is a relative weights array, not inches. A table too dense for its assigned area should be split or represented by a faithful source crop rather than silently dropping relevant context.

## Result comparison reconstruction

Use the optional `slides[].result_claims` list when a reader must recover a comparison without the original paper, particularly when values in the main text and conditions in an appendix could be confused. It does not replace source-page reading, visible citations or rendered review; a schema match is not proof that the scientific mapping is correct.

Each claim needs nonempty `result_id`, `experiment_id`, `model`, `dataset`, `split`, `metric` and `unit` strings. `result_id` is unique within its slide. If `claim_id` is supplied, it must match the slide's top-level `claim_id`; a missing claim-level `claim` falls back to the slide claim in generated notes. The IDs provide an auditable handle, not evidence that the paper assigned a formal experiment identifier. If the exact split is not stated, say so explicitly—do not substitute a development, validation or test split from another table.

`arms` needs at least two entries, including at least one `control` and one `comparator`. A within-method budget comparison may use a lower-budget arm as its control when that is the actual comparison; control does not automatically mean full fine-tuning. Every arm needs `arm_id`, `entity` and literal `value_text`. Optional `parameter_budget` is `{"value_text": "...", "unit": "..."}` or a nonempty string; optional `configuration` and `configuration_note` are strings. Omit an unreported budget rather than inventing a percentage or turning absence into zero.

`conditions` is a nonempty list. Every item needs a nonempty `name`, `value_text`, and `condition_id` (or the `id` alias). `phase`, `unit` and `source_note` may retain additional context. `scope_arm_ids` explicitly lists the arms to which a condition applies; `dataset` must equal the claim's dataset or `*`. Do not infer an arm scope from omission of `scope_arm_ids`, or from `phase` alone. Use `table_anchor_required: true` for a condition whose literal value must be tied to a chosen table cell.

### Bind to actual fields, displays and physical sources

Every `sources[]` item refers to an `evidence_id` already registered on **that same slide**, and may declare `quote_contains` tokens as a string or list. If source ID/page are repeated, they must match the local evidence record. Reuse neither an ID nor a page binding implicitly from another slide. A source can use:

- `fields`: nonempty property-path strings such as `model`, `split`, `arms.ft.value_text`, `arms.ft.parameter_budget`, `arms.ft.configuration`, or `conditions.prefix_lr.value_text`. Readback paths use the same arm/condition IDs. Evidence metadata such as `ev-main.pdf_page` is not a result-field path.
- `quote_contains`: additional literal tokens that must occur on the cited physical page. This is useful for a field that the literal-field matcher does not cover automatically, but it still does not identify the scientific row by itself.
- an optional single-field `table_anchor`, described below, when the row/cell choice matters. Declare arm-level `table_anchor_fields` or condition-level `table_anchor_required: true` when an anchor is mandatory rather than merely decorative.

Listing a field in `fields` establishes coverage and makes it available for structured notes/readback; it does **not** mean every identifier or entity received an automatic literal page match. Automatic literal checking covers numeric `value_text`, nonempty `configuration`, numeric parameter budgets, and nonmissing condition names/values. Science-specific interpretation and exact row attribution remain the author's responsibility.

For a **native table**, put each arm's `display` inside that arm:

```json
{
  "element_id": "result-table",
  "display_label": "A",
  "entity_cell": [1, 0],
  "value_cell": [1, 1]
}
```

These are zero-based `[row, column]` indices in the planned native table, including its header row. `entity_cell`/`value_cell` must select actual table cells; the selected display values must match the bound literals. For a **native text** element, `display` may instead contain `element_id` and optional `text`; the element must contain the entity/display label and value, and `text`, if present, must match the whole element. A source image is not a native arm display, although a claim may use `element_ids` to identify a related figure. A central/important claim needs either `element_ids` or a native arm display.

### Literal `table_anchor`, not a PDF parser

An individual source may carry this shape (the values are explicitly synthetic and illustrate the structure, not a realistic experiment or a complete valid claim):

```json
{
  "evidence_id": "ev-main",
  "fields": ["arms.a.value_text"],
  "table_anchor": {
    "field": "arms.a.value_text",
    "block_text": "Model A 10 5 units fixed budget",
    "row_text": "Model A 10 5 units fixed budget",
    "row_cells": ["Model A", "10", "5 units", "fixed budget"],
    "columns": ["entity", "value", "budget", "configuration"],
    "column_index": 1
  }
}
```

The normalized contiguous `block_text` must appear on the actual declared page; `row_text` must be within that block. `row_cells` and `columns` are nonempty string lists; zero-based `column_index` must select a valid position in both. The selected cell must equal the field's normalized literal. An optional `row_label` must appear in the block. Conditions are addressed through `conditions.<condition_id>.value_text`.

**This is an author-transcribed source locator and cell consistency check, not a general PDF table parser, OCR, or semantic table-understanding system.** It does not infer merged cells, multilevel headers, captions, corresponding rows across separate tables, or the correctness of the chosen comparator. The `columns` names and `row_cells` are not newly extracted from the PDF. Inspect the original page/table image to verify them. Although `entity` is accepted in the arm anchor declaration whitelist, the current literal anchor implementation does not support resolving `arms.<id>.entity`; do not assume that a permitted name proves entity-anchor support. Use supported `value_text`, `parameter_budget` or `configuration` anchors where relevant.

### Readback and precision

`readback_questions` is a nonempty list. Each item needs a unique `question_id` within the slide's result claims, a `question`, and an `answer`. `support_fields` must resolve to result fields already bound in `sources[].fields`. The recommended `answer_must_include` form is `{field_path: [required tokens]}`; those paths must also be in `support_fields`. Tokens must occur both in the corresponding field value and in the written answer. These checks establish structural and literal support, not the scientific correctness of the answer by themselves.

Use `value_text`, not parsed numeric values, to retain source precision. These are literal checks, not recomputation:

- `10` must not match `110`; numeric continuation boundaries also block longer scientific-notation matches.
- `1e1` is not treated as interchangeable with `1e+1`; no floating-point equivalence conversion is performed.
- Slash-separated values are not interpreted as divisions or a fused metric. A component such as `91.7` in `73.4/91.7` remains independently matchable, while the author must still retain both metric identities.
- Numeric uncertainty spacing is normalized so `87.4 ± 2.5` and `87.4±2.5` compare as the same printed value. Linguistic wording remains distinct. A `±` sign alone does not establish that the statistic is a confidence interval, standard deviation or seed summary.
- Missing forms such as `N/A`, `not reported`, `unknown`, `?` or `-` are not converted into numeric zero. Their scientific meaning still needs review.

See the validator API and legacy-notes rules in [validation and failures](validation-and-failures.md#result-reconstruction-validation). When reusing these structures, also use the [authoring checks](authoring-and-layout.md#values-tables-equations-and-units).

## Visualization review and result mapping

A review record is defined in `validation-and-failures.md`. It is bound to the final deck SHA-256 and actual previews so that changing content invalidates the old sign-off.

`result_fields` overrides keys in a deep copy of the original output contract. It does not silently rename the four checkpoint files. If a contract requires a different specific filename, first create an unambiguous actual alias/copy under `/app/output` using ordinary file operations, inspect it, point the corresponding field at that actual file, and record the relationship. Do not point a required field at a planned/nonexistent artifact.

All scientific choices and modifications belong in the plan and change records. Scripts cannot prove semantic correctness from a schema match alone.
