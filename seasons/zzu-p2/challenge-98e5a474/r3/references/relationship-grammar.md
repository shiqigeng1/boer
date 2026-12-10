# Relationship job and review grammar

## Job schema

The root fields are:

- `schema_version`: exactly `sourcebound-relationship-schematic/v1`;
- `case_id`: the actual case identifier;
- `title`: optional visible title;
- `output_stem`: optional safe filename stem, default `figure`;
- `canvas`: `width`, `height`, optional `font_family` and `background`;
- `sources`: declared source records with `id`, `document`, `version`, and optionally `path` and `sha256`;
- `groups`: zero or more containment regions;
- `nodes`: one or more editable entities;
- `edges`: zero or more source-bound relationships;
- `legend`: optional `show`, `x`, `y`, `width`, and `columns`;
- `uncertainty`: source- or interpretation-specific limitations.

A declared source `path` is resolved relative to the job file. When present, the script computes its SHA-256 and rejects a mismatch with a supplied hash. The reproduction job retains the computed hash but removes the path. Omitting a path does not authorize inventing a source observation; initial case work should hash the actual input.

Every node, group, and edge has a stable ID matching `[A-Za-z][A-Za-z0-9_.-]{0,79}` and this provenance object:

```json
{
  "source_id": "declared-source-id",
  "locator": "physical page 3, figure 3a, upper-right edge",
  "evidence": "Exact source excerpt, or an explicitly visual observation of this region"
}
```

Do not write quotation marks around a visual paraphrase or an OCR reading that has not been checked against the original.

## Nodes and containment

Node fields:

- `id`, `label`, `x`, `y`, `width`, `height`, `source_ref`;
- optional `parent`, `shape` (`rect`, `rounded_rect`, `ellipse`), `fill`, `stroke`, and `font_size`.

Group fields are `id`, `label`, `x`, `y`, `width`, `height`, `source_ref`, and optional `parent`, `fill`, and `stroke`.

Coordinates use SVG units and top-left rectangles. `parent` asserts both semantic containment and geometric inclusion. Nested groups are supported; cycles and children extending outside a parent are rejected. Do not add a `contains` edge.

## Live-text and edge-label layout

Generated node labels use the original node rectangle as an immutable text container. The renderer tries the largest font from the declared size down to 10 SVG units, wrapping at spaces before resorting to character-level splits for an unbroken identifier or CJK text. The reproduction job retains the raw label without inserted display newlines. A label that still cannot fit is rejected with an instruction to enlarge the node or use a shorter source-verified label; clipping is not an accepted fallback.

Edge labels are live text with a light halo. Their position is selected from deterministic candidates around the longest route segment, with penalties for canvas overflow, node overlap, and group-border crossings. A distant label receives a thin dotted leader to its own edge. The leader is an annotation guide, not an additional scientific relation. Inspect the final PNG to ensure the label and leader are associated with the intended edge.

Legend entries are keyed by relation, direction, and line style. Solid and dashed edges sharing a relation/direction receive separate samples and explicit `(solid)` / `(dashed)` text. Direction phrases describe semantics, not canvas orientation: `source_to_target` is written as `source → target` even when the visible route goes upward, downward, or diagonally. Do not reintroduce global `left to right` / `right to left` claims from endpoint order alone. Crossing hops are visual conventions rather than scientific relation entries; their limited size and absence of a separate hop-symbol legend entry require full-size visual review.

## Edge fields and scientific roles

Each edge requires:

- `id`, `source`, `target`, `relation`, `direction`, `source_ref`;
- optional `label`, `color`, `line_style` (`solid` or `dashed`), and `via` (`[[x, y], ...]`).

`source` and `target` are stable endpoint IDs, not permission to guess the biological direction. For `source_to_target`, the source is the acting entity and the marker is at the target. For `target_to_source`, the target is the acting entity and the marker is at the source. For `bidirectional`, both ends carry the relation marker. For `undirected`, neither end carries a marker.

