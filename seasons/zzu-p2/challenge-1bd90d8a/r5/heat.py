"""Source-addressed rectangular cells. Categorical axes or measured bin coordinates."""

import hashlib
import json
import math

from source import num, require


def axis(raw, mode, edges, name):
    values = list(dict.fromkeys(raw))
    if edges is not None:
        require(mode == "numeric", "Explicit edges need numeric " + name)
    if mode == "numeric":
        pairs = sorted((num(label, name), label) for label in values)
        ticks, values = map(list, zip(*pairs))
        require(
            len(set(ticks)) == len(ticks), name + ": multiple labels for one coordinate"
        )
        if edges is None:
            require(len(ticks) >= 2, "One numeric coordinate requires explicit edges")
            mids = [(i + j) / 2 for i, j in zip(ticks, ticks[1:])]
            edges = [2 * ticks[0] - mids[0], *mids, 2 * ticks[-1] - mids[-1]]
            basis = "midpoints, outer half spacing"
        else:
            basis = "explicit bin boundaries"
        require(
            len(edges) == len(values) + 1
            and all(math.isfinite(i) for i in edges)
            and all(l < t < h for l, t, h in zip(edges, ticks, edges[1:])),
            "Need increasing edges enclosing each " + name + " coordinate",
        )
    else:
        ticks = list(range(len(values)))
        edges = [j - 0.5 for j in range(len(ticks) + 1)]
        basis = "first appearance, categorical"
    return dict(labels=values, ticks=ticks, edges=edges, basis=basis)


def tick_spec(a, meta):
    if not a.edge_ticks:
        return meta
    labels = [format(v, ".12g") for v in meta["edges"]]
    require(len(labels) == len(set(labels)), "Use distinct physical boundaries")
    return dict(labels=labels, ticks=meta["edges"])


def rgb_fn(a):
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgb

    if not a.anchors:
        cmap = plt.get_cmap(a.cmap)
        require(cmap.N >= 256, "Use a continuous colormap")
        return cmap
    require(a.cmap == "viridis", "Specify --anchors alone, without a named colormap")
    low, mid, high = [to_rgb(c) for c in a.anchors]

    def blend(p):
        l, h, f = (low, mid, 2 * p) if p <= 0.5 else (mid, high, 2 * p - 1)
        return tuple(
            math.floor(255 * ((1 - f) * u + f * v) + 0.5000000001) / 255
            for u, v in zip(l, h)
        )

    return blend


