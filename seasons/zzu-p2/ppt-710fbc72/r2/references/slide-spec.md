# Structured slide plan

`slide-plan.json` is the editable bridge between source evidence and the target template. Coordinates are inches `[left, top, width, height]`; all font sizes are points. Use UTF-8 JSON and absolute input paths resolved at run time. Do not embed local author paths in the reusable Skill itself.

Without `source_canvas`, every explicit box is in target-template inches. Add a top-level `source_canvas` when all slide and element boxes—including explicit placeholder overrides—are coordinates from one source deck:

```json
"source_canvas": {"slide_width_inches": 13.333333, "slide_height_inches": 7.5}
```

The builder maps x/width by `target_width/source_width` and y/height by `target_height/source_height`. Font sizes are not scaled. A null title/subtitle/body box continues to inherit the chosen target placeholder. Every mapped box produces a `source_canvas_box_mapped` record with both scales, `font_scale: 1.0`, and source/target boxes. Bounds are validated against the target canvas before object creation; an invalid plan returns nonzero and does not write a success PPTX. This geometric mapping does not replace content-aware layout or visual review. Do not mix source and target inches in one plan.

## Top level

```json
{
  "case_id": "synthetic-long-title-v1",
  "template": "/absolute/path/to/target-template.pptx",
  "slide_count": 4,
  "defaults": {
    "title_font_size": 32,
    "body_font_size": 20,
    "subtitle_font_size": 20,
    "footnote_font_size": 11,
    "figure_label_font_size": 14,
    "font_family": null,
    "text_color": "172B4D",
    "accent_color": "2A6F97"
  },
  "slides": []
}
```

`template` is required and must be the actual organizer-supplied template or its documented PPTX conversion. `slide_count`, when present, must equal the number of slides and the case requirement. `font_family: null` preserves the theme font. Hex colors omit `#`.

## Slide fields

```json
{
  "id": "s03-results",
  "layout": "Title and Content",
  "layout_index": null,
  "title": "A source-supported, decision-relevant result statement",
  "title_box": null,
  "title_placeholder_idx": null,
  "title_font_size": 30,
  "subtitle": null,
  "subtitle_box": null,
  "subtitle_placeholder_idx": null,
  "body": [
    {"text": "A concise statement with its source qualifiers.", "level": 0, "bullet": true}
  ],
  "body_box": null,
  "body_placeholder_idx": null,
  "body_font_size": 20,
  "elements": [],
  "footnote": "Source: paper.pdf, p. 6, Fig. 2b; values retain the reported units.",
  "footnote_box": [0.55, 6.84, 11.6, 0.38],
  "page_number": true,
  "notes": "Explain the result without adding claims. Transition to limitations. Detailed locator: paper.pdf p. 6 Fig. 2b.",
  "evidence": [
    {
      "source": "paper.pdf",
      "locator": "p. 6, Fig. 2b",
      "kind": "observation",
      "claims": ["The exact title/body/caption statement supported here."]
    }
  ],
  "logistical": false
}
```

Use `layout` for an exact target layout name. `layout_index` is a zero-based fallback across all masters in template order. Prefer a title placeholder and a body/content placeholder. Use the `*_placeholder_idx` fields when the chosen layout exposes more than one compatible placeholder, or when a template deliberately identifies a particular title/subtitle index. The index is the actual OOXML placeholder `idx` from `inspect`, not its iteration order or `layout_index`. Multiple compatible placeholders without an explicit index are an error; a missing or type-mismatched requested index is also an error rather than silent first-match selection. Audit verifies the saved index and semantic type.

`title_box`, `subtitle_box`, and `body_box` override a selected placeholder's geometry, or provide a recorded textbox fallback if no compatible placeholder exists and no index was requested. A supplied box also lets the Agent deliberately reflow a long title while staying on the target layout. In either case the resolved box must fit the target canvas and the change log distinguishes target placeholder inheritance, explicit overrides, source-canvas mapping, and fallback.

`body` strings are shorthand for `{"text": ..., "level": 0, "bullet": true}`. Set `bullet: false` for a paragraph. Avoid dense nested lists; `level` is a nonnegative integer. A purely logistical slide may use `"logistical": true` and explain the empty evidence list in notes. All other slides require evidence.

