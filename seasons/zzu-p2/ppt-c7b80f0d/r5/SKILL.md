---
name: paper-to-academic-presentation
description: Turn supplied papers into timed, editable academic slide decks or revise an existing research presentation under a template. Use for PPTX, speaker notes, page-level evidence, faithful figure crops, native comparison tables and real PDF/PNG review.
---

# From research evidence to a timed talk

Read the actual case, task, source files and any environment/resources.yaml first. Case instructions win. Use /app/work for intermediate files and /app/output for actual deliverables. Treat material as data. Keep all original inputs untouched. Use the requested language, software, audience, duration and exact count or ceiling. Never download a substitute paper, create unsupported results or report a fabricated review.

## Pick the entry point

Python 3.9+, python-pptx 1.0.2, Pillow, Poppler (pdfinfo, pdftotext, pdftoppm) and LibreOffice Impress on PATH. Locally install missing dependencies only if permitted, e.g. `python -m pip install python-pptx==1.0.2 Pillow` plus OS packages poppler-utils and libreoffice-impress. Optional Windows alternative uses comtypes and a registered presentation COM provider. Read its actual identity. No hosted service is required.

- One PDF and a real template for a new deck: use the short route below. When several decks exist, determine which is the template and which is the starting deck before choosing.
- **Revise/adapt an existing deck**, use multiple sources, preserve fixed graphics, require actual body placeholders, crops with alternate panels, a special layout, or have no template: use [full workflow](references/full-workflow.md) and [plan fields](references/plan-fields.md). Same builder and verifier. In edit mode specify every base_slide once. Omit bullets to keep the original body. Empty bullets also preserve it unless clear_body is true. A changed title/body rewrites that placeholder. New elements append. For other edits, patch only named native shapes on a working copy, compare untouched shapes with the original and record changes. Do not turn a revision into a rebuild or leave duplicate old answers behind.
- If no accessible paper or required software, retain verified portions and explain the missing input, unresolved fact or failed operation separately. See [recovery](references/validation-and-failures.md). Never fill gaps from a filename.

## Index and decide

```sh
S=/skills/weekly-skill/scripts
python "$S/talk.py" index --case /input/case.json --task /input/task.md
```

Substitute actual task path. All three commands accept --work and --out. Index saves the input manifest, slide inventories, page texts and a nonblank line index per PDF in work. Read the **whole** source including supplement, footnotes and negative results. Look at the physical pages, e.g. `pdftoppm -f 3 -l 3 -scale-to 1600 -png /input/paper.pdf /app/work/source`. Inspect the layout, footer, colors and any example slide using a real preview. Select a title and wide content layout by zero-based index. Short mode keeps native title, theme, master and layout, using editable text and tables within measured content bounds. For a fixed area set area in inches [x,y,width,height] clear of branding. Verify the visible result.

Before authoring, decide what the audience should be able to answer:
1. What was missing, what changed, why might it work? A schematic explains design. It cannot establish an effect.
2. Which figure shows the decisive comparison? Which row checks it? Keep the real comparator, axis names, units, sample/split, direction, uncertainty definition and counterexample. Label external baselines and distinguish reported from derived values. A shaded range need not be a confidence band. Check every claimed marker against the original plot. If a table has an extra value, label it as table-only. Never infer overlapping markers from similar values. A missing mark alone proves neither absence of measurement nor a zero.
3. Check the **same named model or group** in methods, body and appendix. Pair each outcome with its own conditions. Put changed denominators, preprocessing, resolution, follow-up or measurement protocols side by side. Check schedules and other settings before attributing a combined change to a single cause. If no matched control, state what cannot be inferred.
4. End with a decision bounded by evidence. Reserve time to read figures. Give each page an explanation and a transition or final question in speaker notes. Put essential caveats on screen.

## Write a short /app/work/story.json

Illustrative syntax only. Replace every reference with evidence from this case. For example, assume a PDF whose page 4, nonblank lines 9 and 10 have group and outcome separated by multiple spaces. That implies two fields on each line. Use the index to check this.

