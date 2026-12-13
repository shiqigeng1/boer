"""Change one unique text leaf or a named vector style without rebuilding the source."""

import argparse
import math
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from source import digest, dump, require


def size(root):
    def px(v):
        m = re.fullmatch(r"([\d.]+)(px|pt|mm|cm|in)?", v.strip())
        if m:
            return (
                float(m[1])
                * {
                    None: 1,
                    "px": 1,
                    "pt": 96 / 72,
                    "mm": 96 / 25.4,
                    "cm": 96 / 2.54,
                    "in": 96,
                }[m[2]]
            )

    box = re.split(r"[,\s]+", root.get("viewBox", "").strip())
    w, h = [px(root.get(k, "")) for k in ["width", "height"]]
    if w and h:
        return w, h, "physical viewport"
    require(
        len(box) == 4 and not w and not h, "Supply explicit SVG viewport dimensions"
    )
    return float(box[2]), float(box[3]), "assumed viewBox in CSS pixels"


def preview(svg, root, dpi):
    from PIL import Image, ImageStat

    w, h, units = size(root)
    require(
        0 < w and 0 < h and 72 <= dpi <= 1200 and w * h * (dpi / 96) ** 2 < 5e7,
        "Check viewport and DPI",
    )
    png, pdf = svg.with_suffix(".png"), svg.with_suffix(".pdf")
    try:
        import cairosvg
    except (ImportError, OSError):
        cairosvg = None
    if cairosvg:
        cairosvg.svg2png(
            url=str(svg),
            write_to=str(png),
            output_width=round(w * dpi / 96),
            output_height=round(h * dpi / 96),
        )
        cairosvg.svg2pdf(
            url=str(svg), write_to=str(pdf), output_width=w, output_height=h
        )
        engine = "CairoSVG " + cairosvg.__version__
    else:
        import base64

        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            exe = next(
                (
                    shutil.which(x)
                    for x in ("chromium", "chromium-browser", "google-chrome")
                    if shutil.which(x)
                ),
                None,
            )
            b = p.chromium.launch(
                channel="chrome" if os.name == "nt" else None, executable_path=exe
            )
            page = b.new_page(
                viewport=dict(width=math.ceil(w), height=math.ceil(h)),
                device_scale_factor=dpi / 96,
            )
            uri = (
                "data:image/svg+xml;base64,"
                + base64.b64encode(svg.read_bytes()).decode()
            )
            page.set_content(
                f'<style>@page{{size:{w}px {h}px;margin:0}}body{{margin:0}}img{{display:block;width:{w}px;height:{h}px}}</style><img src="{uri}">'
            )
            page.locator("img").evaluate("el=>el.decode()")
            page.pdf(
                path=str(pdf),
                prefer_css_page_size=True,
                print_background=True,
                page_ranges="1",
            )
            page2 = b.new_page(
                viewport=dict(width=round(w * dpi / 96), height=round(h * dpi / 96))
            )
            page2.set_content(
                f'<style>body{{margin:0}}img{{display:block;width:100vw;height:100vh}}</style><img src="{uri}">'
            )
            page2.locator("img").evaluate("el=>el.decode()")
            page2.screenshot(path=str(png), omit_background=True)
            engine = "Chromium " + b.version
            b.close()
    with Image.open(png) as im:
        dims = im.size
        require(
            all(abs(d - v * dpi / 96) < dpi / 96 + 1 for v, d in zip((w, h), dims)),
            "Preview size mismatch",
        )
        canvas = Image.new("RGBA", dims, "white")
        canvas.alpha_composite(im.convert("RGBA"))
        require(max(ImageStat.Stat(canvas.convert("RGB")).stddev) > 1, "Blank preview")
        im.load()
        im.save(png, dpi=(dpi, dpi))
    require(pdf.read_bytes().startswith(b"%PDF"), "No PDF")
    return dict(
        engine=engine,
        size_basis=units,
        css_px=[w, h],
        png_px=dims,
        dpi=dpi,
        png_sha256=digest(png),
        pdf_sha256=digest(pdf),
    )


def tag(e):
    return e.tag.split("}")[-1] if isinstance(e.tag, str) else ""


