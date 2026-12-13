# Evidence-bound pathway job reference

Schema: `evidencebound-pathway-job/v2`; tool version `2.3.0-column-evidence`. The runnable public-literature example is in `examples/plant-light-pif7/job.json`; this document defines semantics rather than supplying answers for a new case. A v1 job is rejected rather than silently promoted: re-adjudicate every edge and explicitly add `claim_status` before migration. The directed edges in the examples were classified from their cited experimental propositions, not automatically from their syntax.

## Original case versus internal job

- `case_id`: identifier read from the actual case, not `challenge-*` or an invented paper title.
- `original_output_contract`: exact case contract retained for inspection.
- `required_result_fields`: every required original result path. Nested object paths use dots. Verify this manually when the contract has arrays, unusual nesting, or nonstandard requirements.
- `result`: final-result field values, with actual relative artifact filenames and honest pending/partial state before review. `result.skill_artifacts`, `skill_render_report`, and `skill_run_status` are appended by the tool; do not use them as replacements for original keys.
- `output_stem`: one safe identifier, normally `pathway`, used to name artifacts. `figure.title` and `style.dpi` (72–900) set display/export controls. `style.font_size_pt` must remain 7–24; `font_families` is optional and all chosen glyphs must be covered by an installed font.

The generator writes into the requested output directory and uses its sibling `work/` for an intermediate unlayered SVG. In Harbor, use `/app/output` so intermediate work is `/app/work`. It never treats an artifact's filename or JSON declaration as proof of successful rendering.

## Sources and evidence references

```json
{
  "id": "S1",
  "title": "Actual paper or supplied-material title",
  "version": "Actual attachment revision or precise abstract/full-text/excerpt access statement",
  "doi": "DOI only when retrieved for this same work",
  "url": "Retrieved public URL when available",
  "path": "relative/to/job/actual-source.pdf",
  "required_local_file": true
}
```

Only `title`, `path`, `doi`, or `url` is required to identify a source, but use the supplied primary material whenever available. Local file hashes are measured; if `sha256` is supplied it must match. `required_local_file` is appropriate for required case inputs, not optional external records. Record that a source was abstract-only rather than implying a complete paper was read.

Evidence for entities, edges and mappings has this form:

```json
{
  "source_id": "S1",
  "locator": "PDF page 6, Results paragraph 2, sentence beginning '...'",
  "excerpt": "Exact supporting text within the material."
}
```

For a visual-only datum replace or supplement `excerpt` with a concrete `observation`, for example "Figure 3A: arrow from EGFR to GRB2; label reads 'recruitment'." Never invent literal resource IDs. A locator like `paper`, `source`, `unknown`, or `see paper` fails. Specify PDF page versus printed page when relevant. The script requires evidence structure and preserves excerpts; the Agent must check that every excerpt really supports the associated object.

An unresolved compartment is a generated qualification (`kind: unresolved`, `generated_from_missing_evidence: true`) and carries no fabricated localization evidence. A regular region/membrane needs source evidence; each node within it additionally needs `localization_evidence`. A node's entity evidence alone cannot establish its compartment.

## Entity records

Required keys:

- `id`, `label`, `entity_type`, `compartment`, `rank`, `evidence`;
- `entity_type`: `gene`, `protein`, `complex`, `family`, `small_molecule`, `process`, `cell_type`, or `other`;
- gene `nomenclature_note`: source label/species/typography and whether normalization was not performed;
- `localization`: `not_determined` when placed in the unresolved compartment;
- `localization_evidence`: required in supported regions/membranes;
- `spatial_role: transmembrane`: additionally required for nodes in a `kind: membrane` band. The supplied evidence must support spanning, not merely peripheral association. The automatic layout rejects stacked nodes at the same membrane/rank because otherwise their glyphs would overlap; use a real object-preserving layout for that case.
- `canonical_identifier` and `identifier_evidence`: only when an external/authoritative normalization is actually verified.

Optional `figure.layout` accepts `auto`, `ranked` and `adjacent_paths`. Auto selects adjacent endpoints for a scoped graph if each component is a simple path contained within one non-membrane band. Each path occupies one row. Endpoint rank and ID break ties between possible path orientations. The edge record still supplies the arrow direction and style. Ranked mode uses the supplied columns. An explicit adjacent_paths request reports an error for cycles, over two neighbors, parallel edges, membrane bands or cross-band edges. Use ranked for these topologies or when positions are fixed by the source. Inspect `layout.routing_mode` and `layout.checked_clearance_edges` in the generated provenance. In adjacent_paths, the visible connector including its terminal mark must clear unrelated glyphs and all visible text.
  
