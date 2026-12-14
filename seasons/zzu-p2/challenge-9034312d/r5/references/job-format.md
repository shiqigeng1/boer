# Job and edit format

## 1. Source-bound job

`diagram_tool.py render` accepts UTF-8 JSON with `schema_version: sourcebound-setup-route-job/v1`. Use this mode for fine layout, exact ports, complex recycling or preserving edits. The minimal job below needs your own source file. Add "expected_connections" next to "edges" for independent port-pair checks read from the rendered SVG. Each row is keyed by edge ID, for example
```json
{"feed_to_reactor":["feed","out","material","reactor","in","forward"]}
```
Supply the source table independently before drawing. Use "" for an omitted port. Document IDs must resolve in sources. Only sequencing edges count towards sequence reachability. Edits preserve the original job DPI unless overridden. A canonical text edit may also target a group, legend, heading or named port label. A generic SVG text edit needs a leaf text or tspan with a unique ID. Use "old" for exact original text. Generic SVG editing preserves XML elements and attributes semantically, with possible XML reserialization. Keep sibling spans intact.

Minimal structure:

```json
{
  "schema_version": "sourcebound-setup-route-job/v1",
  "case_id": "actual-case-id",
  "source_version": "actual-source-version",
  "title": "Actual figure title",
  "output_stem": "diagram",
  "canvas": {"width": 1200, "height": 800, "margin": 36},
  "export": {"dpi": 300, "renderer": "auto"},
  "sources": [
    {"id": "methods", "path": "actual-methods.md", "version": "v1"}
  ],
  "nodes": [
    {
      "id": "feed", "label": "Feed reservoir", "kind": "source",
      "shape": "cylinder", "x": 80, "y": 180, "w": 150, "h": 80,
      "step": 1,
      "ports": {"out": {"side": "E", "offset": 0.5}},
      "source_ref": {"document": "methods", "locator": "paragraph 2, sentence 1"}
    },
    {
      "id": "reactor", "label": "Reactor", "kind": "apparatus",
      "shape": "rounded", "x": 400, "y": 180, "w": 170, "h": 90,
      "step": 2,
      "ports": {"in": {"side": "W"}, "out": {"side": "E"}},
      "source_ref": {"document": "methods", "locator": "paragraph 2, sentence 2"}
    }
  ],
  "edges": [
    {
      "id": "feed_to_reactor", "source": "feed", "target": "reactor",
      "source_port": "out", "target_port": "in", "kind": "material",
      "direction": "forward", "route": "orthogonal", "label": "feed",
      "source_ref": {"document": "methods", "locator": "paragraph 2, sentences 1–2"}
    }
  ]
}
```

Every critical node, edge, annotation, stage group, and declared sequence needs `source_ref.document` and `source_ref.locator`. A document ID should resolve in `sources`; use a page, paragraph, table row, JSON pointer, or other precise locator. If a source path is available relative to the job, the tool calculates its SHA-256 and checks any supplied hash. A self-contained reproduce job may retain a recorded hash when the original source is no longer beside the job.

Do not invent an interface or direction to make a graph connected. For an unresolved relation, retain it in the uncertainty ledger, use `direction: none` only if the source truly supports a nondirectional association, and mark the case partial when the missing relation affects the requested result.

## 2. Nodes, ports, and layout

- IDs are unique across nodes, edges, annotations, and groups. Stable IDs are used in SVG and provenance mappings.
- Shapes: `rect`, `rounded`, `terminator`, `diamond`, `ellipse`, `cylinder`, `junction`, and `beamsplitter`. A beamsplitter is an editable square plus diagonal split plane; its label is placed outside the small symbol and its four faces still use explicit named ports.
- Kinds `split`, `join`, and `decision` receive structural checks. A split needs at least one input and two outputs; a join needs at least two inputs and one output; a decision needs at least two outputs. Use explicit junction nodes for branch/merge semantics rather than allowing ambiguous line crossings.
- Coordinates are SVG units with `(x,y)` at the node top-left. `w` and `h` are dimensions. All nodes must be inside the canvas.
- A named port has `side: N|E|S|W`, normalized `offset` in `[0,1]`, and an optional short label. Edges naming a nonexistent port fail.
- Optional `flow_kinds` is a nonempty list of allowed edge kinds, and optional `io` is `in`, `out`, or `both`. Declare these only when the source supports them. `port_flow_contract` rejects an edge kind outside either endpoint's list; `port_io_contract` rejects an edge direction inconsistent with either endpoint's role. For `direction: both`, both endpoint roles must be `both`; for `direction: none`, no directional I/O failure is imposed.
- Optional `label_inside: true` places a dense port label just inside the node instead of outside it; `label_width` controls its wrap width. Neither changes the port coordinate or connection semantics.
- If an edge omits a port, the tool selects a facing side from node centers. Name ports explicitly whenever the source specifies an interface or when several branches could be confused.
- Either all nodes have `x/y`, or none do. With no coordinates, `layout: {"direction":"LR","rank_gap":100,"lane_gap":50}` computes ranks from the acyclic main graph. `TB` is also supported. Mark a return edge as `kind: recycle`; other cycles need explicit positions and routing.
- `groups` adds source-bound stage backgrounds with `id`, `label`, `x`, `y`, `w`, `h`, and `source_ref`.

