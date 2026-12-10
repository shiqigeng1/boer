---
name: sourcebound-setup-routes
description: Create, edit, and independently verify source-bound experimental apparatus diagrams, optical setups, process flows, and technical route charts with explicit port-to-port tables, directed arrows, split/join/recycle semantics, editable SVG, real PNG/PDF exports, move-and-rewire checks, word-aware long-label reflow, and source-to-detector terminal tracing. Use for apparatus assembly descriptions, beam-splitting/recombining optics with two readouts, experimental workflows, research stages, or source-preserving SVG text/style edits. Do not use for numerical analysis, wave-optics simulation, experimental safety approval, or decorative artwork without scientific sources.
---

# Source-bound apparatus and technical routes

Produce a usable drawing plus an evidence chain: **actual source → independent port table and entity/relation model → editable SVG → real PNG/PDF → mechanical, path and visual checks → structured result**. The scientific source determines what may be drawn; layout convenience never supplies a missing component, interface, direction, or step.

## 1. Read the runtime contract before drawing

The closest non-trigger is numerical charting, statistical analysis, or an illustration without source-bound entities and editable-output requirements.

For Harbor:

1. Read `/input/case.json`, `/input/task.md`, every named attachment, and `environment/resources.yaml` when present. Inspect actual content rather than relying on a domain label or filename. For a PDF, extract text and render relevant pages; retain page locators. For Office/SVG inputs, inspect native objects rather than treating a preview as editable source.
2. Inventory source IDs, versions, hashes, file formats, requested output formats, dimensions, and edit requirements. Record actual tool and font availability.
3. Copy **every key in the case's original `output_contract`**, including nested keys and required types, into a checklist. `case_id` is mandatory. Do not replace the case schema with a personal schema or drop unresolved fields.
4. Create `/app/work` and `/app/output`. Write an honest partial `/app/output/result.json` once the contract is known, then update it as artifacts and checks complete. Keep extraction notes, temporary jobs, and regression copies under `/app/work`; keep actual deliverables, previews, provenance, render reports, and change records under `/app/output`.
5. Resolve Skill resources from the loaded Skill directory, normally `/skills/weekly-skill`, not from the process working directory. The commands below use `SKILL_DIR` for that location.

Do not submit or generate prepared answers for unseen cases. Bundled examples exercise the interface with synthetic material or a cited public optical topology; they are not organizer-case answers.

## 2. Write the connection table before styling

Read `references/job-format.md` and create a job under `/app/work`. First, independently of the drawing, write a table with one row per connection: `source node.port → target node.port`, carried material/beam/information, and source locator. This is the reference used to audit the rendered arrows; do not derive the table back from a convenient layout.

Then extract directly from the workorder and primary sources:

- entities with exact names, quantities when supplied, stable IDs, and source locators;
- apparatus interfaces and spatial relations, distinguishing repeated components;
- directed material, optical, energy, information, waste, recycle, and dependency relations;
- main sequence, numbered steps, parallel branches, explicit split/join nodes, return paths, and termination;
- technical-route stages, inputs, methods, outputs, milestones, and dependencies;
- annotations, conditions, legends, requested style, and explicit uncertainties.

Use named `source_port` and `target_port` whenever the source identifies interfaces or several edges could be confused. Model a meaningful split or merge as an explicit `split`/`join` node. For optics, a beamsplitter that both splits and recombines needs separate named input/output ports; never let a crossing or a diagonal glyph substitute for those connections. Do not interpret a line crossing as a junction unless the source says so. Preserve source terminology, capitalization, Greek letters, subscripts, units, and qualifiers.

When a reader must reach a particular detector, camera, product, or terminal, declare `expected_terminal_traces` with `from`, `terminal`, and the expected `last_edge`. In a Mach–Zehnder setup, for example, both arms may legitimately reach each detector after recombination; the check therefore verifies every full directed path and the final detector edge rather than requiring only one arm per detector.

If an interface, direction, or order is unresolved, record the exact source ambiguity. Do not silently complete a plausible connection. A missing input, an unresolved source ambiguity, and a failed rendering operation are different states and must be reported separately.

## 3. Render editable artifacts

From a shell with Python 3.10+:

```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/diagram_tool.py" render \
  --job /app/work/diagram.job.json \
  --out /app/output \
  --renderer auto
```

