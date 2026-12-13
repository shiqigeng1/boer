---
name: evidencebound-pathway-diagrams
description: Create, audit, relabel, or restyle biological mechanism and pathway diagrams from actual papers, case materials, source-data tables, or editable SVG. Use for linear, branching, feedback, conditional or multi-compartment diagrams requiring source-traceable entity identity, condition/assay qualifiers, activation versus inhibition, binding/modification/transport semantics, direction, uncertainty, legends, editable SVG and real PNG/PDF exports. Supports figure-local condition-to-edge/source bindings, source review and source-preserving SVG edits. Do not use for statistical-test selection, ordinary data-chart plotting without biological relationships, or decorative artwork without an editable/evidence requirement.
---

# Evidence-bound pathway diagrams

Turn the supplied material into a source-linked editable pathway. For a change to an existing vector original, go to §5 after inventory. For new drawings use §§1–3 and check §6. The machine indexes material and tests bindings. You decide what the scientific statements mean.

## 1. Read and index the case

Read /input/task.md and /input/case.json including inline material and every output_contract field. Check actual attachments and environment/resources.yaml. Within 64 calls and 900 seconds save the scaffold first, obtain an early render, reserve time to open and repair previews, then check the contract.

```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/pathway_tool.py" init --case /input/case.json --task /input/task.md --work /app/work --out /app/output
```

Read /app/work/materials.json and indexed M*.txt lines. This file inventory makes no relevance judgments. Check unindexed files and figures yourself. Indexing covers up to 100 files, 50 MB each, UTF-8 text including tables and JSON, and PDF via pdftotext -layout when available. Render relevant PDF pages and inspect all source images, particularly legends, arrow tips, subscripts, quantitative mappings and qualifiers. Review OCR against pixels. Never infer a result from filenames or unread citations.

Edit /app/work/pathway.job.json in place. Preserve the case ID, original_output_contract, all requested result keys, types and destinations. The scaffold handles plain field maps, name lists, fields and JSON Schema properties. Review the generated checklist against the actual case, especially for unusual descriptors or constraints. Fill job.result with real deliverable paths and honest review status. Missing material, ambiguity and tool failures need separate explanations in the partial result.

**Fast source binding.** Copy used records from materials.json into job.sources with id, path, version, sha256 and required_local_file. Add paper title and known identifiers. Choose lines for each text claim and register a reusable snippet once. Syntax example with invented indices:

```json
{"snippets":{"a":["M3",1,"7-8"],"b":["M3",1,11,"exact words from the material"]},"strict_quotes":true}
```

Use `"evidence":["a"]` for a node, branch or condition and `"localization_evidence":["b"]` only if it supports placement. Singular mapping or omission evidence takes one key. Page and line numbers are 1-based as in the index. Text files have one logical page. A fourth array element selects a literal phrase within those lines. Omit it for full lines up to 4000 characters. Retain hedges, conditions and negation. The tool expands keys in the reproduction job, checks text after whitespace normalization and emits *.bindings.json. For figures or tables you can use full evidence objects with source_id, precise locator and excerpt or concrete visual observation. Unanchored quotes are checked for presence in readable local text. Independently verify each locator, entailment, manual observation and non-text item.

## 2. Extract and adjudicate evidence before drawing

Read `references/job-schema.md` while converting the actual case into the job. Use `references/source-and-visual-review.md` as the independent checklist.

For **every displayed node**, record its exact source label, `entity_type`, source/version, precise locator, and excerpt or concrete visual observation. Distinguish:

- gene versus protein, including source typography/species and historical alias;
- complex versus individual subunit, and family versus selected member;
- molecular state (modified, bound, localization/state) from an unsupported renaming of the same node;
- process/condition/cell type from molecular entities;
- container compartment from an entity. Do not turn a membrane or organelle into a network node merely to complete a layout.

Do not silently normalize to a human identifier or split a source complex into plausible members. A normalized identifier needs its own source. Use separate evidence-backed state nodes for translocation rather than one protein teleporting between compartments. Every supported compartment/node placement needs localization evidence; otherwise use a `kind: unresolved` compartment labeled as an evidence limitation. Nodes sharing that band must not imply colocalization. A node in a `kind: membrane` band also requires source-backed `spatial_role: transmembrane`; do not draw peripheral membrane association as membrane-spanning. The automatic layout permits one such node per rank/membrane; use a source-preserving custom layout for stacked membrane complexes.