## 3. Edges, order, and flow encoding

Built-in flow kinds are `material`, `energy`, `information`, `recycle`, `waste`, `dependency`, and `association`. The default palette is color-vision-deficiency-aware, but kind is also encoded by dash pattern; do not rely on color alone. Override styles with `style` or a job-relative `style_path`.

- `direction`: `forward`, `both`, or `none`. A forward connector starts at the source port and ends with an arrow at the target port.
- `route`: `orthogonal`, `direct`, or `waypoints`. Waypoints are absolute SVG coordinates `[x,y]`; explicit endpoints still come from current node ports.
- `label_t` selects fractional path length and `label_offset` the preferred normal displacement. If the preferred label box intersects a node, the renderer searches a bounded set of nearby tangent/normal displacements. Inspect label-to-edge proximity after every layout change.
- `step` on nodes supports source-defined numbering. On ordinary forward edges, numeric target steps must exceed source steps. A recycle edge is exempt. For another documented exception, set `allow_step_decrease: true` and explain it. Set `sequence: false` for a nonprocess association that should not impose step order.
- `sequences` records source-defined ordered paths: `{ "id":"main", "nodes":["a","b","c"], "source_ref":{...} }`. Each consecutive pair must have a directed path through the main graph. Parallel branches may share a step number when the source does so.
- `legend` has `title`, `x`, `y`, `w`, and `items: [{"kind":"material","label":"process material"}]`.
- `expected_terminal_traces` declares reader-checkable routes: `{ "id":"temperature_record", "from":"sensor", "terminal":"recorder", "flow_kind":"information", "first_edge":"sensor_to_se1", "last_edge":"logger_to_pc", "require_unique_last_edge":true, "source_ref":{...} }`. `flow_kind` is optional and restricts traversal to that edge kind; `first_edge` is optional and distinguishes a channel before a shared downstream path. `last_edge` identifies the required terminal connection. The tool enumerates simple directed paths (up to 128 per expectation) and requires at least one path satisfying the declaration. With `require_unique_last_edge`, an additional path within the same first-edge/flow scope that enters through another final edge fails. Paths belonging to another declared first edge or flow kind are reported separately rather than treated as intrusions. This supports both recombination and shared loggers: several arms or channels may reach one terminal while each retains its own required route.

The verifier checks connector endpoints, full path geometry, arrow marker references, direction and triangle definitions, first/last-segment direction relative to the source/target face, declared port flow/I/O contracts, live labels, wrapped-label boxes, channel-specific terminal paths, and crossings through unrelated nodes. Proper crossings between connectors away from shared endpoints become semantic warnings for review. These checks cannot infer whether the source intended a connection, determine electrical behavior, or compute optical phase.

## 4. Annotations and leaders

```json
{
  "id": "condition-note",
  "text": "Source-verified condition",
  "x": 700, "y": 80, "w": 220, "h": 56,
  "anchor_node": "reactor",
  "anchor_port": "optional-named-port",
  "follow_node": false,
  "source_ref": {"document": "methods", "locator": "paragraph 3"}
}
```

With `follow_node: false`, the note box remains fixed and its leader is recalculated after node movement. With `true`, the box moves by the same delta and the leader is recalculated. Without a named `anchor_port`, the nearest node side is selected.

## 5. Move and source-preserving edit operations