def prepare(a, records, sources, edits, scale, k, b):
    require(
        a.value and len(a.y) == 1 and len({a.x, a.y[0], a.value}) == 3,
        "Heatmap: specify different --x COLUMN --y ROW --value FIELD",
    )
    require(
        not (
            a.group
            or a.dates
            or a.bounds
            or a.error
            or a.errors
            or a.flag
            or a.xticks
            or a.yticks
            or a.xlim
            or a.ylim
            or a.zero
            or a.sort
            or a.color
            or a.legend
        )
        and a.xscale == a.yscale == "linear",
        "Use grid axes and --clim for heatmaps",
    )
    missing = set(a.missing + [""])

    def absent(v):
        return v is None or str(v).strip() in missing

    from matplotlib.colors import to_hex

    require(
        not (a.equal or a.edge_ticks) or a.grid == ["numeric", "numeric"],
        "Use two numeric axes for --equal or --edge-ticks",
    )
    cells = {}
    changes = []
    for ref, row in records:
        if any(f not in row or str(row[f]) != v for f, v in a.where):
            continue
        require(
            all(not absent(row.get(c)) for c in [a.x, a.y[0]]),
            ref + ": missing coordinate",
        )
        pair = str(row[a.x]), str(row[a.y[0]])
        require(pair not in cells, ref + ": duplicate heatmap cell " + repr(pair))
        raw = row.get(a.value)
        cell = dict(row=ref, raw=raw)
        cells[pair] = cell
        if absent(raw):
            cell["state"] = "null" if a.value in row else "absent_field"
            continue
        value = num(raw, ref)
        if (ref, a.value) in edits:
            from decimal import Decimal

            old, new = edits.pop((ref, a.value))
            require(
                Decimal(str(raw)) == Decimal(old) and value != num(new, ref),
                ref + ": stale or no-op edit",
            )
            require(not absent(new), ref + ": edit would insert a missing code")
            changes.append(
                dict(row=ref, field=a.value, old=raw, new=new, reason=a.reason)
            )
            value = num(new, ref)
        cell.update(effective=value, value=scale(value), state="observed")
    require(not edits, "Unmatched edit or missing value")
    require(cells, "No cells after filtering")
    xs, ys = zip(*cells)
    x = axis(xs, a.grid[0], a.xedges, "x")
    y = axis(ys, a.grid[1], a.yedges, "y")
    require(len(x["ticks"]) * len(y["ticks"]) <= 5000, "Split large matrices")
    values = [c["value"] for c in cells.values() if "value" in c]
    require(values, "No numeric cells")
    lo, hi = a.clim or (min(values), max(values))
    if not a.clim and lo == hi:
        lo -= 0.5
        hi += 0.5
    require(
        math.isfinite(hi - lo) and lo < hi and lo <= min(values) <= max(values) <= hi,
        "Color limits must increase and cover all display values; no silent saturation",
    )
    marks = []
    for j, row in enumerate(y["labels"]):
        for i, col in enumerate(x["labels"]):
            c = cells.get((col, row), dict(row=None, raw=None, state="absent_cell"))
            uid = (
                "cell-"
                + hashlib.sha256(
                    json.dumps([a.x, col, a.y[0], row, a.value]).encode()
                ).hexdigest()[:16]
            )
            c.update(
                id=uid,
                field=a.value,
                x_raw=col,
                y_raw=row,
                x=x["ticks"][i],
                y=y["ticks"][j],
                extent=x["edges"][i : i + 2] + y["edges"][j : j + 2],
            )
            if "value" in c:
                c["fraction"] = (c["value"] - lo) / (hi - lo)
                c["label"] = format(
                    c["value"], ".6g" if a.labels is None else f".{a.labels}f"
                )
                if a.signed:
                    if c["value"] > 0:
                        c["label"] = "+" + c["label"]
                    elif c["value"] == 0:
                        c["label"] = "0"
            else:
                require(
                    a.gap, f"{row} / {col}: missing cell. Inspect and confirm --gap"
                )
                c["label"] = "NA"
            marks.append(c)
    gaps = [c["id"] for c in marks if "value" not in c]
    return dict(
        sources=sources,
        options=vars(a),
        changes=changes,
        axes=dict(x=x, y=y),
        marks=marks,
        gaps=gaps,
        units=dict(source=a.unit, display=a.to or a.unit, factor=k, offset=b),
        scale=dict(
            limits=[lo, hi],
            cmap=a.cmap
            if not a.anchors
            else "sRGB linear from low to midpoint to high",
            anchors=a.anchors,
            missing=to_hex(a.na_color),
            direction="up" if a.grid[1] == "numeric" else "down",
        ),
    ), {}


