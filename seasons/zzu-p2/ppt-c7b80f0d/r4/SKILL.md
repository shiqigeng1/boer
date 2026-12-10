---
name: paper-to-academic-presentation
description: Convert a supplied research paper or research material into an editable, template-conformant academic PPTX with page-level evidence and substantive speaker notes. Use for paper-to-slide conversion, evidence-bound revision of an existing scientific deck, or adapting such a deck to a fixed audience, duration, slide limit, template, and software constraint. Do not use for ordinary literature Q&A, manuscript drafting, standalone scientific illustration, or designing results without source material.
---

# Paper to evidence-mapped academic presentation

Reorganize the paper around its contribution and evidence; do not translate its section order into slides. The central contract is **one defensible page-level claim, inspectable source locations, editable content, and actual rendered inspection**. A good-looking PPTX without these is incomplete.

## Initial gate

1. Read the actual `case.json`, `task.md`, all supplied material files, and `environment/resources.yaml` when present. Honor task-specific instructions over generic presentation preferences. Identify exact audience, language, duration, maximum slide count, required output fields, template/starting-deck distinction, and required software. Do not infer scientific content or the existence of a file from a name or case label.
2. Work under `/app/work`; place actual artifacts under `/app/output` (or the paths specified by the case). Resolve this Skill's resources relative to its own installed directory, not the caller's current directory.
3. Dependencies: Python 3.9+, `python-pptx` 1.0.2 (the implementation version exercised by this Skill), Pillow, and Poppler (`pdfinfo`, `pdftotext`, `pdftoppm`). On Linux, put LibreOffice Impress (`soffice` or `libreoffice`) on PATH. On Windows, you may also use an installed presentation application with a registered Office COM provider and the optional Python package `comtypes`. Both backends produce a real PDF, which Poppler rasterizes page by page. Use tools already supplied for parsing, OCR, font inspection, and image inspection. Do not replace the requested renderer with a browser slideshow.
4. Check dependencies before doing expensive scientific work. If a required input cannot be read, a template cannot be opened, or no supported renderer or image-inspection route exists, preserve an honest partial result instead of claiming success. See [failure handling](references/validation-and-failures.md).

If the request is merely to explain a paper, answer that question without constructing a presentation.

## Run

Use the single helper entry point below; substitute the loaded Skill directory for `/skills/weekly-skill` in local use.

### 1. Snapshot inputs and create a readable evidence index

```sh
python /skills/weekly-skill/scripts/run_case.py discover \
  --case /input/case.json --task /input/task.md \
  --input-dir /input --work /app/work
```

Read `/app/work/input_manifest.json`, the actual task snapshot, `pdf_text/*.txt`, the physical-page JSON files, and every relevant `*.inventory.json`. The manifest contains source IDs, paths, SHA-256 hashes, PDF page counts, text status, input limitations, and detected rendering tools. It records facts; it does not validate scientific conclusions.

Use physical PDF numbering starting at 1 for `pdf_page`. A printed page number is an additional locator, not a substitute. Never subtract a guessed front-matter offset. If actual OCR is needed, retain the real OCR output, uncertainty, and original page images; do not silently invent text-layer matches.

### 2. Inspect before choosing a layout

Read the source-paper pages and the actual template/starting-deck previews needed for selection. Confirm section headings, figure/table captions, formula conditions, units, footnotes, comparisons, and limitations in their original locations. Read figures as figures, tables as tabular evidence, and schematics as schematics—not interchangeable result plots.

For a **template**, reuse its masters/layouts/theme; instruction/example slides may be removed only when the task identifies the file as a template. For a **starting deck to adapt**, use `base_mode: "edit"` and retain its real pages, logos, footers, and unplanned content. Plan and review every resulting page, including preserved ones. Never turn an editable starting deck into a flattened page image. Use existing placeholders when adequate; when they are not, select another existing layout and place restrained text/table boxes in its safe content area rather than changing the master to impose a new brand.

### 3. Draft the claim-led sequence and evidence ledger

Read [authoring rules](references/authoring-and-layout.md) before writing content and [plan fields](references/plan-fields.md) before creating JSON. Use `/app/work/plan.json` with `schema_version: "paper-deck-plan/v1"` and the exact case ID.

The normal sequence is: design problem → new method/mechanism → decisive evidence → comparison/conditions → conclusion and evidence boundary. Select evidence by its role in this sequence, not by where it appears in the PDF. A focused case may need a different order when the task or paper warrants it; make the reason explicit.

Each non-cover slide needs:

- one concise, conclusion-like `claim` that the cited material supports;
- concrete textual/table/visual content with `evidence_ids`;
- evidence records with real source ID, physical PDF page, figure/table/equation/section locator, source role, and verbatim supporting quote;
- visible citations containing the source filename or ID plus the page and locator;
- substantive notes explaining emphasis, conditions, limitations, and the transition to the next claim;
- a speaking-time allocation, rather than merely satisfying a slide-number cap.

