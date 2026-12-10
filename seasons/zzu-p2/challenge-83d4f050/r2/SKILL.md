---
name: evidencebound-pathway-diagrams
description: Create, audit, relabel, or restyle biological mechanism and pathway diagrams from actual papers, case materials, source-data tables, or editable SVG. Use for linear, branching, feedback, or multi-compartment diagrams requiring source-traceable entity identity, activation versus inhibition, binding/modification/transport semantics, direction, uncertainty, legends, editable SVG and real PNG/PDF exports. Handles figure03-style source review and source-preserving SVG edits. Do not use for statistical-test selection, ordinary data-chart plotting without biological relationships, or decorative artwork without an editable/evidence requirement.
---

# Evidence-bound pathway diagrams

Produce a **reviewable scientific claim and its editable source**, not an attractive arrangement of nouns. The required chain is:

actual material → entity/compartment/edge evidence → editable SVG → real PNG/PDF → independent source and visual checks → original result contract.

Mechanical checks do not certify biological correctness. Never promote an uncertain direction, sign, interaction, direct molecular basis, localization, value, or author hypothesis into a definite mechanism.

## 1. Establish the actual case contract first

For the Harbor runtime:

1. Read actual `/input/case.json`, `/input/task.md`, every named attachment, and `environment/resources.yaml` when present. Do not assume a mechanism from a filename or topic label.
2. Inventory each material's path, type, version, hash when available, and evidence access (full text, abstract only, figure, table, supplied excerpt). Use actual PDF extraction and relevant page rendering. Match external DOI/PMID records to the same work when looked up; do not convert an unread abstract into a full-text claim or invent a resource ID, page, DOI, measurement, or installed tool.
3. Copy every original `output_contract` key into the result checklist, including nested keys and required value types. `case_id` is required. Do not replace the original schema with `pathway_tool.py`'s internal job schema.
4. Create `/app/work` and `/app/output`. Keep intermediates in work and actual deliverables in output.
5. Resolve resources from the loaded Skill directory, normally `/skills/weekly-skill`, using `SKILL_DIR`. Do not depend on the caller's working directory or author-local files.

Run the entry point immediately to retain an honest partial result before detailed extraction:

```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/pathway_tool.py" init \
  --case /input/case.json --task /input/task.md \
  --work /app/work --out /app/output
```

Inspect `/app/work/pathway.job.json` and `/app/output/result.json`. Confirm the generated `required_result_fields` against the original contract; manually correct it if the original contract is not an object-shaped map. The initializer supports common object and JSON-Schema-like maps, not every possible array-based contract. Placeholders or nulls fail final rendering. If a required attachment is absent, name it precisely in status/uncertainty and retain the partial result rather than fabricating a diagram.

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

Preserve conditionality, cell/organism context, assay, time, and qualifiers in the edge label, scope field, result or figure note as appropriate. `Activation of kinase activity` is not activation of every entity function. `Promotes degradation` is not automatically ubiquitination. No rapid response under one condition is not universal inhibition. Record important non-edges and bounded negative results under `omissions`, with the same evidence locator discipline.

If evidence cannot support an edge, **do not draw it**. Mark missing material, unresolved source ambiguity, or unsupported requested relation. An author speculation may only be shown as such; do not manufacture an unresolved edge merely to demonstrate the feature.

## 3. Populate and render the job

Copy the scaffold into the actual case content. The public example shows a full job but is not a template answer to an organizer case. Required top-level content includes source versions, explicit compartments, all nodes with evidence, all edges with evidence, data mappings when present, original result paths, uncertainty and actual change records. Set explicit `rank` for layout without treating rank as evidence; retain feedback edges even when they run backward.

```bash
python "$SKILL_DIR/scripts/pathway_tool.py" render \
  --job /app/work/pathway.job.json --out /app/output
```

The renderer uses Python, NumPy and Matplotlib, selects an installed font covering all supplied glyphs, creates live SVG text with semantic IDs/layers, exports PNG/PDF, writes source/node/edge/mapping/omission TSV ledgers, a self-contained job, provenance and a mechanical report. PNG defaults to 240 DPI; set `style.dpi` to the case requirement within 72–900. The diagram uses content-derived canvas dimensions; if the case imposes other exact physical dimensions, adjust/export with an available vector tool and recheck all text rather than clipping the figure.

