---
name: sourcebound-setup-routes
description: Create, edit, and independently verify source-bound experimental apparatus diagrams, process flows, and technical route charts with explicit ports, directed connectors, step order, split/join/recycle semantics, editable SVG, real PNG/PDF exports, and move-and-rewire regression checks. Use for apparatus assembly descriptions, experimental workflows, material/energy/information flows, research stages, or an existing SVG needing source-preserving text/style edits. Do not use for numerical data analysis, statistical fitting, experimental safety approval, or decorative artwork without scientific sources.
---

# Source-bound apparatus and technical routes

Produce a usable drawing plus an evidence chain: **actual source → entity/port/relation model → editable SVG → real PNG/PDF → mechanical and visual checks → structured result**. The scientific source determines what may be drawn; layout convenience never supplies a missing component, interface, direction, or step.

## 1. Read the runtime contract before drawing

The closest non-trigger is numerical charting, statistical analysis, or an illustration without source-bound entities and editable-output requirements.

For Harbor:

1. Read `/input/case.json`, `/input/task.md`, every named attachment, and `environment/resources.yaml` when present. Inspect actual content rather than relying on a domain label or filename. For a PDF, extract text and render relevant pages; retain page locators. For Office/SVG inputs, inspect native objects rather than treating a preview as editable source.
2. Inventory source IDs, versions, hashes, file formats, requested output formats, dimensions, and edit requirements. Record actual tool and font availability.
3. Copy **every key in the case's original `output_contract`**, including nested keys and required types, into a checklist. `case_id` is mandatory. Do not replace the case schema with a personal schema or drop unresolved fields.
4. Create `/app/work` and `/app/output`. Write an honest partial `/app/output/result.json` once the contract is known, then update it as artifacts and checks complete. Keep extraction notes, temporary jobs, and regression copies under `/app/work`; keep actual deliverables, previews, provenance, render reports, and change records under `/app/output`.
5. Resolve Skill resources from the loaded Skill directory, normally `/skills/weekly-skill`, not from the process working directory. The commands below use `SKILL_DIR` for that location.

Do not submit or generate prepared answers for unseen cases. The bundled example is synthetic and exercises only the interface.

## 2. Build the scientific graph before styling

Read `references/job-format.md` and create a job under `/app/work`. Extract the following directly from the workorder and primary sources:

- entities with exact names, quantities when supplied, stable IDs, and source locators;
- apparatus interfaces and spatial relations, distinguishing repeated components;
- directed material, energy, information, waste, recycle, and dependency relations;
- main sequence, numbered steps, parallel branches, split/join nodes, return paths, and termination;
- technical-route stages, inputs, methods, outputs, milestones, and dependencies;
- annotations, conditions, legends, requested style, and explicit uncertainties.

Use named `source_port` and `target_port` whenever the source identifies interfaces or several edges could be confused. Model a meaningful split or merge as an explicit `split`/`join` node. Do not interpret a line crossing as a junction unless the source says so. Preserve source terminology, capitalization, Greek letters, subscripts, units, and qualifiers.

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

The tool writes editable `<stem>.svg`, real `<stem>.png` and `<stem>.pdf`, `<stem>.reproduce.job.json`, `<stem>.provenance.json`, and `<stem>.render_report.json`. SVG contains live text and vector shapes in node, edge, group, and annotation layers. Every critical element maps back to its source reference in provenance.

`auto` uses CairoSVG when installed, otherwise a detected headless Chromium/Chrome/Edge. If neither is usable, use an available official renderer and retain an honest partial report. Never substitute an SVG renamed as PDF/PNG, a blank preview, or a raster screenshot for the editable source.

## 4. Apply an edit and test move-and-rewire behavior

For a requested move or a nonsemantic regression on a copy, create an operations JSON as specified in `references/job-format.md`. Use the actual workorder as `source_ref` for a requested edit. For an additional self-test, label it `layout self-test`, retain the unmodified deliverable, and do not imply that the source requested the move.

```bash
python "$SKILL_DIR/scripts/diagram_tool.py" edit \
  --source /app/output/diagram.svg \
  --operations /app/work/move.operations.json \
  --out /app/output/edited \
  --stem diagram-after-move \
  --renderer auto
```

On canonical SVG generated by this Skill, `move_node` updates the node transform, its internal labels and ports, every incident connector, arrow endpoint, edge label, and anchored annotation leader. It then re-exports SVG/PNG/PDF. `move_regression` also requires unrelated connector path data to remain unchanged. Check the moved node's old/new coordinates and every incident edge in the report.