`rank` is a nonnegative explicit layout column, not biological direction evidence; multiple nodes may share one. `order` optionally controls stacking within a rank/compartment. Separate crowded source/target columns or rank orders when long qualified labels cross; do not compress or delete source-backed qualifications. Limitation/omission paragraphs are wrapped independently at 155 characters, and existing newlines do not disable wrapping of an overlong paragraph. Footer reservation and drawing use this same per-line rule, preserving all text. `state`, `source_nomenclature` and other supplied qualifiers are preserved in the ledger. The renderer rejects self-loops: represent evidenced molecular states explicitly rather than silently inventing a self-interaction. If the requested dimer/autophosphorylation cannot be represented without inventing a state, use an appropriate source-preserving vector workflow and flag the limitation.

## Edge records

```json
{
  "id": "e_example_01",
  "source": "n_source",
  "target": "n_target",
  "relation": "phosphorylation",
  "direction": "source_to_target",
  "claim_status": "supported_direction",
  "directness": "direct",
  "unresolved_aspects": [],
  "site": "Ser15",
  "label": "A phosphorylates B Ser15 (assay qualifier)",
  "scope_qualifiers": ["Actual condition, if relevant"],
  "uncertainty": "Precise residual limitation; optional when no aspect is unresolved",
  "evidence": [{"source_id": "S1", "locator": "page 6, paragraph 2", "excerpt": "Actual sentence."}]
}
```

Relations are `promotion` (reported increase), `activation`, `inhibition`, `binding`, `phosphorylation`, `ubiquitination`, `acetylation`, `methylation`, `modification`, `recruitment`, `translocation`, `transport`, `degradation`, `production`, `expression`, `regulation`, and `other`. Except binding/other where explicitly appropriate, regulatory and process relations are directional. Direction `undirected` is not a fallback for unread text. Binding cannot substitute for activation.

`claim_status` is mandatory on every edge, independently of relation, direction and directness:

- `observed_association`: the selected proposition reports an association/interaction without implying directional causality. Its existence cannot also be declared unresolved. Direct physical contact, if established, is a separate `directness` decision.
- `supported_direction`: the evidence supports the ordered effect/process in its stated experimental scope. It requires `direction: source_to_target`; `existence` or `direction` cannot simultaneously be unresolved. Unknown direct molecular steps may remain explicit through `directness`.
- `author_hypothesis`: an explicitly proposed, non-demonstrated mechanism or interpretation. It requires `existence` in `unresolved_aspects` and `directness: not_determined`. It may preserve a proposed `source_to_target` direction, rendered as a long-dash open arrow rather than a confident filled arrow/T-bar. If direction is not proposed, it must remain `undetermined` and unresolved instead.

The renderer automatically displays `[observed association]`, `[supported direction]`, or `[AUTHOR HYPOTHESIS]`, and writes `claim_status` into the edge ledger. These tags do not replace detailed assay, time and biological qualifiers. When the cited proposition itself contains `It is possible that`, `we hypothesize(d) that` (also British spelling), `we propose that`, or `our hypothesis is that`, the tool rejects a non-hypothesis classification. This is a guard against losing the proposition's hedge, not automatic interpretation of all literature. Never delete the qualifying words to evade a failed check; other proposal language still requires human source adjudication.

`directness` is `direct`, `indirect`, or `not_determined`, and means directness of the ** molecular relationship**, not whether a sentence was read directly. `not_determined` must co-occur with `unresolved_aspects: ["directness"]`. Direct knockout/perturbation evidence may establish a functional effect without establishing direct physical contact; do not conflate those levels. Direct phosphorylation in an immunoprecipitated experiment must not be silently promoted to an identical in-vivo mechanism.

The six allowed unresolved aspects are:

| Aspect | Meaning | Required representation |
|---|---|---|
| `direction` | ordered endpoints cannot be established | `direction: undetermined`; grey dashed/no arrow |
| `sign` | regulation exists but activation/inhibition is unknown | `relation: regulation`; open/grey qualifier, not activation/T-bar |
| `relation` | nature of association unclear | candidate relation/other with qualifier and no confident directional semantic |
| `existence` | only an explicitly requested/author-proposed hypothesis or unresolved association exists | no definite edge; exact proposal evidence and uncertainty |
| `directness` | reported effect may contain unobserved intermediates | dotted colored semantic edge + `[direct?]` |
| `magnitude` | displayed relationship lacks a required magnitude | retain numeric uncertainty; never invent a scale |

