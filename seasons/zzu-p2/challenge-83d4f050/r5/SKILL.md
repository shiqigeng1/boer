---
name: evidencebound-pathway-diagrams
description: "Create or locally edit evidence-bound mechanism and pathway illustrations. Read supplied papers, figure panels and source tables, distinguish entity identity, location, direction, inhibition, association and uncertainty, retain editable SVG objects, export PNG and PDF, and check source and change records. Use for safe static scientific illustrations, including multi-compartment figures and narrowly scoped revisions."
---

# Evidence-bound pathway diagrams

Deliver the requested figure and actual files. Read the current task before choosing a route. This skill covers non-sensitive static illustration and source review only. Exclude experimental procedures and high-risk biological workflows.

## Start with the source

In Harbor, read /input/case.json, task.md and the actual attachments. Respect case_id, original output_contract fields, types, requested filenames, physical size and language. Inspect environment/resources.yaml when present. Work under /app/work. Put final deliverables and result.json under /app/output. Substitute the actual installation and input paths elsewhere.

    S=/skills/weekly-skill
    W=/app/work
    O=/app/output
    python "$S/scripts/pathway_tool.py" init --case /input/case.json --task /input/task.md --work "$W" --out "$O"

Init needs only Python 3.10+. It writes a partial result and a work-only pathway.job.json. Check generated fields against the actual contract, including lists or nested structures. Read materials.json and the selected M*.txt files. Each index row starts with a material, page and original line number. Inspect original PDF pages and captions visually too. If pdftotext is missing or a source is scanned, use available page renderers or OCR and record observations with panel locators. Identify unavailable files, versions or evidence explicitly. Never fill gaps from a topic label. Stop indexing at 100 files or 50 MB per file and inspect the remainder separately.

**If supplied editable artwork must be preserved, go directly to Local revision.** For a new drawing follow the next section. Custom layouts are appropriate when the request specifies precise geometry, non-SVG originals, additional formats or visual encodings outside this engine. Preserve the same evidence and export checks.

## New drawing

Read [job schema](references/job-schema.md) for detail. Populate the scaffold with a short local Python script to reuse evidence. The following is an illustrative interface fragment. Use the source's actual words, locations and file paths.

    job["sources"] = [dict(id="S",path="/input/notes.txt",version="supplied version",required_local_file=True)]
    job["snippets"] = {"q":["S",1,"3-4","exact phrase from lines 3 and 4"]}
    # "evidence":["q"] expands to source_id, locator and excerpt.
    # For visual evidence use [{"source_id":"S","locator":"Fig 1 panel b","observation":"concrete visible fact"}].

Each snippet must occur at that location after whitespace normalization. Use separate ranges for disjoint observations. Text presence cannot certify the inference. For tables retain the exact target, row, column, value, unit, scale and source version. When a datum and the plot disagree, record the conflict and draw only the supported portion.

- Every ID begins with an ASCII letter. Keep it short, using letters, digits, underscores or hyphens. Define ordered compartments with id, label, order, kind and evidence. For unsupported placement use kind unresolved and generated_from_missing_evidence true. Never infer colocalization from that band. A membrane-spanning glyph requires supported spatial_role transmembrane.
- Each node needs id, label, entity_type, compartment, integer rank, evidence and separate localization_evidence unless unresolved. Types are gene, protein, complex, family, process, cell_type, small_molecule and other. Preserve species, isoforms and source spelling. Genes need nomenclature_note. Keep a complex distinct from its members. Encode a movement between evidenced states with two state nodes. Use the supplied normalized ID only with identifier_evidence.
- Each edge needs id, source and target node IDs, relation, direction, claim_status, directness, unresolved_aspects and evidence. Use label for the exact action or qualifier. Include site only when supported. Read the source before assigning direction. The order of words and node ranks supplies no evidence.
- Use supported_direction with source_to_target for an evidenced directional effect. Choose activation, promotion, inhibition (terminal bar), expression, production, recruitment, degradation, phosphorylation, ubiquitination, acetylation, methylation, modification, transport, translocation or other. Use regulation with sign unresolved for a directed effect of unknown sign. Use binding, undirected and observed_association for binding alone. Co-occurrence alone uses other, undetermined, observed_association and direction unresolved, with a neutral explicit label. Do not upgrade association into activation.
- Use author_hypothesis for a proposal. Mark existence and directness unresolved, keep the conditional wording, and retain a proposed direction only where supported. The visual mark is open or non-directional. Distinguish direct, indirect and not_determined. The last requires directness in unresolved_aspects. Every nonempty unresolved_aspects requires uncertainty explaining the specific limitation. For any conditional claim put the condition in a visible label or scope_contexts with its own evidence. Never merge observations from different panels or conditions into a stronger edge.
- Put excluded alternatives in omissions with candidate, reason and one evidence object. Record limitations in uncertainty and versioned edits in change_records. Use data_mappings for documented node fill, size or stroke_width only. Aesthetics without data must be described as categorical or decorative. Show real units and scales in the legend.

For a case-specific legend use figure.legend_note (a short sentence describing the actual symbols). Set figure.notes_in_ledger_only true only when the task reserves omissions and limitations for the accompanying record. Keep all limitations in the job and result, and scientific uncertainty visible on the affected mark. Empty uncertainty and omissions arrays are valid.