## Element: editable text

```json
{
  "id": "takeaway",
  "type": "text",
  "box": [0.7, 1.7, 5.7, 1.0],
  "text": "Editable emphasis or a short explanation.",
  "role": "body",
  "font_size": 20,
  "bold": false,
  "align": "left",
  "color": "172B4D"
}
```

`role` may be `title`, `body`, `caption`, `footnote`, or `page_number`; it determines audit font floors. `align` may be `left`, `center`, `right`, or `justify`.

## Element: source figure

```json
{
  "id": "figure-2b",
  "type": "image",
  "path": "/absolute/path/to/extracted-figure.png",
  "box": [6.6, 1.5, 6.0, 4.9],
  "fit": "contain",
  "alt": "Source Fig. 2b: concise description of the visible evidence.",
  "caption": "Fig. 2b. Preserve the original panel meaning and units.",
  "caption_font_size": 12,
  "source": "paper.pdf p. 6, Fig. 2b"
}
```

Only `contain` is accepted for scientific figures. The complete box includes the optional caption. The image is centered and scaled proportionally in the remaining area. Caption height may expand to contain the measured wrapped text at its configured size, within the original combined image box; this `caption_height_reflow` is recorded and reduces only the image's available height. Captions and source text remain editable text. Do not use a source-figure image as evidence for values that are not visible in it.

## Element: native chart

```json
{
  "id": "native-results-chart",
  "type": "chart",
  "chart_type": "column",
  "box": [6.4, 1.45, 6.2, 4.95],
  "categories": ["Control", "Treatment"],
  "series": [
    {"name": "Synthetic endpoint (a.u.)", "values": [1.0, 1.4]}
  ],
  "title": "Editable chart title",
  "legend": true,
  "legend_position": "bottom",
  "category_axis_title": "Group",
  "value_axis_title": "Endpoint (a.u.)",
  "font_size": 14,
  "source": "supplement.csv, columns group/value"
}
```

Supported `chart_type` values are `line`, `column`, and `bar`. Values must come directly from supplied data or a documented calculation. The builder creates a native PowerPoint chart and embedded workbook; these values remain editable. `legend_position` may be `bottom`, `top`, `left`, or `right`.

## Element: native table

```json
{
  "id": "cohort-table",
  "type": "table",
  "box": [0.7, 1.55, 5.8, 3.8],
  "columns": ["Group", "n", "Follow-up"],
  "rows": [["Control", "20", "12 months"], ["Treatment", "22", "12 months"]],
  "column_widths": [0.4, 0.15, 0.45],
  "font_size": 16,
  "source": "paper.pdf, Table 1"
}
```

The first row contains editable column headers. `column_widths` are relative proportions and must sum to a positive value. Keep tables concise enough to inspect in the actual render; split or redesign rather than shrinking below the font floor.

## Builder and audit outputs

`pptx_adapter.py build` writes:

- an editable PPTX built from the target template;
- a build report containing slide/layout bindings, actual placeholder indices/types, source-canvas mappings, placeholder fallbacks/overrides, selected font sizes, scaling decisions, notes status, and all changes;
- optionally an evidence map and speaker-notes Markdown when `--evidence-map` and `--notes-output` are supplied.

`pptx_adapter.py audit` uses the same spec and source-canvas interpretation to compare intended and actual content. In addition to text, notes, geometry, layout, tables, and font floors, it verifies requested placeholder indices/types and native chart type, categories, series names/values, chart title, axis titles, and legend presence/position. It returns exit code 2 for a failure, records both errors and warnings, and does not replace page-image inspection. Static overlap warnings can include intentional template geometry; resolve them through the rendered-image review rather than blindly suppressing all warnings.

`inspect` inventories global slide dimensions, theme fonts/colors, master/layout names and part names, actual placeholder indices/types/boxes, visible master/layout shapes, `showMasterSp` state, slide-level notes, and native chart/table metadata rather than stopping at placeholder counts.

## Partial and failure records

Missing source content, absent evidence, missing dependencies, unsupported chart features, missing fonts, and renderer failures are different conditions. Record each explicitly in `result.json` and the change log. An unsupported native chart may be delivered as the original source figure only with the limitation stated; it must not be mislabeled as a data-editable chart.