The job's `output_stem` controls filenames. Existing outputs cause a nonzero exit unless `--overwrite` is explicitly appropriate for the current work product. Use a separate directory for an edit or regression run rather than overwriting the initial evidence.

The tool writes editable `<stem>.svg`, real `<stem>.png` and `<stem>.pdf`, `<stem>.reproduce.job.json`, `<stem>.provenance.json`, and `<stem>.render_report.json`. When terminal traces are declared it also writes `<stem>.trace_report.json`. SVG contains live text and vector shapes in node, edge, group, and annotation layers. Every critical element maps back to its source reference in provenance. `beamsplitter` draws an editable square and diagonal split plane with an external label; ports remain explicit on its faces.

`auto` uses CairoSVG when installed, otherwise a detected headless Chromium/Chrome/Edge. If neither is usable, use an available official renderer and retain an honest partial report. Never substitute an SVG renamed as PDF/PNG, a blank preview, or a raster screenshot for the editable source.

## 4. Move a component or change a long label

For a requested move or text edit, or a nonsemantic regression on a copy, create an operations JSON as specified in `references/job-format.md`. Use the actual workorder as `source_ref` for a requested edit. For an additional self-test, label it `layout self-test`, retain the unmodified deliverable, and do not imply that the source requested the move.

```bash
python "$SKILL_DIR/scripts/diagram_tool.py" edit \
  --source /app/output/diagram.svg \
  --operations /app/work/move.operations.json \
  --out /app/output/edited \
  --stem diagram-after-move \
  --renderer auto
```

On canonical SVG generated by this Skill, `move_node` updates the node transform, its internal labels and ports, every incident connector, arrow endpoint, and anchored annotation leader. Edge-label positions are then reconsidered against the current nodes, and unrelated connector path data must remain unchanged.

`set_text` on a canonical node, edge, or annotation label does **not** leave one unbounded SVG line. The editor re-wraps the label (Latin text at word boundaries, CJK per character), rebuilds its tspans, recenters it, and resizes an edge-label background box. A label that still exceeds its node height, frame width, or canvas produces a failed `node_label_layout`/`edge_label_layout` check and `partial` status; shorten the source-consistent wording or revise the node/canvas explicitly instead of accepting hidden overflow. A single unbreakable token wider than the frame is split explicitly; inspect that forced break in the preview and shorten the wording when it would mislead.

For an existing noncanonical SVG, use only source-verified `set_text` and `set_style`; arbitrary `move_node` is deliberately rejected because external connector semantics are unknown. Preserve original IDs and raster-image count. A rebuilt diagram based on a flattened or noncanonical source is a reconstruction and must be labeled accordingly. Use a native Office editor for Office objects.

When fixed coordinates are mandatory, run any additional move regression only under `/app/work`, not on the requested final layout. When the task explicitly requests a move, the edited version becomes a deliverable and both before/after evidence should be retained.

## 5. Verify independently and trace what a reader sees

Run the verifier into a different report:

```bash
python "$SKILL_DIR/scripts/diagram_tool.py" verify \
  --provenance /app/output/edited/diagram-after-move.provenance.json \
  --out /app/output/edited/independent.render_report.json
```

Compare render-time and independent reports. Check source/artifact hashes, required IDs, live text, absence of raster substitution, node/edge mappings, arrow endpoints, full connector paths, split/join degree rules, sequence reachability, nonincident-edge preservation, wrapped-label geometry, PNG pixels/DPI/nonblank content, PDF signature/page size, and available font-embedding output.

For each `terminal_trace:<id>` check, read `reader_paths`: every line is a complete directed route from the declared source to the declared terminal and ends with its final edge. `path_count: 0`, a path ending at the wrong detector, truncation, or an undeclared additional entry into the terminal fails the case. `edge_arrow_out_of_source` and `edge_arrow_into_target` additionally test the first/last segment against the outward/inward face normal, so an arrow ending on the wrong face is not accepted merely because its coordinates match. Proper connector crossings away from shared endpoints are recorded as semantic warnings for review, not automatically reinterpreted as junctions.

Open the actual PNG and inspect it at delivery size. Rasterize the PDF separately when PDF is a target. Compare against the original material and the independent port table, not only the job:

1. Follow every directed edge from source port to target arrow. Confirm no reversed, dangling, duplicated, or invented connection.
2. For each split and recombiner, trace every input and output by port name. For two detection ends, start at the source and follow both arms through recombination to each detector; compare those traces with `reader_paths` and the source's functional readout statements.
3. Read the numbered main sequence and each parallel branch. Confirm split outputs, join inputs, recycle returns, waste outlets, and terminal nodes against the cited text.
4. Check every entity name, quantity, unit, condition, legend entry, and annotation against its source locator. Mark unresolved items instead of guessing.
5. After a move or long-label edit, confirm each incident line and label still belongs to the intended component, unrelated connectors remain unchanged, annotation leaders end at the intended node, and labels do not cover ports, badges, other labels, or the wrong optical path. Look for clipping and ambiguous crossings.
6. Check CJK, Greek, subscript, and special-symbol rendering. Record missing glyphs or unembedded fonts when detected; a successful file signature is not a font check.

Mechanical geometry/path checks and scientific/visual review are separate obligations. A `passed` report does not prove scientific correctness. Resolve warnings or carry the specific remaining limitation into status and uncertainty.

## 6. Complete the original result contract

Populate all original `output_contract` fields and `case_id` with actual relative paths and required types. Ensure referenced files exist under `/app/output`. Include source IDs, versions/hashes and precise locators in evidence fields. In change fields, distinguish generated content, source-preserving edits, requested layout changes, and additional self-tests.

Use `partial` when a required editable artifact, preview, source mapping, move regression, terminal trace, label layout, or scientific check is unresolved. Preserve failed-operation details in provenance/render reports. Do not invent missing software state, successful inspections, source facts, benchmark scores, or scientific data.

## 7. Calling examples

### Synthetic branch/merge interface test

`examples/synthetic_branch_merge/` contains `case.json`, `task.md`, `source.md`, `job.json`, `move.json`, and illustrative `result.example.json`. Its three-feed merge, separator, product/recycle split, and recycle return are invented solely for interface testing.

### Public optical split/recombine test

`examples/optical_mzi/` contains a cited public Mach–Zehnder topology, an independent eight-row port table, `job.json`, `operations.json`, and illustrative `result.example.json`. It moves the sample cell along its own beam and replaces detector 1 with a longer source-verified label. Two terminal declarations require all directed source paths to detector 1 to end at `c7_bs2_d1`, and all paths to detector 2 to end at `c8_bs2_d2`. The example makes no intensity or alignment-safety claim.

From the Skill directory (the optical example uses `mzi.svg`; the synthetic example uses `diagram.svg`):

```bash
python scripts/diagram_tool.py render \
  --job examples/optical_mzi/job.json \
  --out /tmp/sourcebound-setup-optical/initial
python scripts/diagram_tool.py edit \
  --source /tmp/sourcebound-setup-optical/initial/mzi.svg \
  --operations examples/optical_mzi/operations.json \
  --out /tmp/sourcebound-setup-optical/edited \
  --stem mzi-after-edit
python scripts/diagram_tool.py verify \
  --provenance /tmp/sourcebound-setup-optical/edited/mzi-after-edit.provenance.json \
  --out /tmp/sourcebound-setup-optical/edited/independent.render_report.json
```

`result.example.json` illustrates contract completion only; it is not a run result. A real case must use its own sources, hashes, artifacts, inspections, status, uncertainties, and change records.

## 8. Dependencies, scope, and failure handling

`diagram_tool.py` 1.1.0 uses Python 3.10+ and the standard library. Full PNG/PDF export requires CairoSVG 2.x or a supported headless Chromium-family browser. Pillow is optional for PNG pixel/DPI checks; `pdfinfo` and `pdffonts` are optional for PDF page/font inspection. Install dependencies only when the runtime permits, and record actual versions. No internet source, private path, personal font, hidden answer, or prepared formal-case output is required by the tool itself; a case must supply its own authorized source material.

The tool does not infer scientific relations from prose, compute phases/intensities/visibility, perform wave-optics or alignment simulation, validate experimental safety, choose statistical methods, recover editable objects from a raster image, or understand arbitrary SVG connector semantics. Terminal tracing is topological: it verifies directed connectivity and terminal assignment, not interference. Text width uses built-in font metrics rather than browser glyph bounding boxes, so final visual inspection remains mandatory, especially for badge/label and label/label collisions. Preserve partial outputs early; after two failures with the same rendering strategy, switch to an available official renderer or report the blocker rather than repeating it.
