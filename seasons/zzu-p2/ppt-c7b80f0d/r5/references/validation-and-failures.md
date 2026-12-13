# Validation, review schema, and failure handling

## Four different kinds of evidence

Do not collapse these statements:

1. **Structure verified**: a PPTX reopens; titles, tables, notes, citations, source hashes, page counts and native editable objects match the plan.
2. **Source-location checks passed**: quoted snippets and recognized locators match the actual extracted text on the declared physical pages. This does not independently establish a causal interpretation.
3. **Actual rendering passed**: a real Office renderer produced a nonempty PDF and a complete set of actual slide PNGs; their page counts and image dimensions were checked.
4. **Page-level visual review passed**: a reviewer with real image access opened the current previews, read the notes/source, and recorded each slide's science and layout findings.

The optional edit probe changes only a temporary copy and confirms that the source can be edited/reopened. It is not a substitute for opening and reviewing the presentation with presentation-capable software.

## Actual-delivery title editing

The routine editability probe changes only a copy. When the delivered title itself is meant to change, use the `edit-delivery` command documented in `SKILL.md` before finalizing. Its scope is one exact non-cover claim title, a single formatted paragraph/run, and a one-to-one current plan/evidence-map. It does not replace more general scientific or rich-text editing.

The command validates current source hashes and existing notes/plan/snapshot/map agreement, creates a fresh backup, changes the native title and synchronized notes/state, reopens the resulting PPTX, and checks native table contents, picture blobs and all other visible text. Locks, ambiguity, failed payload checks or write failures must not be described as a completed edit. The backup retains all five pre-edit text/PPTX artifacts. In the event of failed synchronized replacement, originals are restored and rehashed.

`edited_and_native_reopened` is deliberately narrower than an application render or human/editor review. The next required step is `verify --renderer auto`, followed by opening every current slide and notes with real presentation/image access. Rerun source reading for the new title, then bind the final visual review to the changed delivery SHA. The editor never decides that a replacement claim is semantically supported.

## Panel-view verification

Panel mode records source SHA, physical pages, normalized/pixel crop bounds, child captions and actual display dimensions. `verify` rechecks the actual PNG hashes, the plan/asset correspondence, and the required native text bindings. Errors such as `panel_crop_asset_invalid`, `panel_source_hash_mismatch`, `panel_view_count_mismatch` or `panel_readout_native_binding_missing` are retained as structural or scientific failures; passing ordinary deck checks cannot cancel them.

A source-bound crop and a nonempty `panel_readback` do not establish that the chosen panels, control interpretation, line style or uncertainty reading is correct. Open every overview/detail crop and the actual full-slide preview, compare them with the original source, and inspect native text for clipping/recoding. At least one overview and one detail are necessary for this optional mode; neither is sufficient to prove readability or complete scientific comparison. Do not pretend a higher-DPI small placement is an enlarged panel.

The added `render_dpi` option (integer 120–360) and ordinary 180-DPI path explicitly pass their values to Poppler. Diagnostics are decoded without hiding a process failure, while nonzero return codes and missing output remain failures. Renderer warnings do not certify font substitution or exact source glyph appearance; inspect the rendered graphic.

## Result reconstruction validation

