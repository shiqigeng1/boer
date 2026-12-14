---
name: sourcebound-setup-routes
description: Draw or edit research apparatus, instrument connections, process flows and technical routes from supplied scientific materials. Create layered editable SVG and real PNG/PDF exports with port, step, evidence and change checks. Use for source-bound schematics and workflow edits, including paired setup and method views.
---

# From experimental records to editable figures

Start with the requested figure and the supplied primary sources. Do not infer the experiment from a label, template or typical lab setup. Follow the actual output language, file names, references, layout, page size and work order.

## Read and save early

Read /input/case.json, task.md and the actual referenced files. Inspect output_contract including nested fields, types, constraints and any required before/after pair. Work in /app/work. Create /app/output/result.json early with the actual case_id, all requested fields, an honest incomplete status and known limitations. Update it after each successful export. Keep scratch data out of /app/output. The runtime has 64 requests and 900 s. Aim to have the first editable artifact in the first third. Never spend the budget on installing a drawing stack.

```sh
D=/skills/weekly-skill/scripts
mkdir -p /app/work /app/output
ls -la /input
cat /input/case.json
```

For PDFs read methods and figure captions with pdftotext -layout, then render relevant pages with pdftoppm to check signs, subscripts, labels and arrows. For an existing SVG inspect IDs, transforms, groups, marker endpoints, dimensions, raster dependencies and editable text first. For a table inspect headers, units, actual values and missing codes. Resolve conflicts using the work order and cited version. Log missing inputs, ambiguous evidence and failed operations separately.

## Decide what to show

Write a short evidence table before drawing. Give each finding a stable ID and document/page/section, panel, row or JSON pointer. Keep independent expected endpoints separate from layout decisions.

- **Assembly**. List instances, counts, containment, physical contacts, interface names and positions. Distinguish a unit's external port from a detector inside it. Use named logical anchors when no real pin is specified. Do not invent equipment, terminals, dimensions or a direction for a mechanical attachment.
- **Flow**. For each wire record from.port, to.port, carrier, direction and label. Trace material, light, power and data separately. State where the carrier changes. Follow each measurement to the documented collection or reporting endpoint. Do not silently connect every input to every output. Mark unreadable or unresolved edges in uncertainty and omit unsupported geometry.
- **Procedure**. Record actions with input, component, condition, output and next action. Preserve quantities, units, stage goals, controls, reference vs sample, alternative vs parallel branches, joins, returns and their stopping rules. A preparatory blank does not imply a simultaneous second instrument. Distinguish required settings from examples, recommendations and measured results.
- Draw only the needed view. When both assembly and order matter, show complementary views using the same IDs and shared names. A procedural arrow is never proof of a pipe. For an apparatus with strict spatial constraints use explicit geometry. Prefer a directly labelled schematic with restrained line keys over an inventory or long prose in boxes. Preserve requested source numbering, aspect and visual encodings.

## Choose one entry

**New figure, compact layout**. For a linear apparatus, fork/join method, unequal branch lengths, a single conditional return or a combined plate, read [the scene interface and complete example](references/scene.md). Write one compact scene. Omit unused parts or steps. Bind all repeated names with {ID}. Supply expect from the independent table, particularly for similar ports. Set lang to zh for Chinese. Give every branch a short, source-backed label where it matters. In the receiving action state whether it needs both inputs or just one. Show where a retry ends and what triggers it. Include a visible label for the successful exit. Never add intermediate operations solely to align columns. The compiler reserves empty lanes for bypasses, wraps long actions and sizes steps before routing. Run from a shell where D points at the scripts directory.

```sh
python -B "$D/plate.py" /app/work/scene.json --out /app/output --stem figure
```

Run a separate readback on the actual file after any revision. Check its output against the primary evidence table, especially each arm of an asymmetric fork, each input of a join, and the exact re-entry point. A missing arrow cannot be inferred from proximity. Save the report in work if needed.

```sh
python -B "$D/plate.py" /app/output/figure.scene.json --check-svg /app/output/figure.svg
```

The generation command emits figure.svg, figure.png, figure.pdf, figure.scene.json and figure.audit.json. Preserve the scene as an editable source alongside the SVG. Audit status needs_review prompts the separate checks below. For a requested synchronized rename use the literal old name, new name, cited work-order ref and reason. Keep an unmodified copy.

```sh
python -B "$D/plate.py" /app/output/figure.scene.json --out /app/output/revised \
  --before /app/output/figure.svg --edit /app/work/patch.json
```

