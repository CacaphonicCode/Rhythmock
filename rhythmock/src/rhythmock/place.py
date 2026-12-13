"""Baseline helpers: row placement of standard cells and supply straps.

These are deliberately simple.  They exist so that the flow can be run end
to end and so that agents have a starting point; agents are free to place
every instance themselves instead.
"""
from __future__ import annotations

import math
from collections import defaultdict, deque

import klayout.db as kdb

from .layout import Layout, LayoutError
from .schematic import Schematic


def _site(layout: Layout, sch: Schematic | None = None) -> tuple[float, float]:
    lef = layout.pdk.lef
    names = [i["master"] for i in sch.instances.values()] if sch else []
    for n in names:
        m = lef.macros.get(n)
        if m and m.site in lef.sites:
            return lef.sites[m.site]
    if lef.sites:
        return next(iter(lef.sites.values()))
    raise LayoutError("no SITE definition found in the PDK LEF files")


def _order(sch: Schematic) -> list[str]:
    """Breadth-first order over the connectivity graph so neighbours end up close."""
    nets = sch.nets(include_supplies=False)
    adj: dict[str, set[str]] = defaultdict(set)
    for pins in nets.values():
        if len(pins) > 12:
            continue        # ignore clock-like high fanout nets for ordering
        for a, _ in pins:
            for b, _ in pins:
                if a != b:
                    adj[a].add(b)
    seen, order = set(), []
    for start in sorted(sch.instances, key=lambda n: (-len(adj[n]), n)):
        if start in seen:
            continue
        q = deque([start])
        seen.add(start)
        while q:
            n = q.popleft()
            order.append(n)
            for m in sorted(adj[n]):
                if m not in seen:
                    seen.add(m)
                    q.append(m)
    return order


