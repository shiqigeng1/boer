# Synthetic minimal task — not an organizer benchmark case

Adapt the supplied synthetic starting deck to `target-template.pptx`. Produce exactly four slides for research-methods reviewers in no more than eight minutes. Preserve the complete cover title. Keep body text at or above 18 pt where possible, figure labels at or above 14 pt, and source footnotes at or above 11 pt unless reflow is necessary; never go below the Skill's hard floors.

Required outputs are an editable PPTX, actual exported PDF, one PNG per slide, notes, source/evidence mapping, build/audit/render/change records, and a structured `result.json`. Inspect every rendered page. The native chart must retain the values in `source.md`; the source figure must retain both axes and its two-entry legend. All scientific-looking values are synthetic fixture values, not empirical results.

Generate the local fixture and then run the actual builder:

```bash
SKILL_ROOT=/skills/weekly-skill  # replace with the actual loaded directory elsewhere
python "$SKILL_ROOT/examples/minimal/make_fixture.py" --output-dir /app/work/example-input
python "$SKILL_ROOT/scripts/pptx_adapter.py" inspect --deck /app/work/example-input/target-template.pptx --report /app/work/example-input/template-report.json
python "$SKILL_ROOT/scripts/pptx_adapter.py" build --spec /app/work/example-input/slide-plan.json --output /app/work/example-output/example.pptx --report /app/work/example-output/build-report.json --evidence-map /app/work/example-output/evidence-map.json --notes-output /app/work/example-output/speaker-notes.md
python "$SKILL_ROOT/scripts/pptx_adapter.py" audit --deck /app/work/example-output/example.pptx --spec /app/work/example-input/slide-plan.json --report /app/work/example-output/layout-audit.json
```

The generated example contains no prebuilt final PPTX, PDF, or expected benchmark answer.
