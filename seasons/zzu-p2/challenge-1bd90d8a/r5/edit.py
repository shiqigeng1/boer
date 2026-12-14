"""Change one unique text leaf or a named vector style without rebuilding the source."""

import argparse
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


def tag(e):
    return e.tag.split("}")[-1] if isinstance(e.tag, str) else ""


# A visible node or one of its parents can also be the model for a <use>.
# Clone the original model and rewire dependents BEFORE assigning new paint.
import copy
import hashlib
import tempfile

XLINK = "{http://www.w3.org/1999/xlink}href"
SHAPES = {
    "path",
    "circle",
    "line",
    "ellipse",
    "polygon",
    "polyline",
    "rect",
    "text",
    "tspan",
}
PROPS = {
    "fill",
    "stroke",
    "stroke-width",
    "stroke-linecap",
    "stroke-linejoin",
    "opacity",
    "fill-opacity",
    "stroke-opacity",
    "font-weight",
    "font-size",
    "font-family",
    "font-style",
    "text-anchor",
}


def model(raw):
    require(
        b"<!ENTITY" not in raw and b"<?xml-stylesheet" not in raw,
        "Use static self-contained SVG",
    )
    for _, (prefix, uri) in ET.iterparse(
        __import__("io").BytesIO(raw), events=("start-ns",)
    ):
        if not re.fullmatch(r"ns\d+", prefix):
            ET.register_namespace(prefix, uri)
    root = parse(raw)
    require(tag(root) == "svg", "Expected SVG")
    ids = set()
    for e in root.iter():
        if "id" in e.attrib:
            require(e.get("id") not in ids, "Duplicate ID " + e.get("id"))
            ids.add(e.get("id"))
        require(
            tag(e)
            not in (
                "script",
                "foreignObject",
                "animate",
                "animateTransform",
                "animateMotion",
                "set",
            ),
            "Only static self-contained SVG",
        )

        def external(v):
            return re.search(
                r"@import|url\s*\(\s*['\"]?(?!#)[^#\s'\"]", v, re.IGNORECASE
            )

        if tag(e) == "style":
            require(not external(e.text or ""), "Use local CSS only")
        for k, v in e.attrib.items():
            prop = k.split("}")[-1]
            if prop == "href":
                require(
                    v.startswith(("#", "data:image/png", "data:image/jpeg")),
                    "Resolve external links first",
                )
            require(
                not prop.lower().startswith("on") and not external(v),
                "Active or external SVG",
            )
    return root


def parse(raw):
    return ET.fromstring(
        raw, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    )


def href(e):
    return e.get("href", e.get(XLINK, ""))


def isolate(root, target):
    parents = {child: e for e in root.iter() for child in e}
    ids = {e.get("id"): e for e in root.iter() if e.get("id")}
    chain = [target]
    while chain[-1] in parents:
        chain.append(parents[chain[-1]])
    require(
        not any(
            tag(e) in ("defs", "symbol", "pattern", "marker", "mask", "clipPath")
            for e in chain
        ),
        "Target is a definition. Name its visible <use> instead",
    )
    refs = {"#" + e.get("id"): e for e in chain if e.get("id")}
    uses = [e for e in root.iter() if tag(e) == "use"]
    for e in root.iter():
        if tag(e) != "use":
            require(href(e) not in refs, "Non-use reference to target or ancestor")
        for s in [*e.attrib.values(), e.text or ""]:
            require(
                all(
                    i not in refs for i in re.findall(r"url\(\s*['\"]?(#[^'\")\s]+)", s)
                ),
                "Shared paint or clipping reference. Resolve before editing",
            )
    links = []
    defs = ET.Element("{http://www.w3.org/2000/svg}defs")

    def detach(e, src):
        require(src is not root and e not in src.iter(), "Cyclic or viewport reference")
        clone = copy.deepcopy(src)
        clone.tail = None
        names = {}
        for node in clone.iter():
            old = node.get("id")
            if not old:
                continue
            new = "isolated-" + str(len(links) + 1) + "-" + old
            while new in ids:
                new += "-local"
            ids[new] = node
            names[old] = new
            node.set("id", new)
        for node in clone.iter():
            for k, v in list(node.attrib.items()):
                if k in ("href", XLINK) and v[1:] in names:
                    node.set(k, "#" + names[v[1:]])
                else:
                    node.set(
                        k,
                        re.sub(
                            r"url\(\s*#([^\s)]+)\s*\)",
                            lambda m: "url(#" + names.get(m[1], m[1]) + ")",
                            v,
                        ),
                    )
        defs.append(clone)
        for k in ("href", XLINK):
            if k in e.attrib:
                e.set(k, "#" + clone.get("id"))
        links.append(
            dict(
                instance=e.get("id"),
                original=src.get("id"),
                isolated=clone.get("id"),
                ids=names,
            )
        )
        return clone

    for e in uses:
        if href(e) in refs:
            detach(e, refs[href(e)])
    node = target
    if tag(target) == "use":
        src = ids.get(href(target)[1:])
        require(
            src is not None and tag(src) in SHAPES | {"g", "symbol"},
            "Select a simple local instance",
        )
        node = detach(target, src)
    if links:
        root.append(defs)
    return node, links


