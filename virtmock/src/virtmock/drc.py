"""Design-rule checker driven by the constraints of the Virtuoso tech file.

Every rule in the selected constraint groups is either checked or reported
under `unsupported_rules` - nothing is silently dropped.

Semantics (documented approximations):
* minSpacing(L)            spacing between *different* merged polygons of L.
                           If the file has no minSameNetSpacing(L), notches
                           inside one polygon are checked with the same value.
* minSameNetSpacing(L)     notch check inside one merged polygon (connectivity
                           is not extracted during DRC, so "same net" means
                           "same merged polygon").
* minSpacing(L1,L2)        separation between L1 and L2 shapes that do not overlap.
* minEnclosure(OUT,IN)     enclosure margin where IN overlaps OUT; IN shapes that
                           straddle the OUT edge are flagged too. Value 0 = no check.
* minExtension(L1,L2)      L1 must extend past L2 by the value (e.g. poly end-cap).
* minOverlap(L1,L2)        minimum overlap dimension.
* minWidth / maxWidth / minArea / minHoleArea(minEnclosedArea) / minDensity / maxDensity
* spacingTables minSpacing width[/length] dependent spacing ("wide metal").
* OFFGRID                  vertices of top-level shapes and instance origins
                           must be on the manufacturing grid.
* KEEPOUT / LOCKED         user region constraints of the layout.
"""
from __future__ import annotations

import klayout.db as kdb

from .layout import Layout
from .techfile import Rule

SUPPORTED = {"minWidth", "maxWidth", "minSpacing", "minSameNetSpacing", "minEnclosure",
             "minExtension", "minOverlap", "minArea", "minHoleArea", "minEnclosedArea",
             "minDensity", "maxDensity", "minNotch"}


def _ep_marker(ep: kdb.EdgePair, dbu: float) -> tuple[tuple[int, int, int, int], float]:
    b = ep.bbox()
    try:
        dist = ep.distance() * dbu
    except Exception:  # very old klayout
        dist = float("nan")
    return (b.left, b.bottom, b.right, b.top), round(dist, 6)


def _poly_marker(p) -> tuple[tuple[int, int, int, int], None]:
    b = p.bbox()
    return (b.left, b.bottom, b.right, b.top), None


