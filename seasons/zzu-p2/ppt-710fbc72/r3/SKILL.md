---
name: academic-slide-template-adapter
description: "Adapt scientific papers, research materials, or an existing PPT/PPTX into a specified academic presentation template with real master/layout inheritance, editable content, evidence mapping, speaker notes, and page-by-page rendering checks. Use for 学术 PPT 模板套用、学术 PPT 模板与格式适配、科研汇报迁移、paper+template→PPTX+PDF, and long-title/figure/legend/footnote overflow repair. Do not use for general prose writing, poster design, or requests without a scientific presentation or template-adaptation component."
---

# Academic slide template adapter

## Outcome and non-negotiables

Turn the actual inputs into a scientific presentation whose content is supported by the sources and whose slides remain editable after adaptation. A recolored screenshot, a default-theme deck, or a visually plausible but unreviewed export is not completion. Inspect color projection previews and the Office application's native grayscale-print preview on the same input, including title, footnote, formula and legend identity. Preserve any achieved repair only after changing a theme or an editable label, saving, closing and reopening the final path.

1. Read `/input/case.json` and `/input/task.md` in full. The case, its `output_contract`, explicit page count, audience, duration, filenames, and template constraints override defaults below.
2. Work only under `/app/work`; write final artifacts under `/app/output`. Never modify `/input` or the loaded Skill directory. Use the actual loaded Skill directory for resources, not the process working directory. In Harbor it is normally `/skills/weekly-skill`.
3. Inventory the actual inputs. Distinguish the paper/supplement, target template, starting deck, figures, tables, and data. Do not infer scientific content from a filename or domain label.
4. Preserve exact requested slide count and source fidelity. Never invent a numerical result, citation, chart value, successful render, font availability, or comparison score.
5. Save an honest partial `/app/output/result.json` as soon as the input and output contract are known; retain all original contract fields and `case_id`. Improve it incrementally. Use `complete` only after the checks below pass.

## Executable resources

Resolve `SKILL_ROOT` from this Skill's loaded location. The three entry points accept explicit paths and return nonzero on failure.

```bash
python "$SKILL_ROOT/scripts/pptx_adapter.py" --help
python "$SKILL_ROOT/scripts/render_slides.py" --help
python "$SKILL_ROOT/scripts/check_delivery.py" --help
```

The tools require Python 3.10+ and `python-pptx>=1.0,<2`; `render_slides.py` uses an available Office renderer plus `pdftoppm`. Pillow is required for native-grayscale neutral-pixel verification, and provides optional contact sheets. Check imports and executables before building. If dependency installation is authorized and network access exists, install into a work-local target rather than changing system packages, and record the resolved versions. If installation is unavailable, use the provided Office/scientific tools where possible; otherwise preserve source inventories and a partial result with the exact missing dependency. Do not repeatedly retry an unavailable install.

## 1. Establish provenance and constraints

1. Enumerate `/input` recursively. Record each relevant file's role, byte size, SHA-256, and source path in `/app/output/source-manifest.json`. Include template and starting-deck identities separately. Locate and read `environment/resources.yaml` when present so the declared PDF, Office, font, and scientific tools are used rather than assumed.
2. Record the case ID, required output fields, slide count, aspect ratio if specified, audience, duration, required language, and any font/export requirements in `/app/work/task-constraints.json`.
3. Extract source text page by page with the provided PDF parser or `pdftotext`. Use the original PDF when parsed text is absent. Inspect original figures and tables when extraction is ambiguous. Do not equate OCR output with verified text without checking it.
4. Run template and starting-deck inventories, using actual paths rather than these illustrative names:

```bash
python "$SKILL_ROOT/scripts/pptx_adapter.py" inspect \
  --deck /input/template.pptx \
  --report /app/output/template-report.json
python "$SKILL_ROOT/scripts/pptx_adapter.py" inspect \
  --deck /input/starting-deck.pptx \
  --report /app/work/starting-deck-report.json
```

5. Record slide dimensions, master/layout part names, layout names, actual placeholder `idx`/type/box, visible master/layout shapes, theme fonts/colors, existing text/table/chart/image metadata, native chart categories/series/values/title/axis/legend, notes, and font sizes. The inventory distinguishes native chart data from a raster figure. A `.potx` may need conversion to `.pptx` by the available Office renderer; record that conversion and preserve the original hash.
6. Inventory fonts actually available in the renderer. Match requested/theme fonts before laying out text. If a font is missing, select a metrically reasonable installed fallback, document the substitution, and rerender; do not merely set an unavailable font name.

## 2. Build the evidence ledger before the slide plan

