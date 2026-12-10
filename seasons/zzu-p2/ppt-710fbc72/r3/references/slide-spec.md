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

For line charts, `grayscale_safe` defaults to `true`. Each series accepts:

| Field | Meaning and constraints |
|---|---|
| `theme_accent` | `accent1` through `accent6`, with optional underscore and case normalization. An absent value cycles through target accent slots; the target theme color remains bound, rather than freezing the initial template's RGB. |
| `color` | Explicit RRGGBB, optional leading `#`. Do not combine it with `theme_accent` or `theme_tint`. |
| `theme_tint` | Finite theme-brightness adjustment in `[-1, 1]`, used only with theme color. |
| `marker` | `circle`, `diamond`, `square`, `triangle`, `x`, `plus`, `star`, `dot`; matching is case-insensitive. Under grayscale safety, a multi-series missing/`none` marker is rejected. |
| `marker_size_pt` | Integer from 4 through 24; default 7. |
| `dash` | `solid`, `dash`, `dot`, or `dash_dot`; defaults cycle in that order. |
| `line_width_pt` | Finite width between 0.5 and 6 points; default 2. |

Example, using source-supported fixed values:

```json
{
  "id": "comparison-chart",
  "type": "chart",
  "chart_type": "line",
  "grayscale_safe": true,
  "box": [6.6, 1.5, 6.0, 4.6],
  "categories": ["C1", "C2", "C3", "C4"],
  "series": [
    {"name": "Reference", "values": [1.2, 1.35, 1.1, 1.5], "theme_accent": "accent1", "marker": "circle", "dash": "solid"},
    {"name": "Comparator", "values": [1.0, 1.15, 1.25, 1.4], "theme_accent": "accent2", "marker": "diamond", "dash": "dash"}
  ],
  "title": "Fixed source values (synthetic a.u.)",
  "legend": true,
  "category_axis_title": "Category",
  "value_axis_title": "Synthetic response (a.u.)"
}
```

Default markers cycle through CIRCLE, DIAMOND, SQUARE, TRIANGLE, X, PLUS, STAR and DOT. Duplicate/default collisions, unsupported markers/dashes, invalid typography bounds, marker or dash properties on nonline charts, and more than eight grayscale-safe line series are hard failures. An explicitly chosen `grayscale_safe: false` permits another encoding, but does not document or establish its print readability; inspect gray-rendered legends separately. Both `LINE` and native `LINE_MARKERS (65)` are valid saved line-family representations, not permission to overlook changed series values, axis ranges or style bindings.

Each build report includes `series_styles`, marker/dash/size, RGB and theme-color bindings. The audit compares requested types and styles to those read from the saved PPTX. Compatible Office APIs can return an empty series `.Name` or deny `.Name` writes for a workbook-linked chart. Independently read the persisted chart/workbook/name relationship and rendered legend; do not treat an empty COM getter or a setter error as a successful edit, and do not create a new display name that is absent from the source.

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

## Conservative background promotion after template migration

`full_page_background_candidate(master, presentation)` recognizes only a candidate whose removal can semantically preserve the solid page background:

- the shape belongs to the target master, is a zero-rotation automatic rectangle, is bottommost and covers the entire actual slide canvas;
- it contains no text, click action, image or group/media dependency;
- its outline has no actual stroke (`None` or `MSO_FILL.BACKGROUND (5)`, both no-border states in the tested templates);
- its fill is SOLID with supported RGB or theme color, and neither transparency/effect-list nor 3-D modifiers occur.

A gradient/pattern, picture, real border, text, partial-canvas rectangle, unsupported color representation, transparency, nonempty effect list, or ambiguity stays untouched. This is a semantic solid-background promotion, not background art removal. On an eligible candidate, `normalize_page_backgrounds` promotes the master background, `apply_native_page_background` binds every slide to it, and the target layout/master relationship remains intact. Inspect source and candidate renders to detect color differences. In the development pair, dark promotion was pixel-identical before/after promotion; light promotion was not pixel-identical, so do not promise byte or pixel equivalence for every template.

`ApplyTemplate` can reimport this full-page rectangle even though it was already normalized. On a **work copy**, invoke the same guarded functions again, write `post-theme-backgrounds.json`, save through the actual compatible Office interface, close, reopen, verify dimensions, and rebuild audit/render review records. Refrain from automation when effects/transparency, arbitrary theme components or media cannot be mapped safely; retain the complex artwork and state what still requires a manual grayscale design. Also restore any Office-induced width drift to the documented target size before visual approval. Compare aspect ratios with the `source_canvas` `1e-6` absolute tolerance, not silently rounded observations.

## Native grayscale and review bookkeeping

On an available PowerPoint-compatible Windows application, `render_slides.py --native-grayscale` uses a byte-identical temporary PPTX copy, requests and reads back `Presentation.PrintOptions.PrintColorType=2`, exports a grayscale PDF and rasterizes it. The original color deck remains unchanged. Please also request `--native-png` for direct application PNG exports, but distinguish their lack of renderer independence from PDF exports using the same implementation.

`--grayscale-pdf`, `--grayscale-output-dir` and `--grayscale-review` specify the gray preview output. The manifest binds the source/print-copy/PPTX/PDF/page hashes, page counts, actual application and print-setting readback. Equality of R/G/B for every pixel verifies monochrome mode, not that text/line/marker/footnotes are readable. Open all gray pages alongside color PDF-derived/native PNGs. Color gray output paths must differ; stale files, missing print-copy hash binding and wrong page counts are failures, not successful prose descriptions.

Actual image review, rather than the manifest's `status: rendered`, establishes per-page readability. Change color and gray review markers to `complete`, enumerate every reviewed page, and provide page-specific notes before claiming completion. A failed RPC, unavailable `PrintColorType`, or untested printer is an explicit limitation. `check_delivery.py` validates nonempty review observations and neutral-gray evidence as well as artifact/PPTX/PDF/page binding; it cannot substitute for a reviewer's chart/name/value reading or physical projectors/printers.

Equations validated by the current work are editable Unicode text (including Greek and superscripts/subscripts), not arbitrary OMML, Equation Editor or LaTeX conversion. Unsupported semantic-equation roles are failures rather than invisible flattening.

## Partial and failure records

Missing source content, absent evidence, missing dependencies, unsupported chart features, missing fonts, renderer failures, rejected chart/native-label edits, incompatible effect-rich template backgrounds and a theme that affects only the active slide-master theme are different conditions. Record each explicitly in `result.json` and the change log. An unsupported native chart may be delivered as the original source figure only with the limitation stated; it must not be mislabeled as a data-editable chart.
