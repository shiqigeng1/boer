# Reading a pair from evidence

The narrative source supplies context, method and scope quotes and locators. For PDF include a 1-based page on each. The two observations may come from a separate table. Verify the selected metric, units, population, time, treatment, test split and analysis against the brief before selecting keys. The program checks the specified coordinates. Choosing the right scientific comparison still requires judgment.

## Contrast job

Use the shape in examples/contrast/job.json. With simple text, use a full, unique physical line for each numeric quote, its L-number and exact label. Plain named pairs such as “East 12 West 8” work. Bare adjacent numbers, censoring, scientific notation and intervals need explicit handling in a custom scene. Never strip a bound or error bar.

For a CSV or TSV replace the entire focus and reference objects with labels only. Add a shared table selector to the job. Here is a synthetic fragment.

```json
{
  "table":{"source":"results.csv","version":"example","group":"Arm","where":{"Set":"held out","Day":"7"},"column":"Retention (%)"},
  "focus":{"label":"Film"},
  "reference":{"label":"Glass"},
  "metric":"Retention · day 7",
  "unit":"%",
  "difference_unit":"percentage points",
  "range":[0,100]
}
```

For a free layout or native edit, save just this fragment in selection.json and run `python scripts/observations.py selection.json /app/work`. Use the resulting exact tokens, column names, locators and formula in your mapping. For a custom spec with simple named pairs, set source_label on the corresponding values entry to the exact label immediately before the value. This is an extra quote check. Keep the original record.

Use exact headers including case. Put the measured column name on the figure. Optional delimiter, header_line (1-based) and unit_column support other flat files. For wide data with groups as columns, omit group and column, put the metric and all fixed keys in where, and use column names as labels. For compound headers like East_share_pct and West_share_pct use table.indicator equal to share_pct (or set metric to this exact field). A shared suffix or prefix and matching unit are checked. Set table.groups to both group strings in order if group names span multiple words. For simple group columns like East and West keep the measurement in the shared row keys. Arbitrary column codes still need the source dictionary and visual checks. A supplied value is an assertion only. Duplicate matches, missing cells and mismatches fail. A percent difference in level is in percentage points. For an additional relative change set relative to true, optionally relative_places to 0–4. This prints 100 × (focus − reference) / reference in percent beside the finding. Use only for nonnegative measurements with a meaningful zero and positive denominator. Never treat fractions as percent values without an explicit conversion and provenance.

For whitespace-aligned PDF tables substitute a selector such as `{"mode":"layout","page":4,"header_line":5,"column":"Test","occurrence":1,"last_line":17}`. Inspect that page alone via `pdftotext -layout -enc UTF-8 -f 4 -l 4 paper.pdf -`. Count lines including blanks. Use a one-token lower header and the exact printed row labels with two or more spaces before the data. If a column name repeats choose its 1-based occurrence under the correct parent heading. Check the upper heading, metric and unit in the rendered page and cite them in context.locator. Selection uses character positions under that header, preserving blank cells. Check the saved token and coordinates yourself. Irregular spacing, merged cells, multiple units, wrapped rows and footnotes may require a custom scene with manual visual locators.

For a replacement from the same table use `{"reference":{"label":"Other"},"reason":"Requested alternate comparator"}` with --replace. Keep the scope independent of sign. For a Chinese subtitle set difference_label to 上组减下组. A non-English custom scene may be preferable. Rerun from authoring.json with the original sources available. The shared interval is a distance on one scale. It represents neither uncertainty nor a time trend.

## Supplied SVG with a different reference

Use scripts/reference_edit.py for text leaves and linear coordinates. Inspect source XML and its original render first. Enumerate all dependent IDs, including any title, desc, difference and conclusion. Use a separate job like this synthetic shape.

```json
{
  "case_file":"case.json","svg":"original.svg","version":"1","reason":"Update comparator",
  "table":{"source":"results.csv","group":"Arm","where":{"Day":"7"},"column":"Retention (%)"},
  "unit":"%","focus":{"label":"Film"},"old_reference":"Glass","reference":{"label":"Other"},
  "pixels":[1600,900],"target":480,
  "text":{"control-label":"{reference}","control-rate":"{b}%","gap":"{delta} pp","reading":"{focus} {relation} {reference}"},
  "marks":[{"id":"control-dot","field":"cx","axis":[0,100,500,1300]}],
  "allowed_pixels":[[24,350,1540,440],[110,550,1240,650]]
}
```

Run `python scripts/reference_edit.py --job edit.json --out fresh --work scratch`. The same text template must reproduce the exact old leaf. Fields are focus, reference, a, b, relation, unit, delta and du. Map a linear mark with [low value, high value, low coordinate, high coordinate] in local SVG units. Bar lengths require zero origins. Set tight rectangles in rendered pixels [left, top, right exclusive, bottom exclusive]. Use original aspect ratio. Compare edit.json with the requested changes. Protected pixels outside the rectangles must match. A pixel match cannot detect an omitted change. Check old labels, colors, data attributes and hidden descriptions separately. Supply sources and summary for unchanged material and complete result.json. For rich text, unsupported formats, shared definitions, non-linear axes or different source files use a targeted native edit with the same checks.
