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

## Visualization review and result mapping

A review record is defined in `validation-and-failures.md`. It is bound to the final deck SHA-256 and actual previews so that changing content invalidates the old sign-off.

`result_fields` overrides keys in a deep copy of the original output contract. It does not silently rename the four checkpoint files. If a contract requires a different specific filename, first create an unambiguous actual alias/copy under `/app/output` using ordinary file operations, inspect it, point the corresponding field at that actual file, and record the relationship. Do not point a required field at a planned/nonexistent artifact.

All scientific choices and modifications belong in the plan and change records. Scripts cannot prove semantic correctness from a schema match alone.