def _check_rule(rule: Rule, regs: dict[str, kdb.Region], dbu: float, has_same_net: set[str],
                extent: kdb.Box) -> list | None:
    """Return list of (bbox_dbu, measured) markers, or None if the rule is unsupported."""
    name, L, v = rule.name, rule.layers, rule.value
    E = kdb.Region()
    d = (lambda x: int(round(x / dbu)))
    r1 = regs.get(L[0], E) if L else E
    r2 = regs.get(L[1], E) if len(L) > 1 else None

    if "Table" in rule.section:
        if name != "minSpacing" or len(L) != 1 or not v:
            return None
        idx = rule.params.get("index", [])
        out = []
        for key, sp in v:
            w = key[0]
            plen = key[1] if len(key) > 1 and len(idx) > 1 else 0.0
            if sp <= 0:
                continue
            wide = r1.sized(-d(w) // 2).sized(d(w) // 2) if w > 0 else r1
            if wide.is_empty():
                continue
            other = r1 - wide
            kw = {"min_projection": d(plen)} if plen > 0 else {}
            eps = list(wide.separation_check(other, d(sp), **kw).each())
            eps += list(wide.isolated_check(d(sp), **kw).each())
            out += [_ep_marker(e, dbu) for e in eps]
        return out

    if name not in SUPPORTED or not isinstance(v, (int, float)) or not L:
        return None
    if name == "minWidth":
        return [_ep_marker(e, dbu) for e in r1.width_check(d(v)).each()]
    if name == "maxWidth":
        return [_poly_marker(p) for p in r1.sized(-(d(v) // 2 + 1)).sized(d(v) // 2 + 1).each()]
    if name == "minSpacing" and r2 is None:
        eps = list(r1.isolated_check(d(v)).each())
        if L[0] not in has_same_net:
            eps += list(r1.notch_check(d(v)).each())
        return [_ep_marker(e, dbu) for e in eps]
    if name in ("minSameNetSpacing", "minNotch") and r2 is None:
        return [_ep_marker(e, dbu) for e in r1.notch_check(d(v)).each()]
    if name == "minSpacing":
        return [_ep_marker(e, dbu) for e in r1.separation_check(r2, d(v)).each()]
    if name == "minEnclosure" and r2 is not None:
        if v <= 0:
            return []
        out = [_ep_marker(e, dbu) for e in r1.enclosing_check(r2, d(v)).each()]
        out += [_poly_marker(p) for p in r2.overlapping(r1).not_inside(r1).each()]
        return out
    if name == "minExtension" and r2 is not None:
        return [_ep_marker(e, dbu) for e in r1.enclosing_check(r2, d(v)).each()] if v > 0 else []
    if name == "minOverlap" and r2 is not None:
        return [_ep_marker(e, dbu) for e in r1.overlap_check(r2, d(v)).each()] if v > 0 else []
    if name == "minArea" and r2 is None:
        lim = v / dbu / dbu
        return [_poly_marker(p) for p in r1.each() if p.area() < lim - 0.5]
    if name in ("minHoleArea", "minEnclosedArea") and r2 is None:
        lim = v / dbu / dbu
        return [_poly_marker(p) for p in r1.holes().each() if p.area() < lim - 0.5]
    if name in ("minDensity", "maxDensity") and r2 is None:
        if extent.empty() or extent.area() == 0:
            return []
        dens = r1.area() / extent.area()
        frac = v / 100.0 if v > 1 else v
        bad = dens < frac if name == "minDensity" else dens > frac
        return [((extent.left, extent.bottom, extent.right, extent.top), round(dens, 4))] if bad else []
    return None


def _raw_check(layout: Layout) -> tuple[list[dict], list[str]]:
    pdk = layout.pdk
    regs = layout.regions()
    rules = pdk.tech.rules_for(pdk.drc_groups)
    has_same_net = {r.layers[0] for r in rules if r.name == "minSameNetSpacing" and len(r.layers) == 1}
    _, top = layout.build()
    extent = top.bbox()
    out, unsupported = [], []
    for rule in rules:
        markers = _check_rule(rule, regs, pdk.dbu, has_same_net, extent)
        if markers is None:
            unsupported.append(rule.id + (" [table]" if "Table" in rule.section else ""))
            continue
        for bbox, meas in markers:
            out.append({"rule": rule.id, "layers": rule.layers,
                        "required": rule.value if isinstance(rule.value, (int, float)) else "table",
                        "measured": meas, "_b": bbox})
    return out, unsupported


def _master_markers(layout: Layout, master: str) -> list[tuple[str, tuple]]:
    cache = layout.pdk.__dict__.setdefault("_drc_master_cache", {})
    if master not in cache:
        tmp = Layout(layout.pdk, "_m")
        tmp.objects["I1"] = {"id": "I1", "type": "inst", "name": "m", "master": master,
                             "x": 0.0, "y": 0.0, "orient": "R0"}
        v, _ = _raw_check(tmp)
        cache[master] = [(m["rule"], m["_b"]) for m in v]
    return cache[master]


def run_drc(layout: Layout, bbox: list[float] | None = None, limit: int = 200,
            include_library: bool = False) -> dict:
    """Run all checks. Violations that are already present inside an unmodified
    library cell (cell checked on its own) are counted under `library_internal`
    and do not make the design dirty; everything else does."""
    pdk = layout.pdk
    dbu = pdk.dbu
    viol, unsupported = _raw_check(layout)

    # violations inherited verbatim from library cells
    known: set[tuple[str, tuple]] = set()
    for inst in layout.instances():
        tr = layout.trans(inst)
        for rule, b in _master_markers(layout, inst["master"]):
            tb = kdb.Box(*b).transformed(tr)
            known.add((rule, (tb.left, tb.bottom, tb.right, tb.top)))
    design, library = [], []
    for m in viol:
        (library if (m["rule"], m["_b"]) in known else design).append(m)

    # off-grid check
    g = max(1, int(round(pdk.mfg_grid / dbu)))
    for o in layout.objects.values():
        pts = []
        if o["type"] == "inst":
            pts = [(layout._d(o["x"]), layout._d(o["y"]))]
        elif o["type"] != "label":
            for _, _, poly in layout.object_polygons(o):
                pts += [(p.x, p.y) for p in poly.each_point_hull()]
        bad = [p for p in pts if p[0] % g or p[1] % g]
        if bad:
            xs, ys = [p[0] for p in bad], [p[1] for p in bad]
            design.append({"rule": "OFFGRID", "layers": [o.get("layer", o.get("viadef", o.get("master", "")))],
                           "required": pdk.mfg_grid, "measured": None, "object": o["id"],
                           "_b": (min(xs), min(ys), max(xs), max(ys))})

    def fmt(m: dict) -> dict:
        b = m.pop("_b")
        m["bbox"] = [round(c * dbu, 6) for c in b]
        return m

    design = [fmt(m) for m in design]
    library = [fmt(m) for m in library]
    cons = layout.constraint_violations()
    if bbox:
        x1, y1, x2, y2 = bbox
        inside = lambda m: not (m["bbox"][2] < x1 or m["bbox"][0] > x2 or m["bbox"][3] < y1 or m["bbox"][1] > y2)
        design = [m for m in design if inside(m)]
        library = [m for m in library if inside(m)]
        cons = [m for m in cons if inside(m)]

    def summary(ms):
        s: dict[str, int] = {}
        for m in ms:
            s[m["rule"]] = s.get(m["rule"], 0) + 1
        return dict(sorted(s.items()))

    res = {
        "clean": not design and not cons,
        "n_violations": len(design),
        "n_constraint_violations": len(cons),
        "summary": summary(design),
        "violations": design[:limit],
        "truncated": len(design) > limit,
        "constraint_violations": cons[:limit],
        "library_internal": {"count": len(library), "summary": summary(library),
                             "note": "already present inside unmodified library cells checked standalone; "
                                     "not counted against the design"},
        "rules_checked": len(pdk.tech.rules_for(pdk.drc_groups)) - len(unsupported),
        "unsupported_rules": unsupported,
        "region": bbox,
    }
    if include_library:
        res["library_internal"]["violations"] = library[:limit]
    return res
