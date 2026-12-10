---
name: sourcebound-relationship-schematics
description: Generate, relabel, structurally edit, or independently verify editable scientific relationship schematics from papers, figure captions, source notes, case contracts, or existing generated SVG. Use for mechanisms, pathways, experimental workflows, structural hierarchies, cross-group relations, node moves, edge reconnection, live-text reflow, and distinguishing true branches from nonconnecting line crossings with real SVG/PNG/PDF outputs and element-level provenance. Do not use for statistical-test selection, numerical source-value charts, decorative artwork, inventing biological relationships absent from the source, or guessing topology from flattened/generic SVG.
---

# Source-bound relationship schematics

Produce a scientific figure and its evidence chain: **actual source → entity/relation ledger → editable SVG → real PNG/PDF exports → independent scientific and visual review → structured result**. A polished drawing does not compensate for a reversed arrow, an inhibition drawn as activation, or a containment relation drawn as an association.

The closest non-trigger is a numerical source-value chart or a statistical-analysis request; use a chart/analysis workflow for those. Use this Skill when scientific entities, relations, hierarchy, or an existing editable diagram are the primary object.

## 1. Establish the runtime contract

1. Read `/input/case.json`, `/input/task.md` (or the actual stated task path), every named attachment, and `environment/resources.yaml` when present. Inspect the actual PDF, image, table, or SVG rather than trusting filenames or domain labels.
2. Inventory source identifiers, versions, hashes, physical PDF pages, figure/panel numbers, and requested export dimensions/formats. For a paper-derived `figure03`, read both the primary figure and its caption; use the paper's physical page number in locators.
3. Copy every original `output_contract` key, nested key, and required value type into a checklist. `case_id` is mandatory. Do not replace the case schema with a personal schema.
4. Create `/app/work` and `/app/output`. Write an honest partial `/app/output/result.json` as soon as the contract is known, then update it as artifacts pass checks. Keep extraction notes and temporary renders in `/app/work`; retain final figures, previews, provenance, change records, and `result.json` in `/app/output`.
5. Resolve this Skill's resources from the loaded Skill directory, normally `/skills/weekly-skill`; do not resolve them from the process working directory. The commands below use `SKILL_DIR` for that location.

If a required input is absent, distinguish **missing material** from **unresolved source ambiguity** and **operation/render failure**. Preserve partial outputs instead of inventing content or claiming an unperformed check.

## 2. Extract and review relations before styling

Create a ledger with one row per node, group, and edge. Each row must contain:

- exact source entity label, stable element ID, and source version;
- `source_id`, precise locator, and a source excerpt or clearly labeled visual observation;
- for each directed edge: regulating/acting entity, affected entity, relation type, direction, and the exact words or graphical marker supporting them;
- for containment: parent, child, and geometric group boundary;
- uncertainties, contradictory passages, and requested manual edits.

Read the source twice. First extract candidate relations; after the SVG exists, independently compare each retained edge with the original source. Record `source → target`, actual acting entity, relation, expected target-end marker, and observed SVG marker. Do not treat the job JSON as evidence of its own correctness.

Apply these rules:

- `A activates B`: `source=A`, `target=B`, `relation=activation`, `direction=source_to_target`; the arrowhead is at **B**.
- `A inhibits B`: the same direction rule, but `relation=inhibition`; the perpendicular T-bar is at **B**, never an arrowhead.
- `A binds B` or an explicitly symmetric association: `relation=binding` or `association`, `direction=undirected`; use a line without arrowheads. Do not infer binding from mere co-occurrence.
- If layout requires the JSON endpoint order to be reversed, `target_to_source` makes the **target** the acting entity and places the marker at the **source**. Write this semantic reversal explicitly in the ledger and review it again in the render.
- Use separate directed edges for two independently supported one-way relations. Use `bidirectional` only when the source supports both directions or an explicitly reciprocal relation.
- Encode `contains`, `part of`, and compartment hierarchy with `node.parent` / `group.parent`; do not convert them into parallel nodes or activation arrows. The child's geometry must lie inside the parent group.
- Correlation, co-expression, sequential position, and generic regulation do not by themselves prove activation, inhibition, direct binding, causation, or catalysis. For genuinely sign-unspecified regulation, use `regulation` and a visible edge label stating the supported relation; otherwise mark the relation unresolved.
- Preserve capitalization, Greek letters, subscripts, species, gene/protein/compound names, numerical values, and units. Do not add plausible genes, concentrations, time points, significance marks, or mechanisms.
- OCR and visual observations require inspection of the original rendered region. If the original is a raster or flattened PDF, call a rebuilt SVG a **reconstruction**, not a source-preserving edit.

