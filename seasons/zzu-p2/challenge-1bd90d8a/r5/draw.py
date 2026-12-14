"""Plot directly from raw scientific tables. See --help."""

import argparse
import datetime as dt
import math
import platform
import shutil
import sys
import tempfile
import warnings
from pathlib import Path

from source import build, digest, dump, require


def parser():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("files", nargs="+")
    for k in ("inspect", "sort", "gap", "transparent", "zero"):
        p.add_argument("--" + k, action="store_true")
    for k in (
        "array",
        "sheet",
        "x",
        "group",
        "xlabel",
        "ylabel",
        "error",
        "meaning",
        "unit",
        "to",
        "reason",
        "title",
        "note",
        "font",
        "case-id",
        "source",
    ):
        p.add_argument("--" + k)
    for k in ("header", "end", "step", "dpi", "labels"):
        p.add_argument(
            "--" + k, type=int, default=dict(header=1, step=1, dpi=300).get(k)
        )
    for k in ("offset", "factor", "size", "rotate"):
        p.add_argument(
            "--" + k, type=float, default=dict(offset=0, size=9, rotate=0).get(k)
        )
    for k in ("xscale", "yscale"):
        p.add_argument("--" + k, choices=["linear", "log"], default="linear")
    p.add_argument("--flag", nargs=3, metavar=("COLUMN", "REGEX", "DESCRIPTION"))
    p.add_argument(
        "--kind", choices=["line", "scatter", "bar", "heatmap"], default="line"
    )
    p.add_argument("--out", default="/app/output")
    p.add_argument("--stem", default="figure")
    p.add_argument("--y", nargs="+")
    p.add_argument("--missing", action="append", default=[])
    for k in ("where", "edit", "color", "legend"):
        p.add_argument(
            "--" + k, action="append", nargs=4 if k == "edit" else 2, default=[]
        )
    for k in ("dates", "bounds"):
        p.add_argument("--" + k, nargs=2)
    for k in ("mm", "xlim", "ylim", "xticks", "yticks"):
        p.add_argument(
            "--" + k,
            nargs="+" if k.endswith("ticks") else 2,
            type=float,
            default=[180, 110] if k == "mm" else None,
        )
    p.add_argument(
        "--errors", nargs="+", help="One symmetric distance column per wide y, in order"
    )
    p.add_argument("--xunit")
    p.add_argument("--xto")
    xk = p.add_mutually_exclusive_group()
    xk.add_argument("--xfactor", type=float)
    xk.add_argument("--xdivisor", type=float)
    p.add_argument("--value")
    p.add_argument("--quantity")
    p.add_argument(
        "--grid",
        nargs=2,
        choices=["category", "numeric"],
        default=["category", "category"],
    )
    p.add_argument("--clim", nargs=2, type=float)
    p.add_argument("--cmap", default="viridis")
    p.add_argument("--anchors", nargs=3, metavar=("LOW", "MID", "HIGH"))
    p.add_argument("--na-color", default="#e0e4e8")
    for opt in ["equal", "edge-ticks", "signed"]:
        p.add_argument("--" + opt, action="store_true")
    p.add_argument("--no-values", action="store_true")
    for direction in ("x", "y"):
        p.add_argument("--" + direction + "edges", nargs="+", type=float)
    return p