Create `/app/work/evidence-ledger.json`. Every scientific statement used in a title, body, caption, table, chart, or note must map to a source locator. For quantitative results retain value, unit, comparator, experimental condition, sample size, and uncertainty when reported. Distinguish:

- `observation`: text, data, figure, or table directly present in a source;
- `computed`: a reproducible calculation from supplied data, with code and inputs;
- `inference`: a conclusion drawn by the Agent, explicitly labeled;
- `uncertainty`: a limitation or ambiguity with a specific source or missing-evidence basis.

Use locators such as `paper.pdf p. 6 §3.2`, `Fig. 2b`, `Table 1 row 3`, `starting-deck.pptx slide 4`, or a dataset path plus query. A figure citation supports what that figure shows, not a broader causal claim. Preserve negative results and source qualifiers. Do not manufacture limitations unrelated to the study; use stated limitations or clearly identify a scope boundary.

Plan the main line as research question → method → evidence/results → limitations → conclusion. Give each slide one decision-relevant message and a logical verbal transition. Respect the audience and time budget. Preserve a long formal paper title exactly on the cover; slide titles may be concise claims only when the evidence supports the claim.

## 3. Map content to the real target template

Create `/app/work/slide-plan.json` using `references/slide-spec.md`. Build from the target template, never from an unrelated default presentation:

```bash
python "$SKILL_ROOT/scripts/pptx_adapter.py" build \
  --spec /app/work/slide-plan.json \
  --output /app/work/adapted.pptx \
  --report /app/work/build-report.json \
  --evidence-map /app/work/evidence-map.json \
  --notes-output /app/work/speaker-notes.md
```

The builder opens the template, retains its masters/layouts/theme, removes only template-example slides, and adds slides attached to selected target layouts. It writes editable title/body text, native tables, native charts when data are supplied, separately addressable pictures, page footers, and speaker notes.

Layout selection and fallback:

- Select a target layout by role and placeholder compatibility, not just by layout index. Record the selected layout name and part for each slide. On multi-column layouts, specify `title_placeholder_idx`, `subtitle_placeholder_idx`, or `body_placeholder_idx` using the inspected actual OOXML `idx`. More than one compatible placeholder without an index is an explicit build failure; never silently bind the first one. Audit checks the saved index and semantic type.
- Prefer real title/body/content placeholders. An unresolved null box inherits the selected target placeholder; an explicit box overrides its geometry and is logged separately. If no suitable placeholder exists, choose a more compatible layout. For a textbox fallback, align with the measured template grid and record `placeholder_fallback` rather than claiming placeholder inheritance.
- For a starting deck, recover its scientific content and media into the structured plan. If all explicit boxes are source-deck coordinates, declare the measured top-level `source_canvas`; do not adapt individual boxes ad hoc or read dimensions from a presentation's name. The builder maps every slide and element box by independent x/y scales, keeps font scale at 1.0, validates mapped target bounds before creating objects, and records both boxes. Do not paste full-slide images or retain orphaned source-theme elements. Preserve required animation/media only when supported and requested; otherwise state the limitation.
- Keep the target slide size and avoid silent dimension drift. Compare source/target x/y aspect ratios using the explicit `source_canvas` tolerance (`abs_tol=1e-6`, no relative tolerance), which accommodates EMU decimal rounding without allowing a changed actual size. WPS-compatible `ApplyTemplate` may change the width in addition to importing the requested theme; explicitly restore the documented target size after saving and verify it on reopen.
- Use actual target placeholder boxes and visible master decorations to define the safe content region. Reserve a separate footnote/citation strip and page-number area.
- Preserve theme fonts and colors unless the task requires explicit formatting. Use a consistent accent color and adequate contrast; do not introduce an unrelated visual theme.

### Theme-bound chart styles and plain-background handling

For line charts, set `grayscale_safe: true` (the default). Use distinct markers **and** line patterns so that identity does not depend on hue alone. The default markers are CIRCLE, DIAMOND, SQUARE, TRIANGLE, X, PLUS, STAR and DOT, and default dashes cycle through solid, dash, dot and dash_dot; allowed values and bounds are specified in `references/slide-spec.md`. Duplicate markers, missing markers on a multi-series line chart, invalid dash/color/tint combinations, marker-on-column requests and more than eight distinct-marker demands fail before output. An explicit `grayscale_safe: false` opt-out is documented and still requires a visual grayscale check.

Leave `color` absent when a series should follow the target theme: it binds to that target layout's `accent1`–`accent6` slot, rather than copying the initial template's RGB. Alternatively specify `color: RRGGBB`. Never treat a previously observed RGB value as proof that a theme-bound series still updates. Inspect the color-to-accent bindings in the build/audit report and after theme switching.