def auto_place(layout: Layout, sch: Schematic, utilization: float = 0.5, aspect: float = 1.0,
               origin: tuple[float, float] = (0.0, 0.0), n_rows: int | None = None,
               fill: bool = True) -> dict:
    """Place all schematic instances in abutted rows (alternating R0 / MX),
    spreading whitespace evenly and filling it with filler cells.
    Row segments that overlap a keep-out or locked region are left empty."""
    pdk = layout.pdk
    sw, sh = _site(layout, sch)
    macros = pdk.lef.macros
    widths = {n: max(1, round(macros[i["master"]].width / sw)) for n, i in sch.instances.items()}
    total = sum(widths.values())
    if not total:
        raise LayoutError("schematic has no instances")
    utilization = min(max(utilization, 0.05), 1.0)
    area_sites = total / utilization
    rows = n_rows or max(1, round(math.sqrt(area_sites * sw / sh / aspect)))
    row_sites = math.ceil(area_sites / rows)
    row_sites = max(row_sites, max(widths.values()))
    x0, y0 = origin

    # remove previous placement of these instances / fillers
    old = [o["id"] for o in layout.instances() if o["name"] in sch.instances or o["name"].startswith("FILL_")]
    if old:
        layout.delete(old)

    ox, oy, cell_layers = _cell_geometry(pdk, {i["master"] for i in sch.instances.values()})

    def segments(nrows: int, nsites: int):
        segs = []
        for r in range(nrows):
            blocked = []
            ry0, ry1 = y0 + r * sh, y0 + (r + 1) * sh
            for c in layout.constraints:
                if c["kind"] == "keepin":
                    continue            # an allowed area, not an obstacle: see shape_rows
                if c["layers"] != "all" and not (set(c["layers"]) & cell_layers):
                    continue            # region does not concern any layer used inside the cells
                bx0, by0, bx1, by1 = c["bbox"]
                bx0, by0, bx1, by1 = bx0 - ox, by0 - oy, bx1 + ox, by1 + oy
                if by1 <= ry0 or by0 >= ry1:
                    continue
                a = max(0, math.floor((bx0 - x0) / sw + 1e-9))
                b = min(nsites, math.ceil((bx1 - x0) / sw - 1e-9))
                if b > a:
                    blocked.append((a, b))
            cur = 0
            row = []
            for a, b in sorted(blocked):
                if a > cur:
                    row.append((r, cur, a))
                cur = max(cur, b)
            if cur < nsites:
                row.append((r, cur, nsites))
            segs += row if r % 2 == 0 else row[::-1]
        return segs

    order = _order(sch)

    def assign_to(segs):
        """Spread the cells over the segments in order; None when they do not all fit."""
        cap = sum(b - a for _, a, b in segs)
        if cap < total:
            return None
        frac = total / cap
        assign: list[list[str]] = [[] for _ in segs]
        k = used = 0
        for name in order:
            w = widths[name]
            while k < len(segs):
                size = segs[k][2] - segs[k][1]
                if used + w <= size and (used < max(frac * size, 0) or k == len(segs) - 1):
                    break
                k, used = k + 1, 0
            if k >= len(segs):
                return None
            assign[k].append(name)
            used += w
        return assign

    shape = shape_rows(layout, cell_layers, sw, sh, ox, oy)
    strap_fill: list[tuple[int, int, int]] = []      # (row, first site, end site): fillers only, for the straps
    if shape:
        # the whole keep-in shape: every row's free segments, with columns for the power straps
        # (fillers only under them, so no pin is covered); a segment too short for a column stays empty
        x0, y0, rows, row_sites, free = shape
        col = strap_column_sites(sw)
        cols = strap_columns(free, col)
        segs = []
        for r, ivs in enumerate(free):
            row = []
            for a, b in ivs:
                ps = [p for p in cols if a <= p and p + col <= b]
                cur = a
                for p in ps:
                    if p > cur:
                        row.append((r, cur, p))
                    strap_fill.append((r, p, p + col))
                    cur = p + col
                if ps and cur < b:
                    row.append((r, cur, b))
            segs += row if r % 2 == 0 else row[::-1]
        assign = assign_to(segs)
        if assign is None:
            cap = sum(b - a for _, a, b in segs)
            raise LayoutError(f"the cells need {total} sites but the keep-in area has room for {cap} (with the "
                              "keep-out regions in it and columns for the power straps): it is too small")
    else:
        for _ in range(200):
            segs = segments(rows, row_sites)
            assign = assign_to(segs)
            if assign is not None:
                break
            if n_rows:
                row_sites += 2
            else:
                rows += 1
        else:
            raise LayoutError("auto_place could not fit the design; lower utilization or free up constraints")

    objs, nfill = [], 0
    fillers = [(max(1, round(macros[f].width / sw)), f) for f in pdk.stdcell.get("fillers", []) if f in macros]
    fillers.sort(reverse=True)

    def put(master: str, name: str, row: int, site: int):
        even = row % 2 == 0
        objs.append({"type": "inst", "name": name, "master": master, "x": round(x0 + site * sw, 6),
                     "y": round(y0 + row * sh + (0 if even else sh), 6), "orient": "R0" if even else "MX"})

    def put_fill(row: int, a: int, b: int):
        nonlocal nfill
        while fill and b > a:
            for w, f in fillers:
                if w <= b - a:
                    nfill += 1
                    put(f, f"FILL_{nfill}", row, a)
                    a += w
                    break
            else:
                break

    for (row, a, b), names in zip(segs, assign):
        if row % 2:
            names = names[::-1]            # serpentine
        free = (b - a) - sum(widths[n] for n in names)
        gaps = len(names) + 1
        pos = a
        for i, n in enumerate(names):
            g = free // gaps + (1 if i < free % gaps else 0)
            put_fill(row, pos, pos + g)
            pos += g
            put(sch.instances[n]["master"], n, row, pos)
            pos += widths[n]
        put_fill(row, pos, b)
    for row, a, b in strap_fill:
        put_fill(row, a, b)
    res = layout.add_many(objs)
    warn = [w for r in res for w in r.get("constraint_warnings", [])]
    return {"rows": rows, "row_sites": row_sites, "site_um": [sw, sh], "placed": len(order), "fillers": nfill,
            "core_bbox": [round(x0, 6), round(y0, 6), round(x0 + row_sites * sw, 6), round(y0 + rows * sh, 6)],
            **({"inside_keepin": True, "note": "placed over the whole keep-in shape (origin and utilization "
                                                 "ignored), with filler-only columns where add_power_straps puts "
                                                 "its straps"} if shape else {}),
            "constraint_warnings": warn}


# the power straps inside a keep-in shape run up through the rows: a column of this width
# holds both supply nets' straps (default width and gap) with a gap on each side
STRAP_COLUMN_UM = 1.5


def strap_column_sites(sw: float) -> int:
    return math.ceil(STRAP_COLUMN_UM / sw - 1e-9)


def _cell_geometry(pdk, masters: set) -> tuple[float, float, set]:
    """How far the cells' shapes (wells, rails) overhang their boundary (x, y), and the layers
    used inside them: regions are kept clear of that too."""
    lib, macros = pdk.lib_layout, pdk.lef.macros
    ox = oy = 0.0
    for mname in set(masters) | set(pdk.stdcell.get("fillers", [])):
        c, m = lib.cell(mname), macros.get(mname)
        if c is None or m is None or c.bbox().empty():
            continue
        bb = c.dbbox()
        ox = max(ox, -bb.left, bb.right - m.width)
        oy = max(oy, -bb.bottom, bb.top - m.height)
    cell_layers = set()
    for li in lib.layer_indexes():
        info = lib.get_info(li)
        lpp = pdk.gds_to_lpp.get((info.layer, info.datatype))
        if lpp:
            cell_layers.add(lpp[0])
    return ox, oy, cell_layers


