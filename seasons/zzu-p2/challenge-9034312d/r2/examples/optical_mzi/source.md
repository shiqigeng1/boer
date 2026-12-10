# Public optical source and independent connection table

## Source

- Title: **Mach–Zehnder interferometer**, Wikipedia (English).
- URL: https://en.wikipedia.org/wiki/Mach%E2%80%93Zehnder_interferometer
- License of text and the referenced schematic: Creative Commons Attribution-ShareAlike (Wikipedia terms); this directory contains a newly drawn schematic, not a copied bitmap.
- Retrieved for this round: 2026-12-10.
- Evidence A (topology), article text: "The collimated beam is split by a half-silvered mirror. The two resulting beams (the 'sample beam' and the 'reference beam') are each reflected by a mirror. The two beams then pass a second half-silvered mirror and enter two detectors."
- Evidence B (complementary readout), article text: in the absence of a sample, sample and reference beams arrive in phase at detector 1 (constructive interference) and with half-wavelength phase difference at detector 2 (complete destructive interference); therefore only detector 1 receives light without a sample.

## Independent port-to-port connection list (written before layout)

| # | From node.port | To node.port | Carried beam | Evidence |
|---|---|---|---|---|
| C1 | laser.out | bs1.in_w | collimated input | Evidence A |
| C2 | bs1.out_ref_n | mirror1.in_s | reference beam (RB) | Evidence A: first splitter creates RB, reflected by a mirror |
| C3 | bs1.out_sample_e | sample.in_w | sample beam (SB) | Evidence A: first splitter creates SB; sample is placed in SB arm |
| C4 | sample.out_e | mirror2.in_w | SB after the sample | Evidence A: SB then reflected by a mirror |
| C5 | mirror1.out_e | bs2.in_ref_w | RB to second splitter | Evidence A: both beams pass second half-silvered mirror |
| C6 | mirror2.out_n | bs2.in_sample_s | SB to second splitter | Evidence A: both beams pass second half-silvered mirror |
| C7 | bs2.out_d1_e | detector1.in_w | recombined output 1 | Evidence A: two detectors; Evidence B: constructive without sample |
| C8 | bs2.out_d2_n | detector2.in_s | recombined output 2 | Evidence A: two detectors; Evidence B: destructive without sample |

## Expected reader traces (must not terminate at the wrong detector)

- Output channel 1: `bs2.out_d1_e → detector1.in_w`; full directed source-to-terminal paths must end at **detector1**, never detector2. Both arms recombine at BS2, so full paths through either mirror may reach detector1.
- Output channel 2: `bs2.out_d2_n → detector2.in_s`; full directed source-to-terminal paths must end at **detector2**, never detector1.
- Neither output arrow may end on BS2's unused face, a mirror, or empty canvas.

## Scope limits

The redrawn diagram records optical topology and the source's qualitative no-sample complementarity. It does not claim measured intensities, a specific commercial instrument's port labels, 50:50 splitting for every implementation, or safety/alignment feasibility. The article notes that non-50:50 splitters are also used; BS labels here mean the conventional symmetric reading of "half-silvered mirror".