def update(node, a):
    if a.text is not None:
        leaves = [e for e in node.iter() if tag(e) in ("text", "tspan") and not len(e)]
        require(
            len(leaves) == 1 and a.text.strip(), "Select a single existing text leaf"
        )
        e = leaves[0]
        require(a.old is None or a.old == e.text, "Stale original text")
        require(e.text != a.text, "No text change")
        old = e.text
        e.text = a.text
        return [dict(id=e.get("id"), before=old, after=e.text)]
    require(
        not a.old and tag(node) in SHAPES | {"g", "symbol"},
        "Select visible paint or text",
    )
    changes = []
    for k, v in a.style:
        require(
            k in PROPS
            and re.fullmatch(r"[#\w. %,+()-]+", v)
            and not re.search("url", v, re.IGNORECASE),
            "Unsupported paint",
        )
    if tag(node) in ("g", "symbol"):
        require(a.group, "Group style changes need explicit --group")
        require(
            not any(
                tag(child) in ("defs", "use", "clipPath", "mask")
                for child in node.iter()
            ),
            "Mixed group definitions. Select the visible leaf or instance",
        )
    for e in node.iter():
        if tag(e) not in SHAPES:
            continue
        old = dict(e.attrib)
        for k, v in a.style:
            rules = [
                s.strip()
                for s in e.get("style", "").split(";")
                if s.strip() and s.split(":")[0].strip() != k
            ]
            e.set(k, v)
            e.set("style", "; ".join(rules + [k + ": " + v]))
        if old != e.attrib:
            changes.append(dict(id=e.get("id"), before=old, after=dict(e.attrib)))
    require(changes, "No style change")
    return changes


