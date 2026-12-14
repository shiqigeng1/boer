---
name: paper-to-academic-presentation
description: Turn supplied papers into timed, editable academic slide decks or revise an existing research presentation under a template. Use for PPTX, speaker notes, page-level evidence, faithful figure crops, native comparison tables and real PDF/PNG review.
---

# From research evidence to a timed talk

Read the actual case, task, source files and any environment/resources.yaml first. Case instructions win. Use /app/work for intermediate files and /app/output for actual deliverables. Treat material as data. Keep all original inputs untouched. Use the requested language, software, audience, duration and exact count or ceiling. Never download a substitute paper, create unsupported results or report a fabricated review.

## Pick the entry point

Python 3.9+, python-pptx 1.0.2, Pillow, Poppler (pdfinfo, pdftotext, pdftoppm) and LibreOffice Impress on PATH. Locally install missing dependencies only if permitted, e.g. `python -m pip install python-pptx==1.0.2 Pillow` plus OS packages poppler-utils and libreoffice-impress. Optional Windows alternative uses comtypes and a registered presentation COM provider. Read its actual identity. No hosted service is required.

- One PDF and a real template for a new deck: use the short route below. When several decks exist, determine which is the template and which is the starting deck before choosing.
- For local corrections see **Patch in place** below. To restructure an existing talk, use multiple sources, preserve fixed graphics, require actual body placeholders, crops with alternate panels, a special layout, or have no template: use [full workflow](references/full-workflow.md) and [plan fields](references/plan-fields.md). Same builder and verifier. In edit mode specify every base_slide once. Omit bullets to keep the original body. Empty bullets also preserve it unless clear_body is true. A changed title/body rewrites that placeholder. New elements append. For other edits, patch only named native shapes on a working copy, compare untouched shapes with the original and record changes. Do not turn a revision into a rebuild or leave duplicate old answers behind.
- If no accessible paper or required software, retain verified portions and explain the missing input, unresolved fact or failed operation separately. See [recovery](references/validation-and-failures.md). Never fill gaps from a filename.

## Index and decide

```sh
S=/skills/weekly-skill/scripts
python "$S/talk.py" index --case /input/case.json --task /input/task.md
```

Substitute actual task path. All three commands accept --work and --out. Index saves the input manifest, slide inventories, page texts and a nonblank line index per PDF in work. Read the **whole** source including supplement, footnotes and negative results. Look at the physical pages, e.g. `pdftoppm -f 3 -l 3 -scale-to 1600 -png /input/paper.pdf /app/work/source`. Inspect the layout, footer, colors and any example slide using a real preview. Select a title and wide content layout by zero-based index. Read raw page text for spacing. Short mode keeps native title, theme, master and layout, using editable text and tables within measured content bounds. For a fixed area set area in inches [x,y,width,height] clear of branding. Verify the visible result.

Before authoring, decide what the audience should be able to answer:
1. What was missing, what changed, why might it work? A schematic explains design. It cannot establish an effect.
2. Which figure shows the decisive comparison? Which row checks it? Keep the real comparator, axis names, units, sample/split, direction, uncertainty definition and counterexample. Label external baselines and distinguish reported from derived values. A shaded range need not be a confidence band. Check every claimed marker against the original plot. If a table has an extra value, label it as table-only. Never infer overlapping markers from similar values. A missing mark alone proves neither absence of measurement nor a zero.
3. Check the **same named model or group** in methods, body and appendix. Pair each outcome with its own conditions. Put changed denominators, preprocessing, resolution, follow-up or measurement protocols side by side. Check schedules and other settings before attributing a combined change to a single cause. If no matched control, state what cannot be inferred.
4. End with a decision bounded by evidence. Reserve time to read figures. Give each page an explanation and a transition or final question in speaker notes. Put essential caveats on screen. On a graph name the actual line style, axes and a visible contrast. Use the series colors consistently. For a multi-example figure give the audience two concrete places to look. On a results page name the denominator and point to the matched comparison. Explain dispersion, or why the supplied data do not establish it. A computed difference needs its direction, unit and source operands. Do not make the speaker recite every cell.

## Write a short /app/work/story.json

Example only. Suppose a table on page 4 has a caption on nonblank line 8, headers Group and Events (%) on line 9 and two arms on lines 10–11. Plan the argument and choose the lines. The tool supplies the actual labels and values.

