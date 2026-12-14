---
name: sourcebound-relationship-schematics
description: Create and locally edit scientific diagrams, research workflows, mechanism maps and grouped relationship schematics from primary text, figures, tables or an existing SVG. Use for editable live-text SVG, source-preserving corrections, arrow and T-bar audits, evidence, PNG and vector PDF. Includes source-keyed table links, cross-version edit replay and synchronized exports. 科研示意图、关系图、分组流程与局部修改。
---

# Scientific schematics from evidence · 2.1.1

Deliver the actual figure first, then complete the case record. Prefer **edit** on supplied editable artwork. For a new figure choose **render** with a short ledger for linear/grouped layouts or full geometry for a prescribed arrangement. You extract and check the science. The script handles placement, links, provenance and export.

## Start in the actual case

Read /input/case.json, task.md, any resource inventory and each cited attachment. List the requested outputs, names, page size, DPI, language, source versions and authorized changes. Inspect the actual pages and panels as well as captions. Never infer an entity or sign from a domain tag. Keep originals untouched. Set up once:

```sh
mkdir -p /app/work /app/output
S=/skills/weekly-skill
T="$S/scripts/schematic_tool.py"
W=/app/work
O=/app/output
```

Adjust paths only if installed elsewhere. Write an early honest partial $O/result.json with the original case_id and all actual output_contract fields (including nested objects, arrays, required types and names). Preserve it through retries. Resolve blockers per item. Distinguish absent material, conflicting evidence and technical failure. Never use the example schema in place of the contract.

## Read the science before placing shapes

- Give each entity a distinct short ASCII ID. Retain exact visible spelling, case, isoform, species, panel, subscripts, values and units. Keep similar names separate unless explicitly equated. Record exclusions and uncertainties outside the drawing. A negative observation does not establish inhibition.
- Extract one row **per direct statement**. Expand “each to both” into all supported pairs. Resolve passive voice. For a bypass, keep the original endpoints even when a nearer intermediate sits on the route. Do not add a shortcut for a multistep chain. Separate direct, proposed, associative and negative evidence.
- Trace actor → recipient in the primary figure. Activation ends with an arrow, inhibition ends with a T at the affected object. Binding/association has no arrow. Temporal sequence, signal, movement, feedback and flow have their own types. Never promote correlation to activation. A group is a boundary, not an edge. Match each source panel's grouping, direction, quantities, proportions and legend. Keep conceptual layouts explicitly unscaled when appropriate.
- If a table controls labels, categories, units or colors, read the actual table programmatically, map by exact keys, check missing/duplicate rows and generate all affected labels, colors and legend from that same mapping. Retain this transformation and source row keys. Re-run after data edits. For quantitative plots use a data plotting tool with native scales and an editable source. This router does not calculate statistics.

For each primary relationship write down the actor, recipient, exact qualifier, marker end and source locator. For figure-to-figure edits compare the old and new panels and legends. Inventory the unchanged objects too. The two-pass example in references/relationship-grammar.md shows how to join visual observations back to these records.

## New diagram from prose

Number lines of a UTF-8 source with `nl -ba file.txt`. Write a short $W/job.json. **Synthetic interface example**, for an input file notes.txt with these two lines:

```text
Rack A contains ports X and X2. Rack B contains Y.
X sends a continuous signal to Y. X2 sends an intermittent signal to Y.
```

```json
{"case_id":"demo","source":"notes.txt","version":"draft 1",
 "columns":[["Rack A",1,[["x","X",1],["x2","X2",1]]],["Rack B",1,[["y","Y",1]]]],
 "links":[["x","signal","y",2,"","feedA"],["x2","~signal","y",2,"","feedB"]],
 "line_key":{"solid":"continuous","dashed":"intermittent"}}
```

Column = [group title, evidence line, nodes], node = [id, display label, evidence line]. Use ["",0,nodes] for an ungrouped column. Columns run left to right, nodes top to bottom. A line number or "2,4" copies the actual lines and locator into provenance. Use an absolute source path or a path relative to the job. If using a transcript, keep it and separately cite the original page/panel or input field and hash. The compiler never judges what a quotation means.

Link = [actor ID, kind, recipient ID, evidence line, optional visible caption, optional stable relation ID]. Kinds include flow, sequence, signal, feedback, activation, inhibition, binding, association, translocation, conversion, production, degradation. Add a precise caption for regulation, modification or catalysis. Prefix ~ for dashed. Bindings and associations are undirected. Use line_key to give supported style meanings, never invent a meaning for a dash. Explicitly label relationships that might be confused by color alone. Use optional "canvas":{"width":1200,"height":740,"font_family":"sans-serif"} in CSS px, and "title" if wanted. Omit dimensions for automatic sizing only if free.