Existing output files cause nonzero exit unless `--overwrite` is deliberately appropriate for this case's current work product. Read the resulting `result.json`: it retains the populated original fields and adds `skill_artifacts`, `skill_render_report`, and a pending-review `skill_run_status`. Update status only after the actual scientific/visual checks; mechanical `passed` alone never justifies `complete`.

The script validates source references, direction/relation consistency, duplicate IDs, missing gene nomenclature notes, missing localization evidence, undefined colors, conflicting mappings, font glyphs, text clipping and visible text collisions. Fix the specific problem. For dense pathways, use meaningful panels with separate jobs and case-compliant outputs instead of deleting branches, shrinking below 7 pt, or letting labels overlap. Never bypass a failed scientific mapping just to obtain files.

## 4. Encode data only when the case supplies it

Optional `data_mappings` support node fill, linear-size multiplier and stroke width. Each target's raw source value needs a concrete evidence reference and each legend entry must match the actual aesthetic. Declare units and threshold/category meanings from the material. The renderer does not invent normalization, bins, expression units, p-values or significance.

Multiple aesthetics can describe one node, but one node cannot have two competing source mappings for the same channel. Fill mappings draw color swatches; size/stroke mappings show their actual multiplier/width. Entity colors are explicitly labeled as defaults when data override them. Without data, retain neutral entity styles and no numerical/color-intensity claim. Statistical analysis belongs to a separate workflow.

## 5. Audit or edit an existing SVG without flattening it

For source-preserving **text/style edits**, create an operations JSON like `examples/literature-p53-mdm2/edit.operations.json`, then run:

```bash
python "$SKILL_DIR/scripts/svg_edit.py" \
  --source /input/actual-editable.svg \
  --operations /app/work/edit.operations.json \
  --out /app/output --stem edited --renderer auto --dpi 300
```

Each operation requires one ID or exact-text selector, expected cardinality, a concrete source document/locator, and a reason. A semantic group ID containing exactly one text element is accepted for `set_text`. The editor preserves element IDs, geometry and raster-node count, records old/new values and hashes, and exports real previews. `auto` uses installed CairoSVG or a detected Chromium-family browser; `--renderer none` is a partial delivery and exits nonzero. Inspect actual rendered pixels, not just XML. Update the accompanying source/edge/change ledger and the original result fields after editing; do not modify the cited source file.

Changing a label does not validate its scientific correctness. This editor does not change paths, coordinates, viewBox, transforms or arbitrary connector semantics. **Do not recolor an activation arrow and call it inhibition, and do not silently flip a connector in an unsupported SVG.** For relation/direction, node-placement, Office, draw.io or flattened-image changes, use a real object-preserving editor available in the runtime or a clearly labeled evidence-based reconstruction. Preserve all unrelated objects, record object/edge IDs and all changes, render again, and repeat every affected direction/legend check. Wrapping a raster in SVG does not make it editable.

## 6. Verify independently against both materials and pixels

Run deterministic artifact verification:

```bash
python "$SKILL_DIR/scripts/pathway_tool.py" verify \
  --provenance /app/output/pathway.provenance.json \
  --out /app/work/independent.render_report.json
```

Then use image/PDF tools in the actual runtime:

1. Open the actual PNG at delivery size; separately rasterize the delivered PDF and open that preview. Check every node ID/label/entity type, every edge's source ID, endpoints, activation/T-bar/modification/binding/transport meaning, feedback direction, compartments, qualifier and legend swatch. Compare IDs against `pathway.edges.tsv`, not memory.
2. Re-read each cited source as needed and adjudicate each ledger row against [references/source-and-visual-review.md](references/source-and-visual-review.md). Distinguish evidence obtained from abstract, full text, figure observation and external normalization. Correct contradictory materials or preserve their disagreement; never average them into a confident edge.
3. Check SVG reparse, live editable text, semantic IDs/layers, no raster substitute, output dimensions/DPI, PDF signature/page rendering, font coverage, clipping and collisions. For edited SVG compare source/output IDs and geometric preservation in its edit report.
4. Confirm every original `output_contract` field exists with its required type, real relative output paths, `case_id`, source versions/locators, running state, uncertainty and exact change records. Referenced files must exist under `/app/output`.
5. Record achieved checks and remaining limits honestly. Missing material, unresolved source ambiguity and operation/render failure are different states. Use the case's required partial vocabulary when necessary and name precisely what remains unverified.

