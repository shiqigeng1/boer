"""Copy only the selected chart/workbook path. Preserve all other consumers."""
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
import posixpath as pp
from chart_values import (ET, NS, ChartDataError, serialize_xml, resolve, relationships,
                          chart_context, workbook_reference)

RID = "{%s}id" % NS["r"]


def relname(part):
    return pp.join(pp.dirname(part), "_rels", pp.basename(part)+".rels")


def consumers(z, part):
    sources = []
    for name in z.namelist():
        if not name.endswith(".rels") or "/_rels/" not in name:
            continue
        owner = pp.join(pp.dirname(pp.dirname(name)), pp.basename(name)[:-5])
        for rel in ET.fromstring(z.read(name)):
            if rel.get("TargetMode") != "External" and rel.get("Target") and resolve(owner, rel.get("Target")) == part:
                sources.append(owner)
    return sources


def detach(z, slide, req):
    root = ET.fromstring(z.read(slide))
    hits = []
    for frame in root.findall(".//p:graphicFrame", NS):
        node = frame.find("./a:graphic/a:graphicData/c:chart",NS)
        if node is None:
            continue
        ctx = chart_context(z, slide, frame)
        keys = [k for k in ("shape_id","shape_name","chart_title") if req.get(k) is not None]
        if keys and all(str(req[k])==ctx[k] for k in keys):
            hits.append((ctx,node))
    if len(hits)!=1:
        raise ChartDataError(f"Select exactly one chart by shape_id/name or title; found {len(hits)}")
    ctx,node = hits[0]
    rid = node.get(RID)
    chart = ctx["chart_part"]
    book = workbook_reference(z,chart,ctx["chart_root"])
    old_charts = consumers(z,chart)
    old_books = consumers(z,book)
    clone_chart = old_charts!=[slide] or sum(e.get(RID)==rid for e in root.iter())!=1
    if not clone_chart and old_books==[chart]:
        return {}, None
    if not book.lower().endswith(".xlsx") or relname(book) in z.namelist():
        raise ChartDataError("Only a stand-alone embedded .xlsx can be detached")
    changes = {}
    types = ET.fromstring(z.read("[Content_Types].xml"))
    used = {n.casefold() for n in z.namelist()}
    def allocate(old,stem,suffix):
        n = 1
        while True:
            new = pp.join(pp.dirname(old),stem+str(n)+suffix)
            if new.casefold() not in used and relname(new).casefold() not in used:
                break
            n += 1
        for e in list(types):
            if e.get("PartName")=="/"+old:
                ET.SubElement(types,e.tag,PartName="/"+new,ContentType=e.get("ContentType"))
                changes["[Content_Types].xml"] = serialize_xml(types)
                break
        changes[new] = z.read(old)
        return new
    dest = chart
    if clone_chart:
        dest = allocate(chart, "chart", ".xml")
        rels = ET.fromstring(z.read(relname(slide)))
        rel = next(x for x in rels if x.get("Id")==rid)
        if sum(e.get(RID)==rid for e in root.iter())>1:
            taken = {x.get("Id") for x in rels}
            new_id = next("rId"+str(i) for i in range(1,len(taken)+2) if "rId"+str(i) not in taken)
            rel = ET.SubElement(rels,rel.tag,Id=new_id,Type=rel.get("Type"))
            node.set(RID,new_id)
            changes[slide] = serialize_xml(root)
        rel.set("Target",pp.relpath(dest,pp.dirname(slide)))
        changes[relname(slide)] = serialize_xml(rels)
    new_book = allocate(book,"Microsoft_Excel_Sheet",".xlsx")
    rels = ET.fromstring(z.read(relname(chart)))
    ext = ctx["chart_root"].find("./c:externalData",NS).get(RID)
    link = next(x for x in rels if x.get("Id")==ext)
    link.set("Target",pp.relpath(new_book,pp.dirname(dest)))
    changes[relname(dest)] = serialize_xml(rels)
    return changes, dict(chart=[chart,dest],workbook=[book,new_book],
                         prior_chart_references=old_charts,prior_workbook_references=old_books)


def write(z, changes, dest):
    with ZipFile(dest,"w",ZIP_DEFLATED) as out:
        for part in z.namelist():
            if part not in changes:
                out.writestr(part,z.read(part))
        for k,v in changes.items():
            out.writestr(k,v)


def edit(z, slide, req, mods):
    """Apply any pending text edits before chart isolation on the same page."""
    from chart_values import apply_value_edit
    buf = BytesIO()
    write(z,mods,buf)
    with ZipFile(buf) as current:
        delta, audit = detach(current,slide,req)
        mods.update(delta)
        if delta:
            buf2 = BytesIO()
            write(current,delta,buf2)
            with ZipFile(buf2) as isolated:
                update,record = apply_value_edit(isolated,slide,req)
        else:
            update,record = apply_value_edit(current,slide,req)
    mods.update(update)
    record["isolation"] = audit
    return record
