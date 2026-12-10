---
name: sourcebound-relationship-schematics
description: Generate, relabel, or independently verify editable scientific relationship schematics from papers, figure captions, source notes, case contracts, or existing SVG. Use for mechanisms, pathways, experimental workflows, structural hierarchies, cross-group relations, and source-preserving long-label edits requiring real SVG/PNG/PDF outputs, explicit activation/inhibition/binding direction checks, element-level provenance, live-text reflow, and synchronized exports. Do not use for statistical-test selection, numerical source-value charts, decorative artwork, or inventing biological relationships absent from the source.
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

The relation legend is generated from the actual edge relation/direction combinations, avoiding a separately typed legend that can drift from the drawing. Its direction text is semantic (`source → target`, `target → source`, `both directions`, or `no direction marker`), never a false claim that every geometric route runs left to right. The renderer does not claim CMYK conversion, journal compliance, or scientific correctness.

## 4. Edit an existing label without rebuilding the figure

When an editable SVG is supplied, copy and edit that source rather than regenerating its layout. Visible edits are restricted to existing SVG `<text>` content; when the target is a generated node label, the same old → new raw value is also updated in the embedded reproduction job so it cannot remain stale. A long generated node label is automatically reflowed into live `<tspan>` lines and, if needed, a smaller font inside the original node text box. Only the target text's internal layout may change: node/group/edge geometry, relationship markers, IDs, other text, and raster count are protected. The editor refuses path/raster substitutions, non-text geometry changes, relationship-marker changes, ID changes, other-text changes, ambiguous selectors, nested identified tspans, and same-value pseudo-edits. For an arbitrary SVG without embedded node geometry, perform the visible fit review explicitly rather than assuming automatic reflow occurred.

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

## 5. Verify mechanically, scientifically, and visually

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

Then complete the non-mechanical checks:

1. **Source review**: for every edge, read the original source again and record acting entity, affected entity, relation, direction, expected marker, and observed marker. Explicitly check every reverse-direction and bidirectional edge. Confirm all group parent/child relations and every numeric/unit annotation. Any mismatch blocks a `passed` scientific result even if the mechanical report passes.
2. **Visible output review**: open the actual PNG and a rasterized PDF at final display size. Inspect entity spelling, marker tips/T-bars, line crossings, erroneous connections, label clipping/overlap, edge-label association, CJK/Greek/subscript glyphs, panel labels, legend entries, color discriminability, and required dimensions.
3. **Blind grouped-figure review**: for a figure with groups, cross-group edges, or a long edited label, give an independent reader only the exported PNG—not the job, source notes, SVG, or answer key. Ask for every node's innermost group, every edge's start/end and marker, each edge label's associated relation, and the complete edited label. Record wrong or uncertain readings and revise the layout; do not count the review as passed until these observations agree with the separately retained answer key.
4. **Edit review**: verify that only the intended label changed; non-text geometry, IDs, other labels, and relation markers remain unchanged; any new tspans are confined to the edited label; the complete raw label is present in the embedded job and visible without clipping in the regenerated PNG/PDF. Retain the actual operation and before/after evidence in change records.
5. Record actual render engine/version, runtime, fonts, export parameters, checks, failures, warnings, manual rework, and blind-reader observations. Do not convert an unrun visual inspection into `passed`.

## 6. Finish `result.json`

Populate **all original `output_contract` fields** and `case_id` with actual relative paths and required types. Ensure every referenced file exists under `/app/output`. Include source identifiers, versions/hashes, precise locators, element mappings, manual changes, and export checks in the contract's corresponding fields.

Use `partial` whenever a required editable source, export, source review, synchronized edit, or visual inspection remains unresolved. Separate missing material, source ambiguity, and failed operations in status/uncertainty fields. Do not fabricate values to make the schema look complete. Mechanical `passed` means only that the listed deterministic checks passed; the final case status must also reflect scientific and visual review.

## 7. Minimal synthetic calling example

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

## 8. Dependencies, limits, and failure handling

The generator/editor uses Python 3.10+ and the standard library. Complete PNG/PDF export requires CairoSVG 2.x or a headless Chromium/Chrome/Edge browser. PNG pixel inspection uses Pillow when available. `pdftotext` and `pdffonts` are used when present for text synchronization and font-embedding checks; absence is reported rather than silently treated as success. Discover and record the actual available tools and fonts. Install dependencies only when the runtime permits.

The script does not perform OCR, choose biological relations, prove causality, infer missing labels, or convert a flattened image into an editable scientific source. Those steps require actual source inspection and the supplied environment tools. Unsupported relation semantics must remain unresolved or be manually represented with an equally explicit, source-reviewed grammar; never coerce them into activation.

Preserve partial outputs early. If rendering fails, retain the editable SVG and audit records, report the exact renderer error, and use an available official renderer rather than repeatedly retrying the same failed strategy. If the source is ambiguous, mark only the affected scientific fields unresolved and do not silently substitute a plausible mechanism.
