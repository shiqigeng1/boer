"""Select a single native chart point, verify cell provenance and update caches."""
from __future__ import annotations

import copy
import io
import math
import posixpath
import re
try:
    from lxml import etree as ET
except ImportError:
    import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
}
ET.register_namespace("c", NS["c"])
ET.register_namespace("r", NS["r"])

CELL_RANGE = re.compile(r"\$?([A-Z]{1,3})\$?([1-9]\d*)(?::\$?([A-Z]{1,3})\$?([1-9]\d*))?$")


class ChartDataError(RuntimeError):
    """A chart-data selection, binding or consistency failure."""


def relationships(archive, part):
    rel_name = f"{PurePosixPath(part).parent}/_rels/{PurePosixPath(part).name}.rels"
    if rel_name not in archive.namelist():
        return {}
    return {rel.attrib["Id"]: rel.attrib for rel in ET.fromstring(archive.read(rel_name)).findall("pr:Relationship", NS)}


def resolve(part, target):
    if not isinstance(target, str) or target.startswith("//") or ":" in target or "\\" in target:
        raise ChartDataError(f"Unsupported external or unresolved package target: {target}")
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(part), target))
    resolved=resolved.lstrip("/")
    if resolved.startswith("../"):
        raise ChartDataError(f"Relationship target escapes the PPTX package: {target}")
    return resolved


def chart_title(root):
    return "".join(node.text or "" for node in root.findall("./c:chart/c:title//a:t", NS))


def numeric(value, location):
    if isinstance(value, bool):
        raise ChartDataError(f"Expected a numeric value at {location}, not a Boolean")
    if isinstance(value, float) and not math.isfinite(value):
        raise ChartDataError(f"Non-finite number at {location}")
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as error:
        raise ChartDataError(f"Expected a numeric value at {location}: {value!r}") from error
    if not number.is_finite():
        raise ChartDataError(f"Non-finite number at {location}")
    return number


def number_text(value):
    return format(value, "f")


def cached_points(container):
    if container is None:
        return []
    indices=[int(p.get("idx")) for p in container.findall("./c:pt",NS)]
    if len(set(indices))!=len(indices):raise ChartDataError("Duplicate chart point index")
    return {int(point.attrib["idx"]): (point.findtext("./c:v", namespaces=NS) or "")
            for point in container.findall("./c:pt", NS)}


def series_records(chart_root):
    records = []
    for ordinal, series in enumerate(chart_root.findall("./c:chart/c:plotArea/*/c:ser", NS), 1):
        name_nodes = series.findall("./c:tx//c:v", NS) + series.findall("./c:tx//a:t", NS)
        names = [node.text or "" for node in name_nodes]
        if len(names) != 1:
            raise ChartDataError("Series must have exactly one readable cached or rich-text label")
        categories = None
        category_kind = None
        category_functor = series.findtext("./c:cat/c:multiLvlStrRef/c:f", namespaces=NS)
        cursor = series.find("./c:cat/c:multiLvlStrRef/c:multiLvlStrCache", NS)
        if cursor is not None:
            levels = cursor.findall("./c:lvl", NS)
            if len(levels) != 1:
                raise ChartDataError("Multi-level categories need explicit paths; a single label is ambiguous")
            categories = cached_points(levels[0])
            category_kind = "single-level multiLvlStrRef/multiLvlStrCache"
        else:
            for reference, cache in (("strRef", "strCache"), ("numRef", "numCache")):
                candidate = series.find(f"./c:cat/c:{reference}/c:{cache}", NS)
                if candidate is not None:
                    categories = cached_points(candidate)
                    category_kind = f"cat/{reference}/{cache}"
                    category_functor = series.findtext(f"./c:cat/c:{reference}/c:f", namespaces=NS)
                    break
        if not categories or not category_functor:
            raise ChartDataError("Series needs one resolvable strRef, numRef or single-level category cache")
        cache = series.find("./c:val/c:numRef/c:numCache", NS)
        value_formula = series.findtext("./c:val/c:numRef/c:f", namespaces=NS)
        if cache is None or not value_formula:
            raise ChartDataError("Series needs an embedded numeric value range and numCache; literal/scatter-only binding is not supported")
        recorded = {
            "name": names[0], "ordinal": ordinal, "categories": categories,
            "category_kind": category_kind, "category_formula": category_functor,
            "values": cached_points(cache), "value_formula": value_formula,
        }
        records.append({"record": recorded, "element": series, "value_cache": cache})
    return records