def edit(a):
    src, base = Path(a.svg).resolve(), Path(a.out).resolve() / a.stem
    require(a.stem and re.fullmatch(r"[\w-]+", a.stem), "Use a simple stem")
    base.parent.mkdir(parents=True, exist_ok=True)
    require(
        not any(
            base.with_suffix(ext).exists() for ext in (".svg", ".png", ".pdf", ".json")
        ),
        "Choose a fresh stem",
    )
    require(a.ref.strip() and a.reason.strip(), "State edit evidence and reason")
    raw = src.read_bytes()
    require(b"<!ENTITY" not in raw, "External or custom entities unsupported")
    for _, (prefix, uri) in ET.iterparse(src, events=("start-ns",)):
        if not re.fullmatch(r"ns\d+", prefix):
            ET.register_namespace(prefix, uri)
    root = ET.fromstring(
        raw, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    )
    require(tag(root) == "svg", "Expected SVG")
    for e in root.iter():
        require(
            tag(e) not in ("script", "foreignObject", "style")
            or (tag(e) == "style" and not re.search(r"@import|url\s*\(", e.text or "")),
            "Use self-contained static SVG",
        )
        for k, v in e.attrib.items():
            prop = k.split("}")[-1]
            if prop == "href":
                require(
                    v.startswith(("#", "data:image/png", "data:image/jpeg")),
                    "External link. Resolve offline first.",
                )
            require(
                not prop.lower().startswith("on")
                and not re.search(r"url\(\s*[^#\s]", v),
                "Resolve active or external SVG content first",
            )

    def state(root):
        return [(tag(e), dict(e.attrib), e.text, e.tail) for e in root.iter()]

    initial = state(root)
    targets = [
        e
        for e in root.iter()
        if (
            e.get("id") == a.id
            if a.id
            else tag(e) in ("text", "tspan") and not len(e) and e.text == a.match
        )
    ]
    require(len(targets) == 1, "Need exactly one target, found " + str(len(targets)))
    target = targets[0]
    if a.text is not None:
        if tag(target) == "g":
            leaves = [
                e for e in target.iter() if tag(e) in ("text", "tspan") and len(e) == 0
            ]
            require(len(leaves) == 1, "Select one text leaf")
            target = leaves[0]
        require(
            tag(target) in ("text", "tspan") and not len(target) and a.text.strip(),
            "Choose one existing text leaf",
        )
        if a.old is not None:
            require(target.text == a.old, "Stale original text")
        target.text = a.text
    else:
        k, v = a.style
        require(
            tag(target)
            in (
                "use",
                "path",
                "line",
                "polygon",
                "circle",
                "rect",
                "text",
                "tspan",
                "ellipse",
                "polyline",
            ),
            "Choose one visible leaf, not its parent group",
        )
        require(
            k in ("fill", "stroke", "stroke-width", "font-size", "font-weight")
            and re.fullmatch(r"[#\w. %-]+", v),
            "Unsupported style",
        )
        style = [
            s.strip()
            for s in target.get("style", "").split(";")
            if s.strip() and s.split(":")[0].strip() != k
        ]
        target.set("style", "; ".join(style + [k + ": " + v]))
        target.set(k, v)
    final = state(root)
    changed = [i for i, (l, r) in enumerate(zip(initial, final)) if l != r]
    require(len(changed) == 1, "No-op or unexpected change")
    idx = changed[0]
    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    check = ET.fromstring(
        data, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    )
    require(state(check) == final, "Serialization altered unrelated fields")
    svg = base.with_suffix(".svg")
    svg.write_bytes(data)
    log = dict(
        source=src.name,
        source_sha256=digest(src),
        argv=sys.argv[1:],
        ref=a.ref,
        reason=a.reason,
        svg_sha256=digest(svg),
        node_index=idx,
        before=initial[idx][:3],
        after=final[idx][:3],
        original_images=sum(tag(e) == "image" for e in root.iter()),
        structure_rechecked=True,
    )
    try:
        log["preview"] = preview(svg, root, a.dpi)
    except Exception as exc:
        log["preview_failure"] = str(exc)
        dump(base.with_suffix(".json"), log)
        sys.exit("Partial: editable SVG retained. " + str(exc))
    dump(base.with_suffix(".json"), log)
    print("One leaf edited. Compare source and previews visually.", base)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("svg")
    s = p.add_mutually_exclusive_group(required=True)
    s.add_argument("--match")
    s.add_argument("--id")
    m = p.add_mutually_exclusive_group(required=True)
    m.add_argument("--text")
    m.add_argument("--style", nargs=2)
    p.add_argument("--old")
    p.add_argument("--ref", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--out", default="/app/output")
    p.add_argument("--stem", default="edited")
    p.add_argument("--dpi", default=300, type=int)
    edit(p.parse_args())