def ticks(ax, which, scale, chosen, cats, dates, rotation):
    from matplotlib.ticker import MaxNLocator

    axis = getattr(ax, which + "axis")
    lo, hi = getattr(ax, "get_" + which + "lim")()
    require(math.isfinite(lo + hi) and hi > lo, "Invalid limits")
    if cats:
        require(not chosen, "Category ticks follow input labels")
        values = list(range(len(cats)))
        labels = cats
    elif dates:
        step = max(1, math.ceil((len(dates) - 1) / 5))
        indices = list(range(0, len(dates), step))
        if len(indices) > 1 and len(dates) - 1 - indices[-1] < step / 2:
            indices[-1] = len(dates) - 1
        elif len(dates) - 1 != indices[-1]:
            indices.append(len(dates) - 1)
        length = (
            dt.date.fromisoformat(dates[-1]) - dt.date.fromisoformat(dates[0])
        ).days
        values = [i * length / max(1, len(dates) - 1) for i in indices]
        labels = [dates[i] for i in indices]
    else:
        if chosen:
            values = chosen
        elif scale == "log":
            e = math.floor(math.log10(lo))
            values = [
                v * 10.0**j
                for j in range(e, math.ceil(math.log10(hi)) + 1)
                for v in (1, 2, 5)
                if lo <= v * 10.0**j <= hi
            ]
            if len(values) > 8:
                values = values[:: math.ceil(len(values) / 7)]
            if len(values) < 2:
                values = [lo, math.sqrt(lo * hi), hi]
        else:
            values = [
                float(x)
                for x in MaxNLocator(nbins=6).tick_values(lo, hi)
                if lo <= x <= hi
            ]
        labels = [format(v, ".12g") for v in values]
        require(
            len(values) >= 2 and len(labels) == len(set(labels)),
            "Need distinct, legible ticks",
        )
    require(
        values == sorted(set(values)) and all(lo <= x <= hi for x in values),
        "Ticks must increase within limits",
    )
    getattr(ax, "set_" + which + "ticks")(values, labels, rotation=rotation)
    result = []
    for i, (tick, x, t) in enumerate(zip(axis.get_major_ticks(), values, labels)):
        uid = which + "tick-" + str(i)
        tick.tick1line.set_gid(uid)
        tick.label1.set_gid(uid + "-text")
        if rotation:
            tick.label1.set_ha("right")
        result.append(dict(id=uid, value=x, text=t))
    return result


def save(a, ledger, base, fig):
    import matplotlib.pyplot as plt
    from matplotlib.text import Text

    fig.canvas.draw()
    boxes = []
    issues = ledger.get("layout_warnings", [])
    for t in fig.findobj(Text):
        if not t.get_visible() or not t.get_text():
            continue
        bb = t.get_window_extent().transformed(fig.transFigure.inverted())
        if bb.width == 0 or bb.height == 0:
            continue
        if min(bb.x0, bb.y0) < 0 or max(bb.x1, bb.y1) > 1:
            issues.append("outside: " + t.get_text())
        for other, text in boxes:
            if bb.overlaps(other):
                issues.append("overlap: " + text + " / " + t.get_text())
        boxes.append((bb, t.get_text()))
    ledger["layout_warnings"] = issues[:20]
    for ext in ["svg", "pdf", "png"]:
        fig.savefig(str(base) + "." + ext, dpi=a.dpi, transparent=a.transparent)
    plt.close(fig)


def configure(a, ledger, texts):
    import matplotlib as mpl
    import matplotlib.font_manager as fm
    from matplotlib.ft2font import FT2Font

    require(4 <= a.size <= 50, "Check --size in points")
    require(
        all("\n" not in t for t in texts),
        "Use one-line labels and move long explanations to caption",
    )
    installed = {f.name for f in fm.fontManager.ttflist}
    for font in (
        [a.font]
        if a.font
        else [
            "DejaVu Sans",
            "Noto Sans CJK SC",
            "Source Han Sans SC",
            "Microsoft YaHei",
            "SimHei",
            "Noto Sans CJK JP",
            "WenQuanYi Zen Hei",
            "Arial Unicode MS",
        ]
    ):
        if font not in installed:
            continue
        path = fm.findfont(fm.FontProperties(family=[font]), fallback_to_default=False)
        face = FT2Font(path)
        if all(c.isspace() or face.get_char_index(ord(c)) for c in "".join(texts)):
            break
    else:
        raise ValueError(
            "No installed font covers labels. Check fc-list, specify --font or retain honest partial."
        )
    mpl.rcParams.update(
        {
            "font.family": font,
            "font.size": a.size,
            "text.parse_math": False,
            "axes.unicode_minus": False,
            "axes.spines.right": False,
            "axes.spines.top": False,
            "axes.edgecolor": "#596773",
            "axes.labelpad": 6,
            "xtick.color": "#354550",
            "ytick.color": "#354550",
            "text.color": "#172E42",
            "axes.labelcolor": "#172E42",
            "svg.fonttype": "none",
            "pdf.fonttype": 42,
            "path.simplify": False,
            "svg.hashsalt": "scientific-table-v5",
        }
    )

    ledger.update(
        font=font,
        font_sha256=digest(path),
        runtime={"python": platform.python_version(), "matplotlib": mpl.__version__},
    )