def workbook_sheet_index(workbook):
    if "xl/workbook.xml" not in workbook.namelist():
        raise ChartDataError("Embedded workbook is not an OOXML XLSX/XLSM ZIP with xl/workbook.xml")
    root = ET.fromstring(workbook.read("xl/workbook.xml"))
    rels = relationships(workbook, "xl/workbook.xml")
    sheet_names = {}
    for sheet in root.findall("./s:sheets/s:sheet", NS):
        rid = sheet.attrib.get(f"{{{NS['r']}}}id")
        if rid not in rels:
            raise ChartDataError(f"Worksheet relationship is missing: {rid}")
        relation = rels[rid]
        if relation.get("TargetMode") == "External":
            raise ChartDataError("Only worksheets embedded in the XLSX are supported")
        sheet_names[sheet.attrib["name"]] = resolve("xl/workbook.xml", relation["Target"])
    shared_strings = []
    if "xl/sharedStrings.xml" in workbook.namelist():
        strings = ET.fromstring(workbook.read("xl/sharedStrings.xml"))
        shared_strings = ["".join(node.text or "" for node in item.findall(".//s:t", NS))
                          for item in strings.findall("./s:si", NS)]
    return sheet_names, shared_strings


def cell_text(cell, shared_strings):
    kind = cell.attrib.get("t", "n")
    if kind == "s":
        raw = cell.findtext("./s:v", namespaces=NS)
        try:
            return shared_strings[int(raw)]
        except (ValueError, IndexError, TypeError) as error:
            raise ChartDataError(f"Invalid shared-string reference in {cell.attrib.get('r')}") from error
    if kind == "inlineStr":
        return "".join(node.text or "" for node in cell.findall(".//s:is//s:t", NS))
    return cell.findtext("./s:v", namespaces=NS) or ""


def column_number(label):
    value = 0
    for letter in label:
        value = value * 26 + ord(letter) - 64
    return value


def column_label(number):
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def worksheet_rect(formula):
    if not isinstance(formula, str) or "!" not in formula:
        raise ChartDataError(f"Expected a worksheet range, got {formula!r}")
    sheet_name, address = formula.rsplit("!", 1)
    if sheet_name.startswith("[") or "[" in sheet_name or "]" in sheet_name:
        raise ChartDataError("External workbook references are not eligible for embedded editing")
    if sheet_name.startswith("'") and sheet_name.endswith("'"):
        sheet_name = sheet_name[1:-1].replace("''", "'")
    match = CELL_RANGE.fullmatch(address)
    if not match:
        raise ChartDataError(f"Only a literal rectangular cell/range formula is supported: {formula}")
    left_column, top, right_column, bottom = match.groups()
    right_column = right_column or left_column
    bottom = bottom or top
    left, right, top_row, bottom_row = column_number(left_column), column_number(right_column), int(top), int(bottom)
    if left > right or top_row > bottom_row:
        raise ChartDataError(f"Reversed worksheet range is not supported: {formula}")
    return sheet_name, left, top_row, right, bottom_row


def cell_at(formula, point_index):
    sheet_name, left, top_row, right, bottom_row = worksheet_rect(formula)
    if not isinstance(point_index, int) or isinstance(point_index, bool):
        raise ChartDataError(f"Cached point index must be an integer, not {point_index!r}")
    width, height = right - left + 1, bottom_row - top_row + 1
    if point_index < 0 or point_index >= width * height:
        raise ChartDataError(f"Cached point index {point_index} is outside worksheet range {formula}")
    offset_row, offset_column = divmod(point_index, width)
    return sheet_name, f"{column_label(left + offset_column)}{top_row + offset_row}"


def category_matches(value, category, category_kind):
    # String labels are identifiers: 01 and 1 are not interchangeable categories.
    if category_kind != "cat/numRef/numCache":
        return value == category
    try:
        return numeric(value, "worksheet category") == numeric(category, "requested category")
    except ChartDataError:
        return False