Some templates use an editable full-page shape on the master as the background. This shape may mask the intended dark/light conversion in an Office grayscale print preview. A fail-closed helper can promote **only** a bottommost, zero-rotation, auto-shape rectangle that exactly fills the canvas, has no text, click action or real border, and has a supported opaque RGB or theme-solid fill. Transparency/effect-list/3-D modifiers, gradients, pictures, patterns, linked shapes, ambiguous or undersized candidates do not qualify. `MSO_FILL.BACKGROUND (5)` on the shape's outline denotes no border and must not be mistaken for an opaque border.

Promotion sets each slide to follow the master background, removes only the qualifying rectangle, and binds the native page background to the preserved RGB/theme color. Scene/Slide operations should not remove decorations simply because their color is inconvenient. If no candidate qualifies, keep the artwork, report the limitation and design a separately reviewed grayscale treatment. Actual rendered dark and light pages must both be inspected; changing foreground colors to BACKGROUND_1 alone is not a demonstrated printer repair.

After `ApplyTemplate`, repeat the guarded promotion on a work copy if the application reimports the template's full-page rectangle, then save, close, reopen and rerun the static audit and every render. Do not reuse approval from the pre-theme file, and do not remove a complex or newly observed decorative master shape to make a check pass.

### Layout decision rules

The task's explicit sizes take precedence. Otherwise use these preferred minima: slide title 28 pt, body 18 pt, plot axis/legend 14 pt, and citation/footnote 11 pt. Treat 24/16/12/10 pt respectively as hard-stop minima, not targets. Do not use automatic shrink-to-fit as a substitute for layout decisions.

- **Long title:** retain the full text, wrap at a semantic boundary, enlarge the title region or use a compatible layout, and reduce adjacent content. Split a content slide only when the permitted slide count allows. Never truncate a formal title or silently remove qualifiers.
- **Body overflow:** tighten wording without changing facts, rebalance content, or reflow into columns. If the hard-stop body size cannot contain the content, stop and revise the page plan instead of shrinking further.
- **Figures:** use `contain` for scientific plots and preserve aspect ratio. Keep every axis label, scale bar, panel label, and legend visible. Never stretch a plot or crop away evidence. Enlarge a panel only when its source locator and crop are documented.
- **Charts and tables:** reconstruct a native editable chart/table from actual supplied values. If only a source figure exists, insert that figure and state that its graphical marks are not data-editable; do not reverse-engineer values from pixels unless explicitly requested and validated.
- **Captions and references:** keep figure/table numbers consistent with the source and with in-slide references. Captions stay adjacent to their objects; source footnotes remain distinct from explanatory footnotes.
- **Footers and page numbers:** apply one position and type scale across all slides, excluding an explicitly exempt cover. Avoid collisions with master-provided decorations.
- **Notes:** put the spoken expansion, transition, and detailed source locators in speaker notes. Notes supplement rather than repeat the entire slide. Read them back after saving; a missing or misplaced notes relationship must be repaired or reported.

Every substantive slide must have at least one evidence entry. Cover and closing slides map to the paper/deck metadata or the conclusion sources they use. Empty evidence arrays are allowed only for purely logistical slides and must say why.

### Formula scope

The formula checks demonstrated here preserve editable Unicode text such as `Δ₄ = A₄ − B₄` and `f(x) = x² / (1 + x²)`, including Greek, subscript and superscript glyphs in color and native grayscale rendering. That is not a general OMML, MathType, Equation Editor or LaTeX-object conversion. `role: equation` is not a supported text role; an unsupported semantic-equation request must not be silently relabeled as ordinary body text. Preserve the original formula object/evidence, state the limitation and use a separately validated application-supported route when that fidelity is required.

## 4. 审计结构、内容和可编辑性

Run the static audit and reopen the output independently:

```bash
python "$SKILL_ROOT/scripts/pptx_adapter.py" audit \
  --deck /app/work/adapted.pptx \
  --spec /app/work/slide-plan.json \
  --report /app/output/layout-audit.json
```

Resolve all errors and inspect warnings individually. The audit checks package integrity, slide count, source-text retention, notes, evidence coverage, target-layout relationships, selected placeholder indices/types, editable object counts, chart type/categories/series/values/title/axis/legend metadata, out-of-bounds shapes, suspicious overlaps, font floors, picture aspect ratios, and full-slide rasterization. It does not certify scientific correctness or visual quality.