The full machine-readable grammar is in `references/relationship-grammar.md`.

## 3. Generate an editable schematic

Create a job conforming to `sourcebound-relationship-schematic/v1`. Use the synthetic example only to learn the interface; replace all of its content with actual case data. Every node, group, and edge requires a declared `source_ref`. The renderer rejects unknown relation types, incompatible direction/marker combinations, duplicate IDs, invalid containment, out-of-canvas elements, text layouts that cannot fit at the minimum readable size, and legend collisions.

Generated node labels remain live text: the renderer wraps at word boundaries and reduces font size before considering character-level splits for an unbroken identifier or CJK text. It preserves the raw scientific label in the job and does not convert text to paths. Edge labels use deterministic reflow and node/group-border avoidance; a distant label receives a thin dotted leader to its own edge. Inhibition T-bars sit slightly outside the affected node so they do not disappear into its border. These are layout heuristics, not substitutes for inspecting the rendered result.

```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/schematic_tool.py" render \
  --job /app/work/figure.job.json \
  --out /app/output \
  --renderer auto \
  --dpi 300
```

The default output stem is `figure`; set `output_stem` in the job or pass `--stem`. Existing outputs cause a nonzero exit unless `--overwrite` is deliberately appropriate for replacing the current work product.

Generated artifacts:

- `<stem>.svg`: layered groups, editable node/edge primitives, live `<text>`, stable element IDs, and embedded reproduction metadata; no raster substitute;
- `<stem>.png`: real raster export with requested pixel dimensions and DPI metadata;
- `<stem>.pdf`: real vector/print export;
- `<stem>.provenance.json`: source versions/hashes, node/group/edge mappings, semantic direction, renderer, warnings, and uncertainty;
- `<stem>.render_report.json`: mechanical checks only, with explicit scientific and visual review obligations;
- `<stem>.reproduce.job.json`: inline reproduction job without dependence on the original source path.

The relation legend is generated from actual edge relation/direction/line-style combinations, avoiding a separately typed legend that can drift from the drawing. If solid and dashed edges share a relation and direction, the legend gives each line style its own sample and explicit `(solid)` / `(dashed)` label. Direction text is semantic (`source → target`, `target → source`, `both directions`, or `no direction marker`), never a false claim that every geometric route runs left to right. The renderer does not claim CMYK conversion, journal compliance, or scientific correctness.

## 4. Edit an existing label without rebuilding the figure

When an editable SVG is supplied, copy and edit that source rather than regenerating its layout. Visible edits are restricted to existing SVG `<text>` content; when the target is a generated node label, the same old → new raw value is also updated in the embedded reproduction job so it cannot remain stale. A long generated node label is automatically reflowed into live `<tspan>` lines and, if needed, a smaller font inside the original node text box. Only the target text's internal layout may change: node/group/edge geometry, relationship markers, IDs, other text, and raster count are protected. The editor refuses path/raster substitutions, non-text geometry changes, relationship-marker changes, ID changes, other-text changes, ambiguous selectors, nested identified tspans, same-value pseudo-edits, duplicate label targets, and visible-text/embedded-job drift. Combine repeated changes to one node into a single explicit replacement. For an arbitrary SVG without embedded node geometry, perform the visible fit review explicitly rather than assuming automatic reflow occurred.

Create an operations file:

```json
{
  "case_id": "actual-case-id",
  "source_version": "actual-source-version",
  "operations": [
    {
      "op": "set_text",
      "match": {"id": "node-actual-id-label"},
      "value": "Source-verified replacement",
      "source_ref": {
        "document": "actual-source.pdf",
        "locator": "physical page 3, figure 3a"
      },
      "reason": "Apply the requested correction using the exact source label."
    }
  ],
  "uncertainty": []
}
```

Run:

```bash
python "$SKILL_DIR/scripts/schematic_tool.py" edit \
  --source /input/actual-editable.svg \
  --operations /app/work/edit.operations.json \
  --out /app/output \
  --stem edited \
  --renderer auto \
  --dpi 300
```

The editor renders the original and edited SVG under identical settings, then checks that the edited SVG contains the new live label, the PNG pixels changed, the PDF changed, and `pdftotext` can recover the new PDF label when that tool is available. It retains `<stem>.svg`, `<stem>.png`, `<stem>.pdf`, `<stem>.edit_provenance.json`, and `<stem>.edit_report.json`.

These checks do not replace looking at the image. Open original and edited PNGs and confirm that the **new label itself** is visible, legible, and unclipped; rasterize the edited PDF separately when PDF is a target. A changed hash alone is not evidence of synchronized content. For Office or flattened raster/PDF sources, use the actual Office/PDF tools and retain native objects; this SVG editor cannot make a flattened source genuinely editable.

## 5. Move nodes and reconnect edges in a generated SVG

Use `graph_editor.py` when the user explicitly requests structural changes, live-label changes, or both. It requires an SVG generated by this Skill with embedded `sourcebound-job` geometry. It first checks SVG IDs, visible labels, node/group geometry, routes, and embedded metadata for mutual consistency. Generic, flattened, or drifted SVG fails closed; do not infer scientific topology from pixels or arbitrary path order.

A mixed structural workorder uses stable generated IDs: `node-<node_id>`, `edge-<edge_id>`, and `node-<node_id>-label`.

```json
{
  "case_id": "actual-case-id",
  "source_version": "actual-source-version",
  "operations": [
    {
      "op": "move_node",
      "match": {"id": "node-sensor_a2"},
      "by": {"dx": 60, "dy": -20},
      "source_ref": {"document": "workorder.md", "locator": "U1"},
      "reason": "Apply the requested translation without changing size or label."
    },
    {
      "op": "reconnect_edge",
      "match": {"id": "edge-e_display"},
      "source": "sensor_a2",
      "source_ref": {"document": "workorder.md", "locator": "U1"},
      "reason": "Change only this edge's source as explicitly requested."
    },
    {
      "op": "set_text",
      "match": {"id": "node-sensor_a2-label"},
      "value": "Sensor A-2 (field duplicate)",
      "source_ref": {"document": "workorder.md", "locator": "U2"},
      "reason": "Apply the exact requested live-label replacement."
    }
  ],
  "uncertainty": []
}
```

For `move_node`, supply exactly one of `by: {dx, dy}` or absolute `to: {x, y}`. For `reconnect_edge`, supply a new `source`, `target`, or both using declared node IDs. No-op moves/reconnections, duplicate label targets, self-loops, missing endpoints, relation/direction changes, and paths outside the supported grammar are rejected. A relation or direction change requires a separately reviewed source and workorder rather than being hidden inside reconnection.

```bash
python "$SKILL_DIR/scripts/graph_editor.py" \
  --source /input/generated-editable.svg \
  --operations /app/work/structural.operations.json \
  --out /app/output \
  --stem edited \
  --renderer auto \
  --dpi 300
```

The editor applies these geometry and topology rules:

- Moved-node position, live-label layout, incident-edge endpoints, and explicitly reconnected endpoints are recalculated; node dimensions, scientific relation, direction, marker semantics, and unrequested endpoints do not change.
- Existing routes that enter a non-endpoint node receive deterministic visibility-graph detours around expanded node rectangles. Every such change is listed in `obstacle_reroutes` with blocked node IDs and before/after via/point sequences. An incident via point inside its own endpoint, an unavailable in-canvas detour, or persistent node intersection is an error, not an invisible repair.
- Edges sharing a declared node form a genuine branch or join through that node. Proper interior intersections between edges without shared endpoints receive visual-only curved crossing hops with background halos. The cue layer records both edge IDs, hop/under assignment, intersection coordinates, and `data-connected="false"`; it never adds a scientific edge.
- A dashed route takes the hop when clearance permits; otherwise the other route is used. Crossings too close to vertices on both routes, cue centers less than 32 SVG units apart, and collinear overlaps fail closed. Endpoint touches, arrow density, label association, and residual visual ambiguity still require direct review.
- Unaffected edge groups and unmoved/unedited node groups must remain serialized-XML equivalent. Other live text and raster count remain unchanged. ID additions/removals are restricted to generated crossing cues, the synchronized legend, and affected edge-label leaders.
- The relation legend is rebuilt from final relation/direction/line-style combinations. The embedded job and standalone reproduction job contain final positions, endpoints, via points, labels, and source references.

Structural outputs are `<stem>.svg`, `<stem>.png`, `<stem>.pdf`, `<stem>.pdf_preview.png`, `<stem>.reproduce.job.json`, `<stem>.edit_provenance.json`, and `<stem>.edit_report.json`. Original and edited SVG are rendered under identical settings. In addition to SVG/PNG audits, the final PDF is rasterized with `pdftoppm` at the same DPI and compared with the delivered PNG. Dimensions may differ by at most 2 pixels; mean absolute RGB difference must be at most 4/255 and at most 4% of pixels may have grayscale difference above 24. Missing comparison tools or a failed comparison produces a non-passed report rather than treating a changed PDF hash as synchronization.

For independent second-operation tests, start again from the original SVG unless the user explicitly requests a chained edit. Record requested changes, automatic reroutes, crossing misreads, unintended endpoint changes, obscured labels, and manual reconnection count. Mechanical success does not establish visual acceptance.

## 6. Verify mechanically, scientifically, and visually

Run an independent mechanical audit on retained generation outputs:

```bash
python "$SKILL_DIR/scripts/schematic_tool.py" verify \
  --job /app/output/figure.reproduce.job.json \
  --svg /app/output/figure.svg \
  --png /app/output/figure.png \
  --pdf /app/output/figure.pdf \
  --report /app/work/independent.render_report.json \
  --dpi 300
```

For structural edits, use the retained `<stem>.reproduce.job.json`, edited SVG/PNG/PDF, and a separate report path in the same command. The standalone job must be the one written by `graph_editor.py`; do not reconstruct expected endpoints from a blind reader's report.

Then complete the non-mechanical checks:

1. **Source review**: for every edge, read the original source again and record acting entity, affected entity, relation, direction, expected marker, and observed marker. Explicitly check every reverse-direction and bidirectional edge. Confirm all group parent/child relations and every numeric/unit annotation. Any mismatch blocks a `passed` scientific result even if the mechanical report passes.
2. **Visible output review**: open the actual PNG and a rasterized PDF at final display size. Inspect entity spelling, marker tips/T-bars, line crossings, erroneous connections, label clipping/overlap, edge-label association, CJK/Greek/subscript glyphs, panel labels, legend entries, color discriminability, and required dimensions.
3. **Blind topology and grouped-figure review**: for every structural edit, and for any figure with groups, cross-group edges, line crossings, similar labels, or a long edited label, give an independent reader only the final exported PNG—not the job, source notes, SVG, PDF, code, answer key, or earlier review. Ask for every node's innermost group, every edge's start/end and marker, genuine branch/join nodes, every nonconnecting crossing, each edge label's associated relation, similar-label identity, and the complete edited label. Compare those observations with a separately retained answer key. Record crossing misreads, unintended edge changes, obscured labels, uncertainty, and any manual reconnection; do not count the review as passed until requested topology and labels agree.
4. **Edit review**: for label-only edits, verify that non-text geometry, IDs, other labels, and relation markers remain unchanged and new tspans are confined to the edited label. For structural edits, verify exact requested positions/endpoints/text, unchanged relation/direction and unrequested endpoints, serialized preservation of unaffected elements, complete live text, every obstacle reroute, and agreement between the SVG, embedded job, PNG, PDF, and PDF preview. Retain actual operations and before/after evidence in change records.
5. Record actual render engine/version, runtime, fonts, export parameters, checks, failures, warnings, manual rework, and blind-reader observations. Do not convert an unrun visual inspection into `passed`.

