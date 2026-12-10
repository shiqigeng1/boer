---
name: sourcebound-setup-routes
description: Create, edit, and independently verify source-bound experimental apparatus, environmental monitoring/data-acquisition setups, optical systems, process flows, and technical route charts with explicit port-to-port tables, power/data/reference distinctions, directed arrows, editable SVG, real PNG/PDF exports, move-and-rewire checks, long-label reflow, and channel-specific terminal tracing. Use for manual-backed sensor/logger/recorder wiring, apparatus assembly, beam splitting/recombining, experimental workflows, research stages, or source-preserving SVG text/style edits. Do not use for numerical analysis, electrical or experimental safety approval, wave-optics simulation, or decorative artwork without scientific sources.
---

# Source-bound apparatus and technical routes

Produce a usable drawing plus an evidence chain: **actual source → independent port table and entity/relation model → editable SVG → real PNG/PDF → mechanical, channel and visual checks → structured result**. The scientific source determines what may be drawn; layout convenience never supplies a missing component, interface, direction, or step.

## 1. Read the runtime contract before drawing

The closest non-trigger is numerical charting, statistical analysis, or an illustration without source-bound entities and editable-output requirements.

For Harbor:

1. Read `/input/case.json`, `/input/task.md`, every named attachment, and `environment/resources.yaml` when present. Inspect actual content rather than relying on a domain label or filename. For a PDF, extract text and render relevant pages; retain page locators. For Office/SVG inputs, inspect native objects rather than treating a preview as editable source.
2. Inventory source IDs, versions, hashes, file formats, requested output formats, dimensions, and edit requirements. Record actual tool and font availability.
3. Copy **every key in the case's original `output_contract`**, including nested keys and required types, into a checklist. `case_id` is mandatory. Do not replace the case schema with a personal schema or drop unresolved fields.
4. Create `/app/work` and `/app/output`. Write an honest partial `/app/output/result.json` once the contract is known, then update it as artifacts and checks complete. Keep extraction notes, temporary jobs, and regression copies under `/app/work`; keep actual deliverables, previews, provenance, render reports, and change records under `/app/output`.
5. Resolve Skill resources from the loaded Skill directory, normally `/skills/weekly-skill`, not from the process working directory. The commands below use `SKILL_DIR` for that location.

Do not submit or generate prepared answers for unseen cases. Bundled examples exercise the interface with synthetic material or cited public manuals; they are not organizer-case answers.

## 2. Write the connection table before styling

Read `references/job-format.md` and create a job under `/app/work`. First, independently of the drawing, write one row per physical or logical connection: `source node.port → target node.port`, connection kind, direction, and source locator. This is the reference used to audit the rendered arrows; do not derive the table back from a convenient layout.

Then extract directly from the workorder and primary sources:

- entities with exact names, quantities when supplied, stable IDs, and source locators;
- apparatus interfaces and spatial relations, distinguishing repeated components and repeated terminals;
- directed material, optical, energy, information, waste, recycle, dependency, and nondirectional reference/shield relations;
- main sequence, numbered steps, parallel branches, explicit split/join nodes, return paths, and termination;
- technical-route stages, inputs, methods, outputs, milestones, and dependencies;
- annotations, conditions, legends, requested style, and explicit uncertainties.

Use named `source_port` and `target_port` whenever the source identifies interfaces or several edges could be confused. For a manual-backed monitoring or data-acquisition setup:

1. Record each documented terminal separately, including repeated G terminals when wire identity matters.
2. When the manual supports it, declare each port's `flow_kinds` (`energy`, `information`, `association`, or another defined kind) and `io` (`in`, `out`, `both`). Do not infer that a wire is data or power merely from its color; cite the manual row.
3. Distinguish supply, ground/reference, shield, analog/digital measurement, and host communication. A ground or shield line is not automatically a measurement channel; use `direction: none` when no physical/signal direction is stated.
4. Encode power/data/reference with line style and text as well as color. If lines cross without a documented junction, retain separate edges and review the crossing warning; never insert a junction solely because pixels intersect.

Model a meaningful split or merge as an explicit `split`/`join` node. For optics, a beamsplitter that both splits and recombines needs separate named input/output ports. Preserve source terminology, capitalization, Greek letters, subscripts, units, and qualifiers.