For a result comparison that a reader must reconstruct, especially when main-text results and appendix configurations differ, add `slides[].result_claims` using the [result field guide](references/plan-fields.md#result-comparison-reconstruction). Bind the experiment/model, dataset and explicitly stated split, metric and unit, control and comparator values, reported parameter budgets, per-arm conditions/configuration, and physical source pages. Record the displayed native cells and, where row confusion is possible, a literal `table_anchor`. Register every evidence ID locally on the slide using it; an ID on another slide is not an implicit cross-slide source.

For a dense multi-panel result, retain the complete source context while enlarging the specific source panels needed for the claim. Use `panel_views`, `readout_bindings`, and `panel_readback` as defined in [plan fields](references/plan-fields.md#multi-panel-source-views). Bind all six visible text roles: series/styles, axes/units, direction, uncertainty, comparison scope, and source context. Name every panel in the mapping; enlargement does not justify omitting the others. Verify the actual full-slide render, not merely a large source crop. The original figure remains raster, and a higher DPI does not increase the projected font size.

Add readback questions supported by those bound fields. The notes then retain the original spoken notes and append a separate **Evidence reconstruction (retrieval reference, not text to be read aloud in full)** section. This is retrieval context, not a longer mandatory narration. A deck with neither `result_claims` nor the new panel-view fields retains its legacy notes unchanged; panel views append only their explicitly labeled author-declared retrieval map.

Distinguish the paper's results from cited prior work. Distinguish an observed value, an author interpretation, and your synthesis. Do not upgrade a limitation to a result, a schematic to an experiment, or a benchmark snapshot to current superiority. Preserve missing entries as missing, never as zero. If the paper has no explicit limitations section, an evidence-scope slide is permitted but must be labeled as analysis, not an author quotation.

Keep a compact uncertainty/change ledger in `result_metadata`. Record the skills/tools actually invoked, their purpose, and reusable preconditions in the run record or `result_metadata.status_extra`; do not claim that an available-but-unused Skill was exercised.

### 4. Build a checkpoint

```sh
python /skills/weekly-skill/scripts/run_case.py build \
  --plan /app/work/plan.json --work /app/work --out /app/output
```

This first produces `presentation.pptx`, `evidence_map.json`, `speaker_notes.md`, and `deck_plan_snapshot.json`. It validates used-source hashes, page ranges, element references, coordinates, and notes before saving. It does not claim that the presentation has been opened or visually approved.

If an element is too dense, split the claim, use an existing multi-content layout, or move supporting detail into notes. Do not silently shrink to an unreadable font or remove a unit to gain space. Use native text and tables for new/edit content; keep source figures as separately identified images. A cropped source figure must preserve its labels and the evidence needed to interpret it.

### 5. Verify scientific links, editability, and real rendering

```sh
python /skills/weekly-skill/scripts/run_case.py verify \
  --plan /app/work/plan.json --work /app/work --out /app/output \
  --renderer auto
```

Use `powerpoint` or `soffice` explicitly only when that is the installed and requested backend. The verifier:

- rechecks source hashes and page locators against actual extracted source text;
- validates every structured result claim against that slide's actual evidence pages, including literal source coverage, selected native cells, required table anchors and readback support fields;
- checks every declared panel view's source/page/crop identity and hash, actual visible captions/native readout bindings and corresponding geometry record, without treating those checks as semantic verification;
- reads the generated PPTX back and checks visible titles, bullets, tables, citations, and notes;
- edits and reopens a *copy* to confirm editable text without changing the delivered deck; use `edit-delivery` below when an actual delivered title must be changed;
- creates `presentation.pdf`, actual per-slide PNGs and contact sheets, and records actual renderer/provider/version information;
- checks timing allocations and returns nonzero on failures.

PDF page counts and nonzero PNG files are only rendering preconditions. They do not show that content is legible or that a crop contains the declared figure. Likewise, schema validation, a machine-reported scientific pass or a seemingly correct independent reader answer does not prove scientific correctness. Do not call `--renderer none` a completed verification.

The `powerpoint` backend name refers to the registered `PowerPoint.Application` COM provider. Record the actual program/provider and PDF creator, because that ProgID may be served by WPS Presentation or another compatible application; do not report direct Microsoft PowerPoint rendering without actual evidence.

### 6. Open actual previews and perform the page-level review

Open every rendered slide image or readable contact sheet and the relevant individual PNGs. Compare each page both to the original source location and to the plan/evidence map. Read the notes in the actual presentation/notes export and the exported slide text. Specifically check:

- the slide claim follows from the cited evidence, with correct metric, direction, population, units, conditions and prior-work attribution;
- figure/table labels and values match the original page; crops do not cut off an axis, legend, caption prefix or comparator;
- text is not clipped, overlapped, substituted with missing glyphs, or placed over a fixed logo/footer;
- the master/layout result remains intact and all content is editable in the PPTX;
- notes add explanation/transition rather than repeating the visible page and remain aligned to that slide;
- total planned time and final slide count remain within the task.

The `claim` field, when nonempty on a non-cover slide, is the displayed title—not the short `title` identifier. Keep the claim concise enough for the real title area, and open the actual image: clearing the length check does not establish readable wrapping or clearance from body content.

Revise the plan and rerun build/verify after any material change. Keep original failed output and the fix locally. Do not mark an earlier preview as a review of a later PPTX.

Write `/app/work/rendered_review.json` using the exact schema in [validation and failures](references/validation-and-failures.md). Bind `presentation_sha256` to the current deck. List only previews actually opened and give concrete per-slide observations. `editable_source_opened` means the actual source deck was opened in a presentation-capable reader/editor and its notes/content inspected, not merely that a ZIP or JSON file exists. A machine edit probe alone cannot establish this review. A reviewer may be an Agent with real image access; do not label it a human review.

### 7. Test reconstruction, the actual delivery edit, and regression

Use an independent, file-restricted fresh reader if the available tools provide one. For a representative dense multi-panel slide, use two phases:

1. Supply only the **whole actual slide PNG** and the task/questions: no notes, plan, truth card, enlarged source crop or development history. Ask for group/style, axes/units, panel-to-panel direction and differences, displayed uncertainty, comparison/control scope, confidence in the original figure versus added text, and exact source-panel recovery. Save these answers before exposing notes. Do not enlarge the page or supply an assumed answer to help the reader.
2. Expose the current slide's actual notes and ask it to retrieve the exact source figure, panel, physical page and related conditions. Preserve the first answers and record separate corrections, remaining uncertainty and panel-retrieval success. Compare the response against the original paper yourself. If timing is recorded, report local delegation/tool wall time, not standardized human reading time or a reader-effect size.

For quantitative comparisons, also ask for comparator/control identity, reported value and precision, metric/unit, dataset/split, explicit conditions/configuration and physical page/table/section. Distinguish a scientifically equivalent answer from a literally preserved printed value. If something is unreported, require a not-explicitly-reported response rather than a guessed value. A reader's answer, author-written readback, panel map, and high DPI are not independent scientific verification.

Before finalization, perform a small source-supported edit to the **actual delivered file**, not only its edit-probe copy. For one non-cover claim title with one formatted paragraph/run, use:

```sh
python /skills/weekly-skill/scripts/run_case.py edit-delivery \
  --plan /app/work/plan.json --work /app/work --out /app/output \
  --slide-id s03 --old-title "Exact current claim title" \
  --new-title "Equivalent source-supported title" \
  --backup-dir /app/work/revisions/delivery-title-01
```

The command requires a coherent current plan/snapshot/map and exact delivered title, uses a new backup directory, updates native notes/plan/snapshot/map/speaker-notes consistently, reopens the PPTX, and compares other visible text, native table cells and picture payloads. It preserves the original paper/template and restores originals if synchronized replacement fails. Mixed-format titles, ambiguous matches, arbitrary body edits, and other plan evolutions require a rebuild instead. The report proves a **native-PPTX edit/reopen**, not semantic approval or a presentation-application review.

After that real edit, rerun `verify --renderer auto`, open every current preview and the current notes, and bind the final visual review to the new delivery SHA. Do not finalize using the old render or old review. A failing edit leaves originals intact; preserve its error and never turn a failed edit into `complete`.

For implementation changes, retain the original failed artifacts and changed plan/review records. Rerun a fixed real case/template and any legacy case that has neither `result_claims` nor `panel_views`, verifying byte-identical generated notes and unchanged ordinary-image defaults. Verify an intentional scientific mismatch produces its specific error rather than weakening the check. Apply the frozen implementation to a separately supplied paper and its own task constraints before making a generalization claim. These are functional development checks, not organizer scores, human review, model-memory ablation, or proof of universal performance.

### 8. Finalize the case record

```sh
python /skills/weekly-skill/scripts/run_case.py finalize \
  --plan /app/work/plan.json --work /app/work --out /app/output \
  --visual-review /app/work/rendered_review.json
```

`result.json` retains all original top-level `output_contract` fields, applies only explicitly supplied `result_fields`, and includes case ID, actual sources/artifacts/hashes, status, verification, uncertainty and change records. Final status is `complete` only after structural/scientific/edit checks, rendering, and the current-deck visual review all pass. Otherwise preserve the generated artifacts and report `partial` with the specific remaining work.

Never fabricate a native model trajectory, a base-Agent comparison, a benchmark score, a human observation, or a software capability. The platform records those independently.

## Reuse boundaries

The helper supports original-text and image data, experimental methods, explanatory/review material, templates, and actual starting decks. It cannot certify unsupported claims by adding quotations afterward. Complex mathematical typesetting, missing/inaccurate OCR, inaccessible PDF encryption, a template lacking usable layouts, or unavailable office/image tools may require an honest partial result. The [minimum public invocation](examples/minimal-invocation.md) is illustrative only, not a formal test case or a prepared answer.
