---
name: query-literature-graph
description: Extract a queryable graph from research papers with source-bound entities, directed and qualified claims, and actual answers saved under the case's output contract.
---

# Query a literature graph · 2.1.1

Python 3.8+ standard library. In Harbor set `S=/skills/weekly-skill`; work in `/app/work` and write deliverables directly to `/app/output`. For a local assignment use its actual input and final output directories.

**Make the first scientific answer usable immediately.** Open task.md, case.json (especially question IDs and the exact output_contract), the manifest and the two papers. Run the commands below against the actual paths. In the first batch extract one answerable question and its evidence. Save it to disk before doing the other questions. Subsequent batches extend the same UTF-8 JSON Lines file and replace the checkpoint with a more complete export. Spend the remaining time on unanswered questions, cross-paper identity and semantic review.

```sh
python -B "$S/scripts/index_case.py" /input /app/work
# Read /app/work/paragraphs.json for excerpt refs and original locators.
# Write the first actual fact and query to /app/work/claims.jsonl, then execute:
python -B "$S/scripts/quick_case.py" /input /app/work/claims.jsonl /app/output
```

Each line is one JSON object. This fictional miniature shows the **form** of a fact, two supported names for its subject, and a question branch. Substitute what the actual papers assert.

```json
{"s":["device","Amber sensor","instrument",["AS"]],"r":"measured","t":["drift","drift","quantity"],"scope":"sensor reading","at":["p1","The Amber sensor (AS) measured drift."],"for":"Q1"}
```

- Node arrays give ID, label, type and optional aliases. Use a previously defined ID string again. Choose a verb with a fixed argument order. For a negative, withheld, attributed or inferred claim set `polarity` (`positive,negative,unasserted`) and `mode` (`direct,reported,hypothesis,inferred`). Carry comparators, conditions and units into retrievable claims. Each quote must establish the predicate as well as identify both endpoints. Attach a second premise when a pronoun or “the opposite” needs its antecedent.
- Give different samples, trained models and study conditions separate IDs. Merge cross-paper names when the two definitions establish identity. Use an alignment record with `decision,reason,ids,evidence` to document the decision. A shared abbreviation or sample number can identify different things. For author initials, verify the paper's own author list and contribution sentence. Query both the short and long forms after export; the builder records supported unique expansions in `validation.author_alias_decisions`. The original paragraph ID is scoped by the paper, and quotes must fit a single original excerpt.
- `for:"Q1"` creates a forward query from the subject for that question. You can also use `{"q":"Q1","start":"device","rel":"measured"}`. Add branches with the same question ID for a multi-part answer. Set direction, evidence mode, polarity, source, scope and target filters as needed. `at` accepts a ref and quote, a triple `[source_id,paragraph_id,quote]`, or a list of these anchors. An explicit negative is a retrievable assertion. For an unanswered relation add an `unknown` record with subject, relation, target, reason, at and question_id; execute a query for it. An empty search cannot establish a scientific negative.
- Check output files at the requested root after each run. Read the reason when it returns partial. A custom contract can use a `result` row to map real values to its exact nesting; see [full workflow](references/full-workflow.md). Reopen graph.json, queries.json and result.json. Check every question ID, the cited original sentences, both papers' metadata, and all required fields. Answer from retrieved paths, preserving direction, magnitude, comparison and uncertainty. Review `graph.validation.rejected` and `graph.validation.review`. An exact quote alone does not establish entailment.

After reviewing the remaining items run the same `quick_case.py` command with `--final` to request complete status under the actual contract. For a long paper, `python -B "$S/scripts/passages.py" /app/work/paragraphs.json "term" --limit 5 --around 1` returns located hits and their neighbors per paper. If the index does not recognize the supplied representation or the task needs custom queries, the [full workflow](references/full-workflow.md) accepts reader-normalized input and a per-case result template. The [miniature](examples/mini.py) runs in an empty directory and checks an actual two-paper export.