For any unresolved aspect, explain it in `uncertainty`; every unresolved visualization still needs evidence that supports the limited statement. Do not use an unresolved aspect to eliminate source requirements or introduce speculation. Undefined arrows are never inferred from rank/order. Multiple supported relationships between the same nodes receive separate edge IDs, curves, labels and ledger rows.

`translocation` connects different evidenced state nodes in different compartments. When the origin is unknown, keep the uncertainty rather than adding a plausible cytosol/nucleus origin. `site`, modification number, time and other details are optional only when sourced.

## Omissions, uncertainty and changes

An omission records a notable statement that must not become a mechanistic edge:

```json
{
  "id": "o_specific_assay",
  "candidate": "Condition X → activation of Y",
  "reason": "No rapid enhancement under this particular assay; no universal activation or inhibition claim.",
  "evidence": {"source_id": "S1", "locator": "abstract sentence 4", "excerpt": "Actual bounded negative result."}
}
```

General job `uncertainty` records evidence access, missing required material, localization gaps and other exact limitations. `change_records` state what was generated, source-preserved, reconstructed or manually edited and which checks actually occurred. Reflections not grounded in a source do not become graph entities/edges.

## Data mappings (optional)

Each mapping has `id`, `targets`, `aesthetic` (`fill`, `size`, or `stroke_width`), `legend_title`, and `entries`. One target may have different aesthetics, but not contradictory mappings for the same channel.

```json
{
  "id": "m_activity",
  "targets": ["n_protein_a", "n_protein_b"],
  "aesthetic": "fill",
  "legend_title": "Author-defined activity category (no statistical reinterpretation)",
  "entries": [
    {
      "targets": ["n_protein_a"],
      "source_value": "high",
      "aesthetic_value": "#0072B2",
      "label": "High (source category)",
      "evidence": {"source_id": "S2", "locator": "data.csv physical line 2, activity field", "excerpt": "high"}
    },
    {
      "targets": ["n_protein_b"],
      "source_value": "low",
      "aesthetic_value": "#E69F00",
      "label": "Low (source category)",
      "evidence": {"source_id": "S2", "locator": "data.csv physical line 3, activity field", "excerpt": "low"}
    }
  ]
}
```

This categorical example is illustrative only. `size` accepts positive multipliers 0.3–3; `stroke_width` accepts 0.2–12 pt. Raw values are never replaced with invented normalization or significance marks. Every target must occur exactly once in a given mapping, every entry must have source evidence and a unique legend label, and swatches/linear-size/stroke annotations are drawn into the figure.

## Structured condition/source bindings (optional)

Use an `edge.scope_contexts` list for a conditional or multi-assay figure. The field describes existing relationships; it is not a replacement for source reading, node identity or `claim_status`. This fragment specifies shape only; the labels and evidence must come from the current material rather than instructional placeholders:

```json
{
  "id": "e_actual_relationship",
  "scope_contexts": [
    {
      "id": "ctx_unique_per_job",
      "label": "Concise actual condition, tissue/organism, construct, assay and relevant time/age",
      "source_id": "S1",
      "display_locator": "Actual Results paragraph and figure/panel or specific named source region",
      "evidence": [
        {
          "source_id": "S1",
          "locator": "Full paragraph/caption/table locator in the actual source",
          "excerpt": "Exact source text supporting both the condition qualifier and its linkage to this relationship."
        }
      ]
    }
  ]
}
```

Each context has these constraints:

- `id`: the same identifier pattern as other semantic IDs, globally unique across this job, including distinct records on one edge. Keep the ID stable during scoped edits.
- `label`: 3–180 characters, no leading/trailing whitespace or newline. State the actual qualifier and its necessary limits; do not silently remove contradictory or older observations. The parent edge's claim status and direction remain unchanged.
- `source_id`: a registered source and the same source as at least one of the context's own evidence records.
- `display_locator`: 3–180 characters of short original-paper navigation, such as a named paragraph and actual figure/panel. A bare source filename or `[S1]` alone does not tell which experiment established the qualifier. If an excerpt is unnumbered, state that explicitly rather than inventing a figure or PDF page. The longer evidence `locator` remains in the ledger.
- `evidence`: one or more records with the same evidence schema. Data for tissue/age, treatment, organism and construct need their own support. A sentence establishing the broad relationship does not automatically establish every condition attached to it. Use a concrete `observation` only after actual visual inspection of the cited source figure.

