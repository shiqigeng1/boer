---
name: sourcebound-graphical-abstract
description: "Create or edit a one-page scientific graphical abstract from a paper, table, research brief or existing SVG. Preserve source evidence, scientific relationships, comparable measurements, editable objects and genuine SVG, PNG and PDF deliverables. Supports reference swaps and publication-size checks."
---

# Make the finding legible at its final size

Read the actual case, task, original attachments and output contract. In Harbor use /input, work in /app/work, deliver under /app/output and resolve scripts from /skills/weekly-skill. Else use the supplied locations. Keep originals read-only. Save an early partial result.json including case_id and every contract field. Render into fresh staging, then promote the checked artifacts and complete result together.

## Decide what the reader must see

1. Write a private one-sentence reading of the source. Name the question, system, operation, observation, comparison and limit. Verify the methods and primary figure independently from the result. Render relevant PDF pages and inspect legends, footnotes, versions and table cells alongside pdftotext -layout. Record a locator and claim type per entity, relation and visual mark. Separate a result observed under one condition from a proposed explanation.
2. Make one visual argument. Draw the actual objects, their relative positions and the transformation between them. Prefer an informative scene to boxes of prose. Keep a shared outline for related states. Label arrow meaning at the point of use. Distinguish sequence, activation, inhibition, association and hypothesis. Show a calibrated scale only with source calibration. Keep workflow ownership explicit if it describes one arm. Never add an unreported mechanism or procedure just to fill a layout.
3. Put the decisive measurement or qualitative change at the visual focus. Give it a direct label, honest scale, units, comparator and uncertainty when reported. Use position or shape as well as color. Keep sample and setting visible. At thumbnail size retain the conclusion and what it applies to. Reserve longer explanations, citations and qualifications for the caption and ledger. Significant in one subgroup alone cannot establish a subgroup difference.

## Choose the shortest route that preserves the request

**Existing art first.** Keep original layout, IDs, live text, object order, definitions and geometry. Trace inherited styles and shared references. For a sourced reference change on an existing SVG see [linked editing](references/observations.md). For exact leaf text or style changes see [workflow §3C](references/workflows.md) and use scripts/svg_edit.py. For richer objects patch the native source directly with a small task-specific script and compare before and after. A flattened input can support a labeled reconstruction. Record which elements remain raster.

**New matched comparison.** When a single pair and an actual three-step process fit a wide page (16:9 to 4:3), use scripts/contrast.py. Read [source selectors and re-editing](references/observations.md). Starting from examples/contrast/job.json, replace every synthetic field. Use short question, method steps and a scope limit independent of direction. Provide the metric and a shared increasing range covering all versions. The script derives the finding, signed difference and positioned marks. Use exact row keys and headers instead of transcribing values. Use absolute paths for case_file, source and any table.source. Set width, height and target review width (480 or more). Set relative to true only for a requested relative change with a positive reference. Methods can use none, series, links, split, merge, stack, vessel or membrane as supported by evidence. Symbol counts are schematic. Use explicit line breaks in long labels.

```bash
# Runnable synthetic interface example from the Skill directory
python scripts/contrast.py --job examples/contrast/job.json --replace examples/contrast/replace.json --work /tmp/ga-work --out /tmp/ga
```

Example outputs include graphical_abstract.svg, .png, .pdf, .target.png, contrast.json, authoring.json and result.json. The optional replacement creates revised/ with separate artifacts. In this teaching fixture the focus passes 2.26 mL/min more than the first reference and 1.94 mL/min less than the second.

**Other scientific figures.** For qualitative, spatial, mechanism, multi-endpoint, interval or custom size work use [workflow §3A](references/workflows.md), [specification](references/specification.md) and examples/minimal/spec.json. The layered engine supports open scenes, editable paths, panels and data-linked labels and marks. For custom layouts, extract each supported pair first with scripts/observations.py per [source selectors](references/observations.md). In a free spec you may set source_label on a value to check a literal named pair in its evidence quote. Declare dependent numbers via derive. Use examples/physical_revision for physical page size, real print resolution and TOC copy. For a chart panel use scripts/figure_tool.py and examples/source_value_chart per §3B. Keep vectors editable. If helpers cannot encode the source, use native SVG and your own auditable mapping. Never simplify away requested evidence to fit a helper.

## Before handing over

- Inspect the actual PNG and rasterized PDF and check page size, aspect ratio, resolution, glyphs and color. Read the thumbnail without the job. Can a reader recover question, method, key finding, direction, units and scope? Check against the source again, including null results, exceptions and unsupported claims. Shorten or recompose crowded labels. Reopen a copy, change a label and a mark independently and render. For local edits compare protected pixels and XML, including shared instances and accessible descriptions.
- See [workflow §§4–5](references/workflows.md) for verification. Use a real independent reader only if available. Otherwise record self-review and its limits. Generated awaiting_visual_review files require inspection. Repair or explain failed checks. Include actual source hashes and locators, mappings, changes, uncertainties and real paths in result.json. Complete case-specific fields manually when needed. Chart and simple SVG helpers require you to assemble this file. Preserve required types. Run `python scripts/check_delivery.py /input/case.json /app/output` to reopen common declared paths and check basic types. Resolve remaining fields from the original contract. The checker cannot certify scientific correctness.
- Distinguish missing source, ambiguity and software failure. For ambiguous cells, stop that comparison and retain other supported content. Give honest partial results for unresolved items. Never claim a preview or review you did not perform.

Version 1.4.2. Python 3.10+, NumPy, Matplotlib, Pillow 9.1+, CairoSVG with system Cairo or Chromium/Chrome/Edge. PDF extraction needs pdftotext. See workflow §7 for installation and limits. Scripts, templates and synthetic examples are included. No remote service or external asset is required.