For **every edge**, independently write the directed source/target, relation, evidence, `claim_status`, directness, qualifier, and unresolved aspects before assigning its visual style. Sentence order, node rank, pathway naming, or left/right position is not direction evidence. A filled arrow dashed by an annotation still implies a supported relationship. A target arrowhead never substitutes for reading the relation.

Classify the **selected source proposition**, not the molecule or paper as a whole:

| `claim_status` | Evidence assigned by the researcher | Required visible/scientific handling |
|---|---|---|
| `observed_association` | A reported co-occurrence, interaction, or association, including non-directional binding | Explicit edge prefix; do not upgrade it to directional causal activation merely because two assay observations coexist. It need not mean a statistical correlation. |
| `supported_direction` | A directional treatment/perturbation effect or directional molecular process supported in the stated assay and conditions | Retain the assay/condition and independently record directness. It is not proof of direct physical contact or a universal property under every condition. |
| `author_hypothesis` | The authors explicitly propose a mechanism or interpretation that is not itself the demonstrated observation | Declare `existence` unresolved; show a long-dash open arrow when a direction is proposed, never an established filled arrow/T-bar; prefix the edge with `[AUTHOR HYPOTHESIS]`. Preserve both the proposed direction and its non-demonstrated status. |

These categories require an explicit per-edge decision; v2 does not migrate v1 silently or infer a class from relation, direction, or a hedge. An unambiguous quoted proposal such as `It is possible that`, `we hypothesize(d) that` (also British spelling), `we propose that`, or `our hypothesis is that` must be assigned `author_hypothesis`. The lexical check is only a failure guard, not a scientific classifier: read other hedges and the source context yourself. Do not delete a qualifier merely to obtain a render. Either demonstrate the experimental proposition from appropriate evidence, split evidence-backed observations from the interpretation, or retain the proposal as a hypothesis/omission. Every rendered edge retains its source ID and a precise locator in the ledger; the class appears in both SVG text and the edge ledger.

Use these controls, and include `source_id`/precise locator on each rendered edge:

| Material status | Job representation | Visible behavior |
|---|---|---|
| A activates B | `activation`, `source_to_target` | directed arrow; not a binding line |
| A inhibits B | `inhibition`, `source_to_target` | terminal inhibition bar |
| A and B bind | `binding`, `undirected` | no activation arrow and no unresolved marker |
| A modifies B | specific modification type and `source_to_target`; site only when given | directed arrow plus relation/site label |
| A moves between states/compartments | `translocation`/`transport`, separate evidenced state nodes | directed transport, no invented origin |
| A affects B, sign not established | `regulation`, `sign` unresolved | grey dashed open arrow and qualifier, not activation/T-bar |
| endpoints or relation/direction not established | `undetermined` direction where applicable; declare `direction`/`relation`/`existence` unresolved | grey dashed, no directional arrow, qualifier and evidence |
| effect established, direct molecular basis not established | `directness: not_determined` and `directness` unresolved | dotted colored semantic edge, `[direct?]`, qualifier; not fictitious binding |
| source describes an indirect chain | `directness: indirect` | label `[indirect]`; do not imply immediate physical interaction |

Preserve conditionality, cell/organism context, assay, time, and qualifiers directly with the intended relation. For conditional/comparative figures, use `edge.scope_contexts`: each record has a unique `id`, a concise `label`, a registered `source_id`, a short `display_locator` for the actual paper figure/paragraph, and its own `evidence`. The legacy `scope_qualifiers` list is not a substitute for these structured source-linked records and is not silently expanded or interpreted. See the scoped-condition section in [references/job-schema.md](references/job-schema.md).

For an explicitly conditional figure set `figure.require_scope_contexts: true` and list every context that must remain associated with each edge. A genuine relationship reported in two conditions can use one edge with two context records rather than duplicating or deleting one observation. The figure shows concise rows of `edge ID · context ID · qualifier [source; short original locator]` inside the SVG; longer excerpts stay in the ledger. The rows reserve layout space and are included in collision checks, SVG/source verification and conditional editing. Conditions are not automatically evidence for subcellular localization or shared organelles. A state label specific to one construct/experiment must not be projected onto other assays; keep that state and its own endpoints/evidence separate when needed.

A context row does not override the parent edge's format, direction or `claim_status`. Do not merge a measured relationship and an author proposal into one observation just because they share entities or a condition. The tool validates references and bindings, not the biological completeness or truth of a condition string; read its cited paragraph/caption yourself. `Activation of kinase activity` is not activation of every entity function. `Promotes degradation` is not automatically ubiquitination. No rapid response under one condition is not universal inhibition. Record important non-edges and bounded negative results under `omissions`, with the same evidence locator discipline.