`figure.require_scope_contexts: true` requires at least one such record on every edge, including an author-proposal edge. It does **not** guarantee that every required condition was retained: a source-supported relationship reported in two conditions needs both correctly adjudicated records to remain present. Deliberately spaced/context-specific labels can share an edge only when the relationship and node identity are genuinely common. Do not project a phospho-state, reporter construct, species, organ or compartment established in one experiment into another. Observations and hypotheses remain separate edges even if contexts are similar.

The renderer places compact rows in the same SVG/PNG/PDF, not solely in an external ledger. Each row reads `edge ID · context ID · qualifier [source; original display locator]`. Its semantic group ID is `text-edge-{edge_id}-scope-{context_id}`; its attributes retain `data-edge-id`, `data-context-id`, `data-source-id`, `data-display-locator`, `data-scope-label` and measured layout/font metadata. The group contains live `<text>` line children. `data-role="scope-context"` identifies the group for source-preserving editing. Footer height accounts for actual wrapping/font-derived line spacing and is included in clipping/collision checks. Old jobs without the field preserve the former layout. The optional older `scope_qualifiers` array is not inferred into or displayed as structured contexts.

Edge TSV receives a `scope_contexts` JSON column only when a job has scoped records. Independent verification checks unique semantic rows and their text/qualifier/source/locator metadata against the retained input. Neither this check nor an accepted condition-label edit certifies the replacement's scientific meaning; that still needs source and rendered-pixel review. Do not assume a legacy tool handles these fields just because it tolerates extra JSON keys.

### Scoped condition-label editing

`svg_edit.py set_scope_label` resolves exactly one `{edge_id, context_id}` pair. It requires the generating v2 job through `--job`, identical `case_id` in job and operations, the exact `old_value`, a source-supported `value` with the same wrapped line count for the frozen-frame edit, an explicit scientific/editorial reason, and a source reference tied to that context.

`source_ref.document` may be the source ID, title, path, URL or DOI already registered in the job. `source_ref.source_id` must match the context; `source_ref.locator` must match its `display_locator`; and the `excerpt` or concrete `observation` must match a bound context evidence record. Generic text/style operations and enclosing-layer edits cannot rewrite scoped rows. Wrong selectors, sources or line counts fail without an accepted replacement figure.

Successful output includes a new editable SVG with live/reparsed labels and intact source bindings, real PNG/PDF previews, full edit audit, and `.edited.job.json` with updated context labels. All other objects, condition rows and claim classes are preserved. The job retains the original output contract/canonical result paths and records the preview separately; adjusted file paths are rebased to real available case/task/source materials. Different-length context text requires a fresh full render, not clipping or deleting information. New text remains pending scientific and actual-pixel review until those are performed.


For `output_stem=pathway`, artifacts are:

- `pathway.svg`, `pathway.png`, `pathway.pdf`;
- `pathway.sources.tsv`, `.nodes.tsv`, `.edges.tsv`, `.data_mappings.tsv`, `.omissions.tsv`;
- `pathway.provenance.json`, `.render_report.json`, `.reproduce.job.json`;
- `result.json` with original fields and added audit paths.

SVG contains semantic layers `compartments`, `entities`, `relations`, `legend`, `annotations`, and (when edges exist) `edge-labels`; IDs such as `node-n_pif7`, `edge-e_shade_nuclear`, and `text-edge-...-label` map to ledgers. `edge-labels` carries each existing label together with its explicit white background above entity objects, while connector paths remain beneath them; moving the group does not alter geometry or text IDs. If structured condition records exist, their live rows and bound metadata are also retained in this layer. Independent verification checks this paint order as well as label presence. SVG contains live text and no embedded raster substitute. The PDF uses TrueType output (`pdf.fonttype=42`); RGB/RGBA PNG is recorded without claiming CMYK conversion.

The generator and `verify` subcommand check file signatures, dimensions/DPI, nonblank pixels, vector text/IDs/layers, original result paths, evidence-resolution consistency, and any structured condition-row/source bindings. Export errors, clipped/colliding text, missing fonts, contradictory semantics, invalid locations/mappings and existing unapproved outputs produce nonzero status. These checks cannot assess whether an excerpt supports a mechanism, whether a direction was read correctly, whether a line is scientifically appropriate, or whether an expected shared condition is absent despite one valid remaining context; those checks are explicitly separate in the review checklist.