def plot(a, d, base, configure, save):
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_hex, to_rgb
    from matplotlib.patches import Rectangle

    x, y = d["axes"].values()
    unit = d["units"]["display"]
    labels = dict(
        xlabel=a.xlabel or a.x,
        ylabel=a.ylabel or a.y[0],
        colorlabel=(a.quantity or a.value) + (f" ({unit})" if unit else ""),
    )
    if a.title:
        labels["title"] = a.title
    if a.note or d["gaps"]:
        labels["note"] = "   ·   ".join(
            s for s in ["NA = missing" if d["gaps"] else "", a.note] if s
        )
    d["labels"] = labels
    configure(a, d, [*x["labels"], *y["labels"], *labels.values()])
    fig = plt.figure(figsize=[v / 25.4 for v in a.mm], dpi=100, layout="constrained")
    gs = fig.add_gridspec(1, 2, width_ratios=[24, 1], wspace=0.06)
    ax, bar = [fig.add_subplot(g) for g in gs]
    ax.set_xlim(x["edges"][0], x["edges"][-1])
    bottom, top = y["edges"][0], y["edges"][-1]
    ax.set_ylim(*((bottom, top) if a.grid[1] == "numeric" else (top, bottom)))
    ax.set_xlabel(labels["xlabel"]).set_gid("xlabel")
    ax.set_ylabel(labels["ylabel"]).set_gid("ylabel")
    if "title" in labels:
        fig.suptitle(a.title, fontsize=a.size + 2, gid="title")
    if "note" in labels:
        fig.supxlabel(labels["note"], fontsize=a.size * 0.9, gid="note")
    cmap = rgb_fn(a)
    if a.equal:
        ax.set_aspect("equal", adjustable="box")
    for c in d["marks"]:
        l, r, b, t = c["extent"]
        uid = c["id"]
        color = to_hex(cmap(c["fraction"])) if "value" in c else d["scale"]["missing"]
        require(
            not d["gaps"] or "value" not in c or color != d["scale"]["missing"],
            "Missing color conflict; change --cmap",
        )
        c["color"] = color
        ax.add_patch(
            Rectangle(
                (l, b),
                r - l,
                t - b,
                facecolor=color,
                edgecolor="white",
                lw=0.45,
                gid=uid,
            )
        )
        if not a.no_values or "value" not in c:
            lum = sum(
                w * ((v + 0.055) / 1.055) ** 2.4 if v > 0.04045 else w * v / 12.92
                for w, v in zip([0.2126, 0.7152, 0.0722], to_rgb(color))
            )
            ax.text(
                (l + r) / 2,
                (b + t) / 2,
                c["label"],
                ha="center",
                va="center",
                color="black" if lum > 0.179 else "white",
                gid=uid + "-value",
            )
    lo, hi = d["scale"]["limits"]
    bar.set(xlim=(0, 1), ylim=(lo, hi), xticks=[])
    bar.yaxis.tick_right()
    bar.yaxis.set_label_position("right")
    bar.set_ylabel(labels["colorlabel"]).set_gid("colorlabel")
    for aa in [ax, bar]:
        for side in aa.spines.values():
            side.set_visible(False)
    for spine in ax.spines.values():
        spine.set_visible(True)
        spine.set_color('#637685')
        spine.set_linewidth(.5)
    for i in range(256):
        bar.add_patch(
            Rectangle(
                (0, lo + (hi - lo) * i / 256),
                1,
                (hi - lo) / 256,
                ec="none",
                antialiased=False,
                fc=cmap((i + 0.5) / 256),
                gid=f"swatch-{i}",
            )
        )
    cv = [lo + (hi - lo) * i / 4 for i in range(5)]
    ct = [format(v, ".10g") for v in cv]
    require(len(set(ct)) == 5, "Use display units keeping color ticks distinct")
    d["color_ticks"] = dict(ticks=cv, labels=ct)
    for which, axis, meta in [
        ("x", ax.xaxis, x),
        ("y", ax.yaxis, y),
        ("c", bar.yaxis, d["color_ticks"]),
    ]:
        if which != "c":
            meta = tick_spec(a, meta)
        axis.set_ticks(meta["ticks"], meta["labels"])
        for i, tick in enumerate(axis.get_major_ticks()):
            uid = f"{which}tick-{i}"
            tickline = tick.tick2line if which == "c" else tick.tick1line
            label = tick.label2 if which == "c" else tick.label1
            if which == "x" and a.rotate:
                label.set_rotation(a.rotate)
                label.set_ha("right")
            tickline.set_gid(uid)
            label.set_gid(uid + "-text")
    fig.canvas.draw()
    fig.set_layout_engine("none")
    if d["gaps"]:
        box = (
            next(t for t in fig.texts if t.get_gid() == "note")
            .get_window_extent()
            .transformed(fig.transFigure.inverted())
        )
        w, h = [0.85 * a.size * 25.4 / (72 * v) for v in a.mm]
        require(box.x0 > 1.7 * w, "Shorten missing-data note or increase width")
        chip = Rectangle(
            (box.x0 - 1.5 * w, (box.y0 + box.y1 - h) / 2),
            w,
            h,
            transform=fig.transFigure,
            facecolor=d["scale"]["missing"],
            edgecolor="#627280",
            linewidth=0.55,
            gid="missing-key",
        )
        fig.add_artist(chip)
        d["missing_key"] = {"id": "missing-key", "label": "NA", "count": len(d["gaps"])}

    by_id = {t.get_gid(): t for t in ax.texts}
    d["layout_warnings"] = []
    for c in d["marks"]:
        artist = by_id.get(c["id"] + "-value")
        if artist:
            l, r, b, t = c["extent"]
            box = artist.get_window_extent().transformed(ax.transData.inverted())
            if box.xmin < l or box.xmax > r or box.ymin < b or box.ymax > t:
                d["layout_warnings"].append("Label too large: " + c["id"])
    save(a, d, base, fig)