**Free layout or existing SVG**. Read [job and operation formats](references/job-format.md). Use diagram_tool.py for precise port faces, optical paths, fixed positions, complex branching/recycling, stage groups, annotations, module movement or third-party SVG edits. Start with explicit coordinates for fixed spatial relationships. Use expected_connections, port flow_kinds/io, sequences and expected_terminal_traces where supported. Set sequence:false on unrelated connections. Choose a route with clear gaps and use waypoints for crowded edges.

```sh
python -B "$D/diagram_tool.py" render --job /app/work/drawing.json --out /app/output
python -B "$D/diagram_tool.py" verify --provenance /app/output/diagram.provenance.json --out /app/output/check.json
```

For a supplied source, preserve its bytes and hash. Capture its unmodified preview for comparison. For a text-only change to a complex document go straight to the operations format in section 5, without creating a new job. For a shared term, inventory the affected and protected IDs separately. Distinguish a label from a matching legend, ID, note, or unchanged historical value. If the style comes from CSS, check the computed appearance, since a presentation attribute might have no effect. Edit the actual source on a copy. Select each target by verified unique ID and expected old text. Do not redraw an unrelated replacement. With operations JSON from the reference, run only the requested edit (substitute the actual source path).

```sh
python -B "$D/diagram_tool.py" edit --source /input/source.svg --operations /app/work/ops.json --out /app/output/revised --stem changed
```

Canonical free-layout moves reattach incident paths and leaders. Inspect every endpoint after movement and compare unaffected paths. For arbitrary SVG only leaf text and explicit safe style properties are supported. Preserve sibling spans and check inherited CSS. Use a targeted native edit for other objects, keep layers, styles and IDs, and verify the XML/object diff against an allowlist. Use the original editor format for non-SVG source work. A flattened image cannot provide original objects. Disclose a reconstruction and any unsupported edit. If only a demonstration of editability is needed, do it on a separate copy, labelled as a test. Keep the requested figure intact.

## Check what a reader actually receives

1. Reopen SVG, PNG and PDF. Render the PDF independently with pdftoppm. Check physical size, DPI, RGB or requested profile, embedded fonts (pdffonts), real glyphs, line ends, label widths and stray overlaps at intended size. Make sure ports, crossings, reference marks, legends and arrowheads survive export. Both renderers use approximate string widths. Widen, re-route or abbreviate faithfully and re-export after a defect.
2. Without looking at the input, read back each channel and operation from the preview. Then check the reconstructed tuples against the primary page. Compare actual endpoints, split/join and loop conditions, control vs specimen, direction, numbers and final result. Confirm that line styles and colors denote the same thing everywhere. Record differences, corrections, checks actually performed and remaining doubts. A tool pass cannot establish scientific truth.
3. Re-render the **edited** scene/job to /app/work/replay with matching DPI. Compare live text by ID, all port pairs, paths, marker directions, untargeted shapes and pixels against the delivered edit. Check expected changes happened everywhere requested and nowhere else. For an external original, compare before/after XML plus rendered diff, and retain the exact operations for replay.
4. Complete the actual result.json contract. Link real output-relative paths, versions, source hashes and element locators, encoding, checks, changes, human-confirmation needs and uncertainty in the requested fields. Use partial for missing requirements. Never claim a visual check you could not run. Run the read-only checker below and compare every field with the original specification manually. It checks common top-level contract shapes, likely output links, file signatures, known sidecar hashes and the wire geometry of saved plates. Review possible false alarms for source paths or free prose in unfamiliar contracts. Supply the actual result.json yourself. Do not replace it with a tool sidecar.

```sh
python -B "$D/contract.py" /input/case.json /app/output
```

## Runtime and scope

Bundled text code, version 1.4 (plate 1.1). Python 3.10+ standard library. The scripts in this package are bundled source. Keep all four scripts together. For real exports use an installed Chromium-family browser or CairoSVG 2.x. Auto tries the available browser first for font shaping and falls back to CairoSVG. Choose --renderer browser or --renderer cairosvg explicitly when needed. Pillow enables pixel and DPI metadata checks. Poppler enables page and font checks. Outside the supplied runtime install missing Python packages with pip if allowed, and install suitable fonts for the language. No model service, private file or network input is required. On renderer failure keep the editable source, use a working local renderer and log actual versions and limits. Do not fabricate previews. Never infer calibration, safety, causality or numerical results from topology.