If evidence cannot support an edge, **do not draw it**. Mark missing material, unresolved source ambiguity, or unsupported requested relation. An author speculation may only be shown as such; do not manufacture an unresolved edge merely to demonstrate the feature.

## 3. Populate and render the job

Render produces a layered topology plus editable 85 mm and 178 mm relation sheets at 300 DPI (minimum 7.2 pt, numbered pages). Keep all pages when using them. They preserve IDs and endpoints, repeat shared nodes, show the actual key and condition pointers, and link to full snippets via the edge ledger. Read repeated IDs as one entity. They complement the topology, compartment bands and quantitative legend. Use `figure.column_views: false` for a restricted file list or different required format. Change the canonical job and re-render into a fresh directory to synchronize all views. Use short stable IDs. Use relation `promotion` for a reported increase without implying biochemical activation. A supported direction with unknown directness keeps its filled tip or inhibition cap on a dotted shaft. A directed author proposal uses long dashes and an open head.

With the default `figure.layout: auto`, scoped diagrams use adjacent endpoints when the graph consists of separate paths within non-membrane bands. The renderer orders each connected path in one row and draws each edge directly between its neighbors. At a shared outcome, arrows arrive from opposite sides. Read the arrow tip for direction. The first node on the page can be either endpoint. The claim and edge ID sit above each connector. Use that ID to locate its condition and source. The renderer checks each connector, including its terminal mark, against other node boxes and visible text.

For an unscoped path diagram, request the same arrangement with `figure.layout: adjacent_paths`. Manual columns, cycles, parallel relations, higher-degree branches and links across compartments use `ranked`. Auto falls back to ranked when necessary. Use ranked explicitly for a source-defined spatial sequence. The provenance file records the chosen layout and the edge IDs checked for clearance. Trace each delivered line from its source to its tip in the actual SVG and PNG.

Copy the scaffold into the actual case content. The public example shows a full job but is not a template answer to an organizer case. Required top-level content includes source versions, explicit compartments, all nodes with evidence, all edges with evidence, data mappings when present, original result paths, uncertainty and actual change records. Set explicit `rank` for layout without treating rank as evidence; retain feedback edges even when they run backward.

```bash
python "$SKILL_DIR/scripts/pathway_tool.py" render \
  --job /app/work/pathway.job.json --out /app/output
```

The renderer uses Python, NumPy and Matplotlib, selects an installed font covering all supplied glyphs, creates live SVG text with semantic IDs/layers, exports PNG/PDF, writes source/node/edge/mapping/omission TSV ledgers, a replay job pointing to the retained sources, provenance and a mechanical report. PNG defaults to 240 DPI; set `style.dpi` to the case requirement within 72–900. The diagram uses content-derived canvas dimensions; if the case imposes other exact physical dimensions, adjust/export with an available vector tool and recheck all text rather than clipping the figure.

A first render replaces the matching partial scaffold. Other existing output files cause nonzero exit unless `--overwrite` is deliberately appropriate for this case's current work product. Read the resulting `result.json`: it retains the populated original fields and adds `skill_artifacts`, `skill_render_report`, and a pending-review `skill_run_status`. For closed schemas or reserved-key conflicts the tool keeps job.result unchanged. Update status only after the actual scientific/visual checks; mechanical `passed` alone never justifies `complete`.

The script validates source references, direction/relation consistency, duplicate IDs, missing gene nomenclature notes, missing localization evidence, undefined colors, conflicting mappings, font glyphs, text clipping and visible text collisions. Fix the specific problem. For dense pathways, use meaningful panels with separate jobs and case-compliant outputs instead of deleting branches, shrinking below 7 pt, or letting labels overlap. Never bypass a failed scientific mapping just to obtain files.

## 4. Encode data only when the case supplies it

Optional `data_mappings` support node fill, linear-size multiplier and stroke width. Each target's raw source value needs a concrete evidence reference and each legend entry must match the actual aesthetic. Declare units and threshold/category meanings from the material. The renderer does not invent normalization, bins, expression units, p-values or significance.

Multiple aesthetics can describe one node, but one node cannot have two competing source mappings for the same channel. Fill mappings draw color swatches; size/stroke mappings show their actual multiplier/width. Entity colors are explicitly labeled as defaults when data override them. Without data, retain neutral entity styles and no numerical/color-intensity claim. Statistical analysis belongs to a separate workflow.