## 7. Finish `result.json`

Populate **all original `output_contract` fields** and `case_id` with actual relative paths and required types. Ensure every referenced file exists under `/app/output`. Include source identifiers, versions/hashes, precise locators, element mappings, requested edits, automatic obstacle reroutes, manual reconnection count, blind-reader observations, and export checks in the contract's corresponding fields.

Use `partial` whenever a required editable source, export, source review, synchronized edit, or visual inspection remains unresolved. Separate missing material, source ambiguity, and failed operations in status/uncertainty fields. Do not fabricate values to make the schema look complete. Mechanical `passed` means only that the listed deterministic checks passed; the final case status must also reflect scientific and visual review.

## 8. Minimal synthetic calling example

`examples/synthetic_pathway/` is a **synthetic interface fixture, not an organizer case or biological result**. It contains source notes, a generation job, an edit operation, and an illustrative `result.example.json`. It deliberately includes activation, inhibition with reversed JSON endpoint order, undirected binding, translocation, nested containment, and a real `Kinase A` → `Kinase A2` correction.

From the Skill directory:

```bash
python scripts/schematic_tool.py render \
  --job examples/synthetic_pathway/job.json \
  --out /tmp/sourcebound-schematic-example/original \
  --renderer auto --dpi 300
python scripts/schematic_tool.py verify \
  --job /tmp/sourcebound-schematic-example/original/figure.reproduce.job.json \
  --svg /tmp/sourcebound-schematic-example/original/figure.svg \
  --png /tmp/sourcebound-schematic-example/original/figure.png \
  --pdf /tmp/sourcebound-schematic-example/original/figure.pdf \
  --report /tmp/sourcebound-schematic-example/independent.json \
  --dpi 300
python scripts/schematic_tool.py edit \
  --source /tmp/sourcebound-schematic-example/original/figure.svg \
  --operations examples/synthetic_pathway/edit.operations.json \
  --out /tmp/sourcebound-schematic-example/edited \
  --stem edited --renderer auto --dpi 300
```

A successful command sequence produces real local artifacts; the included JSON is only an interface illustration. Real cases must use their own contracts, hashes, source observations, outputs, inspection records, and uncertainties.

## 9. Dependencies, limits, and failure handling

The generator and editors use Python 3.10+ and the standard library. Complete PNG/PDF export requires CairoSVG 2.x or a headless Chromium/Chrome/Edge browser. PNG pixel inspection uses Pillow when available. `pdftotext` and `pdffonts` are used when present for text synchronization and font-embedding checks. Structural-edit acceptance additionally requires `pdftoppm` and Pillow for the retained PDF preview and PDF/PNG raster comparison; their absence or a comparison failure prevents a passed structural report. Discover and record the actual available tools and fonts. Install dependencies only when the runtime permits.

The script does not perform OCR, choose biological relations, prove causality, infer missing labels, or convert a flattened image into an editable scientific source. Those steps require actual source inspection and the supplied environment tools. Unsupported relation semantics must remain unresolved or be manually represented with an equally explicit, source-reviewed grammar; never coerce them into activation.

Preserve partial outputs early. If rendering fails, retain the editable SVG and audit records, report the exact renderer error, and use an available official renderer rather than repeatedly retrying the same failed strategy. If the source is ambiguous, mark only the affected scientific fields unresolved and do not silently substitute a plausible mechanism.
