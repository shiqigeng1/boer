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

## Binding a table by key

For a full job, give each table its own source ID and key_column. Supply raw UTF-8 CSV or TSV with a header. This synthetic fragment maps a row whose link_id is E17 to an edge. Exact source fields are checked before the correction. Different conventions (aliases, unit conversions or reversed endpoint representation) require an explicit separately checked transformation.

```json
{"sources":[{"id":"channels","path":"channels.tsv","document":"connections","version":"2","key_column":"link_id"}],
 "edges":[{"id":"E17","source":"a","target":"b","relation":"signal","direction":"source_to_target",
 "source_ref":{"source_id":"channels","record_key":"E17","check":{"id":"link_id","source":"from","target":"to","relation":"kind"}}}]}
```

Use the same pattern for node and group tables, e.g. check label against the header for display text. The script captures the complete matched row, key, physical end line and file hash. Do not put sensitive columns in a public artifact. Reproduction jobs keep evidence and hashes, without local input paths. They reproduce a drawing offline. To revalidate a source use the original job with its actual files.

Record IDs are distinct from row offsets. Preserve record_key for cross-version joins. For non-tabular sources with persistent panel or claim IDs include the corresponding record_key alongside the usual locator and evidence. The tool cannot verify a hand-transcribed ID against an image. With unkeyed parallel prose an unchanged distinguishing caption or evidence is needed in both versions. Treat a failed match as a request to inspect the actual sources. No automatic fuzzy name matching is used. Explicit new source instructions override past edits.

## Nodes and containment

Node fields:

- `id`, `label`, `x`, `y`, `width`, `height`, `source_ref`;
- optional `parent`, `shape` (`rect`, `rounded_rect`, `ellipse`), `fill`, `stroke`, and `font_size`.

Group fields are `id`, `label`, `x`, `y`, `width`, `height`, `source_ref`, and optional `parent`, `fill`, and `stroke`.

Coordinates use SVG units and top-left rectangles. `parent` asserts both semantic containment and geometric inclusion. Nested groups are supported; cycles and children extending outside a parent are rejected. Do not add a `contains` edge.

## Live-text and edge-label layout

Generated node labels use the original node rectangle as an immutable text container. The renderer tries the largest font from the declared size down to 10 SVG units, wrapping at spaces before resorting to character-level splits for an unbroken identifier or CJK text. The reproduction job retains the raw label without inserted display newlines. A label that still cannot fit is rejected with an instruction to enlarge the node or use a shorter source-verified label; clipping is not an accepted fallback.

Edge labels use a single text fill so PDF selection does not repeat a stroked text layer. Placement considers the longest route segment, competing paths, earlier labels, canvas overflow, nodes and group borders. A distant label receives a thin dotted annotation leader. Inspect the final PNG to ensure the label and leader are associated with the intended edge.

Legend samples use the real marker direction, color and dash style. Use line_key to name styles and legend_label for a source-backed short relation name. Use distinct styles or explicit captions where color alone is ambiguous.

## Edge fields and scientific roles

Each edge requires:

- `id`, `source`, `target`, `relation`, `direction`, `source_ref`;
- optional `label`, `color`, `line_style` (`solid` or `dashed`), and `via` (`[[x, y], ...]`).

`source` and `target` are stable endpoint IDs, not permission to guess the biological direction. For `source_to_target`, the source is the acting entity and the marker is at the target. For `target_to_source`, the target is the acting entity and the marker is at the source. For `bidirectional`, both ends carry the relation marker. For `undirected`, neither end carries a marker.

Arrow and plain-line paths start at the source-node boundary and end at the target-node boundary. For inhibition, the final segment stops slightly outside the affected node so the T-bar remains visibly distinct from that node's border; its semantic endpoint is unchanged. Optional `via` points create explicit routed segments. Self-loops are rejected rather than assigned ambiguous geometry.

| `relation` | Allowed direction | Target/source-end encoding | Required caution |
| --- | --- | --- | --- |
| flow, sequence, signal, feedback | directed set | arrowhead | Preserve the exact kind, without implying biochemical activation. |
| activation | `source_to_target`, `target_to_source`, `bidirectional` | solid filled arrowhead | Use only for supported positive regulation. |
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

For grouped figures compare the image-only reading to the source. Record whether an independent reader was available.

File timestamps, changed hashes, or a JSON declaration alone do not prove that the exported figure visibly reflects the edit.
