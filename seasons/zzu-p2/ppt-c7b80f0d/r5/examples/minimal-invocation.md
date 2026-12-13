# Minimum invocation — illustrative example only

This example creates **one metadata cover**, not a complete academic presentation and not a formal benchmark answer. It exercises input discovery, source-linked planning, editable output, notes, rendering, and final review. The full-paper workflow and evidence rules are in the main `SKILL.md`.

## Input and conditions

- Paper: Ronneberger, Fischer and Brox, *U-Net: Convolutional Networks for Biomedical Image Segmentation*, arXiv:1505.04597v1.
- Public PDF: <https://arxiv.org/pdf/1505.04597>. Download it as `unet.pdf`; no PDF is bundled in this text-only Skill submission.
- Included example inputs: `case.sample.json`, `task.sample.md`, and `plan.sample.json`.
- Preconditions: the dependencies listed in `SKILL.md`, and a supported real Office renderer. Image inspection is required before finalization.
- The example uses `plain` mode only because this one-slide interface demonstration deliberately has no required template. A real template/starting-deck case must use its actual input.

## Invocation from this Skill's directory

```sh
mkdir -p work/example-input
cp examples/case.sample.json work/example-input/case.json
cp examples/task.sample.md work/example-task.md
curl -L --fail https://arxiv.org/pdf/1505.04597 -o work/example-input/unet.pdf

python scripts/run_case.py discover \
  --case work/example-input/case.json \
  --task work/example-task.md \
  --input-dir work/example-input \
  --work work

cp examples/plan.sample.json work/plan.json
python scripts/run_case.py build --plan work/plan.json --work work --out output
python scripts/run_case.py verify --plan work/plan.json --work work --out output --renderer auto
```

The sorted example input contains `case.json` followed by `unet.pdf`, so the example plan references `src_02_unet`. Always read your run's actual `work/input_manifest.json` and use the IDs it assigns; do not rely on this ID in another case.

Read `output/qa_report.json`, `output/render_report.json` and `output/speaker_notes.md`. Open all actual previews and the source deck in an Office-compatible editor. Compare the title/authors with PDF page 1, check the citation and notes, and test an editable text change to a temporary copy. Only then write an honest `work/rendered_review.json` using the schema in `../references/validation-and-failures.md`, binding the current deck hash and previews you actually opened.

```sh
python scripts/run_case.py finalize \
  --plan work/plan.json --work work --out output \
  --visual-review work/rendered_review.json
```

The expected structure and permitted states are illustrated in [expected-output.sample.json](expected-output.sample.json). That file is explicitly **not an executed result**. Real artifacts and `result.json` are produced by running the commands above; their hashes, timings, renderer/provider, status and uncertainties must come from that run.

If the renderer or image-inspection route is unavailable, preserve the checkpoint and report `partial` rather than copying an expected status.