Set figure.title, style.dpi (default 240) and optionally style.font_families. Start with short node IDs, concise labels and 10 pt type. Use ranks for left-to-right preferences. Ranked routing sizes bands by footprint and retries split columns. In a multi-input fan the hub may be centered opposite the inputs. Short edge IDs link crowded arrows to the full on-page key. For a narrow print request set figure.column_views true to add 85 and 178 mm relation sheets. They supplement the topology and omit standalone nodes and data scales. Inspect every sheet at final width.

Fill job.result with all original fields, actual relative output paths and an honest review state. With output_stem pathway, files are pathway.svg, pathway.png, pathway.pdf, pathway.nodes.tsv, pathway.edges.tsv, pathway.sources.tsv, pathway.data_mappings.tsv, pathway.omissions.tsv, pathway.bindings.json, pathway.reproduce.job.json, pathway.provenance.json and pathway.render_report.json. The reproduction job references the original materials. Preserve them in place or rebase those paths when moving it.

    python "$S/scripts/pathway_tool.py" render --job "$W/pathway.job.json" --out "$O"
    python "$S/scripts/pathway_tool.py" verify --provenance "$O/pathway.provenance.json" --out "$W/recheck.json"

Use an empty folder or the matching initializer's directory. Failed renders retain prior files. A fresh failure leaves diagnostic partial status and a recovery job when readable. Correct the cited error, missing dependency or glyph, split independent branches into panels with linked IDs, or relocate display text to a keyed ledger. Do not remove a relation, citation or geometry check to force a pass. Retry in a fresh directory. Use --overwrite only for a verified same-case replacement. Keep requested absolute paths under /app/output, prefer relative filenames. Document any renaming and update all references.

## Local revision

Read the SVG tree including namespaces, styles, transforms, viewBox and existing IDs. Keep original bytes. Make an edit spec in work. Example for a synthetic label:

    {"case_id":"demo","source_version":"supplied v1","operations":[
      {"op":"set_text","match":{"id":"caption"},"old_value":"Track I","value":"Track 1","expected_count":1,
       "source_ref":{"document":"task.md","locator":"revision line 1"},"reason":"Apply requested numbering."}]}

    python "$S/scripts/svg_edit.py" --source /input/original.svg --operations "$W/edits.json" --out "$O" --stem revised --dpi 300

For set_style supply properties such as {"fill":"#006E73"} on the exact leaf ID. Check inherited styles, explicit child paints and computed contrast. Avoid mixed groups. Match one leaf by text_exact only if unique. Use set_scope_label with --job and the retained reproduction job for existing scope rows, following the schema's scoped-edit example. Render the emitted edited job separately for updated canonical ledgers. For semantic changes in a generated figure, edit its job, re-export and verify all changed facts. For arbitrary SVGs, preserve the original structure and create a semantic change table keyed by original IDs. Never redraw a whole supplied artwork just to relabel an object. For unsupported input types edit natively where possible. Label any reconstruction and list the editable and protected portions.

Use static self-contained SVGs only. Reject scripts, external dependencies, ambiguous selection and unapproved changes. The editor handles simple leaf text and style edits, preserves geometry, and writes revised.svg, revised.edit_provenance.json and revised.edit_report.json. Include revised.pdf and revised.png only when actually present and verified. Use a fresh name. The editor does not fill the case contract. **Write result.json yourself** for this route, including every required field, references, actual changes and status. Compare the before/after XML, text content, unchanged positions and rendered pixels outside the requested area. Correct clipping or font changes before reporting success.

## Inspect and finish

Open the actual layered SVG and PNG, independently rasterize the PDF, and check the source again in both directions. Trace every arrow to its endpoint, read the condition, distinguish an open hypothesis tip from a filled arrow or inhibition bar, check position within bands, legend and swatch mapping, font coverage, dimensions, color and DPI. See [visual checklist](references/source-and-visual-review.md). Try changing one label in a separate work copy and export it. Compare all unrelated objects and identifiers. Re-read result.json, update status and limitations after review, then rerun verify for generated diagrams and run this final path check for either route.

    python "$S/scripts/delivery.py" "$O/result.json"

This checker opens local filenames including nested exports. Use plain paths in artifact fields, keep source filenames under source, document or input_file. Check prose references and case-specific formats independently. Editability, geometry and export checks cannot decide the scientific claims. Report missing material, unresolved interpretation and software failures separately. Retain useful partial work and name the missing deliverables without claiming they exist.

## Example and requirements

Run the included [public illustration example](examples/plant-light-pif7/task.md) offline from a fresh folder. This is a teaching example with pending review status. Example outputs include plant-pif7.svg, plant-pif7.pdf, plant-pif7.png and condition-bound source tables.

    python "$S/scripts/pathway_tool.py" render --job "$S/examples/plant-light-pif7/job.json" --out demo
    python "$S/scripts/pathway_tool.py" verify --provenance demo/plant-pif7.provenance.json --out demo-check.json

Version 2.5.0, Python 3.10+, Matplotlib 3.6+, NumPy and Pillow. Use available packages or, where permitted, python -m pip install "matplotlib>=3.6" numpy pillow. SVG editing tries CairoSVG with system Cairo, then local Chrome/Chromium or Edge, then PyMuPDF for simple graphics. Use --renderer browser for complex supported styles or --renderer none for editable-only partial work. Missing optional renderers must be disclosed. PDF signature checks are supplemented by raster reads when PyMuPDF is present. Keep fonts with the target installation. Maintain the job schema, relation labels, drawing and legend together when adding a new supported type.