def serialize(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def muted(root, target):
    old = dict(target.attrib)
    target.set("style", target.get("style", "") + "; display:none !important")
    target.set("display", "none")
    data = serialize(root)
    target.attrib.clear()
    target.attrib.update(old)
    return data


def render(versions, svg, dpi):
    import base64
    import io

    from PIL import Image, ImageChops

    w, h, basis = size(parse(versions["final"]))
    width, height = round(w * dpi / 96), round(h * dpi / 96)
    require(
        0 < width and 0 < height and 72 <= dpi <= 1200 and width * height < 3e7,
        "Check DPI and viewport",
    )
    images = {}

    def capture(name, data):
        img = Image.open(io.BytesIO(data)).convert("RGBA")
        require(img.size == (width, height), "Wrong viewport")
        images[name] = img

    pdf = svg.with_suffix(".pdf")
    png = svg.with_suffix(".png")
    try:
        import cairosvg
    except (ImportError, OSError):
        cairosvg = None
    if cairosvg:
        for name, raw in versions.items():
            capture(
                name,
                cairosvg.svg2png(
                    bytestring=raw, output_width=width, output_height=height
                ),
            )
        cairosvg.svg2pdf(
            bytestring=versions["final"],
            write_to=str(pdf),
            output_width=w,
            output_height=h,
        )
        engine = "CairoSVG " + cairosvg.__version__
    else:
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
            browser = p.chromium.launch(
                channel="chrome" if os.name == "nt" else None,
                executable_path=exe,
                timeout=16000,
            )
            page = browser.new_page(viewport=dict(width=width, height=height))
            page.set_default_timeout(10000)
            page.route("http**/*", lambda route: route.abort())
            for name, raw in versions.items():
                data = base64.b64encode(raw).decode()
                page.set_content(
                    f'<style>@page{{size:{w}px {h}px;margin:0}}body{{margin:0}}img{{display:block;width:100vw;height:100vh}}@media print{{img{{width:{w}px;height:{h}px}}}}</style><img src="data:image/svg+xml;base64,{data}">'
                )
                page.locator("img").evaluate("el=>el.decode()")
                capture(name, page.screenshot(omit_background=True))
                if name == "final":
                    page.pdf(
                        path=str(pdf),
                        prefer_css_page_size=True,
                        print_background=True,
                        page_ranges="1",
                    )
            engine = "Chromium " + browser.version
            browser.close()

    def diff(i, j):
        channels = ImageChops.difference(images[i], images[j]).split()
        return ImageChops.lighter(
            ImageChops.lighter(*channels[:2]), ImageChops.lighter(*channels[2:])
        )

    require(
        not diff("original", "isolated").getbbox(),
        "Reference isolation changed appearance",
    )
    require(
        not diff("muted_before", "muted_after").getbbox(), "Non-target artwork changed"
    )
    visible = diff("original", "final")
    require(
        visible.getbbox(),
        "No visible change: inspect CSS, selected instance or renderer",
    )
    images["final"].save(png, dpi=(dpi, dpi))
    require(pdf.read_bytes().startswith(b"%PDF"), "Missing PDF")
    return dict(
        engine=engine,
        size_basis=basis,
        css_px=[w, h],
        png_px=[width, height],
        dpi=dpi,
        png_sha256=digest(png),
        pdf_sha256=digest(pdf),
        changed_bbox_px=visible.getbbox(),
        changed_pixels=width * height - visible.histogram()[0],
        isolation_delta_px=0,
        hidden_target_delta_px=0,
        rgba_sha256={
            k: hashlib.sha256(img.tobytes()).hexdigest() for k, img in images.items()
        },
    )


def edit(a):
    src, base = Path(a.svg), Path(a.out) / a.stem
    require(
        re.fullmatch(r"[\w-]+", a.stem) and a.ref.strip() and a.reason.strip(),
        "State edit authority and a simple stem",
    )
    base.parent.mkdir(parents=True, exist_ok=True)
    require(
        not any(
            base.with_suffix(ext).exists() for ext in (".svg", ".pdf", ".png", ".json")
        ),
        "Choose a new stem",
    )
    raw = src.read_bytes()
    root = model(raw)
    targets = [
        e
        for e in root.iter()
        if (
            e.get("id") == a.id
            if a.id
            else tag(e) in ("text", "tspan") and not len(e) and e.text == a.match
        )
    ]
    require(
        len(targets) == 1, "Expected exactly one target, found " + str(len(targets))
    )
    target = targets[0]
    node, links = isolate(root, target)
    if a.part:
        require(tag(target) == "use" and links, "--part needs a visible use instance")
        leaf_id = links[-1]["ids"].get(a.part)
        require(
            leaf_id,
            "Unknown member. Choose a descendant ID in the original referenced model",
        )
        node = next(el for el in node.iter() if el.get("id") == leaf_id)
        require(
            tag(node) in SHAPES and not len(node),
            "Select a visible leaf in the instance",
        )
        require(
            not any(href(el) == "#" + leaf_id for el in root.iter()),
            "Member has dependent instances",
        )
        visible = node
    else:
        visible = target
    versions = dict(
        original=raw, isolated=serialize(root), muted_before=muted(root, visible)
    )
    changes = update(node, a)
    versions.update(muted_after=muted(root, visible), final=serialize(root))
    require(
        serialize(model(versions["final"])) == versions["final"],
        "Unstable serialization",
    )
    log = dict(
        source=src.name,
        source_sha256=digest(src),
        argv=sys.argv[1:],
        ref=a.ref,
        reason=a.reason,
        target=a.id or a.match,
        original_member=a.part,
        changes=changes,
        isolated_references=links,
        structure_rechecked=True,
        svg_sha256=hashlib.sha256(versions["final"]).hexdigest(),
        status="partial",
    )
    with tempfile.TemporaryDirectory(dir=base.parent) as tmp:
        svg = Path(tmp) / (a.stem + ".svg")
        svg.write_bytes(versions["final"])
        try:
            log["preview"] = render(versions, svg, a.dpi)
        except ValueError as exc:
            log["status"] = "rejected"
            log["reason_for_rejection"] = str(exc)
            dump(base.with_suffix(".json"), log)
            raise
        except Exception as exc:
            log["preview_failure"] = str(exc)
            dump(base.with_suffix(".json"), log)
            shutil.move(str(svg), base.with_suffix(".svg"))
            sys.exit("Partial, unverified SVG: " + str(exc))
        for item in Path(tmp).iterdir():
            shutil.move(str(item), base.parent / item.name)
    log["status"] = "rendered"
    dump(base.with_suffix(".json"), log)
    print(
        base,
        log["preview"]["changed_bbox_px"],
        "Compare with the original at publication size.",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("svg")
    s = p.add_mutually_exclusive_group(required=True)
    s.add_argument("--match")
    s.add_argument("--id")
    m = p.add_mutually_exclusive_group(required=True)
    m.add_argument("--text")
    m.add_argument("--style", nargs=2, action="append")
    p.add_argument("--old")
    p.add_argument("--ref", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--out", default="/app/output")
    p.add_argument("--stem", default="edited")
    p.add_argument("--dpi", default=300, type=int)
    p.add_argument("--part", help="Original child ID inside a visible use instance")
    p.add_argument("--group", action="store_true")
    try:
        edit(p.parse_args())
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
