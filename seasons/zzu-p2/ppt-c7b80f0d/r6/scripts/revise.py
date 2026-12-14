"""Local revisions only. Keep unrelated package parts byte-identical."""
import argparse
from io import BytesIO
from pathlib import Path
import re
from types import SimpleNamespace
from zipfile import ZipFile

from pptx import Presentation
import run_case as engine
from talk import read, write, positive, select, evidence


def frame(slide, op):
    shape, = [s for s in slide.shapes if s.shape_id == op["shape"]]
    if "cell" in op:
        r, c = op["cell"]
        if not all(type(i) is int and i > 0 for i in (r, c)):
            raise ValueError("Use one-based [row, column]")
        cell = shape.table.cell(r-1, c-1)
        if cell.is_spanned or cell.is_merge_origin:
            raise ValueError("Inspect merged cells manually")
        return cell.text_frame
    return shape.text_frame


def replace(slide, op):
    tf = frame(slide, op)
    old, new = op["old"], op["new"]
    if not old or not new or old == new or tf.text.count(old) != 1:
        raise ValueError("Expected one unique old substring and a distinct replacement: " + str(op))
    hits = [r for p in tf.paragraphs for r in p.runs if old in r.text]
    if len(hits) != 1 or any(c in new for c in "\r\n\v"):
        raise ValueError("Edit one run at a time to retain styling: " + old)
    expected = tf.text.replace(old, new)
    hits[0].text = hits[0].text.replace(old, new)
    if tf.text != expected:
        raise ValueError("Unexpected replacement")
    return expected


def verify_cell(slide, op, refs, pages):
    """Compare an actual table cell with a single header and leading row label."""
    a, b = op["source"]
    h = op["header"]
    if not all(type(n) is int and n > 0 for n in (a, b, h)):
        raise ValueError("Use one-based source and header indices")
    row, head = refs[a-1], refs[h-1]
    if (row["locator_kind"] != "table" or row["pdf_page"] != head["pdf_page"]
            or row["locator"] != head["locator"] or head["line"] >= row["line"]):
        raise ValueError("Expected one table, header first")
    def fields(ref):
        line = [x for x in pages[ref["pdf_page"]].splitlines() if x.strip()][ref["line"]-1]
        return list(re.finditer(r"\S+(?: \S+)*", line))
    data, labels = fields(row), fields(head)
    src = data[b-1]
    aligned = [x.group() for x in labels if x.end() > src.start() and x.start() < src.end()]
    table, = [s.table for s in slide.shapes if s.shape_id == op["shape"]]
    r, c = op["cell"]
    key = op.get("key", 1)
    target = table.cell(r-1, c-1).text.strip()
    if (r <= 1 or c <= 1 or type(key) is not int or not 1 <= key < b
            or any(re.search(r"[A-Za-z一-龥]", v.group()) for v in data[key:b-1])
            or data[key-1].group() != table.cell(r-1, 0).text.strip()
            or aligned != [table.cell(0, c-1).text.strip()] or target != src.group()):
        raise ValueError("Check table value, row key and aligned column header")
    return dict(shape=op["shape"], row=r, col=c, value=target, row_key=data[key-1].group(), column=aligned[0],
                evidence_id=row["evidence_id"], header_id=head["evidence_id"], field=b)


