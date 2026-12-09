# Validation, review schema, and failure handling

## Four different kinds of evidence

Do not collapse these statements:

1. **Structure verified**: a PPTX reopens; titles, tables, notes, citations, source hashes, page counts and native editable objects match the plan.
2. **Source-location checks passed**: quoted snippets and recognized locators match the actual extracted text on the declared physical pages. This does not independently establish a causal interpretation.
3. **Actual rendering passed**: a real Office renderer produced a nonempty PDF and a complete set of actual slide PNGs; their page counts and image dimensions were checked.
4. **Page-level visual review passed**: a reviewer with real image access opened the current previews, read the notes/source, and recorded each slide's science and layout findings.

The optional edit probe changes only a temporary copy and confirms that the source can be edited/reopened. It is not a substitute for opening and reviewing the presentation with presentation-capable software.

## `paper-deck-rendered-review/v1`

Create this file only from an actual review. Keep initially failed reviews and the corresponding original renders separately, rather than overwriting their evidence.

```json
{
  "schema_version": "paper-deck-rendered-review/v1",
  "reviewer": "Agent with image-preview access (not a human review)",
  "presentation_sha256": "<exact SHA-256 of current presentation.pptx>",
  "editable_source_opened": true,
  "opened_previews": [
    "previews/contact-01.png",
    "previews/slide-01.png"
  ],
  "reviewed_slides": [
    {
      "slide_id": "s01",
      "layout_pass": true,
      "notes_checked": true,
      "evidence_checked": true,
      "observations": "Checked title/authors against PDF p. 1; subtitle and citations read correctly at actual exported size.",
      "problems": []
    }
  ],
  "remaining_uncertainties": ["State any specific unresolved source/rendering limitation; use [] if none."],
  "reviewed_at": "<optional actual review timestamp; do not invent>"
}
```

When there are multiple slides, `reviewed_slides` must contain exactly one record per actual output slide; include preserved pages from an edited starting deck. Short observations should identify the figure/table/number or layout feature actually inspected, not merely state `checked`. `problems` is an array; an unresolved item must be named rather than hidden to obtain a green record.

Paths in `opened_previews` must be real PNGs from `out/previews`. Their current hashes must match the current rendering report. Contact sheets help inspect the sequence but do not make unreadably small original labels acceptable. Open individual PNGs when judgment requires them. Enumerating a preview filename without opening it is not a visual review. The finalizer cannot itself see an image and therefore relies on this honest provenance; do not delegate visual judgment to it.

The helper's result intentionally distinguishes an Agent-rendered-preview review from a human review. User-facing status should not upgrade it to human adjudication.

## Problem-specific responses

### Missing or unreadable paper/PDF

Distinguish a file absent from a supplied but unreadable file. Read `pdfinfo` errors and the manifest's `text_status`: encrypted PDF, damaged PDF, empty text layer and wrong physical-page splits are different conditions. Use supplied decryption/OCR routes only when permitted and appropriate. Record OCR origin and language, actual pages processed, uncertainties, and original page previews. A visually checked original page may support a partial record, but the automated text-check failure must not be relabeled as a textual match.

If no readable source supports the paper's content, stop substantive deck generation and write a partial result identifying the missing input and what can still be delivered. Never fabricate a plausible paper from case labels.

### Figure/table extraction fails

Use actual full-page renders as the starting point. If a crop's label is visually incomplete, fix the normalized crop. If the table is too complex to reconstruct faithfully, use a source crop and mark its vector/cell editability limit; retain editable explanatory text and evidence mapping. If neither figure nor caption can be read reliably, do not invent the numeric trend from a nearby paragraph.

### Equations are images or Unicode rendering is uncertain

Retain the equation source crop/page and its printed equation number. Check any new text transcription against the image; Unicode subscripts and special glyphs require a capable actual font. When a correct editable typeset form is unavailable, explicitly note the raster-equation limitation rather than inserting an implied corrected equation.

### Template/starting deck fails inspection

A template with missing required masters/placeholders, fixed branding, corrupt XML or custom fonts must not be silently replaced with a default white theme. Determine whether another supplied layout is compliant, use layout-safe native text boxes, or report the exact blocker. Preserve the original file and hashes.

When editing a starting deck, do not use `template` mode just to obtain its theme. Keep unmodified shapes and notes, cover every final page in the plan/evidence map/rendered review, and identify any preserved page whose source evidence or speaker notes remain unknown. Unmodified content still needs scientific review.

### Text overflow or font substitution

Rework the claim and allocation, use another existing layout, move details into notes, or split within the real slide cap. Do not mask text, set zero-size frames, crop away a citation, or permit arbitrary automatic shrinking. Inspect high-density formulas, footnotes, table cells and CJK text specifically. Record actual renderer and provider: `PowerPoint.Application` can be served by a PowerPoint-compatible Office application; the ProgID alone does not prove Microsoft PowerPoint's product version.

### No renderer or no image-inspection tool

Produce the best honest source/checkpoint you can, but do not call rendering or visual inspection complete. Leave `result.json` as `partial`, name the unavailable executable or inspection route, and preserve source/evidence files for later continuation on a machine that has the necessary tools. `--renderer none` is a deliberate partial path, not a successful preview.

### Slide-count or duration overrun

Remove lower-priority support while preserving indispensable qualification. Do not omit criticisms simply because they are unfavorable to a strong title. A planned budget is a check on the script, not an actual rehearsal. State when timing has not been measured.

### Stale reviews and modified inputs

Rebuild after any source/plan change and rerender after any deck change. Source hashes are checked at build/verify. The finalizer checks PPTX and opened-preview hashes against current reports. A source mismatch, earlier plan snapshot or old visual review must block a `complete` result until renewed.

## Partial-result minimum

Even when early build is impossible, preserve an output `result.json` with:

- exact `case_id` and all original `output_contract` fields, with unresolved fields left at their original value or an actual partially produced artifact;
- `status: "partial"`;
- actual sources inspected and real artifacts produced (including hashes where applicable);
- specific `uncertainties`/`incomplete_items` distinguishing missing input, parse failure, template failure and unavailable verification;
- actual change records, with no invented success or renderer state.

Do not submit this runtime partial result in place of the Skill submission. The authored Skill submission itself contains UTF-8 text resources only; runtime PPTX/PDF/PNG files are generated inside case work/output directories.
