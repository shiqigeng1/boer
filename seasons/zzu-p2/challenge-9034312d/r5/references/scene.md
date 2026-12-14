# Compact scene | plate.py 1.1

One UTF-8 JSON object. Omit unneeded views. Order in parts is physical layout. Order in steps breaks ties between **parallel** actions. Only arrows impose temporal order. The tool cannot decide what a source means.

## Small runnable example

Synthetic demonstration only. Put the following two lines in `note.txt` beside `scene.json`.

```text
The gauge sends data to the recorder input IN1. Read the gauge then log the result.
Editorial request: rename Gauge to Test gauge everywhere.
```

```json
{
 "case_id":"demo", "title":"Readout path",
 "sources":{"m":{"path":"note.txt","version":"1"}},
 "refs":{"r":["m","line 1"],"request":["m","line 2"]},
 "parts":{"G":["Gauge","", "", "r"], "R":["Recorder","", "", "r"]},
 "links":{"sig":["G.out","R.in","data","Reading","r"]},
 "pins":{"R.in":"IN1"},
 "steps":{"s":["Read {G}","","r"], "t":["Log result","Use {R}","r"]},
 "arrows":{"next":["s","t","","r"]},
 "expect":{"sig":["G.out","R.in","data"],"next":["s","t","order"]}
}
```

Save `patch.json` as `{"rename":"G","old":"Gauge","new":"Test gauge","ref":"request","reason":"Requested naming"}`.

```sh
python -B /skills/weekly-skill/scripts/plate.py scene.json --out initial
python -B /skills/weekly-skill/scripts/plate.py scene.json --out revised --before initial/figure.svg --edit patch.json
```

Illustrative output in revised/ is figure.svg, figure.png, figure.pdf, figure.scene.json and figure.audit.json with changes to name-G and action-s. The two wires and remaining text are unchanged. An export failure retains the source and an audit when available.

## Fields

Read the actual source figure as well as its text. Preserve the spatial order in parts, including right-to-left paths. When the source constrains orientation, add e.g. `"left_of":[["A","B","r"]]` for a cited left/right check on part IDs. The arrow still follows the order of the declared endpoints. Light source and detector symbols face along the named light path.

- `case_id`, `title`, `sources`, `refs` as above. Give each source a version when available. File paths are relative to the scene or absolute. Actual file bytes are hashed. For replay with missing originals a recorded digest is retained, which does not verify a missing file. Use precise locators including PDF page and section, panel, table row, or JSON pointer. Cite multiple sections in a locator for a composite statement. Do not use one vague locator for the entire plate.
- Short unique ASCII IDs starting with a letter, followed by letters, digits or underscore. No comments inside JSON. Use empty strings for omitted display text. Terms and part names are literal. Reference them with `{ID}` everywhere they recur, including operation, heading, condition, inline detail and note. Use `terms` for repeated conditions or outputs without a separate component, each value `[name,ref]`. A ref is a key in refs.
- `parts` maps IDs to `[name, detail, symbol, ref]`. Leave symbol empty for processes, software and unspecified objects. Available abstract symbols when justified are cell (optical cuvette), emitter, detector, display, vessel, probe, filter, pump. Symbols do not specify actual geometry or levels. `frames` optionally groups contiguous parts into a cited physical unit, e.g. `{"U":["Instrument",["G","R"],"r"]}` only if actually enclosed. Do not nest or overlap. An external signal can start at U.out instead of falsely attaching the cable to an internal component.
- `links` values are `[from.port,to.port,kind,short label,ref]`. Only adjacent parts or frame boundaries. Kinds light, data, material, power are directed. Use joint for nondirectional attachment only. Several different wires between neighbors get distinct lanes. Ports are logical diagram anchors, not claims about pinout. Use `pins` to display actual named interfaces, especially parallel channels. Keep each name short. Use the detailed tool for fixed sides/positions, bidirectional interfaces or branched physical topology.
- `steps` values are `[short action, detail, ref]`. Prefer verb + object, then condition, value, output or criterion. `arrows` values are `[earlier,later,condition or empty string,ref]`. A shared predecessor with two successor steps makes a fork. Supply both arcs into an actual join. Keep parallel branches in consistent order. An optional fifth field `"return"` marks a conditional loop to an earlier rank, with both endpoints on the same outside margin. For separate activities with no inferred dependency use independent:true. Numbers show topological layers. Preserve manuscript numbering in text when given. A shorter arm can connect straight to a later join. Empty lanes are routing space. No synthetic processing node is added. For multiple returns, crossed or very dense dependencies use the detailed tool. Increase width or shorten a tag if the arm is crowded. To allow a longer future name reserve space now using width, part_height and step_height.
- `expect` maps wire IDs to `[from.port,to.port,kind]` or `[step,step,order or return]`. Transcribe from the source before layout. Omitted checks are listed in without_independent_target. They are never independent evidence if copied from the graph. Verify measured units, real pin labels and whether the intended terminal is a physical detector, a collection program, or a reported result.
- `note` is optional `[text,ref]`. `uncertainty` is a list. `lang:"zh"` selects Chinese keys in the legend. `apparatus` and `procedure` override headings. Width in CSS pixels is a minimum (1200 default). part_height 174, step_height 108, dpi 180. Use part_height at least 180 with two-line names and symbols. Widen or shorten labels before reducing type. For exact page size choose the detailed tool. The default font stack includes Noto Sans CJK SC. Set font to an installed family supporting the actual language.
- The audit contains source mapping, dependencies, read-back edges, used line encodings, text and export metadata. A rename checks the actual before SVG against the scene and guards non-text geometry. It will reject stale unbound repeats. For a single mention change, edit only that field on a scene copy, compare SVG IDs/paths/text, log the change and keep both versions. To reproduce use the generated scene in a new output folder. Use the same fonts, renderer and DPI.

## Inspect a saved plate

Use `python -B /skills/weekly-skill/scripts/plate.py initial/figure.scene.json --check-svg initial/figure.svg`. The two example paths should read G.out to R.in by data, and s to t by order. For a split followed by unequal work, list the short branch's direct edge into the join. Do not label a branch with a step that the input never required.

- `measured_paths` lists actual SVG coordinates and contact faces. `procedure_graph` lists starts, terminals, forks, joins, connected components and a forward path that closes each conditional return. Compare the printed labels and each branch condition with the original. A graph by itself cannot show whether both incoming actions are mandatory.
- The reader accepts the native absolute M/L paths, checks boxes, pin positions, incoming and outgoing tangents, arrowhead definitions, crossings, spacing and the legend. It then compares the full rendered structure to a fresh build, including styles, transforms and text. A manually restyled or optimized SVG may fail this strict replay even if it looks the same. Keep that version separate. For a linked rename the authoritative editable source is the scene. A trusted scene can regenerate a damaged wire into a fresh folder, after checking that no other local changes would be lost.
- `independent:true` permits multiple disconnected workflows only when the source requires them. A condition and an actual forward path must exist for a return. If the workflow terminates on a decision, describe that outcome explicitly. Label alternatives and required joint inputs in the diagram. Unexplained return triggers, underspecified exits, numerical claims and scientific accuracy need human or model review.