def draw(a, ledger, series, base):
    import matplotlib as mpl

    mpl.use("Agg")
    from itertools import groupby

    import matplotlib.pyplot as plt
    from matplotlib.colors import to_hex
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.ticker import NullLocator

    require(
        72 <= a.dpi <= 1200
        and all(40 <= x <= 600 for x in a.mm)
        and math.prod(a.mm) * (a.dpi / 25.4) ** 2 < 5e7,
        "Check mm, DPI or pixel budget",
    )
    if a.kind == "heatmap":
        from heat import plot

        return plot(a, ledger, base, configure, save)
    names = ledger["series"]
    for named in [a.color, a.legend]:
        require(
            len(dict(named)) == len(named) and set(dict(named)) <= set(names),
            "Unknown or duplicate series override",
        )
    palette = [
        "#18649A",
        "#B64818",
        "#008167",
        "#934984",
        "#956500",
        "#4B59AB",
        "#B63257",
        "#444444",
    ]
    quantity = a.ylabel or (a.y[0] if len(a.y) == 1 else None)
    require(quantity, "Name shared --ylabel for multiple fields")
    unit = a.to or a.unit
    ylabel = quantity + (f" ({unit})" if unit else "")
    xlabel = (a.xlabel or a.x) + (f" ({a.xto or a.xunit})" if a.xunit else "")
    status = "× missing" if a.dates and ledger["gaps"] else ""
    if a.flag:
        status += "   + " + a.flag[2]
    note = "   ·   ".join(s for s in [a.meaning, status, a.note] if s)
    legend = {
        name: dict(a.legend).get(name, f"{a.group} {name}" if a.group else name)
        for name in names
    }
    require(
        all(t.strip() and not t.startswith("_") for t in legend.values())
        and len(set(legend.values())) == len(names),
        "Set unique, visible legend labels via --legend",
    )
    texts = [
        a.title or "",
        xlabel,
        ylabel,
        note,
        *ledger["categories"],
        *legend.values(),
    ]
    configure(a, ledger, texts)
    fig, ax = plt.subplots(figsize=[x / 25.4 for x in a.mm], dpi=100)
    fig.subplots_adjust(left=0.14, right=0.96, bottom=0.17, top=0.79)
    ax.set_xscale(a.xscale)
    ax.set_yscale(a.yscale)
    ax.set_axisbelow(True)
    ax.grid(axis="y", linewidth=0.55, color="#DBE2E7")
    labels = {"xlabel": xlabel, "ylabel": ylabel}
    ax.set_xlabel(xlabel).set_gid("xlabel")
    ax.set_ylabel(ylabel).set_gid("ylabel")
    ax.margins(x=0.06, y=0.16 if a.labels is not None else 0.09)
    handles = []
    ledger.update(
        labels=labels,
        keys={},
        paths={},
        ticks={},
    )
    coincident = {}
    if a.kind != "bar":
        for name in names:
            for m in series[name]:
                if "id" in m:
                    coincident.setdefault((m["x"], m["y"]), []).append(m["id"])
    intervals = {}
    for m in ledger["marks"]:
        if a.kind != "bar" and "low" in m:
            intervals.setdefault(m["x"], []).append(m)
    from itertools import islice

    ledger["overlapping_intervals"] = list(
        islice(
            (
                [l["id"], r["id"]]
                for group in intervals.values()
                for i, l in enumerate(group)
                for r in group[i + 1 :]
                if max(l["low"], r["low"]) <= min(l["high"], r["high"])
            ),
            100,
        )
    )
    ledger["coincident"] = [v for v in coincident.values() if len(v) > 1]
    # Work backwards in paint order. Earlier coincident endpoints need a
    # wider cap so later strokes cannot entirely cover the previous color.
    occupied = {}
    for name in reversed(names):
        for m in reversed(series[name]):
            if "low" not in m:
                continue
            ends = [
                (m["x"], round(float(format(m[k], ".12g")), 14))
                for k in ["low", "high"]
            ]
            level = (
                max((occupied.get(key, 0) for key in ends), default=0)
                if a.kind != "bar"
                else 0
            )
            m["cap_pt"] = 6 + 3.5 * min(level, 4)
            for key in ends:
                occupied[key] = level + 1
    ledger["shared_caps"] = [m["id"] for m in ledger["marks"] if m.get("cap_pt", 0) > 6]
    for j, name in enumerate(names):
        color = to_hex(dict(a.color).get(name, palette[j]))
        shape = ["o", "s", "^", "D", "v", "P", "X", "h"][j]
        line_pattern = ["-", "--", "-.", ":"][j % 4] if a.kind == "line" else "none"
        entries = series[name]
        markers = [m for m in entries if "id" in m]
        key = "key-" + str(j)
        ledger["keys"][name] = dict(
            id=key, color=color, marker=shape, text=legend[name], linestyle=line_pattern
        )
        if a.kind == "bar":
            handles.append(Patch(color=color, label=legend[name]))
        else:
            handles.append(
                Line2D(
                    [],
                    [],
                    color=color,
                    marker=shape,
                    markersize=5,
                    lw=1.4 if a.kind == "line" else 0,
                    linestyle=line_pattern,
                    label=legend[name],
                )
            )
        if a.dates:
            for q, gap in enumerate(g for g in entries if "id" not in g):
                tag = f"status-{j}-{q}"
                ax.plot(
                    [gap["x"]],
                    [-0.045 - 0.05 * j],
                    transform=ax.get_xaxis_transform(),
                    clip_on=False,
                    ls="none",
                    marker="+" if a.flag and gap["state"] == a.flag[2] else "x",
                    color=color,
                    ms=5,
                    mew=1.1,
                    gid=tag,
                )
        if a.kind == "line":
            for i, (observed, chunk) in enumerate(
                groupby(entries, lambda m: "id" in m)
            ):
                part = list(chunk)
                if not observed or len(part) < 2:
                    continue
                uid = "curve-%d-%d" % (j, i)
                ax.plot(
                    [m["x"] for m in part],
                    [m["y"] for m in part],
                    color=color,
                    lw=1.35,
                    linestyle=line_pattern,
                    zorder=2,
                    gid=uid,
                )
                ledger["paths"][uid] = [m["id"] for m in part]
        for m in markers:
            x, y, uid = m["x"], m["y"], m["id"]
            if a.kind == "bar":
                w = 0.78 / len(names)
                x += (j - (len(names) - 1) / 2) * w
                ax.bar(x, y, width=0.91 * w, color=color, zorder=2).patches[0].set_gid(
                    uid
                )
            else:
                peers = coincident[x, y]
                diameter = 4.8 + min(3, len(peers) - 1 - peers.index(uid)) * 2.5
                ax.plot(
                    [x],
                    [y],
                    ls="none",
                    marker=shape,
                    ms=diameter,
                    mec="white",
                    mew=0.5,
                    color=color,
                    gid=uid,
                    clip_on=False,
                    zorder=4,
                )
            m["plot_x"] = x
            if "low" in m:
                lo, hi = m["low"], m["high"]
                ax.plot(
                    [x, x],
                    [lo, hi],
                    color=color if a.kind != "bar" and len(names) > 1 else "#24313B",
                    lw=0.85,
                    marker="_",
                    ms=m["cap_pt"],
                    mew=0.85,
                    zorder=3,
                    clip_on=False,
                    gid=uid + "-err",
                )
            if a.labels is not None:
                m["label"] = format(y, f".{a.labels}f")
                top = m.get("high", y)
                ax.annotate(
                    m["label"],
                    (x, top),
                    xytext=(0, 5),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    color="#172E42",
                    size=a.size * 0.88,
                    gid=uid + "-value",
                )
    require(
        len(set(q["color"] for q in ledger["keys"].values())) == len(names),
        "Duplicate series colors",
    )
    if a.zero:
        require(a.yscale != "log", "Zero not defined on log scale")
        lo, hi = ax.get_ylim()
        ax.set_ylim(min(lo, 0), max(hi, 0))
    if ledger["dates"]:
        days = (
            dt.date.fromisoformat(ledger["dates"][-1])
            - dt.date.fromisoformat(ledger["dates"][0])
        ).days
        pad = max(days * 0.04, 0.5)
        ax.set_xlim(-pad, days + pad)
        require(not a.xticks, "Calendar ticks are generated automatically")
    if a.kind == "bar":
        ax.set_xlim(-0.55, len(ledger["categories"]) - 0.45)
    if a.xlim or a.ylim:
        for lim, mode in [(a.xlim, a.xscale), (a.ylim, a.yscale)]:
            require(
                not lim or mode != "log" or lim[0] > 0, "Positive log limits required"
            )
    if a.xlim:
        ax.set_xlim(*a.xlim)
    if a.ylim:
        ax.set_ylim(*a.ylim)
    for which, scale, chosen in [("x", a.xscale, a.xticks), ("y", a.yscale, a.yticks)]:
        getattr(ax, which + "axis").set_minor_locator(NullLocator())
        ledger["ticks"][which] = ticks(
            ax,
            which,
            scale,
            chosen,
            ledger["categories"] if which == "x" else [],
            ledger["dates"] if which == "x" else [],
            a.rotate if which == "x" else 0,
        )
    if a.dates and ledger["gaps"]:
        ax.tick_params(axis="x", pad=6 + 8 * len(names))
    ledger["limits"] = [list(ax.get_xlim()), list(ax.get_ylim())]
    (l, r), (bottom, top) = ledger["limits"]
    for m in ledger["marks"]:
        require(
            l <= m["plot_x"] <= r
            and bottom <= m.get("low", m["y"]) <= m.get("high", m["y"]) <= top,
            "Limit clips data: " + m["row"],
        )
    if a.kind == "bar":
        require(
            l <= -0.39 and r >= len(ledger["categories"]) - 0.61 and bottom <= 0 <= top,
            "Clipped bar or baseline",
        )
    width, height = [x * 72 / 25.4 for x in a.mm]
    if a.title:
        fig.text(
            0.035, 1 - 8 / height, a.title, va="top", fontsize=a.size + 2, gid="title"
        )
        labels["title"] = a.title
    if note:
        fig.text(
            0.035, 7 / height, note, va="bottom", fontsize=a.size * 0.89, gid="note"
        )
        labels["note"] = note
    y_top = 1 - ((a.size + 19) if a.title else 8) / height
    for cols in range(len(names), 0, -1):
        leg = fig.legend(
            handles=handles,
            loc="upper left",
            frameon=False,
            ncol=cols,
            bbox_to_anchor=(0.035, y_top),
            borderaxespad=0,
            borderpad=0,
            fontsize=a.size * 0.94,
            columnspacing=1.35,
        )
        fig.canvas.draw()
        rect = leg.get_window_extent().transformed(fig.transFigure.inverted())
        if rect.x1 <= 0.98:
            break
        leg.remove()
    require(rect.x1 <= 0.98, "Shorten legend or increase width")
    leg.set_gid("legend")
    for name, h, t in zip(
        names,
        getattr(leg, "legend_handles", None) or leg.legendHandles,
        leg.get_texts(),
    ):
        key = ledger["keys"][name]
        h.set_gid(key["id"])
        t.set_gid(key["id"] + "-text")
    for _ in range(3):
        fig.canvas.draw()
        bb = ax.get_tightbbox(fig.canvas.get_renderer()).transformed(
            fig.transFigure.inverted()
        )
        pos = ax.get_position()
        left = pos.x0 - bb.x0 + 9 / width
        right = pos.x1 + 1 - bb.x1 - 10 / width
        floor = pos.y0 - bb.y0 + ((a.size + 17) if note else 9) / height
        ceil = rect.y0 - 10 / height - (bb.y1 - pos.y1)
        require(
            right - left > 0.22 and ceil - floor > 0.24, "More space needed for text"
        )
        fig.subplots_adjust(left, right=right, bottom=floor, top=ceil)
    save(a, ledger, base, fig)


