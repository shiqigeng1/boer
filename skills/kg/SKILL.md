---
name: query-literature-graph
description: Build and query evidence-linked knowledge graphs from research articles. Use for cross-paper entity alignment, scoped scientific claims, paper-specific source attribution, and queries over exported nodes and edges.
---

# Query a literature graph

Use an Agent for reading and semantic decisions. Two Python 3.8+ standard-library commands bind the extracted records to the source and run directed queries on the saved graph. Version 1.0. No installation or network is required.

## Read the case

In Harbor read the actual `/input/case.json`, task.md and referenced files. Work in `/app/work`. Check `corpus-manifest.json` against the two paper files. For each paper record its own source_id, DOI, title, authors, file and supplied hash. Where a hash has a defined byte scope, check it against those bytes. A combined material index, Markdown rendition and publisher XML can represent the same paper. Identify it once. Root metadata belongs to the primary paper. Use the secondary paper's own metadata. Retain missing metadata explicitly.

Create `paragraphs.json`, an array of `{"source_id":"…","paragraph_id":"…","text":"…"}`, from the actual fields. Copy text exactly so a reader can find the quote. Scope repeated JATS IDs by paper. Keep supplied IDs, captions and table/section labels; record where each ID came from. Use XML to clarify linearized symbols. Missing images, supplements or unreadable sections go into the case limitations. For sources without paragraph IDs give a reproducible local locator and identify its origin.

## Extract and align

1. Start with the questions and requested entity types. Read each paper's methods, results and limitations within the available evidence. Keep a coverage list by paper and question, including unreported items. Write a draft early. Extract the direction, actor, predicate, argument, attribution and scope of each claim. Split coordinated targets if both can be queried separately. Store a comparison's comparator, metric, units, population, study arm and conditions when they affect the answer.
2. Assign stable IDs to referents. Preserve each paper's original spelling in the evidence. Evaluate a name match using object type, level of identity, definition, identifier and local context. Shared terminology may designate a reusable concept, two study-specific realizations, or unrelated objects. Separate method families from trained model instances, and substances from individual samples. Disambiguate homonyms by id/type. Keep true alternative names on the same node. Case, punctuation or acronym similarity can generate candidates; inspect a defining statement before merging. Recheck all edges incident to a merge. Give `alignment` records for material decisions with considered IDs/mentions, decision (merge / separate / unresolved), reason and source anchors. Where ambiguity remains, retain separate nodes.
3. Store one directed edge per assertion and independent reporting source. Use a stable relation in its natural argument order. A subject's interaction with a named method can be real even when a cited paper supplies the underlying method. Identify who did what. Record `mode` as `direct` for the paper's own explicit assertion, `reported` for attribution to earlier work, `hypothesis` for proposed explanations and `inferred` for your supported derivations. A quote must support the predicate, endpoints and qualifiers. Reopen every key quote and try to answer the question from the cited passage. For a derivation retain each premise and a short rationale. A paper mentioning A and another mentioning B cannot directly document a relation between A and B.
4. Record `polarity` as `positive`, `negative` or `unasserted`. Preserve the predicate to which the negation applies. “We did not measure X” negates the measurement. “We cannot conclude X” records a withheld conclusion. Failure to detect a difference or a significant effect has its own metric, test and population. Preserve these distinctions for querying. Keep contradictory observations as separate attributable assertions and explain which conditions differ.

## Save and query

Write `draft.json` with `nodes`, `edges` and the alignment, source, change and uncertainty records needed for the case. Node fields are `id,label,type,aliases,evidence`. Edge fields are `id,source,relation,target,polarity,mode,scope,evidence`. Each evidence item contains `source_id,paragraph_id,quote`; use an array. Use concise verbatim spans that include the decisive clause. For context-dependent language include the antecedent as a second span. Preserve qualifiers as extra fields. For a direct claim independently reported in two papers, give each a separate edge ID and evidence. The two papers may report different scopes, values or outcomes.

Set `S=/skills/weekly-skill` in the evaluation shell, or set S to the installed folder locally. From the working directory run

```sh
python "$S/scripts/build.py" paragraphs.json draft.json /app/output/graph.json
python "$S/scripts/query.py" /app/output/graph.json queries.json /app/output/queries.json
```

The builder verifies verbatim evidence at the specified locator, stable IDs and endpoints. Exit 2 preserves the usable subgraph and lists rejected records under `validation.rejected`. Repair from the source or report the omission. Review `coverage` by source and every ambiguous name; equal normalized strings can correctly map to multiple IDs. A valid span still needs a human-language entailment check.

Construct at least three real, case-relevant questions. Include requested questions first. Useful tests include a typed alias lookup, a directed path tied to one paper, and an adverse query that could return a reverse edge, a study-specific condition or a withheld conclusion. Use an explicit scientific question per query. Run on the final export after every edit. Pass IDs or typed names and ordered hops. Each hop may request evidence mode, polarity, direction, source or scope. Defaults retrieve direct positive claims. Request other modes explicitly. State whether the returned evidence supports, negates or leaves the proposition unresolved. Empty direct results do not establish the opposite. Return path IDs, original evidence, scope and reasons for ambiguities. Inspect `truncated` before treating answers as exhaustive. In a fresh empty directory run `python "$S/examples/mini.py"` for a [fictional two-source example](examples/mini.py) with input, query syntax and expected answers.

For Harbor write `/app/output/result.json` with the original `case_id` and **every field as defined in this case's output_contract**. Fit answers, nodes/edges, citations, query results, uncertainty, status, changes and artifact paths to the specified nesting and types. Include the actual records wherever the contract calls for values; a filename alone can leave a field unanswered. Reopen result.json and the artifacts, check IDs, contract keys/types, evidence anchors, both papers' coverage and at least three actual query traces. Identify omissions by paper and location and distinguish unreported findings, missing input and a failed tool. For an incremental case retain earlier node IDs, append independently attributed assertions, log redirects and rerun affected paths.