When a reader must reach a detector, recorder, product, sensor supply input, or another terminal, declare `expected_terminal_traces`. Add `flow_kind` when power and information share modules, and `first_edge` when temperature, humidity, SDI-12, or another channel must be distinguished before a common recording path. `last_edge` identifies the required terminal connection. The check enumerates complete directed paths only within the declared channel and rejects missing paths or undeclared entries within its scope.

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

The tool writes editable `<stem>.svg`, real `<stem>.png` and `<stem>.pdf`, `<stem>.reproduce.job.json`, `<stem>.provenance.json`, and `<stem>.render_report.json`. When terminal traces are declared it also writes `<stem>.trace_report.json`. SVG contains live text and vector shapes in node, edge, group, and annotation layers. Every critical element maps back to its source reference in provenance. Dense device ports can use `label_inside: true`; this changes only label placement, not port coordinates or connectivity.

`auto` uses CairoSVG when installed, otherwise a detected headless Chromium/Chrome/Edge. If neither is usable, use an available official renderer and retain an honest partial report. Never substitute an SVG renamed as PDF/PNG, a blank preview, or a raster screenshot for the editable source.

## 4. Move a module or change a long label

For a requested move or text edit, or a nonsemantic regression on a copy, create an operations JSON as specified in `references/job-format.md`. Use the actual workorder as `source_ref` for a requested edit. For an additional self-test, label it `layout self-test`, retain the unmodified deliverable, and do not imply that the source requested the move.

```bash
python "$SKILL_DIR/scripts/diagram_tool.py" edit \
  --source /app/output/diagram.svg \
  --operations /app/work/move.operations.json \
  --out /app/output/edited \
  --stem diagram-after-move \
  --renderer auto
```

On canonical SVG generated by this Skill, `move_node` updates the node transform, its internal labels and ports, every incident connector, arrow endpoint, and anchored annotation leader. Edge-label positions are reconsidered against current nodes, and unrelated connector path data must remain unchanged. After moving a sensor, collector, or other module, repeat the manual port table audit rather than checking only the moved shape.

`set_text` on a canonical node, edge, or annotation label re-wraps the label (Latin text at word boundaries, CJK per character), rebuilds tspans, recenters it, and resizes an edge-label background box. A label that still exceeds its node height, frame width, or canvas produces a failed layout check and `partial`; shorten the source-consistent wording or revise the node/canvas explicitly instead of accepting hidden overflow.

For an existing noncanonical SVG, use only source-verified `set_text` and `set_style`; arbitrary `move_node` is deliberately rejected because external connector semantics are unknown. Preserve original IDs and raster-image count. A rebuilt diagram based on a flattened or noncanonical source is a reconstruction and must be labeled accordingly. Use a native Office editor for Office objects.

When fixed coordinates are mandatory, run any additional move regression only under `/app/work`, not on the requested final layout. When the task explicitly requests a move, the edited version becomes a deliverable and both before/after evidence should be retained.

## 5. Verify independently and audit what a reader sees

Run the verifier into a different report:

```bash
python "$SKILL_DIR/scripts/diagram_tool.py" verify \
  --provenance /app/output/edited/diagram-after-move.provenance.json \
  --out /app/output/edited/independent.render_report.json
```

Compare render-time and independent reports. Check source/artifact hashes, required IDs, live text, node/edge mappings, arrow endpoints and face direction, full connector paths, declared port flow/I/O contracts, split/join degree rules, nonincident-edge preservation, wrapped-label geometry, terminal paths, PNG pixels/DPI/nonblank content, PDF signature/page size, and available font-embedding output.

For each `terminal_trace:<id>` check, read `reader_paths`: every line is a complete directed route in the declared `flow_kind`, with any declared `first_edge` and `last_edge`. `path_count: 0`, a wrong terminal connection, truncation, or an undeclared additional entry in the scoped channel fails the case. Port checks are separate: `port_flow_contract` rejects power connected to a data-only port or data connected to a power-only port; `port_io_contract` rejects a direction inconsistent with the declared input/output role. Proper connector crossings away from shared endpoints remain warnings for visual review, not inferred junctions.

Open the actual PNG and inspect it at delivery size. Rasterize the PDF separately when PDF is a target. Compare against the original material and independent port table, not only the job:

1. For every manual row, confirm source port, target port, wire/interface type, arrow direction, and legend. In particular, ensure supply cannot be mistaken for measurement data and ground/shield is not given a data arrow without source support.
2. Follow each measurement channel from sensor through acquisition to the recording end, and each supply path from source to the powered module. Compare these traces with `reader_paths` and the manual.
3. Read the numbered main sequence and each parallel branch when present. Confirm split outputs, join inputs, recycle returns, waste outlets, and terminal nodes against the cited text.
4. Check every entity name, quantity, unit, condition, legend entry, and annotation against its source locator. Mark unresolved items instead of guessing.
5. After a move or long-label edit, repeat steps 1–4. Confirm that every incident line still belongs to the intended port, unrelated connectors remain unchanged, labels do not cover ports or the wrong path, and no crossing suggests a false junction.
6. Check CJK, Greek, subscript, and special-symbol rendering. Record missing glyphs or unembedded fonts when detected; a successful file signature is not a font check.

Mechanical geometry/channel checks and scientific/visual review are separate obligations. A `passed` report does not prove scientific correctness. Resolve warnings or carry the specific remaining limitation into status and uncertainty.

## 6. Complete the original result contract

Populate all original `output_contract` fields and `case_id` with actual relative paths and required types. Ensure referenced files exist under `/app/output`. Include source IDs, versions/hashes and precise locators in evidence fields. In change fields, distinguish generated content, source-preserving edits, requested layout changes, and additional self-tests.

Use `partial` when a required editable artifact, preview, source mapping, move regression, port contract, terminal trace, label layout, or scientific check is unresolved. Preserve failed-operation details in provenance/render reports. Do not invent missing software state, successful inspections, source facts, benchmark scores, or scientific data.

## 7. Calling examples

### Synthetic branch/merge interface test

`examples/synthetic_branch_merge/` contains `case.json`, `task.md`, `source.md`, `job.json`, `move.json`, and illustrative `result.example.json`. Its three-feed merge, separator, product/recycle split, and recycle return are invented solely for interface testing.

### Public environmental monitoring test

`examples/environment_monitor/` contains cited HMP60 and CR1000 manual excerpts, an independent P1–P8 port table, `job.json`, `operations.json`, and illustrative `result.example.json`. It distinguishes external power, sensor power, ground/reference, shield, two analog measurement channels, and the bidirectional RS-232 recording link. The requested edit moves the probe by `(+45,+25)` and repeats every port and channel audit. It makes no calibration, power-budget, installation-safety, or measured-value claim.

From the Skill directory (the environmental example uses `environment-monitor.svg`; the synthetic example uses `diagram.svg`):

```bash
python scripts/diagram_tool.py render \
  --job examples/environment_monitor/job.json \
  --out /tmp/sourcebound-environment/initial
python scripts/diagram_tool.py edit \
  --source /tmp/sourcebound-environment/initial/environment-monitor.svg \
  --operations examples/environment_monitor/operations.json \
  --out /tmp/sourcebound-environment/edited \
  --stem environment-monitor-after-move
python scripts/diagram_tool.py verify \
  --provenance /tmp/sourcebound-environment/edited/environment-monitor-after-move.provenance.json \
  --out /tmp/sourcebound-environment/edited/independent.render_report.json
```

`result.example.json` illustrates contract completion only; it is not a run result. A real case must use its own sources, hashes, artifacts, inspections, status, uncertainties, and change records.

## 8. Dependencies, scope, and failure handling

`diagram_tool.py` 1.2.0 uses Python 3.10+ and the standard library. Full PNG/PDF export requires CairoSVG 2.x or a supported headless Chromium-family browser. Pillow is optional for PNG pixel/DPI checks; `pdfinfo` and `pdffonts` are optional for PDF page/font inspection. Install dependencies only when the runtime permits, and record actual versions. No internet source, private path, personal font, hidden answer, or prepared formal-case output is required by the tool itself; a case must supply its own authorized source material.

The tool does not infer scientific relations from prose, calculate electrical behavior or sensor calibration, compute optical phases/intensities, validate installation or experimental safety, choose statistical methods, recover editable objects from a raster image, or understand arbitrary SVG connector semantics. Port contracts and terminal tracing are topological checks over explicit declarations, not electrical or wave-optics simulation. Text width uses built-in font metrics rather than browser glyph bounding boxes, so final visual inspection remains mandatory, especially for label/label collisions and ambiguous crossings. Preserve partial outputs early; after two failures with the same rendering strategy, switch to an available official renderer or report the blocker rather than repeating it.