Arrow and plain-line paths start at the source-node boundary and end at the target-node boundary. For inhibition, the final segment stops slightly outside the affected node so the T-bar remains visibly distinct from that node's border; its semantic endpoint is unchanged. Optional `via` points create explicit routed segments. Self-loops are rejected rather than assigned ambiguous geometry.

| `relation` | Allowed direction | Target/source-end encoding | Required caution |
| --- | --- | --- | --- |
| `activation` | `source_to_target`, `target_to_source`, `bidirectional` | solid filled arrowhead | Use only for supported positive regulation. |
| `inhibition` | same directed set | perpendicular T-bar | Do not substitute an arrowhead. |
| `binding` | `undirected` | plain line | Requires supported binding, not co-occurrence alone. |
| `association` | `undirected` | plain line | Do not imply direct physical binding unless stated. |
| `regulation` | directed set | arrowhead plus mandatory visible label | Label the supported relation and do not imply an unknown sign. |
| `translocation` | directed set | arrowhead | Target is the destination entity; represent compartments with groups. |
| `conversion` | directed set | arrowhead | Preserve reactant/product direction. |
| `production` | directed set | arrowhead | Do not infer production from correlation. |
| `degradation` | directed set | arrowhead | Ensure the target semantics match the source statement. |
| `modification` | directed set | arrowhead plus mandatory visible label | Name the actual modification; do not invent phosphate or other groups. |
| `catalysis` | directed set | arrowhead plus mandatory visible label | Distinguish catalysis from activation of the catalyst. |

Unknown relation names fail closed. A generic arrow is not a neutral substitute for an unresolved scientific relationship.

## Structural-edit operation grammar

`graph_editor.py` accepts a root `case_id`, optional `source_version` and `uncertainty`, and a non-empty `operations` list. Each operation has a `match` containing exactly one selector (`id` or `text_exact`), a `source_ref` with nonempty `document` and `locator`, and a `reason`. Structural workorders should use stable IDs; text selectors must resolve to exactly one generated node label.

| `op` | Exact target | Additional fields | Invariants |
| --- | --- | --- | --- |
| `move_node` | `node-<node_id>` group | exactly one of `by: {dx, dy}` or `to: {x, y}` | Nonzero finite translation; size, shape, parent, label and scientific relations unchanged. |
| `reconnect_edge` | `edge-<edge_id>` group | new `source`, `target`, or both | New endpoints are declared distinct node IDs; at least one endpoint changes; relation, direction, line style and all other edges' endpoints unchanged. |
| `set_text` | `node-<node_id>-label` live text | nonempty `value` | Actual replacement, synchronized raw job label and live tspans; one operation per node label in a workorder. |

The source must contain a valid embedded `sourcebound-job` of schema `sourcebound-relationship-schematic/v1`. Before editing, generated SVG IDs must be unique; visible/generated labels, node/group geometry, paths, markers and metadata must agree with that job. Generic or flattened SVG and visible-text/metadata drift are rejected. Endpoint re-entry is tested against actual rectangle or ellipse geometry; moving an endpoint over an inherited via point fails rather than passing a bounding-box-only audit.

After all operations, the final job is validated again. Existing routes entering non-endpoint nodes are rerouted with a deterministic in-canvas visibility graph around rectangles expanded by a collision margin and a wider corner-routing margin. The provenance `obstacle_reroutes` records `edge_id`, `blocked_nonendpoint_nodes`, before/after `via`, and before/after complete route points. These are geometric changes, not new scientific relations. If a safe route cannot be found within five deterministic passes, the edit fails and requests explicit via adjustments.

## Branch, join, crossing, and preservation semantics

Edges sharing a declared source or target node are connected through that node; this is a genuine branch or join, not a mere crossing. Only proper interior intersections between routes without any shared endpoint receive cues. Each cue group under `layer-crossing-cues` records:

- `data-crossing-edges`: the two scientific edge IDs;
- `data-hop-edge`: the edge carrying the curved hop;
- `data-connected="false"`: the crossing is not a scientific connection;
- `data-x` and `data-y`: the original segment-intersection coordinates.

The crossing layer contains a straight background mask, restoration of the under-edge, a background halo along the actual curved arc, and the colored hop. The arc halo prevents the curve from creating a new visible intersection with the continuous under-edge. Dashed routes preferentially carry the hop when both have sufficient vertex clearance; otherwise the roles exchange. Crossings too close to both routes' vertices, cue centers less than 32 SVG units apart, and collinear overlaps fail closed. Endpoint touches and shared-node branches are not converted into crossings. The deterministic geometry of the complete cue layer, not only its metadata, is rechecked after serialization.

Structural preservation requires:

1. only explicitly reconnected edge endpoints differ from the original job;
2. relation, direction, source references and scientific edge identities remain intact;
3. unaffected edge groups and unmoved/unedited node groups are serialized-XML equivalent;
4. all other live text and raster-image count remain unchanged;
5. IDs outside generated crossing/legend layers are unique, with additions/removals limited to affected edge-label leaders;
6. no final route enters a non-endpoint node, and the legend matches final relation/direction/line-style combinations;
7. the embedded and standalone reproduction jobs carry final geometry and labels, while final PNG/PDF previews reflect the same edited SVG.

An original collinear overlap may be recorded as uncertified history only when the requested edit removes it; any overlap remaining in the edited topology still fails. Proper-crossing automation does not prove scientific correctness or eliminate the need for endpoint-touch, dense-marker, label-association, and full-size visual review.

## Two-pass edge review

Use one row per edge in `/app/work/source_edge_review.json` and retain the finalized review with the case evidence when the output contract permits:

```json
{
  "edge_id": "e2",
  "source_locator": "physical page 3, figure 3a",
  "acting_entity": "A",
  "affected_entity": "B",
  "relation": "inhibition",
  "json_source": "A",
  "json_target": "B",
  "direction": "source_to_target",
  "expected_target_end": "T-bar at B",
  "observed_svg": "edge-e2-path marker-end=url(#marker-e2-bar)",
  "observed_png": "distinct T-bar just outside B; no arrowhead at B",
  "source_match": true,
  "uncertainty": []
}
```

For `target_to_source`, `acting_entity` is the JSON `target` and the expected marker is at the JSON `source`. For `bidirectional`, record both ends. For `binding`/`association`, record that both ends are plain. A missing observed value means the review is incomplete, not passed.

## Synchronized label-edit review

A valid edit trial must demonstrate all of the following on the same retained files:

1. the selected original SVG `<text>` label differs from the replacement;
2. the edited SVG reparses and the target contains the new live text; display tspans may wrap the label, while whitespace-normalized text and the generated node's embedded raw job label both equal the requested replacement;
3. non-text geometry, element IDs, other visible text, relationship markers, and raster-image count are unchanged; new un-identified tspans occur only inside the edited target;
4. original and edited exports use the same renderer, canvas, and DPI;
5. edited PNG pixels differ in the label region and the complete new label is visibly present without clipping, node/group-border crossing, or connector occlusion;
6. edited PDF contains the new label when text extraction is available, and its fonts/export properties pass the requested checks; comparison ignores layout whitespace and applies Unicode NFKC plus only explicitly recorded renderer-specific compatibility folds (currently the observed Chromium NotoSansSC mapping `⻓` → `长`), while unresolved mismatches still fail;
7. provenance records old/new raw text, display lines, fitted font size/bounds, selector, source locator, reason, hashes, renderer, and unresolved limitations.

For grouped or cross-group figures, an independent reader must inspect only the exported PNG and report node group membership, edge directions/markers, and edge-label association against a separately retained answer key. Mechanical checks do not detect every misleading visual association.

File timestamps, changed hashes, or a JSON declaration alone do not prove that the exported figure visibly reflects the edit.