## 5. Audit or edit an existing SVG without flattening it

For source-preserving **text/style edits**, prepare an operations JSON. Example of a requested change to a leaf label in an existing source:

```json
{"case_id":"example-only","operations":[{"op":"set_text","match":{"id":"leaf"},"old_value":"Leaf","value":"Leaf blade","reason":"Requested terminology","source_ref":{"document":"user brief","locator":"label request"}}]}
```

Target the exact leaf text or tspan. Supply the original value. A stale value or nested formatting is refused. Save the original with its hash. Run:

```bash
python "$SKILL_DIR/scripts/svg_edit.py" \
  --source /input/actual-editable.svg \
  --operations /app/work/edit.operations.json \
  --out /app/output --stem edited --renderer auto --dpi 300
```

Each operation requires one ID or exact-text selector, expected cardinality, a concrete source document/locator, and a reason. A semantic group ID containing exactly one text element is accepted for `set_text`. The editor preserves element IDs, geometry and raster-node count, records old/new values and hashes, and exports real previews. `auto` uses installed CairoSVG or a detected Chromium-family browser; `--renderer none` is a partial delivery and exits nonzero. Inspect actual rendered pixels, not just XML. Update the accompanying source/edge/change ledger and the original result fields after editing; do not modify the cited source file.

Changing a label does not validate its scientific correctness. This editor does not change paths, coordinates, viewBox, transforms or arbitrary connector semantics. **Do not recolor an activation arrow and call it inhibition, and do not silently flip a connector in an unsupported SVG.** For relation/direction, node-placement, Office, draw.io or flattened-image changes, use a real object-preserving editor available in the runtime or a clearly labeled evidence-based reconstruction. Preserve all unrelated objects, record object/edge IDs and all changes, render again, and repeat every affected direction/legend check. Wrapping a raster in SVG does not make it editable.

### Edit a figure-local condition row

For a scoped row made by this renderer, use `op: set_scope_label`, with `match.scope_context: {edge_id: actual-edge-id, context_id: actual-context-id}`. Do not substitute a matching text fragment from another edge. Supply the retained generating job with `--job`; also supply the exact `old_value`, replacement `value`, and a reason. `source_ref.document` must identify the registered source by its ID, title, path, URL or DOI; `source_ref.source_id` must match the context; `source_ref.locator` must equal its `display_locator`; and `source_ref.excerpt` (or a concrete `observation`) must exactly match one of that context's evidence records. The generic text/style operations deliberately reject scoped rows so they cannot bypass this binding check.

```bash
python "$SKILL_DIR/scripts/svg_edit.py" \
  --source /app/output/pathway.svg \
  --operations /app/work/condition-edit.operations.json \
  --job /app/output/pathway.reproduce.job.json \
  --out /app/output/condition-edit --stem condition-edited --renderer auto --dpi 300
```

`examples/plant-light-pif7/scoped-edit.operations.example.json` supplies a runnable condition-label operation for that public fixture. Use the expanded *.reproduce.job.json beside the SVG. Re-render the updated *.edited.job.json to a fresh directory for synchronized print sheets. The selector resolves exactly one edge/context pair and checks the current SVG against the job. The editor writes new `.svg`, `.png`, `.pdf`, `.edit_provenance.json`, `.edit_report.json`, and `.edited.job.json`. The updated job preserves the original result fields and canonical paths, adds the preview/audit information, rebases referenced source paths, and repeats reference/hash validation. It does not overwrite the original job. If the replacement changes the wrapped line count, the edit fails rather than clipping or dropping a qualifier: update the job from the evidence and use a fresh full render instead. Even if geometry stays unchanged, inspect the resulting PNG/PDF and re-read the source for the new condition wording. A retained binding is not a proof of biological correctness, and this edit never upgrades the evidence class.

## 6. Verify independently against both materials and pixels

Run deterministic artifact verification:

```bash
python "$SKILL_DIR/scripts/pathway_tool.py" verify \
  --provenance /app/output/pathway.provenance.json \
  --out /app/work/independent.render_report.json
```

Then use image/PDF tools in the actual runtime:

1. Open the actual PNG at delivery size; separately rasterize the delivered PDF and open that preview. Check every node ID/label/entity type, every edge's source ID, endpoints, activation/T-bar/modification/binding/transport meaning, feedback direction, compartments, qualifier and legend swatch. For a multi-condition figure, first answer from the image alone: which condition produced each observation, which relationship is only proposed, and which exact paper figure/paragraph verifies each statement. Then check those answers against the original material; do not consult a ledger to repair a supposedly figure-only answer. Count cross-condition extrapolations, unsupported arrows and loss of genuine shared relationships, and record actual render/edit corrections. Compare IDs against `pathway.edges.tsv`, not memory.
2. Re-read each cited source as needed and adjudicate each ledger row against [references/source-and-visual-review.md](references/source-and-visual-review.md). Distinguish evidence obtained from abstract, full text, figure observation and external normalization. Correct contradictory materials or preserve their disagreement; never average them into a confident edge.
3. Check SVG reparse, live editable text, semantic IDs/layers, no raster substitute, output dimensions/DPI, PDF signature/page rendering, font coverage, clipping and collisions. For edited SVG compare source/output IDs and geometric preservation in its edit report.
4. Confirm every original `output_contract` field exists with its required type, real relative output paths, `case_id`, source versions/locators, running state, uncertainty and exact change records. Referenced files must exist under `/app/output`.
5. Record achieved checks and remaining limits honestly. Missing material, unresolved source ambiguity and operation/render failure are different states. Use the case's required partial vocabulary when necessary and name precisely what remains unverified.

## 7. Minimal public-literature example

From the Skill directory, run this public interface example with new temporary destinations.

```bash
d=examples/plant-light-pif7
python scripts/pathway_tool.py init --case "$d/case.json" --task "$d/task.md" --work /tmp/example-work --out /tmp/example-output
python scripts/pathway_tool.py render --job "$d/job.json" --out /tmp/example-output
python scripts/pathway_tool.py verify --provenance /tmp/example-output/plant-pif7.provenance.json --out /tmp/example-check.json
```

Example files include plant-pif7.svg, plant-pif7.85mm-1.pdf, plant-pif7.178mm-1.png and plant-pif7.bindings.json. See result.example.json for an illustrative partial response.

The example `examples/plant-light-pif7/` uses selected passages from Huang et al. (2018), DOI `10.7554/eLife.31636`, to compare an observed PIF7–14-3-3 interaction across separately scoped yeast and BiFC conditions, a supported GFP–PIF7 hypocotyl time-course direction, and the authors' explicitly possible phosphatase-protection mechanism. Its `task.md`, `case.json`, `sources.md`, `job.json`, and illustrative `result.example.json` are not answers for another case. The sources distinguish the GFP–PIF7 confocal/ImageJ assay from the different PIF7-Flash fractionation construct and do not infer one phospho-state for every interaction assay. Access is limited to retrieved PMC HTML Results/Discussion and the relevant figure captions; no unexamined PDF page, supplementary file or stronger mechanism is claimed. Run the same `render` and `verify` commands with this example's `job.json` before inspecting its actual generated PNG and separately rasterized PDF.

## 8. Dependencies, scope and maintenance

- Renderer: Python 3.10+, NumPy, Matplotlib 3.6+ with PNG support (normally Pillow). It does not need network access once sources are obtained.
- Existing-SVG re-export: CairoSVG 2.x or an existing Chromium/Chrome/Edge. Resolve available tools from actual input/resources and record real versions. Install dependencies only when the runtime permits; do not fabricate software availability.
- No private file, personal font, prepared organizer answer, benchmark score, persistent service or user credential is required. No additional SciMaster/App Skill is invoked by these resources.
- The tool is a general single-cell/compartment-aware schematic renderer, not an automated literature reader, ontology resolver, SBML/SBGN validator, statistical test, molecular simulator, complete draw.io/Office editor, or PDF-to-vector truth converter. Source reading, semantic adjudication and image review remain Agent responsibilities.
- Within the reported 900-second/64-request case budget, prioritize early partial output, exact evidence registry and valid editable artifacts before aesthetic refinement. Keep Skill resources under the task's file/size limits and avoid unnecessary helper files.
- Script/schema version is `evidencebound-pathway-job/v2` / pathway tool `2.3.0-column-evidence`; the SVG-edit helper is `1.2.0-pathway-scoped-contexts`. V2 explicitly requires source-adjudicated claim classes and rejects an unmigrated v1 job rather than guessing classifications. Jobs without `scope_contexts` retain the prior labels, semantic styles and unscoped editor path. Earlier tools that accept extra JSON fields may nevertheless ignore structured scopes: their mechanical pass is not a substitute for figure-local condition/source review. Rerun the public example, meaningful negative cases and source-preserving ordinary/scoped SVG edits before release. Record failures rather than claiming success from a printed PDF or a self-reported status.
