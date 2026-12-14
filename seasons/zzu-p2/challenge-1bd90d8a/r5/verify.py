"""Re-read tables and measure the exported Matplotlib SVG against its visible ticks."""

import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from source import build, digest, load, require


def verify(base):
    from draw import parser
    from PIL import Image, ImageStat

    base = Path(base)
    d = load(str(base) + ".map.json")
    a = parser().parse_args(d["argv"])
    fresh, series = build(a)
    for key in (
        ("sources", "options", "changes", "units", "gaps", "scale", "axes")
        if a.kind == "heatmap"
        else (
            "sources",
            "changes",
            "units",
            "x_units",
            "gaps",
            "options",
            "categories",
            "series",
            "dates",
        )
    ):
        require(fresh[key] == d[key], "Re-read differs: " + key)
    require(len(fresh["marks"]) == len(d["marks"]), "Mark count")
    for old, new in zip(d["marks"], fresh["marks"]):
        require(
            all(old.get(k) == v for k, v in new.items()),
            "Stale data: " + str(new["row"]),
        )
    root = ET.parse(str(base) + ".svg").getroot()
    ids = {}
    for node in root.iter():
        require(not node.tag.endswith("}image"), "Raster in SVG")
        uid = node.get("id")
        if uid:
            require(uid not in ids, "Duplicate ID " + uid)
            ids[uid] = node

    def text(uid, t):
        items = ids[uid].findall(".//{*}text")
        require(
            len(items) == 1 and "".join(items[0].itertext()) == t,
            "Text mismatch " + uid,
        )

    def uses(uid):
        return [
            (float(e.get("x")), float(e.get("y")))
            for e in ids[uid].findall(".//{*}use")
        ]

    def path(uid):
        p = ids[uid].find("./{*}path")
        require(p is not None, "Missing path " + uid)
        return [
            (float(x), float(y))
            for x, y in re.findall(r"[ML]\s+([-\d.eE+]+)\s+([-\d.eE+]+)", p.get("d"))
        ]

    def color(uid, expected, marker):
        artist = ids[uid].find(".//{*}use" if marker else "./{*}path")
        require(
            artist is not None
            and re.search(
                r"(?:^|;)\s*"
                + ("stroke" if uid.startswith("curve-") else "fill")
                + r":\s*"
                + expected.lower()
                + r"\s*(;|$)",
                artist.get("style", "").lower(),
            ),
            "Series color: " + uid,
        )

    for node in root.iter():
        tag = node.tag.split("}")[-1]
        if tag in ("svg", "g", "use", "path", "text", "rect"):
            style = node.get("style", "").lower().replace(" ", "")
            require(
                all(
                    node.get(k) is None and k + ":" not in style
                    for k in (
                        "display",
                        "visibility",
                        "opacity",
                        "fill-opacity",
                        "stroke-opacity",
                        "transform",
                    )
                    if k != "transform" or tag != "text"
                ),
                "Hidden or transformed artist " + str(node.get("id")),
            )
    for uid, t in d["labels"].items():
        text(uid, t)
    unit = a.to or a.unit
    suffix = f" ({unit})" if unit else ""
    required = {
        "xlabel": (a.xlabel or a.x) + (f" ({a.xto or a.xunit})" if a.xunit else ""),
        "ylabel": (a.ylabel or a.y[0]) + ("" if a.kind == "heatmap" else suffix),
    }
    if a.title:
        required["title"] = a.title
    if a.kind == "heatmap":
        required["colorlabel"] = (a.quantity or a.value) + suffix
        note = "   ·   ".join(
            s for s in ["NA = missing" if fresh["gaps"] else "", a.note] if s
        )
    else:
        status = "× missing" if a.dates and fresh["gaps"] else ""
        if a.flag:
            status += "   + " + a.flag[2]
        note = "   ·   ".join(s for s in [a.meaning, status, a.note] if s)
        require(set(d["keys"]) == set(series), "Series labels")
    if note:
        required["note"] = note
    require(d["labels"] == required, "Wrong quantity, units, title or uncertainty")
    for name, item in d.get("keys", {}).items():
        require(
            item["text"]
            == dict(a.legend).get(name, f"{a.group} {name}" if a.group else name),
            "Legend text mismatch",
        )
        text(item["id"] + "-text", item["text"])
        color(item["id"], item["color"], a.kind != "bar")
    errors = []

    def near(actual, expected, uid):
        delta = abs(actual - expected)
        require(delta < 0.002, f"{uid}: geometry mismatch {delta:.5g} pt")
        errors.append(delta)

    def axis(which, j):
        scale = math.log10 if getattr(a, which + "scale") == "log" else float
        pairs = []
        for tick in d["ticks"][which]:
            uid = tick["id"]
            text(uid + "-text", tick["text"])
            value = tick["value"]
            if which == "y" or not (a.dates or a.kind == "bar"):
                require(
                    math.isclose(float(tick["text"]), value, rel_tol=1e-10),
                    "Tick rounding",
                )
            pairs.append((scale(value), uses(uid)[0][j]))
        (v0, x0), (v1, x1) = pairs[0], pairs[-1]
        if v1 == v0:
            rect = root.find(".//{*}clipPath/{*}rect")
            v0, v1 = d["limits"][j]
            x0 = float(rect.get("x"))
            x1 = x0 + float(rect.get("width"))
        require(v1 > v0 and (x1 - x0) * (1 if j == 0 else -1) > 0, "Axis direction")
        slope = (x1 - x0) / (v1 - v0)
        for v, x in pairs:
            near(x, x0 + (v - v0) * slope, which + " tick")
        return lambda v: x0 + (scale(v) - v0) * slope

    if a.kind == "heatmap":
        from heat import check

        check(a, d, ids, text, uses, path, color, near)
        centers = d["marks"]
        edges = []
    else:
        X, Y = axis("x", 0), axis("y", 1)
        centers = {}
        for m in d["marks"]:
            uid = m["id"]
            x = m["x"]
            if a.kind == "bar":
                n = len(series)
                x += (d["series"].index(m["series"]) - (n - 1) / 2) * 0.78 / n
            near(m["plot_x"], x, uid)
            target = (X(x), Y(m["y"]))
            centers[uid] = target
            if a.kind == "bar":
                pts = path(uid)
                require(len(pts) == 4, uid + " bar")
                for j, (_, v) in enumerate(pts):
                    near(v, Y(0) if j < 2 else target[1], uid)
                actual = ((pts[0][0] + pts[1][0]) / 2, pts[2][1])
            else:
                (actual,) = uses(uid)
            color(uid, d["keys"][m["series"]]["color"], a.kind != "bar")
            near(actual[0], target[0], uid)
            near(actual[1], target[1], uid)
            if a.labels is not None:
                text(uid + "-value", format(m["y"], f".{a.labels}f"))
            if "low" in m:
                e = uid + "-err"
                for pts in (path(e), uses(e)):
                    require(len(pts) == 2, "Missing error endpoints " + e)
                    for (u, v), bound in zip(pts, [m["low"], m["high"]]):
                        near(u, target[0], e)
                        near(v, Y(bound), e)
        if a.dates:
            for j, name in enumerate(d["series"]):
                for q, gap in enumerate(g for g in series[name] if "id" not in g):
                    uid = f"status-{j}-{q}"
                    near(uses(uid)[0][0], X(gap["x"]), uid)
        require(
            {k for k in ids if k.startswith("curve-")} == set(d["paths"]),
            "Unlisted line or gap connection",
        )
        if a.kind == "bar":
            require(
                [(t["text"], t["value"]) for t in d["ticks"]["x"]]
                == [(v, i) for i, v in enumerate(fresh["categories"])],
                "Wrong category order",
            )
        if a.dates:
            for tick in d["ticks"]["x"]:
                require(
                    tick["value"] % a.step == 0
                    and tick["text"] == fresh["dates"][int(tick["value"] / a.step)],
                    "Wrong calendar label",
                )
        edges = set()
        for uid, seq in d["paths"].items():
            pts = path(uid)
            require(len(pts) == len(seq), "Wrong line length: " + uid)
            for (u, v), mid in zip(pts, seq):
                near(u, centers[mid][0], uid)
                near(v, centers[mid][1], uid)
            edges.update(zip(seq, seq[1:]))
            color(uid, d["keys"][d["series"][int(uid.split("-")[1])]]["color"], False)
        expected = {
            (l["id"], r["id"])
            for seq in series.values()
            for l, r in zip(seq, seq[1:])
            if "id" in l and "id" in r
        }
        require(
            edges == (expected if a.kind == "line" else set()),
            "Unexpected series/gap connection",
        )
    with Image.open(str(base) + ".png") as im:
        dims = im.size
        dpi = im.info.get("dpi")
        require(dpi and all(abs(x - a.dpi) < 0.1 for x in dpi), "PNG DPI")
        require(
            all(abs(u - v / 25.4 * a.dpi) < 1.1 for u, v in zip(dims, a.mm)),
            "PNG dimensions",
        )
        require(ImageStat.Stat(im.convert("L")).stddev[0] > 1, "Blank PNG")
    pdf = Path(str(base) + ".pdf").read_bytes()
    require(
        pdf.startswith(b"%PDF") and b"/FontFile2" in pdf,
        "PDF or embedded TrueType font missing",
    )
    for ext in ("png", "svg", "pdf"):
        f = Path(str(base) + "." + ext)
        require(digest(f) == d["files"][f.name], "Export changed: " + f.name)
    return dict(
        series=len(series),
        marks=len(centers),
        segments=len(edges),
        gaps=len(d["gaps"]),
        changes=len(d["changes"]),
        max_delta_pt=max(errors),
        pixels=dims,
        dpi=dpi,
        layout_review=d["layout_warnings"] + d["warnings"],
        observed=len(centers) - len(d["gaps"]) if a.kind == "heatmap" else len(centers),
        overlapping_intervals_first_100=d.get("overlapping_intervals", []),
        coincident_groups=len(d.get("coincident", [])),
        scope="Source replay, SVG geometry and text, PNG dimensions and PDF font stream. Visually review all formats and scientific choices.",
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python verify.py /app/output/figure")
    print(verify(Path(sys.argv[1])))