def workbook_reference(archive, chart_part, chart_root):
    external = chart_root.find("./c:externalData", NS)
    if external is None:
        raise ChartDataError(f"Chart {chart_part} has no embedded workbook link")
    rid = external.attrib.get(f"{{{NS['r']}}}id")
    relation = relationships(archive, chart_part).get(rid)
    if not relation or relation.get("TargetMode") == "External" or not relation.get("Type", "").endswith("/package"):
        raise ChartDataError(f"Chart {chart_part} does not link to an embedded workbook package")
    part = resolve(chart_part, relation["Target"])
    if part not in archive.namelist():
        raise ChartDataError(f"Embedded workbook part is missing: {part}")
    return part


def verify_scope(root,series,book,updates):
    # The selected value range may touch the result cell, but no other binding
    # (including chart titles and categories) may observe a changed input.
    own = series["element"].find("c:val/c:numRef/c:f",NS)
    for f in root.findall(".//c:f",NS):
        name,left,top,right,bottom = worksheet_rect(f.text or "")
        if name not in book.sheet_names:
            raise ChartDataError("Cannot establish worksheet identity: "+name)
        for row in updates:
            if name!=row["sheet"]: continue
            _,x,y,_,_=worksheet_rect("s!"+row["cell"])
            if left<=x<=right and top<=y<=bottom and not (f is own and row["target"]):
                raise ChartDataError(f"Changed cell also feeds another chart binding: {f.text}")


class Workbook:
    def __init__(self, archive, chart_part, chart_root):
        self.chart_part = chart_part
        self.part = workbook_reference(archive, chart_part, chart_root)
        self.data = archive.read(self.part)
        try:
            self.archive = zipfile.ZipFile(io.BytesIO(self.data))
        except zipfile.BadZipFile as error:
            raise ChartDataError("Legacy binary .xls data or an unrecognized embedded workbook is not supported") from error
        self.sheet_names, self.shared_strings = workbook_sheet_index(self.archive)
        self.sheet_roots = {}
        self.index={}

    def cell(self, sheet_name, address):
        if sheet_name not in self.sheet_names:
            raise ChartDataError(f"Worksheet {sheet_name!r} is absent from the embedded workbook {self.part}")
        part = self.sheet_names[sheet_name]
        if part not in self.archive.namelist():
            raise ChartDataError(f"Worksheet part is absent from the embedded workbook: {part}")
        if part not in self.sheet_roots:
            self.sheet_roots[part]=ET.fromstring(self.archive.read(part))
        root=self.sheet_roots[part]
        if part not in self.index:
            cells={}
            for c in root.findall("./s:sheetData/s:row/s:c",NS):
                cells.setdefault(c.get("r"),[]).append(c)
            self.index[part]=cells
        matches = self.index[part].get(address,[])
        if len(matches) != 1:
            raise ChartDataError(f"Worksheet cell {sheet_name}!{address} must occur exactly once; found {len(matches)}")
        return matches[0], part


def chart_context(archive, slide_part, frame):
    label = frame.find("./p:nvGraphicFramePr/p:cNvPr", NS)
    if label is None:
        raise ChartDataError("Graphic frame has no nonvisual name/id metadata")
    chart_node = frame.find("./a:graphic/a:graphicData/c:chart", NS)
    if chart_node is None:
        raise ChartDataError("Graphic frame does not reference a native Office chart")
    rid = chart_node.attrib.get(f"{{{NS['r']}}}id")
    relation_map = relationships(archive, slide_part)
    relation = relation_map.get(rid)
    if not relation or relation.get("TargetMode") == "External" or not relation.get("Type", "").endswith("/chart"):
        raise ChartDataError("Chart frame has no valid internal chart relationship")
    part = resolve(slide_part, relation["Target"])
    root = ET.fromstring(archive.read(part))
    return {"shape_id": label.attrib.get("id"), "shape_name": label.attrib.get("name", ""),
            "chart_part": part, "chart_root": root, "chart_title": chart_title(root)}