def main():
    from verify import verify

    a = parser().parse_args()
    built = build(a)
    if a.inspect:
        return
    ledger, series = built
    folder = Path(a.out)
    require(
        Path(a.stem).name == a.stem
        and a.stem not in ("", ".", "..")
        and "\\" not in a.stem,
        "Use a simple filename stem",
    )
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        base = Path(tmp) / a.stem
        with warnings.catch_warnings(record=True) as msgs:
            warnings.simplefilter("always", UserWarning)
            draw(a, ledger, series, base)
        ledger["warnings"] = sorted(set(str(w.message) for w in msgs))
        ledger["argv"] = sys.argv[1:]
        ledger["files"] = {p.name: digest(p) for p in Path(tmp).iterdir()}
        dump(str(base) + ".map.json", ledger)
        report = verify(base)
        dump(str(base) + ".check.json", report)
        require(
            not any((folder / p.name).exists() for p in Path(tmp).iterdir()),
            "Use a fresh --stem or --out",
        )
        for p in Path(tmp).iterdir():
            shutil.move(str(p), folder / p.name)
        print(folder / a.stem, report)
        if ledger["layout_warnings"] or ledger["warnings"]:
            print(
                "Review warnings",
                ledger["layout_warnings"],
                ledger["warnings"],
                file=sys.stderr,
            )
            return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, ImportError) as e:
        sys.exit(str(e))