**Full job for PDF, several sources, nested groups or precise placement.** Read references/relationship-grammar.md and examples/synthetic_pathway/job.json. Supply sources with real paths and versions, nodes, groups and edges with source_ref {source_id,locator,evidence}. Cite physical PDF page, figure/panel and region, distinguishing visual observations from text. Support reverse JSON order with target_to_source, reciprocal only with explicit evidence. Use via for a chosen route. Check figure vs caption separately. If the constraints require a different grammar or custom structure, directly author layered SVG with an auditable ledger and real export tools.

```sh
python "$T" render --job "$W/job.json" --out "$O" --dpi 300
```

Example output names are figure.svg, figure.png, figure.pdf, figure.proof.png (PDF raster if pdftoppm available), figure.provenance.json, figure.reproduce.job.json and figure.render_report.json. Adjust --stem and --dpi to the request. print width in mm = canvas.width × 25.4 / 96. PNG pixels = round(canvas.width × dpi / 96). For exact nonintegral physical sizes verify the actual PDF page box and adapt the final export if required.

The renderer tries clear lanes around unrelated nodes and group titles, separates crowded endpoints, leaves a light clearance at crossings and keys the legend on kind, direction, style and color. Read layout_issues. If a path remains crowded, inspect the proof, move the fewest relevant positions or specify via in the full job, and render again. Use a new work directory or --overwrite for your own draft only. For compact jobs column/row order specifies the initial layout. For updates lock it with --previous. For precise fixed paths use "routing":"fixed". Retain a usable first draft before polishing.

## Revised sources, parallel links or repeated changes

Keep node IDs, source_id (logical document across versions) and edge IDs from the input. For groups use [title, reference, nodes, stable_group_id]. Supply the caption as "" when only the sixth link field is needed. Never number by file order. Without explicit keys the compact form derives group identity from member IDs and a unique edge from its endpoints, relation and source. For same-kind parallel links supply distinct immutable keys **from the first version**, plus short identifying captions or distinct evidence. Preserve visible identifiers and map any unsafe ID to an ASCII alias in evidence.

For a single CSV/TSV with stable row keys add "key_column":"id" to the compact job and replace line numbers with exact row keys. For multiple files, precise geometry or source-column checks read the keyed example in references/relationship-grammar.md. Read rows by header and preserve units. Confirm every edge against the actual source separately. For paragraphs refresh citation lines after reordering. Only carry a decision forward if the cited identity is still the same.

For drawings generated by this tool, render the earlier job once. Build the current job from the revised material without applying the editorial correction yet. Use the same case_id, canvas, group membership and stable IDs. The following synthetic example assumes a later note explicitly changes feedA to intermittent.

```json
{"case_id":"demo","operations":[
 {"op":"set_style","id":"feedA","old":"solid","value":"dashed",
  "source_ref":{"document":"revision note","locator":"item 3"},
  "reason":"The note assigns the intermittent encoding to feedA."}]}
```

```sh
python "$T" render --job "$W/updated.json" --previous "$W/v1/figure.reproduce.job.json" --changes "$W/change.json" --out "$O" --dpi 300
```

Omit --changes for an uncorrected comparison. --previous holds existing routes and locations while adding links. The changes file supports one set_style per edge or set_label per node/group. The old value must match both versions. Use the unedited original as the anchor for subsequent replay. Reproduction jobs keep all paths fixed, including direct ones. Always reopen the written job and compare each retained path d against the original SVG. The tool compares protected SVG elements against the current uncorrected drawing, updates the legend and stores revisions in provenance. Compare against the earlier version too, including inserts, removals and retained labels, routes and style. Inspect any new crossings. Recheck source mappings, especially for unkeyed prose where the tool cannot resolve renamed concepts. For new membership, different geometry or an already applied correction, review separately and preserve the original. Resolve conflicting keys from primary evidence, never pick the first parallel candidate.

## Existing SVG, one local correction

Inspect the source SVG and render it. Locate the target by stable ID, parent, current text, neighboring shapes and transforms. Make a list of protected objects including aliases, nearby labels and routes. Write $W/change.json. This example shows a single operation:

```json
{"case_id":"demo","source_version":"proof 1","operations":[
 {"op":"set_text","match":{"id":"node-x2-label"},"old":"X2","value":"X2a",
  "source_ref":{"document":"editor note","locator":"revision 2, item 1"},
  "reason":"Use the corrected identifier for the second port."}]}
```

