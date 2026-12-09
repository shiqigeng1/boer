# Synthetic methods fixture

This document is an explicit software-test fixture. It is not a paper, clinical study, empirical result, or organizer-provided benchmark case. Every entity and value below is fixed synthetic input for testing presentation formatting only.

## Formal title

Longitudinal evaluation of an evidence-preserving academic slide adaptation workflow under constrained title, figure, legend, and footnote geometry: a synthetic methods demonstration

## Workflow

The test workflow has four ordered stages: structure the source claims, bind slides to the target layouts, audit editable content and geometry, and inspect every actual render. The test group labels are Control and Treatment, with synthetic planning allocations of 20 and 22 units respectively; both have a nominal 12-unit follow-up interval. These allocations exist only to test an editable table.

## Fixed chart values

The horizontal axis is Cycle, with categories 0, 1, 2, and 3. The vertical axis is Synthetic endpoint (a.u.).

| Series | Cycle 0 | Cycle 1 | Cycle 2 | Cycle 3 |
|---|---:|---:|---:|---:|
| Control | 1.00 | 1.02 | 1.01 | 1.03 |
| Treatment | 1.00 | 1.12 | 1.36 | 1.58 |

The arithmetic Treatment-minus-Control difference at Cycle 3 is 0.55 a.u. The two series are separated at Cycles 2 and 3 in this fixed test input. No variability, statistical test, causal effect, or biological interpretation is defined.

## Rendered source figure

`figure.png` plots exactly the table above. It includes a labeled horizontal axis, a labeled vertical axis, and a two-entry legend containing Control and Treatment. The full axes, line markers, and legend must survive proportional scaling.

## Limits

The fixture tests long-title wrapping, native chart and table editability, figure aspect ratio, legend visibility, footnote placement, notes readback, and template inheritance. Fixed synthetic values cannot support statistical or clinical conclusions. Absence of variance is a fixture constraint, not a finding of precision.