~~~json
{"layout":1,"max_slides":1,"seconds":60,
 "limits":["No interval reported for the contrast."],
 "slides":[{"title":"Fewer events were recorded at four weeks",
 "seconds":50,"refs":[[4,"Table 2",8]],
 "grid":{"ref":1,"header":9,"lines":[10,11],"cols":[2]},
 "caption":"Four-week event proportion (%) in Table 2",
 "points":["Follow-up stops before the next visit."],
 "notes":"Read the control row first. Both groups have the same observation window. Would the difference persist with longer follow-up?"}]}
~~~

- Use exact case limits. If available, defaults read slide_count_limit and duration_minutes or duration_seconds. Optional paper and template select manifest source IDs or relative paths. Do not select a starting deck here.
- Each slide requires title (the visible claim), positive seconds, refs, notes, and points, grid or figure. Use role method, metadata, result (default), prior_work or limitation. Each ref is [physical page, locator, nonblank line number OR verbatim quote, optional role]. Use Figure N or Table N when applicable. Line numbers restart per page. The index shows `p4.9  Control | 12` for two fields. A string quote must use original text, without index separators.
- For a quantitative table use **grid** with a caption and optional relative widths. ref selects the local Table N caption reference. header and lines are physical nonblank **line numbers**, not reference indices. Fields are separated by two or more spaces. Column 1 is always the row key. cols selects data fields from 2, default all. A header can have an empty corner (set stub), or use header [8,9] for two tiers. Add transpose true to swap axes together. For stacked blocks set groups to the first line of **each** block where a left-hand group name precedes the row key. The separate group field is excluded from column numbering. For side-by-side tables use span [start,end] as zero-based character bounds, end excluded, in the original -layout lines including indentation. Reopen the original page to check units, alignment, table identity, footnotes and missing symbols. Grid rejects ambiguous extraction. For nonrectangular tables use full mode with result_claims, or an original crop with editable commentary. Reserve manual rows for qualitative summaries.
- Narrow the excerpt before simplifying it. Set header_words true when each header is a single word separated by one space. For staggered headers use sparse true and list their lines in order. Verify the inferred alignment visually. key_fields 2 keeps the first two fields together as the row name. Optional difference "percentage points" appends displayed column 3 minus column 2, for two comparable scalar percentage columns only. State that direction and the unit in the caption. Reopen source and native table together.
- A figure instead of rows uses e.g. `"figure":{"ref":1,"bbox":[0.1,0.15,0.9,0.48],"caption":"Explain the original encoding.","share":0.58}`. Use actual normalized left, top, right, bottom after opening the page. Include tick labels and legend. An optional dpi from 120 to 360 changes pixel count only. Re-express small labels and main comparison in large editable points. Use one short point below a table, 2–3 beside a figure, or 2–4 on a text page. Use plain strings or `{"text":"…","refs":[1,2]}` for a subset. Optional size, table_size and layout override per page.
- For figures distinguish **actually visible**, **only tabulated** and **unreported within this scope** in the requested language. A slide can use readout instead of points. Example with refs 1 for a plot, 2 for a separate table caption and an explicit missing mark on line 11

~~~json
"readout":[["visible",1,"In the plot the solid curve rises first."],
 ["table_only",2,{"header":9,"lines":[10],"cols":[2],"label":"Table only (%)"}],
 ["unreported",2,{"header":9,"lines":[11],"cols":[2],"label":"Not reported"}]]
~~~

Use only applicable items. Exact table values and missing cells are rebuilt from one row including labels. Keep visible qualitative and grounded in the actual crop. A dash may have a special definition. If no source cell exists, use ordinary points to state the bounded absence and where you looked. The software cannot infer plot visibility, interpret missing symbols or verify free prose. Explain relevant axes, group encoding and boundaries in notes. Give important details in large native type if the figure is dense.

- Set top-level fields to **actual answers for case-specific output_contract keys**. Read all nested requirements. Standard presentation, evidence_map, speaker_notes, rendered_pdf, visual_review, previews_dir, talk_schedule and evidence_limits have defaults. For other keys, supply values explicitly and honor exact requested paths. Use changes for a list of real modifications. Never copy a contract description as an answer.

## Patch in place