After rendering and selecting the most defective or constrained page, actually change a requested theme or edit one substantive but non-critical item on that page—for example a chart label, caption, table cell, native chart datum, or title—using the exposed compatible Office application interface. Save and close the final-path file, reopen it from disk, and verify the active slide-theme readback or changed content, original target master/layout relationships, notes, and unaffected native data. Native table/chart elements must remain native; a movable raster source figure is not equivalent to editable chart data.

A successful API return for one property is not authorization to assume every setter works. In the validated WPS-compatible run, workbook-bound chart legend names were readable through `python-pptx`, but COM `.SeriesCollection(1).Name` returned an empty string and the `.Name` setter failed with `E_ACCESSDENIED (0x80070005)`. Preserve that failure and do not claim a chart-label edit occurred. The verified subsequent operation was `ApplyTemplate`, not a chart-label rewrite. Inspect the saved XML/native objects and rendered labels to establish what actually changed.

A tested theme change recorded the new active slide-master theme's fonts/accent slots while the notes-master theme part and embedded workbook payload were preserved. An application may rename the embedded workbook relationship target even when its payload hash is unchanged. Record these actual effects separately; do not claim that every theme part or the complete package has been preserved byte-for-byte. Similarly, an application may reopen a line chart as native `LINE_MARKERS (65)`; the audit accepts this member of the line family while still checking every series name/value/category/marker/dash requested.

On a final work copy, the guarded background functions can be reused explicitly after the theme operation:

```python
import importlib.util
from pathlib import Path
from pptx import Presentation
import json

skill_root = Path(SKILL_ROOT)
module_spec = importlib.util.spec_from_file_location("pptx_adapter", skill_root / "scripts/pptx_adapter.py")
adapter = importlib.util.module_from_spec(module_spec)
module_spec.loader.exec_module(adapter)
presentation = Presentation(Path("/app/work/theme-applied-copy.pptx"))
promotions = adapter.normalize_page_backgrounds(presentation)
changes = []
for slide in presentation.slides:
    adapter.apply_native_page_background(slide, slide.slide_layout, slide.slide_layout.slide_master, changes)
presentation.save("/app/output/presentation.pptx")
# Then use the actual compatible Office interface to save/close/reopen the final path,
# recheck the target dimensions, rerun the audit, and render/review every page.
Path("/app/work/post-theme-backgrounds.json").write_text(
    json.dumps({"promoted_masters": promotions, "changes": changes}, indent=2), encoding="utf-8"
)
```

Update the final slide plan/evidence map to reflect the edit without discarding the before/after evidence, then rerun the audit and render every final page from that edited path. Complex effect/transparency handling remains a manual limitation rather than a forced automatic conversion. Do not revert to the pre-edit file after this validation.

Copy the generated evidence map and speaker notes to `/app/output/evidence-map.json` and `/app/output/speaker-notes.md`, updating them if the final plan changed. Write `/app/output/change-log.json` with source-to-target layout mapping, title reflow, font substitutions, scaling/cropping, content omissions (if any), and unresolved limitations.

## 5. Render and inspect every page

Use the provided Office renderer where available. A typical LibreOffice route is:

```bash
python "$SKILL_ROOT/scripts/render_slides.py" \
  --deck /app/work/adapted.pptx \
  --output-dir /app/output/rendered \
  --pdf /app/output/presentation.pdf \
  --manifest /app/output/render-manifest.json \
  --review /app/output/render-review.md \
  --engine auto
```

The wrapper supports `soffice`/`libreoffice` and Windows `PowerPoint.Application`-compatible COM automation, exports PDF, removes stale PDF/native PNGs before rerendering, rasterizes each page to PNG with `pdftoppm`, and writes a manifest. Record the actual Office application name, COM version and path, and identify the implementation from process/file evidence when needed. A COM `Name` string alone does not prove a Microsoft Office installation; if the host is WPS Presentation, record WPS-compatible rendering rather than claiming Microsoft PowerPoint. Native Office PNG and PDF-derived PNG from that same engine are two views, not independent renderer products.

With the tested Windows-compatible application, additionally generate an actual grayscale-print preview on a **copy**, leaving the requested color PPTX unchanged:

```bash
python "$SKILL_ROOT/scripts/render_slides.py" \
  --deck /app/output/presentation.pptx \
  --output-dir /app/output/rendered \
  --pdf /app/output/presentation.pdf \
  --manifest /app/output/render-manifest.json \
  --review /app/output/render-review.md \
  --engine powerpoint \
  --native-png \
  --native-grayscale \
  --grayscale-pdf /app/output/presentation-grayscale.pdf \
  --grayscale-output-dir /app/output/rendered/grayscale-native \
  --grayscale-review /app/output/render-review-grayscale.md
```