```sh
python "$T" edit --source /input/original.svg --operations "$W/change.json" --out "$O" --stem edited --dpi 300
```

Use the actual source path. Include old exactly. When editing a generated edge caption include "binding" on the operation, copied from the originally authorized edge group's data-binding attribute or provenance.bindings[id].svg_binding. Compare the actual source and current target before editing. For files predating these bindings manually verify the correspondence and patch locally. If a generated drawing belongs to an earlier case, also give original_case_id. For unique native text without ID use {"text_exact":"X2"} in match. Use one selector per operation. Optional top-level roi = [left,top,right,bottom] in page fractions 0..1 bounds the allowed changed pixels with Pillow. Include both old and new extents. Generated nodes reflow inside their box, mapped group/edge labels update embedded metadata. The edit route never plans other connectors. Native static UTF-8 SVG edits patch only a unique leaf text or identified tspan, preserving surrounding bytes, typography, transforms and viewBox. Check native text fit manually, especially inherited fonts. The tool rejects ambiguous, repeated, indirectly reused or mixed-style targets it cannot safely isolate.

For a requested change outside this operation (e.g. an edge endpoint, missing ID in mixed text, shared use instance, color, label overflow or structural correction), work on a copy of the actual source. Isolate just the affected instance or native primitives, update their dependent metadata and corresponding evidence. Compare a before/after object inventory with an explicit allowlist. Keep unaffected paths identical. Re-export both with the same renderer and inspect changed pixels. If flattened, label reconstruction honestly. Preserve editable Office objects when supplied. Never substitute a new layout for a local correction.

Outputs are edited.svg, edited.png, edited.pdf, optional edited.proof.png, edited.edit_provenance.json and edited.edit_report.json. Keep the actual operation and evidence in the final change record. Check the PDF text, PNG and protected areas individually.

## Close the case

1. For a generated figure recheck the exact saved files:
```sh
python "$T" verify --job "$O/figure.reproduce.job.json" --svg "$O/figure.svg" --png "$O/figure.png" --pdf "$O/figure.pdf" --report "$W/recheck.json" --dpi 300
```
2. Open the actual PNG and the PDF proof at delivery size. Look for missing glyphs, clipping, crossings, leader lines, label attachment, scale, units and legend coverage. Read off every direct connection and innermost group from the image **before** comparing with the original. For each hub count incoming/outgoing edges, check every affected end and compare with the source. When independent review is available, give the reader only the export. Have them name each endpoint, relation, group and changed text before showing the ledger. Record observed mismatches, corrections and remaining uncertainty. If no independent reader or image viewer exists, say so. Hashes and mechanical checks alone cannot establish scientific correctness.
3. Check actual dimensions, DPI, fonts, color mode and requested format using available tools such as pdfinfo, pdffonts, pdftotext and Pillow. Cite renderer/version and unresolved constraints. Do not claim CMYK, font embedding or journal compliance without evidence. Mechanical partial status has a reason in the report. Address it, or preserve partial output and disclose it.
4. Finish /app/output/result.json in the supplied contract, retaining original case_id. Re-open JSON, compare every field/type to the original, resolve all file paths under /app/output, confirm editable source, exports, source/version locators, mappings, change history, actual checks, human decisions and uncertainties. No placeholders, examples, invented approvals, scores or internal planning files in final results.

## Dependencies and offline smoke test

Python 3.10+ with bundled scripts/layout.py and scripts/revisions.py, no service. Prefer Chromium on PATH. Alternative CairoSVG 2.x with system Cairo (check marker and text fidelity). Use --renderer browser or cairosvg to choose. For suitable environments install Chromium, poppler-utils and fonts-noto-cjk via the OS package manager, Pillow and cairosvg via pip. Inspect installed fonts with fc-match and verify rendered characters. Use available offline tools when network access is restricted. If export fails, keep SVG and evidence, use an available renderer, report exactly what was checked. A single raster is capped at 80 MP here. Large, very dense or specialized graphics may need native manual layout and an external renderer.

From the Skill directory, test the bundled synthetic example. The illustrated JSON under examples is only a format illustration. It is never a case answer.

```sh
python scripts/schematic_tool.py render --job examples/synthetic_pathway/job.json --out /tmp/schem-a --dpi 144
python scripts/schematic_tool.py edit --source /tmp/schem-a/figure.svg --operations examples/synthetic_pathway/edit.operations.json --out /tmp/schem-b --dpi 144
```