def select_chart(archive, slide_part, slide_root, request, before=True):
    if "expected_label" in request and (not isinstance(request["expected_label"], str) or not request["expected_label"]):
        raise ChartDataError("expected_label must be a non-empty exact display string when provided")
    candidates = []
    for frame in slide_root.findall(".//p:graphicFrame", NS):
        if frame.find("./a:graphic/a:graphicData/c:chart", NS) is None:
            continue
        candidate = chart_context(archive, slide_part, frame)
        title_ok = request.get("chart_title") is None or candidate["chart_title"] == request["chart_title"]
        name_ok = not request.get("shape_name") or candidate["shape_name"] == request.get("shape_name")
        id_ok = request.get("shape_id") is None or candidate["shape_id"] == str(request["shape_id"])
        if title_ok and name_ok and id_ok:
            candidates.append(candidate)
    if len(candidates) != 1:
        raise ChartDataError(f"Chart selector must match exactly one native chart on slide {request.get('slide')}; found {len(candidates)}. Inspect chart_title/shape_name; do not infer a value from a similar label.")
    chart = candidates[0]
    users = []
    for path in archive.namelist():
        if not path.startswith("ppt/") or not path.endswith(".xml"):
            continue
        rels = relationships(archive, path)
        references = {rid for rid, rel in rels.items()
                      if rel.get("Type","").endswith("/chart") and rel.get("TargetMode") != "External"
                      and resolve(path, rel["Target"]) == chart["chart_part"]}
        if references:
            for node in ET.fromstring(archive.read(path)).findall(".//c:chart", NS):
                if node.get("{%s}id" % NS["r"]) in references:
                    users.append(path)
    if users != [slide_part]:
        raise ChartDataError("Chart part is shared or unresolved: " + str(users))
    if request.get("chart_title") is None and not request.get("shape_name") and request.get("shape_id") is None:
        raise ChartDataError("Provide an exact chart_title, or inspect and add a qualifying shape name")
    workbook = Workbook(archive, chart["chart_part"], chart["chart_root"])
    name = request.get("series")
    if not isinstance(name, str) or not name:
        raise ChartDataError("The chart edit needs a non-empty exact series label")
    matches = [record for record in series_records(chart["chart_root"]) if record["record"]["name"] == name]
    if len(matches) != 1:
        raise ChartDataError(f"Series selector {name!r} matched {len(matches)} entries in {chart['chart_title']!r}; no value was changed")
    series = matches[0]
    category = str(request.get("category", ""))
    if not category:
        raise ChartDataError("The chart edit needs a non-empty exact category label")
    selected = [index for index, value in series["record"]["categories"].items()
                if category_matches(value, category, series["record"]["category_kind"])]
    if len(selected) != 1:
        raise ChartDataError(f"Category {category!r} matched {len(selected)} cached points for series {name!r}; no value was changed")
    index = selected[0]
    if expected_occurrences(request) != 1:
        raise ChartDataError("A chart edit handles exactly one selected category value")
    if index not in series["record"]["values"]:
        raise ChartDataError(f"Category index {index} is missing from the numeric cache")
    cache_value = numeric(series["record"]["values"][index], f"{chart['chart_part']} point {index}")
    value_sheet, address = cell_at(series["record"]["value_formula"], index)
    cell, sheet_part = workbook.cell(value_sheet, address)
    from formulas import verify_input
    updates=verify_input(workbook,(value_sheet,address),request,before)
    for u in updates:
        u["target"]=(u["sheet"],u["cell"])==(value_sheet,address)
    verify_scope(chart["chart_root"],series,workbook,updates)
    old = numeric(request.get("old"), "requested old value")
    new = numeric(request.get("new"), "requested new value")
    expected = old if before else new
    cell_value=expected
    if cache_value != expected:
        raise ChartDataError(f"Chart cache has {cache_value}, expected {expected}")
    for other in series_records(chart["chart_root"]):
        meta=other["record"]
        name_ref = other["element"].find("c:tx/c:strRef/c:f", NS)
        if name_ref is not None:
            label,_=workbook.cell(*cell_at(name_ref.text,0))
            if cell_text(label,workbook.shared_strings)!=meta["name"]:
                raise ChartDataError("Series name differs between workbook and chart cache")
        for field in ("category_formula","value_formula"):
            _,x1,y1,x2,y2=worksheet_rect(meta[field])
            if (x1!=x2 and y1!=y2) or (x2-x1+y2-y1+1)!=len(meta["categories"]):
                raise ChartDataError("Incomplete or non-vector chart binding: "+meta[field])
        if sorted(meta["categories"])!=list(range(len(meta["categories"]))) or not meta["values"].keys()<=meta["categories"].keys():
            raise ChartDataError("Incomplete or misaligned chart point indices")
        for j,v in meta["categories"].items():
            nm,addr=cell_at(meta["category_formula"],j)
            actual=cell_text(workbook.cell(nm,addr)[0],workbook.shared_strings)
            if not category_matches(actual,v,meta["category_kind"]):
                raise ChartDataError(f"Stale category binding at {nm}!{addr}")
            nm,addr=cell_at(meta["value_formula"],j)
            if (nm,addr)==(value_sheet,address): continue
            if j not in meta["values"] and addr not in workbook.index.get(workbook.sheet_names[nm],{}):
                if workbook.sheet_names[nm] in workbook.index: continue
            other_cell,_=workbook.cell(nm,addr)
            observed=cell_text(other_cell,workbook.shared_strings)
            cached=meta["values"].get(j,"")
            if not observed and not cached: continue
            if numeric(observed,addr)!=numeric(cached,addr):
                raise ChartDataError(f"Stale numeric binding at {nm}!{addr}")
    return {"updates":updates, "chart": chart, "workbook": workbook, "series": series, "index": index, "cell": cell,
            "sheet_part": sheet_part, "sheet_name": value_sheet, "cell_address": address,
            "cached_value": cache_value, "cell_value": cell_value}