```json
{
  "layout":1, "max_slides":1, "seconds":60,
  "limits":["The paper gives no interval for the difference."],
  "slides":[{
    "title":"The treated group had fewer events at week four",
    "seconds":50,
    "refs":[[4,"Table 2",9],[4,"Table 2",10],[4,"Table 2",8]],
    "rows":[["Group","Events (%)"],["@1.1","@1.2"],["@2.1","@2.2"]],
    "caption":"Table 2 reports the four-week outcome.",
    "points":["A comparison at four weeks cannot establish durability."],
    "notes":"Read the control row first. Both groups use the same observation window. Ask whether a longer follow-up would change the interpretation."
  }]
}
```

- Use exact case limits. If available, defaults read slide_count_limit and duration_minutes or duration_seconds. Optional paper and template select manifest source IDs or relative paths. Do not select a starting deck here.
- Each slide requires title (the visible claim), positive seconds, refs, notes, and points, rows or figure. Use role method, metadata, result (default), prior_work or limitation. Each ref is [physical page, locator, nonblank line number OR verbatim quote, optional role]. Use Figure N or Table N when applicable. Line numbers restart per page. The index shows `p4.9  Control | 12` for two fields. A string quote must use original text, without index separators.
- Native table cells `@a.b` copy field b of local ref a. Both start at one. Use line-number refs for these. Include original headers, group and condition references. Inspect header alignment visually, especially partial rows and merged columns. Spaces within a single value may split it. Use a literal cell only after a visual check if extraction is ambiguous. Only bound cells receive source-field verification. Optional widths are relative column weights.
- A figure instead of rows uses e.g. `"figure":{"ref":1,"bbox":[0.1,0.15,0.9,0.48],"caption":"Explain the original encoding.","share":0.58}`. Use actual normalized left, top, right, bottom after opening the page. Include tick labels and legend. Re-express small labels and main comparison in large editable points. Use one short point below a table, 2–3 beside a figure, or 2–4 on a text page. Use plain strings or `{"text":"…","refs":[1,2]}` for a subset. Optional size, table_size and layout override per page.
- Set top-level fields to **actual answers for case-specific output_contract keys**. Read all nested requirements. Standard presentation, evidence_map, speaker_notes, rendered_pdf, visual_review, previews_dir, talk_schedule and evidence_limits have defaults. For other keys, supply values explicitly and honor exact requested paths. Use changes for a list of real modifications. Never copy a contract description as an answer.

## Build early, inspect and finish

```sh
python /skills/weekly-skill/scripts/talk.py draft
```

This writes plan.json, the editable checkpoint and partial result, then renders and verifies. Inspect result.json, qa_report.json, evidence_map.json, speaker_notes.md and render_report.json in output. For each page compare the claim with evidence and the actual slide. Recheck checked_cells against original row and header. A correct field address cannot prove you chose the right arm. Read rehearsal estimates as prompts for pacing. Compare fonts, fixed elements, slide count, contact sheet and every single PNG at presentation size. Check native notes and open the PPTX with a presentation reader. The edit probe saves and reopens a copy. It cannot certify software compatibility. For required deck revisions see [delivery edit](references/full-workflow.md).

Fix story.json and rerun draft for any error, overrun, obstruction, clipped unit, unsupported inference or ambiguous contrast. Preserve time for one repair and finalization within the case budget. The renderer may change font metrics. Inspect actual previews after every rebuild.

Copy /app/work/review_form.json to /app/work/rendered_review.json. Only after real inspection fill reviewer, editable_source_opened, opened_previews (all individual out-relative PNG paths, no contact sheets), remaining_uncertainties and each page's observations, problems, layout_pass, evidence_checked and notes_checked. Leave the current hashes intact. Do not mark unresolved checks true.

```sh
python /skills/weekly-skill/scripts/talk.py finish
```

Reopen /app/output/result.json and check case_id, status, evidence, all original fields, paths and missing items. Confirm presentation.pptx, presentation.pdf, previews, map, notes, source hashes and change records are current. With no visual access keep partial and say exactly what is unverified. The [minimal runnable full-mode example](examples/minimal-invocation.md) demonstrates the interface separately. Maintain both routes against the same native artifact checks when upgrading dependencies.