def sync_table(slide, config, refs, pages):
    """Resolve a complete rectangular patch from the original header and row names."""
    shape, = [s for s in slide.shapes if s.shape_id == config["shape"]]
    table = shape.table
    header, rows = config["header"], config["rows"]
    if type(header) is int:
        header = [header]
    idx = header + rows
    if (len(header) not in (1, 2) or len(rows) != len(table.rows)-1 or len(set(idx)) != len(idx)
            or any(type(r) is not int or r < 1 or r > len(refs) for r in idx)):
        raise ValueError("sync needs one or two header refs and one ref per data row")
    first = refs[header[0]-1]
    page = first["pdf_page"]
    lines = [s for s in pages[page].splitlines() if s.strip()]
    a, b = config.get("span", [0, None])
    if type(a) is not int or a < 0 or b is not None and (type(b) is not int or b <= a):
        raise ValueError("Bad column span")
    def line(i):
        ref = refs[i-1]
        if ref["locator_kind"] != "table" or ref["pdf_page"] != page or ref["locator"] != first["locator"]:
            raise ValueError("All sync refs must identify one table on one page")
        s = lines[ref["line"]-1]
        if any(k and k < len(s) and not (s[k].isspace() or s[k-1].isspace()) for k in (a,b)):
            raise ValueError("span splits a word")
        return s[a:b].strip()
    raw = [line(r) for r in header]
    hnums = [refs[r-1]["line"] for r in header]
    if hnums != sorted(set(hnums)) or any(refs[r-1]["line"] <= hnums[-1] for r in rows):
        raise ValueError("Header must precede all rows")
    if len(raw)==2:
        lower = raw[1].split()
        size = next((k for k in range(1,len(lower)) if len(lower)%k==0 and lower[:k]*(len(lower)//k)==lower),0)
        upper = raw[0].split()
        if not size or len(upper) not in (len(lower)//size, len(lower)//size+1):
            raise ValueError("Expected repeating subheaders and one group label per block")
        names = [g+" "+label for g in upper[-(len(lower)//size):] for label in lower[:size]]
    else:
        names = re.split(r"\s{2,}",raw[0])
        if len(names)==1:
            names = raw[0].split()
        if config.get("stub",False):
            names = names[1:]
    aliases = config.get("aliases",{})
    keys = [table.cell(i,0).text.strip() for i in range(1,len(table.rows))]
    cols = [" ".join(table.cell(0,c).text.split()) for c in range(1,len(table.columns))]
    if (any(names.count(col)!=1 for col in cols) or len(set(cols))!=len(cols) or set(aliases)-set(keys)
            or len(set(keys))!=len(keys) or len(set(aliases.get(k,k) for k in keys))!=len(keys)):
        raise ValueError("Column missing or ambiguous, or duplicate row alias")
    def words(s):
        return re.findall(r"\w+",s.casefold())
    ops, checked = [], []
    for r,(key,refno) in enumerate(zip(keys,rows),2):
        full = line(refno).split()
        src = " ".join(full[:-len(names)])
        if not src or src != aliases.get(key,key):
            raise ValueError("Row label differs from mapped PDF row: "+key)
        # Aliases may expand abbreviations but must retain the same ordered words.
        tail = words(src)[-len(words(key)):]
        if len(tail)!=len(words(key)) or not all(re.fullmatch(".*?".join(map(re.escape,x))+".*", y)
                                                for x,y in zip(tail,words(key))):
            raise ValueError("Use exact row keys or ordered expansions of their abbreviations")
        for c,col in enumerate(cols,2):
            f = len(full)-len(names)+names.index(col)+1
            value = full[f-1]
            missing = value in ("-","–","—","−")
            new = config.get("missing",value) if missing else value
            if missing and new not in ("-","–","—","−"):
                raise ValueError("Do not substitute measurements for missing entries")
            old = table.cell(r-1,c-1).text
            if old!=new:
                ops.append(dict(shape=shape.shape_id, cell=[r,c], old=old, new=new, source=[refno,f], header=header))
            checked.append(dict(shape=shape.shape_id, row=r,col=c,value=new,row_key=key,column=col,
                                source_row=src,source_value=value,field=f,span=[a,b],
                                evidence_id=refs[refno-1]["evidence_id"],header_ids=[refs[h-1]["evidence_id"] for h in header]))
    return ops, checked



def write_package(prs, src, parts, extra_rels):
    # Do not iterate prs.slides on the source. python-pptx renames reordered slide parts.
    buf = BytesIO()
    prs.save(buf)
    final = BytesIO()
    with ZipFile(src) as old, ZipFile(buf) as new, ZipFile(final, "w") as out:
        originals = set(old.namelist())
        if len(originals) != len(old.namelist()) or any(k.startswith("_xmlsignatures/") for k in originals):
            raise ValueError("Duplicate parts or signed deck: use native editor")
        if extra_rels:
            parts |= set(new.namelist()) - originals
            parts |= {"[Content_Types].xml", *extra_rels}
            if not any(k.startswith("ppt/notesMasters/notesMaster") for k in originals):
                parts.add("ppt/_rels/presentation.xml.rels")
        for key in sorted(originals | parts):
            z = new if key in parts else old
            out.writestr(z.getinfo(key), z.read(key))
    reopened = Presentation(final)
    with ZipFile(src) as old, ZipFile(final) as new:
        changed = [k for k in new.namelist() if k not in originals or new.read(k) != old.read(k)]
        if not set(changed) <= parts:
            raise ValueError("Unexpected change outside target parts")
    return reopened, changed, final.getvalue()


def revise(w, out, story):
    manifest = read(w/"input_manifest.json")
    base = select(manifest, story.get("deck"), {".pptx"})
    paper = select(manifest, story.get("paper"), {".pdf"})
    pages = {p["pdf_page"]: p["text"] for p in read(w/paper["text_pages_file"])["pages"]}
    src = Path(base["path"])
    dst = out/"presentation.pptx"
    if src.resolve() == dst.resolve() or engine._sha256(src) != base["sha256"]:
        raise ValueError("Keep the input untouched and rerun discover if changed")
    prs = Presentation(src)
    slides = [prs.part.related_slide(s.rId) for s in prs._element.sldIdLst]
    if len(slides) != len(story["slides"]):
        raise ValueError("Give one item per slide, including preserved pages")
    names = [str(s.part.partname) for s in slides]
    note_parts = [str(s.notes_slide.part.partname) for s in slides if s.has_notes_slide]
    if len(set(names)) != len(names) or len(set(note_parts)) != len(note_parts):
        raise ValueError("Shared slide or notes part, use a native editor")
    parts, rels, checks, log = set(), set(), {}, []
    for i, (slide, item) in enumerate(zip(slides, story["slides"]), 1):
        name = str(slide.part.partname).lstrip("/")
        ops = item.get("edits", [])
        if "sync" in item:
            if ops:
                raise ValueError("Use sync or edits on a page, not both")
            refs = [evidence(v, f"s{i:02d}e{n}", paper, pages, "result") for n,v in enumerate(item["refs"],1)]
            ops,_ = sync_table(slide,item["sync"],refs,pages)
        for op in ops:
            key = (i, op["shape"], tuple(op.get("cell", [])))
            if key in checks and "cell" in op:
                raise ValueError("Supply one final replacement per cell")
            checks[key] = (i, op, replace(slide, op))
            parts.add(name)
            log.append(dict(slide=i, edit=op))
        if "notes" in item:
            if not slide.has_notes_slide:
                rels.add("ppt/slides/_rels/" + Path(name).name + ".rels")
            note = slide.notes_slide
            if note.notes_text_frame.text != item["notes"]:
                note.notes_text_frame.text = item["notes"]
                parts.add(str(note.part.partname).lstrip("/"))
                log.append(dict(slide=i, edit="speaker notes"))
    if not log:
        raise ValueError("No changes requested")
    result, changed, raw = write_package(prs, src, parts, rels)
    for i, op, expected in checks.values():
        if frame(result.slides[i-1], op).text != expected:
            raise ValueError("Edit readback failed or repeated target: " + str(op))
    records, times, errors = [], {}, []
    for i, (slide, item) in enumerate(zip(result.slides, story["slides"]), 1):
        sid = f"s{i:02d}"
        times[sid] = positive(item["seconds"], sid)
        title = slide.shapes.title
        title = title.text if title is not None and title.text else item["title"]
        notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
        if notes != item.get("notes", notes):
            raise ValueError("Unexpected notes on " + sid)
        refs = [evidence(v, f"{sid}e{n}", paper, pages, "result") for n, v in enumerate(item["refs"], 1)]
        if not refs:
            raise ValueError("Map all slides to the paper: " + sid)
        cells = []
        if "sync" in item:
            pending,cells = sync_table(slide,item["sync"],refs,pages)
            if pending:
                raise ValueError("Unexpected table values after saving")
        for op in item.get("edits", []):
            if "cell" in op and (op.get("source") or re.search(r"\d", op["old"] + op["new"])):
                try:
                    cells.append(verify_cell(slide, op, refs, pages))
                except (IndexError, KeyError, ValueError, TypeError) as e:
                    errors.append(dict(code="revision_cell_unverified", category="scientific", slide_id=sid,
                                       message=f"Check source, row and header for {op}: {e}"))
        elements = [dict(kind="table", element_id=f"{sid}t{n}", rows=t)
                    for n, t in enumerate(engine._slide_tables(slide), 1)]
        for el, shape in zip(elements, (s for s in slide.shapes if s.has_table)):
            el["cell_sources"] = [x for x in cells if x["shape"] == shape.shape_id]
        records.append(dict(slide_id=sid, base_slide=i, claim_id=sid+"c", claim=title, title=title,
                            notes=notes, citations=item.get("citations", []), evidence=refs,
                            edits=[e["edit"] for e in log if e["slide"]==i and isinstance(e["edit"],dict)], checked_edits=cells, elements=elements))
    case_id = manifest["case_id"]
    meta = dict(change_records=log)
    if story.get("limits"):
        meta["uncertainties"] = story["limits"]
    plan = dict(schema_version="paper-deck-plan/v1", case_id=case_id, base_mode="edit", scope="local_revision",
                base_source_id=base["source_id"], slides=records, revision_issues=errors,
                timing_plan=dict(limit_seconds=positive(story["seconds"], "seconds"), allocations=times),
                result_fields=story.get("fields", {}), result_metadata=meta)
    out.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(raw)
    write(w/"plan.json", plan)
    write(out/"deck_plan_snapshot.json", plan)
    write(out/"evidence_map.json", dict(schema_version="paper-deck-evidence-map/v1", case_id=case_id,
          base_mode="edit", slide_count=len(records), slides=records, source_sha256=base["sha256"],
          changed_parts=changed, presentation_sha256=engine._sha256(dst)))
    (out/"speaker_notes.md").write_text(engine.deck_builder.speaker_notes_markdown(case_id, records), encoding="utf-8")
    return changed


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--work", type=Path, default=Path("/app/work"))
    cli.add_argument("--out", type=Path, default=Path("/app/output"))
    cli.add_argument("--story", type=Path)
    args = cli.parse_args()
    work, out = args.work.resolve(), args.out.resolve()
    print("Changed parts:", revise(work, out, read(args.story or work/"revision.json")))
    opts = SimpleNamespace(work=work, out=out, plan=work/"plan.json", renderer="auto",
                           visual_review=work/"review-pending.no-review")
    rc, report = engine.command_verify(opts)
    print(report["summary"])
    engine.command_finalize(opts)
    raise SystemExit(rc)
