"""PNG rendering of a layout (headless klayout LayoutView)."""
from __future__ import annotations

import math

import klayout.db as kdb
import klayout.lay as klay

from .layout import Layout

_PALETTE = {"nwell": 0xb0c4de, "pwell": 0xe6d8ad, "active": 0x2e8b57, "poly": 0xd62728, "contact": 0x222222,
            "nimplant": 0x98df8a, "pimplant": 0xffbb78}
_METALS = [0x1f77b4, 0xe377c2, 0x17becf, 0xff7f0e, 0x9467bd, 0x8c564b, 0xbcbd22, 0x7f7f7f, 0x2ca02c, 0xd62728]


def render_png(layout: Layout, path: str, bbox: list[float] | None = None, layers: list[str] | None = None,
               width: int = 1200, height: int | None = None, drc_markers: list[dict] | None = None,
               show_labels: bool = True, info: dict | None = None, axes: bool = True) -> str:
    """axes: draw the x=0 / y=0 axes, a grid at a round spacing and its coordinates
    (um) along the bottom and left edges, so a viewer knows where the picture is."""
    pdk = layout.pdk
    src, top = layout.build()
    lay = src.dup()
    top = lay.cell(top.name)
    d = layout._d
    extra = {}
    for kind, num in (("keepout", 9001), ("locked", 9002)):
        for c in layout.constraints:
            if c["kind"] == kind:
                li = lay.layer(num, 0)
                extra[(num, 0)] = kind
                top.shapes(li).insert(kdb.Box(*[d(v) for v in c["bbox"]]))
    if drc_markers:
        li = lay.layer(9003, 0)
        extra[(9003, 0)] = "drc"
        m = max(1, d(0.02))
        for v in drc_markers:
            top.shapes(li).insert(kdb.Box(*[d(x) for x in v["bbox"]]).enlarged(m, m))
    if not bbox:
        b = top.dbbox()
        m = 0.03 * max(b.width(), b.height(), 0.1)
        bbox = [b.left - m, b.bottom - m, b.right + m, b.top + m]
    w, h = max(bbox[2] - bbox[0], 1e-6), max(bbox[3] - bbox[1], 1e-6)
    height = height or max(100, min(2400, int(round(width * h / w))))
    if axes:
        _add_axes(lay, top, bbox, width, height, d, extra)
    view = klay.LayoutView()
    view.show_layout(lay, False)
    view.max_hier()
    view.set_config("background-color", "#ffffff")
    view.set_config("text-visible", "true" if show_labels else "false")
    metal_i = 0
    order = pdk.tech.function_order
    metal_color = {}
    for l in order:
        if pdk.tech.functions.get(l) == "metal":
            metal_color[l] = _METALS[metal_i % len(_METALS)]
            metal_i += 1
    for lp in view.each_layer():
        key = (lp.source_layer, lp.source_datatype)
        lpp = pdk.gds_to_lpp.get(key)
        name = lpp[0] if lpp else extra.get(key)
        if name is None:
            lp.visible = False
            continue
        lp.name = name
        if name in ("grid", "axes", "ticks"):
            lp.fill_color = lp.frame_color = {"grid": 0xd5dbe3, "axes": 0x2b4c9b, "ticks": 0x000000}[name]
            lp.width = 2 if name == "axes" else 1
            continue
        if name in extra.values():
            col = {"keepout": 0xff0000, "locked": 0xff8c00, "drc": 0xff00ff}[name]
            lp.fill_color = lp.frame_color = col
            lp.dither_pattern = {"keepout": 9, "locked": 10, "drc": 1}[name]
            lp.width = 3
            continue
        if layers and name not in layers:
            lp.visible = False
            continue
        fn = pdk.tech.functions.get(name, "")
        col = metal_color.get(name) or _PALETTE.get(name) or (0x111111 if fn == "cut" else 0x999999)
        lp.fill_color = lp.frame_color = col
        lp.dither_pattern = 0 if fn == "cut" else (5 if fn == "metal" else 2)
        lp.transparent = fn == "metal"
    view.resize(width, height)
    view.zoom_box(kdb.DBox(*bbox))
    view.save_image(path, width, height)
    if info is not None:
        vb = view.box()
        info.update({"view": [vb.left, vb.bottom, vb.right, vb.top], "width": width, "height": height})
    return path


def _nice_step(span: float, n: int = 8) -> float:
    raw = span / n
    p = 10 ** math.floor(math.log10(raw))
    return next(k * p for k in (1, 2, 5, 10) if k * p >= raw)


def _add_axes(lay: kdb.Layout, top: kdb.Cell, bbox: list[float], width: int, height: int, d, extra: dict):
    """Grid lines, the x=0 / y=0 axes and coordinate labels for the visible box."""
    # the box the picture will show: bbox fitted into width x height, centred
    w, h = max(bbox[2] - bbox[0], 1e-6), max(bbox[3] - bbox[1], 1e-6)
    s = max(w / width, h / height)
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    x0, x1, y0, y1 = cx - s * width / 2, cx + s * width / 2, cy - s * height / 2, cy + s * height / 2
    step = _nice_step(max(x1 - x0, y1 - y0))
    grid, ax, ticks = (lay.layer(n, 0) for n in (9010, 9011, 9012))
    extra.update({(9010, 0): "grid", (9011, 0): "axes", (9012, 0): "ticks"})
    pad = 4 * s                                          # 4 pixels in from the edge
    fmt = lambda v: f"{round(v, 6):g}"
    k = math.ceil(x0 / step)
    while k * step <= x1:
        x = k * step
        top.shapes(ax if k == 0 else grid).insert(kdb.Edge(d(x), d(y0), d(x), d(y1)))
        top.shapes(ticks).insert(kdb.Text(fmt(x), d(x + pad), d(y0 + pad)))
        k += 1
    k = math.ceil(y0 / step)
    while k * step <= y1:
        y = k * step
        top.shapes(ax if k == 0 else grid).insert(kdb.Edge(d(x0), d(y), d(x1), d(y)))
        top.shapes(ticks).insert(kdb.Text(fmt(y), d(x0 + pad), d(y + pad)))
        k += 1
    if x0 < 0 < x1 and y0 < 0 < y1:
        top.shapes(ticks).insert(kdb.Text("0,0", d(pad), d(pad)))