`diagram_tool.py edit` accepts `case_id`, `source_version`, `operations`, and `uncertainty`. Every operation requires a concrete `source_ref` and `reason`.

Canonical SVG produced by this tool supports `move_node`, `set_text`, and `set_style`:

```json
{
  "case_id": "actual-case-id",
  "source_version": "actual-source-version",
  "operations": [
    {
      "op": "move_node", "node": "reactor", "dx": 80, "dy": 70,
      "source_ref": {"document": "task", "locator": "requested layout change"},
      "reason": "Apply the requested nonsemantic layout change."
    },
    {
      "op": "set_text", "match": {"id": "node-reactor-label"},
      "value": "Source-verified replacement",
      "source_ref": {"document": "methods", "locator": "paragraph 2"},
      "reason": "Match the primary-source terminology."
    },
    {
      "op": "set_style", "match": {"id": "node-reactor-shape"},
      "properties": {"fill": "#EAF3F8", "stroke": "#0072B2"},
      "source_ref": {"document": "task", "locator": "style requirement"},
      "reason": "Apply the requested visual encoding."
    }
  ],
  "uncertainty": []
}
```

A move uses `dx/dy`, or absolute `x/y`. Node labels and port markers inside the node group move with it. Incident connectors, arrow endpoints, edge labels, and annotation leaders are recomputed. Unrelated connector path data must remain unchanged. Original element IDs and raster-image count are checked.

Canonical `set_text` updates the embedded job and re-wraps the edited label into tspans: Latin words remain intact where the frame permits, CJK text wraps per character, and an edge-label background rectangle is resized. The editor also re-evaluates edge-label positions after moves. `node_label_layout` checks line structure, estimated width, available node height, and canvas bounds; `edge_label_layout` checks text, wrapping, background-box dimensions, and canvas bounds. An unreadable label therefore produces `partial` rather than a false pass. Font metrics are estimates and do not replace PNG/PDF inspection.

For an existing noncanonical SVG, only `set_text` and `set_style` are supported. A four-value `viewBox` is required for sized exports. Generic `move_node` fails because the tool cannot infer arbitrary SVG grouping or connector semantics. Rebuilding such a figure is a **reconstruction**, not a source-preserving edit; retain the original and disclose the distinction. Office or raster sources need the appropriate native editor and cannot be converted into a genuinely editable drawing by this script alone.

## 6. Generated files and verification

A render creates:

- `<stem>.svg`: layered vectors and live text, stable node/edge/annotation IDs, embedded normalized job metadata;
- `<stem>.png`: real raster export at requested DPI and expected pixel dimensions;
- `<stem>.pdf`: real one-page vector/PDF preview with page-size check when `pdfinfo` is available;
- `<stem>.reproduce.job.json`: normalized job with inline style and source hashes;
- `<stem>.provenance.json`: source ledger, element mappings, changes, uncertainties, export engine/version, artifact hashes;
- `<stem>.render_report.json`: structural, geometry, wrapped-label, terminal-path, artifact, PNG, PDF, and available font checks;
- `<stem>.trace_report.json` when `expected_terminal_traces` is nonempty: every matching source-to-terminal path, optional flow kind and first edge, final edge, path count, unexpected-entry count, other-first-edge path count, truncation flag, and reader-readable route strings.

An edit creates the same artifact family for the edited stem, with operation-level changes and `move_regression` in its render report. Run `verify` into a separate report path. The independent command reopens retained artifacts and recomputes geometry and terminal paths from current SVG node positions and the embedded job; it does not trust a previous `passed` declaration.

PNG checking uses Pillow when available. `pdfinfo` and `pdffonts` are used when installed. Missing inspection tools are recorded rather than replaced with claims. RGB is recorded; no CMYK conversion is implied. Mechanical checks do not establish scientific correctness, label aesthetics, or glyph completeness.

## Reopening a supplied drawing

Save the source unchanged. A generic edit checks the parsed tree against only the listed leaf-text and style changes after writing, including unnamed siblings. See `source_preservation.xml_matches_allowed_operations` in the provenance file. This is not byte equality. XML namespace prefixes, declarations, processing instructions and formatting may change. Preserve the original format manually when those are significant. Attribute edits cannot override every stylesheet. Reopen the result and verify both the target and protected areas. Use the original plus operations for replay. Only a generated free-layout diagram has a reproduce job.
