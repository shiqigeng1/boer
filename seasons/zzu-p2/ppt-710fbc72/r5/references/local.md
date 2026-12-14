# Scoped edits on the starting deck

Use this route when other slides, layouts and objects must stay as supplied. Keep the original file and the approved edit list separate. First inspect the deck in presentation order, including hidden slides.

```bash
python "$SKILL_ROOT/scripts/local_edit.py" inspect --source "$SRC" --out "$WORK"
```

Read `local-inventory.json`. Match the requested page, shape name, literal text, source evidence and rendered appearance. Use actual IDs from this inventory. Rules are a nonempty JSON array, applied in order. The following values only illustrate the interface.

```json
[
  {"page":2,"id":"3","find":"Trial 1","replace":"Trial A","size":20,"bold":true,"color":"16345A","font":"Arial"},
  {"page":3,"id":"4","cell":[1,2],"find":"Time","replace":"Time (s)"},
  {"page":3,"id":"3","notes":true,"find":"as above","replace":"see Table 2"},
  {"page":4,"id":"5","box":[60,90,280,160]}
]
```

- Use only authorized edits. Page numbers, table rows and columns start at 1. For notes, use the **notes body** shape ID. For merged cells, use the top-left owner. Changing cell text does not update a chart or other dependent data.
- `find` matches exactly once inside a single paragraph, across contiguous regular runs only. No wildcard, field, equation or line-break replacement. Include enough context to disambiguate repeated text. Style affects the matched span only. Specify only the keys required. Size and box coordinates are in points, color is RGB hex. Font sets Latin, East Asian and complex-script faces. Check availability first.
- Existing run boundaries distribute new characters up to the original run lengths, with the remainder placed in the final affected run. Use smaller edits if shortening would empty a run or move text across a hyperlink or formatting boundary. Review linked spans after editing. 
- `box` is [left, top, width, height] for top-level shapes on the canvas. Preserve picture aspect ratio. Graphic frames support moves only. Group children support text edits in place. No master, animation or data changes.

```bash
python "$SKILL_ROOT/scripts/local_edit.py" run --source "$SRC" --out "$OUT" --rules "$WORK/edits.json" --name edited.pptx
python "$SKILL_ROOT/scripts/local_edit.py" verify --source "$SRC" --out "$OUT" --rules "$WORK/edits.json" --name edited.pptx
```

Use a fresh destination. A nonzero exit means stop and inspect the issue before using any previous output. `local-audit.json` records source/output hashes, selected parts and rules. Verification compares each uncompressed part with the original or a replay of the authorized modifications, including the rest of the target slide. Keep the exact output for verification. Office reserialization may change unrelated XML bytes, so use a separate copy for the edit-and-save test. Render both original and output at identical resolution. Check text reflow, contrast, links and any changed pixels outside the requested area. Resolve differences or report a partial result. Deliver evidence, review and result files per the main guide.

