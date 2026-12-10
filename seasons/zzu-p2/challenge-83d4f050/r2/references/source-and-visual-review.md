# Source, edit, and visual review checklist

Complete this review against actual case materials and actual retained exports. A CLI `passed` report covers mechanical structure only. Record unmet items in the original result's status/uncertainty fields rather than silently treating the artifact as finished.

## 1. Material and contract

- [ ] `/input/case.json`, task instructions and each named attachment were opened, not inferred from names or domain labels.
- [ ] Input versions/hashes and the level of access (full article, excerpt, abstract, figure or table) are recorded.
- [ ] Locators point to a physical source page/region/line/record. DOI/URL metadata identifies the same work. No page, volume, DOI, tool version or resource ID was supplied from memory.
- [ ] `result.json` keeps every original `output_contract` field and required type, plus the true `case_id`. All referenced paths resolve under `/app/output`.

## 2. Node-by-node source check

For each `pathway.nodes.tsv` row:

- [ ] Display spelling and entity type match the original: gene/protein/complex/family/molecule/process/cell type are not interchanged.
- [ ] Original species, historical typography and capitalization are retained or a sourced normalization is logged. Gene/protein typography follows the source/workorder rather than guessed species rules.
- [ ] Complex membership or family expansion was not invented. State nodes are justified by actual modifications/localization.
- [ ] Compartment is supported by separate localization evidence. Transmembrane or nuclear placement is not inferred from the protein's familiar name.
- [ ] Unresolved localization is visibly unresolved and does not imply colocalization.
- [ ] `node_id` matches the semantic SVG ID, and displayed source evidence resolves to registered, versioned materials.

## 3. Edge-by-edge adjudication

For each `pathway.edges.tsv` row, read its cited evidence and actual SVG/PNG edge:

- [ ] Each edge has an explicit `claim_status`: an observation is not promoted to causal direction, supported direction is scoped to the actual perturbation/measurement rather than proof of direct contact, and an author hypothesis has unresolved existence without losing its proposed direction.
- [ ] Source and target node IDs are the material's actual ordered endpoints; the arrow was not inferred from left-to-right layout or sentence order.
- [ ] The visible class prefix and line style agree with `edges.tsv`: `[AUTHOR HYPOTHESIS]` uses a long-dash open direction (or a qualified non-directional proposal), not an established filled arrow/T-bar. Exact source locator and preserved hedge are present in the evidence record.
- [ ] Relation is what the evidence states: activation, inhibition, binding, modification, recruitment, transport, degradation, regulation etc. are not conflated.
- [ ] Activation has a directed arrow, inhibition a terminal bar, binding an undirected line without an activation or unresolved marker, and modifications/transports have explicit labels and directions.
- [ ] No extra phosphorylation/ubiquitination, physical directness, magnitude, localization or target-function claim was introduced by simplifying the original statement.
- [ ] Experimental/author qualifiers (in vitro, in vivo inference, cell/condition/time/species, author proposal) remain attached to the claim.
- [ ] Unknown direction/relation/existence receives no confident directional arrow. Unknown sign is not represented as either activation or inhibition. Unknown directness is not falsely represented as physical binding.
- [ ] Parallel branches and feedback loops are all present; no cycle was removed to make layout convenient. Each parallel edge has a separate visible registry ID/source ID and ledger entry.
- [ ] Negative/absence phrases are limited to the reported condition. Important non-edges are logged under `omissions`, not converted into activations or universal inhibitory relations.
- [ ] If materials conflict, the conflict is preserved. If a requested relationship is unsupported, it is identified and not drawn as settled.

A concise review table in the work notes can use these columns:

| edge_id | verbatim evidence/locator | ordered source→target | `claim_status` | semantic relation | directness/conditions | unresolved | SVG/PNG/PDF matches | disposition |
|---|---|---|---|---|---|---|---|---|

Do not mark the last two columns complete without inspecting the relevant pixels.

## 4. Legends and data

- [ ] Every color, size, width and shape that carries scientific meaning appears in the legend and corresponds to the actual artist.
- [ ] Raw values, units, category/threshold definitions and source locators agree with each node; no fabricated normalization or significance was added.
- [ ] Default gene/protein/complex styles are labeled as defaults when a data mapping overrides their fill.
- [ ] Multiple mappings for one node describe different visual channels, not two contradictory values in one channel.
- [ ] Unresolved-value styles are not the same as confident activation/inhibition or known quantitative categories.

## 5. Editable source and modification audit

- [ ] SVG reparses; live text and vector shapes remain, semantic layers/IDs exist, and no raster image replaced editable content. Edge labels and their backgrounds sit in `layer-edge-labels` above entity fills, rather than being hidden beneath `layer-entities`; connector paths remain under the nodes.
- [ ] A real user can select/change a label and re-export. `svg_edit.py` operations had exact selectors/cardinality, source locators and explicit reasons.
- [ ] Edit report shows unchanged geometry and element IDs, unchanged raster count, original/output hashes, and all old/new values. No unsupported relationship edit was hidden as a style edit.
- [ ] Rebuilt raster/flattened content is labeled reconstruction; arbitrary SVG path changes were not called source-preserving edits. Office/draw.io work retains native objects through a suitable actual runtime editor.
- [ ] Modification and source ledgers were updated together with the visible label/style. Original inputs were not overwritten.

## 6. Rendered outputs

- [ ] Actual PNG (and any edited PNG) is opened at delivery size, not merely checked for file existence.
- [ ] Actual final PDF is rasterized separately and that page is opened. Page count/dimensions are recorded when required by the case.
- [ ] All labels, uncertainty statements, arrows/bars, compartment names and legend items are readable; no clipping, overlap, missing glyph or ambiguous hidden endpoint remains.
- [ ] PNG dimensions/DPI and content match the contract; PDF/PNG/SVG depict the same review version. RGB/RGBA is not misreported as CMYK.
- [ ] Independent `verify` passes and the generated and independent reports agree on substantive checks. Remaining warnings are visible in the result with their consequence.

## 7. Honest completion decision

Distinguish:

- **missing material** — required source/input is absent;
- **unresolved source ambiguity** — supplied material cannot settle a specific label, direction, sign, relation, localization or value;
- **operation/render failure** — attempted parsing/editing/export/font/render operation failed;
- **completed with checks** — required original fields, editable artifact, real exports, evidence chain, scientific comparison and visual inspection are all satisfied.

Assign the contract's required status vocabulary accordingly. Preserve partial results and diagnostics; never claim scientific correctness, a successful export, performed OCR, preinstalled software, a benchmark gain, or a complete source review that did not occur.