def expected_occurrences(request):
    value = request.get("expected_occurrences", 1)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def public_chart_summary(context):
    chart = context
    try:
        workbook = Workbook(context["archive"], chart["chart_part"], chart["chart_root"])
        summary = {"shape_id": chart["shape_id"], "shape_name": chart["shape_name"],
                   "chart_part": chart["chart_part"], "chart_title": chart["chart_title"],
                   "embedded_workbook_part": workbook.part, "supported": True,
                   "value_representation": "embedded numeric values or verified arithmetic formulas, paired with chart cache",
                   "series": [], "warnings": []}
        for record in series_records(chart["chart_root"]):
            entry = record["record"]
            cells = {}
            for index, value in entry["categories"].items():
                try:
                    label, address = cell_at(entry["value_formula"], index)
                    cells[str(index)] = f"{label}!{address}"
                except ChartDataError as error:
                    cells[str(index)] = f"unsupported range: {error}"
            summary["series"].append({key: value for key, value in entry.items()})
            summary["series"][-1]["worksheet_value_cells"] = cells
        from isolation import consumers
        summary["chart_users"]=consumers(context["archive"],chart["chart_part"])
        summary["workbook_users"]=consumers(context["archive"],workbook.part)
        summary["formula_cells"]=[]
        for name,part in workbook.sheet_names.items():
            for c in ET.fromstring(workbook.archive.read(part)).findall("./s:sheetData/s:row/s:c[s:f]",NS):
                if len(summary["formula_cells"])==100:
                    summary["warnings"].append("First 100 formulas shown. Inspect workbook for remaining cells.")
                    break
                summary["formula_cells"].append(dict(sheet=name,cell=c.get("r"),formula=c.findtext("s:f",namespaces=NS),value=cell_text(c,workbook.shared_strings)))
        return summary
    except (ChartDataError, zipfile.BadZipFile, KeyError, ET.ParseError) as error:
        return {"shape_id": chart["shape_id"], "shape_name": chart["shape_name"],
                "chart_part": chart["chart_part"], "chart_title": chart["chart_title"],
                "supported": False, "warning": str(error), "series": []}


def inspect_slide_charts(archive, slide_part, slide_root):
    charts = []
    for frame in slide_root.findall(".//p:graphicFrame", NS):
        if frame.find("./a:graphic/a:graphicData/c:chart", NS) is None:
            continue
        context = chart_context(archive, slide_part, frame)
        context["archive"] = archive
        charts.append(public_chart_summary(context))
    return charts