The grayscale route reads back `Presentation.PrintOptions.PrintColorType=2` from the actual application on a temporary copy and exports it as PDF with `SaveAs(...,32)`. It binds source-deck/print-copy hashes, color/gray PDF/page counts and page hashes, checks pixel RGB equality after `pdftoppm` rendering, and rejects color/grayscale path collisions. Preserve the actual PowerPoint.Application COM version and executable-path evidence; this is not a claim that a Microsoft Office installation or human UI interaction was used when the executable is WPS.

Open **each final color PDF-derived PNG, each gray PDF-derived PNG, and separately retained native Office PNGs**, not only the cover or contact sheet. Also inspect the contact sheet for cross-slide consistency. Pixel neutrality verifies grayscale output mode only: it cannot certify adequate contrast, intact glyphs, complete footnotes or chart identity. Rendered digital previews are not physical projector/printer ink-coverage measurements. For every slide, check that each legend series matches its line and marker and read the title, footnotes and formulas literally; cannot-read or merely guessed text is not a pass.

1. all text is visible, with no clipping, overflow, unexpected line break, or font substitution;
2. title, body, caption, legend, footnote, page number, and template decorations do not overlap;
3. font hierarchy and alignment are consistent and readable at full-slide scale;
4. charts match their source values and labels; plots are not distorted and all axes/legends/panels remain legible;
5. figures, tables, equation glyphs, and special characters survived export;
6. page order and slide count match the plan;
7. notes extracted from the saved PPTX match that slide's intended narration and locators.

Record per-page observations and any intentional overlap/crop in `/app/output/render-review.md`; list every reviewed PNG, including separately retained native exports. After the actual review, replace every `PENDING`, set `visual_status: pass` only if justified, and update `render-manifest.json` with `review_status: "complete"` and the complete `reviewed_pages` list. After any final-path edit, rerender every page, inspect all final pages and rerun the cross-slide review; review marks and page hashes from an earlier file do not approve the edited deck. Never write `visual_status: pass` unless this inspection actually occurred.

If rendering fails, preserve the editable PPTX, audit, logs, and explicit unreviewed pages; set status `partial` or `failed` as appropriate. Do not substitute a synthetic thumbnail for the actual render.

## 6. Finalize the structured result

Use contract-required names. Unless otherwise specified, retain:

- `presentation.pptx`, `presentation.pdf`, `rendered/slide-*.png`;
- `result.json`, `evidence-map.json`, `source-manifest.json`, `template-report.json`;
- `layout-audit.json`, `render-manifest.json`, `render-review.md`;
- `speaker-notes.md`, `change-log.json`.

In `result.json`, preserve all original `output_contract` fields and `case_id`; include honest status, input identifiers and hashes, artifact paths, evidence/source locators, per-slide layout and render status, uncertainties, and change records. Copy adapted PPTX from work to output only after its final audit. Run:

```bash
python "$SKILL_ROOT/scripts/check_delivery.py" \
  --case /input/case.json \
  --output-dir /app/output \
  --report /app/output/delivery-check.json
```

A nonzero result requires repair or an honest partial status. A complete result also requires bound PPTX/PDF/page SHA-256 values in the audit and render manifest, so a hash cannot simply be omitted. Final completion requires a readable/editable PPTX, target-template relationships, complete source mapping, successful PDF/PNG export, every page reviewed, and no unresolved audit error.

## Minimal example

`examples/minimal/` contains an explicitly synthetic long-title case and a fixture generator; it is not an organizer test case or a prepared answer. With dependencies available:

```bash
python "$SKILL_ROOT/examples/minimal/make_fixture.py" --output-dir /app/work/example-input
# Read the generated task.md/case.json/source.md. The fixture generator
# already resolves absolute paths in its generated slide-plan.json.
python "$SKILL_ROOT/scripts/pptx_adapter.py" build \
  --spec /app/work/example-input/slide-plan.json \
  --output /app/work/example-output/example.pptx \
  --report /app/work/example-output/build-report.json
```

Expected illustrative outputs are an editable PPTX, build/audit JSON, PDF and one PNG per page after rendering. The bundled values and conclusions are synthetic and must never be reused as scientific evidence in a real case.

## Skill-use record for this submission

The development session loaded `skill-creator` to constrain the working copy, minimal file structure, frontmatter, meaningful fixture, failure checks, and readback. Reuse that Skill only when creating or improving a locally reusable Skill. No other existing App Skill was invoked; this presentation adaptation logic is provided by the current work itself.