def shape_rows(layout: Layout, cell_layers: set, sw: float, sh: float, ox: float, oy: float):
    """The rows of cells a keep-in shape can hold: (x0, y0, rows, sites, free) with x0, y0 on
    the site and row grid of a placement from the origin (pins on the routing tracks) and
    free[r] the site intervals [a, b) of row r inside the shape and clear of the keep-out and
    locked regions. None when no keep-in region concerns the cells' layers."""
    area = layout.keepin_area()
    allowed = None
    for name in cell_layers:
        if name in area:
            allowed = area[name] if allowed is None else allowed & area[name]
    if allowed is None:
        return None
    if allowed.is_empty():
        raise LayoutError("the keep-in regions of the layers the cells use do not overlap")
    d = layout._d
    sw_, sh_, ox_, oy_ = d(sw), d(sh), d(ox), d(oy)
    obstacles = kdb.Region()
    for c in layout.constraints:
        if c["kind"] != "keepin" and (c["layers"] == "all" or set(c["layers"]) & cell_layers):
            obstacles.insert(kdb.Box(*[d(v) for v in c["bbox"]]))
    free_area = allowed - obstacles
    bb = allowed.bbox()
    x0, y0 = -((-(bb.left + ox_)) // sw_) * sw_, -((-(bb.bottom + oy_)) // sh_) * sh_
    nsites, nrows = (bb.right - ox_ - x0) // sw_, (bb.top - oy_ - y0) // sh_
    if nsites <= 0 or nrows <= 0:
        raise LayoutError("the keep-in area is too small for one row of cells")
    free = []
    for r in range(nrows):
        band = kdb.Region(kdb.Box(bb.left, y0 + r * sh_ - oy_, bb.right, y0 + (r + 1) * sh_ + oy_))
        blocked = []
        for p in (band - free_area).merged().each():
            b = p.bbox()
            a = max(0, math.floor((b.left - ox_ - x0) / sw_))
            z = min(nsites, math.ceil((b.right + ox_ - x0) / sw_))
            if z > a:
                blocked.append((a, z))
        row, cur = [], 0
        for a, z in sorted(blocked):
            if a > cur:
                row.append((cur, a))
            cur = max(cur, z)
        if cur < nsites:
            row.append((cur, nsites))
        free.append(row)
    return layout._u(x0), layout._u(y0), nrows, nsites, free


def strap_columns(free: list[list[tuple[int, int]]], col: int) -> list[int]:
    """Where the straps' columns go (first site of each): as few as can cross every row segment
    long enough to hold one (greedy, by each segment's end), so that every segment that holds
    cells is tied to the supplies."""
    segs = sorted(((a, b) for ivs in free for a, b in ivs if b - a >= col), key=lambda s: s[1])
    cols: list[int] = []
    for a, b in segs:
        if not any(a <= p and p + col <= b for p in cols):
            cols.append(b - col)
    return sorted(cols)


def _column_runs(free, p: int, col: int) -> list[tuple[int, int]]:
    """The runs of consecutive rows (first, last) whose free segments hold the column at p."""
    runs, start = [], None
    for r, ivs in enumerate(free + [[]]):
        inside = any(a <= p and p + col <= b for a, b in ivs)
        if inside and start is None:
            start = r
        elif not inside and start is not None:
            runs.append((start, r - 1))
            start = None
    return runs


def add_power_straps(layout: Layout, strap_width: float = 0.3, strap_gap: float = 0.3,
                     strap_layer: str | None = None) -> dict:
    """Tie the abutted supply rails of all rows together with vertical straps
    on both sides of the core and add the supply port labels."""
    pdk = layout.pdk
    pin_layer = pdk.routing.get("pin_layer", "metal1")
    strap_layer = strap_layer or (pdk.routing.get("layers") or ["metal2"])[0]
    vd = pdk.via_between(pin_layer, strap_layer)
    if vd is None:
        raise LayoutError(f"no viaDef between {pin_layer} and {strap_layer}")
    d, u = layout._d, layout._u
    rails: dict[str, kdb.Region] = {}
    core = kdb.Box()
    for o in layout.instances():
        bb = layout.object_bbox(o)
        core += kdb.Box(*[d(v) for v in bb])
        for pin, use in pdk.supply_pins(o["master"]).items():
            net = pdk.stdcell.get("power_net" if use == "POWER" else "ground_net", pin)
            rails.setdefault(net, kdb.Region()).insert(layout.pin_region(o, pin).get(pin_layer, kdb.Region()))
    if core.empty() or not rails:
        raise LayoutError("no placed cells with supply pins")
    sw, sh = _site(layout)
    ox, oy, cell_layers = _cell_geometry(pdk, {o["master"] for o in layout.instances()})
    shape = shape_rows(layout, cell_layers, sw, sh, ox, oy)
    if shape:
        return _column_straps(layout, shape, rails, vd, pin_layer, strap_layer, strap_width, strap_gap)
    w, gap = d(strap_width), d(strap_gap)
    cw, ch = d(vd.cut_w), d(vd.cut_h)
    px = cw + d(vd.cut_space[0])
    cols = max(1, (w - cw) // px + 1)
    objs, skipped = [], 0
    for k, net in enumerate(sorted(rails)):
        reg = rails[net].merged()
        off = gap + k * (w + gap)
        for side, edge in (("L", core.left), ("R", core.right)):
            sx0 = edge - off - w if side == "L" else edge + off
            sx1 = sx0 + w
            probe = kdb.Box(edge, core.bottom - d(1), edge + 2, core.top + d(1)) if side == "L" else \
                kdb.Box(edge - 2, core.bottom - d(1), edge, core.top + d(1))
            ys = sorted({(p.bbox().bottom, p.bbox().top) for p in (reg & kdb.Region(probe)).each()})
            if not ys:
                continue
            ext = d(0.05)
            for ya, yb in ys:
                a, b = (sx0, edge + ext) if side == "L" else (edge - ext, sx1)
                objs.append({"type": "rect", "layer": pin_layer, "bbox": [u(a), u(ya), u(b), u(yb)], "net": net, "by": "power"})
                rows = max(1, ((yb - ya) - ch) // (ch + d(vd.cut_space[1])) + 1)
                objs.append({"type": "via", "viadef": vd.name, "x": u((sx0 + sx1) // 2), "y": u((ya + yb) // 2),
                             "rows": int(rows), "cols": int(cols), "net": net, "enc1": [0, 0], "enc2": [0, 0], "by": "power"})
            y_lo, y_hi = min(y[0] for y in ys), max(y[1] for y in ys)
            objs.append({"type": "rect", "layer": strap_layer, "bbox": [u(sx0), u(y_lo), u(sx1), u(y_hi)], "net": net, "by": "power"})
            if side == "L":
                objs.append({"type": "label", "layer": strap_layer, "x": u((sx0 + sx1) // 2), "y": u((y_lo + y_hi) // 2), "text": net})
    added = []
    for o in objs:
        try:
            added.append(layout.add(o, _batch=True)["id"])
        except LayoutError:
            skipped += 1
    return {"objects_added": len(added), "skipped_due_to_constraints": skipped, "nets": sorted(rails)}



def _column_straps(layout: Layout, shape, rails: dict, vd, pin_layer: str, strap_layer: str,
                   strap_width: float, strap_gap: float) -> dict:
    """Inside a keep-in shape: straps up through the rows, in the filler-only columns auto_place
    left for them (strap_columns), with a via down to every supply rail they cross."""
    d, u = layout._d, layout._u
    x0, y0, _, _, free = shape
    sw, sh = _site(layout)
    col = strap_column_sites(sw)
    cw, ch = d(vd.cut_w), d(vd.cut_h)
    w, gap = d(strap_width), d(strap_gap)
    px = cw + d(vd.cut_space[0])
    vcols = max(1, (w - cw) // px + 1)
    objs, labelled = [], set()
    for p in strap_columns(free, col):
        for r1, r2 in _column_runs(free, p, col):
            ya, yb = d(y0 + r1 * sh), d(y0 + (r2 + 1) * sh)
            for k, net in enumerate(sorted(rails)):
                sx0 = d(x0 + p * sw) + gap + k * (w + gap)
                sx1 = sx0 + w
                objs.append({"type": "rect", "layer": strap_layer, "bbox": [u(sx0), u(ya), u(sx1), u(yb)],
                             "net": net, "by": "power"})
                for piece in (rails[net].merged() & kdb.Region(kdb.Box(sx0, ya, sx1, yb))).each():
                    pb = piece.bbox()
                    vrows = max(1, (pb.height() - ch) // (ch + d(vd.cut_space[1])) + 1)
                    objs.append({"type": "via", "viadef": vd.name, "x": u((sx0 + sx1) // 2),
                                 "y": u((pb.bottom + pb.top) // 2), "rows": int(vrows), "cols": int(vcols),
                                 "net": net, "enc1": [0, 0], "enc2": [0, 0], "by": "power"})
                if net not in labelled:
                    labelled.add(net)
                    objs.append({"type": "label", "layer": strap_layer, "x": u((sx0 + sx1) // 2),
                                 "y": u((ya + yb) // 2), "text": net})
    added, skipped = [], 0
    for o in objs:
        try:
            added.append(layout.add(o, _batch=True)["id"])
        except LayoutError:
            skipped += 1
    return {"objects_added": len(added), "skipped_due_to_constraints": skipped, "nets": sorted(rails),
            "inside_keepin": True}