## 7. Minimal public-literature example

`examples/literature-p53-mdm2/` contains `case.json`, `task.md`, `sources.md`, `job.json`, `edit.operations.json`, and `result.example.json`. This is a small public-literature **interface example, not an organizer case, not experimental data generated by this Skill, and not a comprehensive p53 pathway**. Its source excerpts give three primary-paper DOI records and their retrieval/version context; direct-versus-suggested relations and the scope of negative results are deliberately retained. `result.example.json` describes the locally checked illustration only; it is never a valid answer for an unseen case.

From the Skill directory:

```bash
python scripts/pathway_tool.py init \
  --case examples/literature-p53-mdm2/case.json \
  --task examples/literature-p53-mdm2/task.md \
  --work /tmp/example-work --out /tmp/example-output
python scripts/pathway_tool.py render \
  --job examples/literature-p53-mdm2/job.json --out /tmp/example-output
python scripts/pathway_tool.py verify \
  --provenance /tmp/example-output/pathway.provenance.json \
  --out /tmp/example-independent-report.json
```

`init` refuses to overwrite the rendered result; for a clean example remove only newly created temporary example directories or choose new ones. For a deliberate rerun of the same current illustration, use `--overwrite`. Edit `pathway.svg` using the supplied operations file in a separate output directory to test source preservation. Inspect both generated and edited previews. Do not bundle generated example outputs as formal answers.

A second public fixture, `examples/plant-light-pif7/`, uses selected passages from Huang et al. (2018), DOI `10.7554/eLife.31636`, to compare an observed PIF7–14-3-3 interaction, a supported shade-treatment direction, and the authors' explicitly possible phosphatase-protection mechanism. Its `task.md`, `case.json`, `sources.md`, `job.json`, and illustrative `result.example.json` are not answers for another case. The source-access record limits conclusions to retrieved PMC HTML Results/Discussion passages; no unexamined PDF page or stronger mechanism is invented. Run the same `render` and `verify` commands with this example's `job.json` before inspecting its actual generated PNG and separately rasterized PDF.

## 8. Dependencies, scope and maintenance

- Renderer: Python 3.10+, NumPy, Matplotlib with PNG support (normally Pillow). It does not need network access once sources are obtained.
- Existing-SVG re-export: CairoSVG 2.x or an existing Chromium/Chrome/Edge. Resolve available tools from actual input/resources and record real versions. Install dependencies only when the runtime permits; do not fabricate software availability.
- No private file, personal font, prepared organizer answer, benchmark score, persistent service or user credential is required. No additional SciMaster/App Skill is invoked by these resources.
- The tool is a general single-cell/compartment-aware schematic renderer, not an automated literature reader, ontology resolver, SBML/SBGN validator, statistical test, molecular simulator, complete draw.io/Office editor, or PDF-to-vector truth converter. Source reading, semantic adjudication and image review remain Agent responsibilities.
- Within the reported 900-second/64-request case budget, prioritize early partial output, exact evidence registry and valid editable artifacts before aesthetic refinement. Keep Skill resources under the task's file/size limits and avoid unnecessary helper files.
- Script/schema version is `evidencebound-pathway-job/v2` / pathway tool `2.0.0`; the independent SVG-edit helper remains `1.0.0-pathway`. V2 explicitly requires source-adjudicated claim classes and rejects an unmigrated v1 job rather than guessing classifications. Rerun both public examples, meaningful negative cases and a source-preserving SVG edit before release. Record failures rather than claiming success from a printed PDF or a self-reported status.