For an existing noncanonical SVG, use only source-verified `set_text` and `set_style`; arbitrary `move_node` is deliberately rejected. Preserve original IDs and raster-image count. A rebuilt diagram based on a flattened or noncanonical source is a reconstruction and must be labeled accordingly. Use a native Office editor for Office objects.

When fixed coordinates are mandatory, run any additional move regression only under `/app/work`, not on the requested final layout. When the task explicitly requests a move, the edited version becomes a deliverable and both before/after evidence should be retained.

## 5. Verify independently and inspect what is visible

Run the verifier into a different report:

```bash
python "$SKILL_DIR/scripts/diagram_tool.py" verify \
  --provenance /app/output/edited/diagram-after-move.provenance.json \
  --out /app/output/edited/independent.render_report.json
```

Compare render-time and independent reports. Check source/artifact hashes, required IDs, live text, absence of raster substitution, node/edge mappings, arrow endpoints, full connector paths, split/join degree rules, sequence reachability, nonincident-edge preservation, PNG pixels/DPI/nonblank content, PDF signature/page size, and available font-embedding output.

Open the actual PNG and inspect it at delivery size. Rasterize the PDF separately when PDF is a target. Compare against the original material, not only the job:

1. Follow every directed edge from source port to target arrow. Confirm no reversed, dangling, duplicated, or invented connection.
2. Read the numbered main sequence and each parallel branch. Confirm split outputs, join inputs, recycle returns, waste outlets, and terminal nodes against the cited text.
3. Check every entity name, quantity, unit, condition, legend entry, and annotation against its source locator. Mark unresolved items instead of guessing.
4. After a move, confirm each incident line and label still belongs to the moved component, unrelated connectors remain unchanged, and annotation leaders end at the intended node. Look for labels shifted too far from their edge, node/label overlap, clipping, and ambiguous crossings.
5. Check CJK, Greek, subscript, and special-symbol rendering. Record missing glyphs or unembedded fonts when detected; a successful file signature is not a font check.

Mechanical geometry checks and scientific/visual review are separate obligations. A `passed` report does not prove scientific correctness. Resolve warnings or carry the specific remaining limitation into status and uncertainty.

## 6. Complete the original result contract

Populate all original `output_contract` fields and `case_id` with actual relative paths and required types. Ensure referenced files exist under `/app/output`. Include source IDs, versions/hashes and precise locators in evidence fields. In change fields, distinguish generated content, source-preserving edits, requested layout changes, and additional self-tests.

Use `partial` when a required editable artifact, preview, source mapping, move regression, or scientific check is unresolved. Preserve failed-operation details in provenance/render reports. Do not invent missing software state, successful inspections, source facts, benchmark scores, or scientific data.

## 7. Minimal synthetic calling example

`examples/synthetic_branch_merge/` contains `case.json`, `task.md`, `source.md`, `job.json`, `move.json`, and illustrative `result.example.json`. Its three-feed merge, separator, product/recycle split, and recycle return are invented solely for interface testing.

From the Skill directory:

```bash
python scripts/diagram_tool.py render \
  --job examples/synthetic_branch_merge/job.json \
  --out /tmp/sourcebound-setup-example/initial
python scripts/diagram_tool.py edit \
  --source /tmp/sourcebound-setup-example/initial/diagram.svg \
  --operations examples/synthetic_branch_merge/move.json \
  --out /tmp/sourcebound-setup-example/edited \
  --stem diagram-after-move
python scripts/diagram_tool.py verify \
  --provenance /tmp/sourcebound-setup-example/edited/diagram-after-move.provenance.json \
  --out /tmp/sourcebound-setup-example/edited/independent.render_report.json
```

`result.example.json` illustrates contract completion only; it is not a run result. A real case must use its own sources, hashes, artifacts, inspections, status, uncertainties, and change records.

## 8. Dependencies, scope, and failure handling

The generator and editor use Python 3.10+ and the standard library. Full PNG/PDF export requires CairoSVG 2.x or a supported headless Chromium-family browser. Pillow is optional for PNG pixel/DPI checks; `pdfinfo` and `pdffonts` are optional for PDF page/font inspection. Install dependencies only when the runtime permits, and record actual versions. No internet source, private path, personal font, hidden answer, or prepared formal-case output is required.

The tool does not infer scientific relations from prose, validate experimental safety, choose statistical methods, recover editable objects from a raster image, or understand arbitrary SVG connector semantics. Those steps require the actual runtime tools and explicit evidence. Preserve partial outputs early; after two failures with the same rendering strategy, switch to an available official renderer or report the blocker rather than repeating it.