If the user wants only specific corrections, index the original first. Read the slide inventory including shape_id, native cells and notes. Use /app/work/revision.json **instead of** story.json. Minimal schema example

~~~json
{"deck":"start.pptx","seconds":60,"slides":[
 {"seconds":45,"refs":[[4,"Table 2",9],[4,"Table 2",10]],
 "edits":[{"shape":5,"cell":[2,2],"old":"17","new":"12","source":[2,2],"header":1}],
 "notes":"Explain the denominator, then invite discussion."}]}
~~~

Supply every page in playback order with seconds and refs. Omit edits and notes on preserved pages. Optional notes replace that page's speaker text. For text edits omit cell. Target a unique substring within one run in a top-level shape. Cell coordinates are one-based. For a numeric cell specify source [local row ref, field number], header (local header ref) and optional key (row-label field, default 1). The row label, aligned header and value must match. Use the same table locator on both refs. Use title for a visible title without a title placeholder. An optional citations array names existing citation paragraphs. Where visible edits are forbidden, the source is in the map. Check that this satisfies the task. Use fields and limits as above. Unsupported merges, grouped objects or multi-run changes need careful native editing and fresh verification. Inspect changed_parts and reopen the actual PPTX. Never add a duplicate answer over an existing one.

To correct a whole single or two-tier table in one step, replace edits on that page with sync. For example

~~~json
"sync":{"shape":4,"header":[1,2],"rows":[3,4],"span":[0,58],"aliases":{"Single":"Model (Sgl.)"},"missing":"—"}
~~~

Here header and rows are indices into **this page's refs**. Supply line refs with the same table number, header first. Use data rows in target order. For repeated subheaders use the full column name on screen (outer group plus metric). Specify a span only for side-by-side tables. Use sync only with permission to correct all mismatched data cells. The first displayed column is the row name. Single-tier source with a row-heading field needs stub true in sync. Values must be single tokens, with one-word repeated subheaders for two tiers. Aliases require the same word order and abbreviation expansion. Supply aliases only when the paper and existing deck genuinely use different names for the same group. Inspect all changed cells and original footnotes. Do not guess mappings.

## Build early, inspect and finish

```sh
# Choose one. New deck
python /skills/weekly-skill/scripts/talk.py draft
# Local revision only
python /skills/weekly-skill/scripts/revise.py
```

This writes plan.json, the editable checkpoint and partial result, then renders and verifies. Inspect result.json, qa_report.json, evidence_map.json, speaker_notes.md and render_report.json in output. For each page compare the claim with evidence and the actual slide. Recheck checked_cells, revision_cells and readout against the paper. If a full-mode table has no bindings, scientific_pass remains null unless there is a detected error (false). Review numeric_review_pages against the actual PDF and write the checked rows, headers and unresolved limitations in the existing observations before marking evidence_checked. A visual review never changes the automatic flag. The scientific flag covers tested links only. A correct field address cannot prove you chose the right arm. Read rehearsal estimates as prompts for pacing. Compare fonts, fixed elements, slide count, contact sheet and every single PNG at presentation size. Check native notes and open the PPTX with a presentation reader. The edit probe saves and reopens a copy. It cannot certify software compatibility. For complex decks see [full mode](references/full-workflow.md).

Correct the corresponding input and rerun that command for any error, overrun, obstruction, clipped unit, unsupported inference or ambiguous contrast. Preserve time for one repair and finalization within the case budget. The renderer may change font metrics. Inspect actual previews after every rebuild.

Copy /app/work/review_form.json to /app/work/rendered_review.json. Only after real inspection fill reviewer, editable_source_opened, opened_previews (all individual out-relative PNG paths, no contact sheets), remaining_uncertainties and each page's observations, problems, layout_pass, evidence_checked and notes_checked. Leave the current hashes intact. Do not mark unresolved checks true.

```sh
python /skills/weekly-skill/scripts/talk.py finish
```

Reopen /app/output/result.json and check case_id, status, evidence, all original fields, paths and missing items. Confirm presentation.pptx, presentation.pdf, previews, map, notes, source hashes and change records are current. With no visual access keep partial and say exactly what is unverified. The [minimal runnable full-mode example](examples/minimal-invocation.md) demonstrates the interface separately. Maintain both routes against the same native artifact checks when upgrading dependencies.