Field definitions are in [the result field guide](plan-fields.md#result-comparison-reconstruction). Validation is per slide and has two distinct parts:

```python
for spec in plan["slides"]:
    structure_errors = validate_result_claims(spec)
    evidence_pages = {
        # For each local evidence ID actually used by a result source:
        # "ev-local": {"source_id": "src-paper", "pdf_page": 7,
        #              "text": "<actual extracted text of physical page 7>"}
    }
    source_errors = validate_result_sources(spec, evidence_pages)
```

`validate_result_structure(slide)` is the available structure-name alias. `run_case.py` loads actual physical pages through `manifest.sources[*].text_pages_file` and checks the registered source/page identities; `validate_result_sources` itself does not discover a PDF or infer a page from a citation. Prefer the official `run_case.py build` and `verify` path over an improvised precheck.

**Do not pass the complete plan to either per-slide validator.** These functions inspect the slide root (`result_claims`, `evidence`, `elements`, `notes`), not `plan["slides"]`. A full plan lacks that root-level `result_claims`, so legacy handling can return an empty error list without examining one slide. For an intended reconstruction, inspect each intended slide and the QA report's actual `result_claims_count`; an empty list or a missing optional feature is not evidence that its comparisons were checked.

If `result_claims` is absent or is not a list and no panel-view fields are present, `result_notes(spec)` returns its original notes unchanged, including wording, Unicode and line endings. If `panel_views` is present, it appends a clearly labeled author-declared source-panel retrieval map instead; this never substitutes for checking the source view. When structured claims are present and valid, it appends `Evidence reconstruction (retrieval reference, not text to be read aloud in full)` and explicitly marks each `answer (author readback, not independently verified)`. This backward-compatible behavior does not certify old scientific statements: an unstructured old note has no table anchor or condition mapping for the new checks to inspect. Do not silently add an appendix to a legacy plan or remove source checks to reproduce a green result.

## `paper-deck-rendered-review/v1`

Create this file only from an actual review. Keep initially failed reviews and the corresponding original renders separately, rather than overwriting their evidence.

```json
{
  "schema_version": "paper-deck-rendered-review/v1",
  "reviewer": "Agent with image-preview access (not a human review)",
  "presentation_sha256": "<exact SHA-256 of current presentation.pptx>",
  "editable_source_opened": true,
  "opened_previews": [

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

Paths in `opened_previews` must be real PNGs from `out/previews`. Their current hashes must match the current rendering report. Contact sheets help inspect the sequence but do not make unreadably small original labels acceptable. Open each individual PNG. Include exactly the individual PNG paths in opened_previews. Use work/review_form.json as the current, unchecked template. Enumerating a preview filename without opening it is not a visual review. The finalizer cannot itself see an image and therefore relies on this honest provenance; do not delegate visual judgment to it.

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

A PPTX hash can change even when its rendered PNGs look unchanged. Reopen the current previews and inspect current notes, then bind the review to the new PPTX hash; retain the older archive. Do not assume that equal-looking previews, or even byte-identical PNG and notes exports, prove that every PPTX part is identical. If relocating a case, rerun `discover` into its new work directory rather than editing old absolute manifest pointers merely to bypass path identity checks. A separate output directory does not require modifying the original source manifest.

### Common result-reconstruction and source failures

- **Wrong control/condition row or cell**: `result_table_anchor_value_mismatch` reports the selected literal and the declared field literal. Correct the field or selection after reopening the paper; never replace the source cell to fit the slide.
- **A value exists somewhere on the page but belongs elsewhere**: a literal page-level match alone is insufficient. Add the required block/row/cell binding for confusing repeated values, inspect the corresponding native display and manually check metric, unit, budget and arm scope.
- **Wrong result path or incomplete binding**: `result_source_field_unknown`, `result_source_coverage_missing` and `result_readback_support_unbound` require binding real result fields and registered local evidence—not an invented evidence-page pointer, another slide's ID, or a new waiver in the verifier.
- **The answer omits a supported fact**: `result_readback_answer_omits_fact` identifies an expected token missing from the response; an unbound token check cannot repair an incorrect scientific interpretation. Recompute/verify the answer against the cited comparison rather than stuffing unrelated numbers into it.
- **`evidence_quote_not_found`**: check the actual declared page, exact characters, word breaks and two-column extraction order. For `visual`/`mixed` evidence this can remain a warning pending visual recheck; that is not proof of a textual match or permission to synthesize the quotation. Preserve a genuine unresolved mismatch instead of silencing it with an unrelated quote.
- **A section locator matches incidental paragraph text**: use the actual section number and printed heading plus the physical PDF page. Do not guess a printed-page offset; a printed page can serve only as supplementary provenance.
- **A long claim becomes a long title**: non-cover `claim`, not the short `title` identifier, takes precedence in the rendered title. Shorten the claim while retaining scientific scope and inspect the actual wrapping; removing a machine warning does not establish legibility.
- **Numeric literal mismatch**: preserve precision and do not silently equate `1e1` with `1e+1`, interpret a slash-separated result as division, or assign a `±` value a confidence-interval meaning that the source does not state. The current citation helper recognizes closed physical ranges such as `pp. 19–20` and `pages 19-20`; this recognizes cited pages, not the scientific identity of their contents.

A passing structure/edit/render result and a matching reader answer may coexist with a scientific mismatch. Conversely, a complete-looking visual slide can occlude text in the same shape sequence even when structural and image-file checks pass. These classes must be tested and reviewed separately.

## Partial-result minimum

Even when early build is impossible, preserve an output `result.json` with:

- exact `case_id` and all original `output_contract` fields, with unresolved fields set to null and an explicit reason or an actual partially produced artifact;
- `status: "partial"`;
- actual sources inspected and real artifacts produced (including hashes where applicable);
- specific `uncertainties`/`incomplete_items` distinguishing missing input, parse failure, template failure and unavailable verification;
- actual change records, with no invented success or renderer state.

Do not submit this runtime partial result in place of the Skill submission. The authored Skill submission itself contains UTF-8 text resources only; runtime PPTX/PDF/PNG files are generated inside case work/output directories.