def apply_value_edit(archive, slide_part, request):
    slide_root = ET.fromstring(archive.read(slide_part))
    binding = select_chart(archive, slide_part, slide_root, request)
    if request.get("slide") is None:
        raise ChartDataError("Chart edit requires a slide number for its audit record")
    context = binding["chart"]
    workbook = binding["workbook"]
    series = binding["series"]
    index = binding["index"]
    new = numeric(request["new"], "requested new value")
    updated_caches = []
    containers = [("value", series["value_cache"])]
    for label_cache in series["element"].findall(".//c:dLbls/c:numCache", NS):
        containers.append(("data_labels", label_cache))
    for number, (kind, container) in enumerate(containers):
        points = container.findall(f"./c:pt[@idx='{index}']", NS)
        if len(points) != 1:
            raise ChartDataError(f"Expected one idx={index} point in {kind} cache; found {len(points)}")
        value_node = points[0].find("./c:v", NS)
        if value_node is None or numeric(value_node.text or "", f"{kind} cache") != binding["cached_value"]:
            raise ChartDataError(f"{kind} cache does not match the declared original value at point {index}")
        updated_caches.append({"kind": kind, "point_index": index,
                               "path": f"c:ser[{series['record']['name']}]/c:v[{index}]"})
    original_sheet_value = binding["cell"].findtext("./s:v",namespaces=NS)
    touched=set()
    for u in binding["updates"]:
        c,part=workbook.cell(u["sheet"],u["cell"])
        v=c.find("s:v",NS)
        if v is None:v=ET.SubElement(c,"{%s}v"%NS["s"])
        v.text=u["new"]
        touched.add(part)
    original_cache_values = [point.findtext("./c:v", namespaces=NS)
                             for kind, container in containers
                             for point in container.findall(f"./c:pt[@idx='{index}']", NS)]
    for kind, container in containers:
        container.find(f"./c:pt[@idx='{index}']/c:v", NS).text = number_text(new)
    worksheet_part = binding["sheet_part"]
    workbook_payload = io.BytesIO()
    with zipfile.ZipFile(workbook_payload, "w") as output:
        output.comment = workbook.archive.comment
        for info in workbook.archive.infolist():
            data = serialize_xml(workbook.sheet_roots[info.filename]) if info.filename in touched else workbook.archive.read(info.filename)
            output.writestr(copy.copy(info), data)
    workbook.archive.close()
    chart_part = context["chart_part"]
    modified = {chart_part: serialize_xml(context["chart_root"]), workbook.part: workbook_payload.getvalue()}
    record = {"type": "native_chart_value", "slide": request.get("slide"),
              "shape_id": context["shape_id"], "shape_name": context["shape_name"],
              "chart_title": context["chart_title"], "chart_part": chart_part,
              "series": request["series"], "category": request["category"], "point_index": index,
              "embedded_workbook_part": workbook.part, "worksheet_part": worksheet_part,
              "worksheet": binding["sheet_name"], "cell": binding["cell_address"],
              "old": number_text(numeric(request["old"], "old")), "new": number_text(new),
              "worksheet_value_before": original_sheet_value, "cells":binding["updates"],
              "chart_cache_values_before": original_cache_values,
              "updated_value_caches": updated_caches,
              "logical_data_points_changed": 1,
              "native_display_readback_required": True,
              "display_label_policy": "Only indexed numeric data-label caches are updated. Custom text is not rewritten as if it were a data value. Read DataLabel.Text in the actual supporting application and inspect the real render; a successful package write alone does not prove display-label correctness."}
    return modified, record


def readback(archive, slide_part, request, before):
    slide_root = ET.fromstring(archive.read(slide_part))
    binding = select_chart(archive, slide_part, slide_root, request, before=before)
    return {"updates":binding["updates"],"chart_part": binding["chart"]["chart_part"], "chart_title": binding["chart"]["chart_title"],
            "series": request["series"], "category": request["category"], "point_index": binding["index"],
            "embedded_workbook_part": binding["workbook"].part, "worksheet": binding["sheet_name"],
            "cell": binding["cell_address"], "worksheet_value": number_text(binding["cell_value"]),
            "cached_value": number_text(binding["cached_value"]),
            "native_display_label_not_proven_by_xml": True}


def serialize_xml(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