def check(a, d, ids, text, uses, path, color, near):
    from matplotlib.colors import to_hex

    palette = rgb_fn(a)
    lo, hi = d["scale"]["limits"]

    def measure(name, index, meta, direction):
        if name != "c":
            meta = tick_spec(a, meta)
        coords = []
        for i, (v, t) in enumerate(zip(meta["ticks"], meta["labels"])):
            uid = f"{name}tick-{i}"
            text(uid + "-text", t)
            coords.append((v, uses(uid)[0][index]))
        first, last = coords[0], coords[-1]
        if len(coords) == 1:
            l, r = meta["edges"]
            rect = ids[d["marks"][0]["id"]].find("./{*}path")
            clip = rect.get("clip-path").split("#")[1][:-1]
            frame = ids[clip].find("./{*}rect")
            start = float(frame.get(["x", "y"][index]))
            end = start + float(frame.get(["width", "height"][index]))
            if direction < 0:
                start, end = end, start
            first, last = (l, start), (r, end)
        factor = (last[1] - first[1]) / (last[0] - first[0])
        require(factor * direction > 0, "Grid direction")

        def project(v):
            return (v - first[0]) * factor + first[1]

        for v, p in coords:
            near(p, project(v), name)
        return project

    X = measure("x", 0, d["axes"]["x"], 1)
    Y = measure("y", 1, d["axes"]["y"], 1 if a.grid[1] == "category" else -1)
    if a.equal:
        near(abs(X(1) - X(0)), abs(Y(1) - Y(0)), "equal physical scales")
    values = [lo + (hi - lo) * i / 4 for i in range(5)]
    scale = dict(ticks=values, labels=[format(v, ".10g") for v in values])
    require(d["color_ticks"] == scale, "Color axis")
    C = measure("c", 1, scale, -1)
    if d["gaps"]:
        color("missing-key", d["scale"]["missing"], False)
    for i in range(256):
        uid = f"swatch-{i}"
        color(uid, to_hex(palette((i + 0.5) / 256)), False)
        for (_, v), j in zip(path(uid), [i, i, i + 1, i + 1]):
            near(v, C(lo + (hi - lo) * j / 256), uid)
    require(
        {k for k in ids if k.startswith("cell-") and not k.endswith("-value")}
        == {c["id"] for c in d["marks"]},
        "Cell set",
    )
    for c in d["marks"]:
        uid = c["id"]
        expected = (
            to_hex(palette(float((c["value"] - lo) / (hi - lo))))
            if "value" in c
            else d["scale"]["missing"]
        )
        require(c["color"] == expected, uid + ": unexpected color")
        color(uid, expected, False)
        l, r, b, t = c["extent"]
        pts = path(uid)
        require(len(pts) == 4, uid + ": need a rectangle")
        for (u, v), x, y in zip(pts, [l, r, r, l], [b, b, t, t]):
            near(u, X(x), uid)
            near(v, Y(y), uid)
        if not a.no_values or "value" not in c:
            text(uid + "-value", c["label"])
            el = ids[uid + "-value"].find(".//{*}text")
            tr = el.get("transform", "")
            import re

            require(
                not tr
                or re.fullmatch(r"rotate\(-?0(?:\.0+)?(?:[ ,]+[-+0-9.eE]+){2}\)", tr),
                uid + ": moved cell text",
            )
            near(float(el.get("x")), X((l + r) / 2), uid)
            require(
                abs(float(el.get("y")) - Y((b + t) / 2)) < a.size * 0.55,
                uid + ": label outside cell center",
            )
