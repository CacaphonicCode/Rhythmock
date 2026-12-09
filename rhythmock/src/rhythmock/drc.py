"""Design-rule checker driven by the constraints of the Virtuoso tech file.

Every rule in the selected constraint groups is either checked, shadowed by
group precedence, or reported under `unsupported_rules` - nothing is
silently dropped.  The full table of semantics is docs/LIMITATIONS.md.

Layers: a rule written for ("layer" "purpose") is checked on that
layer-purpose pair only; a rule written for a bare layer is checked on all
purposes listed in pdk.toml [tech].geometry_purposes.

Group operators: constraint groups default to 'precedence, where the first
of several identical constraints (same name, layers and qualifying
parameters) applies and the later ones are ignored.  'and groups check all
members.  'or groups are not interpreted (their rules are unsupported).

Semantics (documented approximations):
* minSpacing(L)            spacing between *different* merged polygons of L.
                           If the file has no minSameNetSpacing(L), notches
                           inside one polygon are checked with the same value.
* minSameNetSpacing(L)     notch check inside one merged polygon (connectivity
                           is not extracted during DRC, so "same net" means
                           "same merged polygon").
* minSameNetSpacing(L1,L2) separation of non-overlapping L1 / L2 shapes,
                           applied to all pairs whatever their nets.
* minSpacing(L1,L2)        separation between L1 and L2 shapes that do not overlap.
* minEnclosure(OUT,IN)     enclosure margin where IN overlaps OUT; IN shapes that
                           straddle the OUT edge are flagged too (also for value 0,
                           which means "must be inside").
* cutNotCovered(...)       not a tech-file constraint name: every shape on a cut
                           layer must lie inside the conductors above and below
                           it for which the file has a minEnclosure / minExtension
                           / minOppExtension rule with that cut (below: any one of
                           them, e.g. active or poly under a contact). A real
                           flow reports such a cut in DRC or as an open in LVS.
* minExtension(L1,L2), minExtensionDistance(L1,L2)
                           L1 must extend past L2 by the value on every side
                           where L2 lies in / crosses L1 (via enclosure, poly
                           end-cap). 'horizontal / 'vertical / 'coincidentAllowed
                           are honoured. If L2 is a cut layer, cuts that stick
                           out of L1 are flagged as well.
* minOppExtension(L1,L2) (a b)
                           each L2 shape lying on L1 needs extension >= a on
                           one pair of opposite sides and >= b on the other
                           pair, in either orientation ('horizontal / 'vertical
                           fix the orientation).
* viaSpacing(L) 'numCuts n 'distance d
                           a cut with at least n other cuts closer than d must
                           keep the given spacing to those cuts (edge to edge,
                           or 'centerToCenter).
* minStubInfluenceSpacing(L) table (width, distance)
                           narrow parts of a shape within `distance` of a part
                           of the same shape that is at least `width` wide must
                           keep the table spacing to other shapes.
* minOverlap(L1,L2)        minimum overlap dimension.
* minWidth / maxWidth / minArea / minHoleArea(minEnclosedArea) / minDensity / maxDensity
* spacingTables minSpacing width[/length] dependent spacing ("wide metal").
* antennaModel             partial and cumulative area ratios per gate (see antenna.py);
                           needs [lvs.devices] in pdk.toml.
* OFFGRID                  vertices of top-level shapes and instance origins
                           must be on the manufacturing grid.
* KEEPOUT / KEEPIN / LOCKED user region constraints of the layout.
"""
from __future__ import annotations

import math

import klayout.db as kdb

from .layout import _made_order, Layout
from .techfile import Rule

SUPPORTED = {"minWidth", "maxWidth", "minSpacing", "minSameNetSpacing", "minEnclosure",
             "minExtension", "minExtensionDistance", "minOppExtension", "minOverlap", "minArea",
             "minHoleArea", "minEnclosedArea", "minDensity", "maxDensity", "minNotch", "viaSpacing",
             "minStubInfluenceSpacing", "antennaModel"}

# parameters that do not change what a rule means geometrically
_NEUTRAL = {"ref", "description", "hard", "soft", "index", "default", "model"}
# parameters each constraint understands; any other parameter makes the rule unsupported
_KNOWN = {
    "minExtensionDistance": {"horizontal", "vertical", "coincidentAllowed"},
    "minExtension": {"horizontal", "vertical", "coincidentAllowed"},
    "minOppExtension": {"horizontal", "vertical", "coincidentAllowed"},
    "viaSpacing": {"numCuts", "distance", "centerToCenter"},
    "minStubInfluenceSpacing": {"width"},
}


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


def _extension_pairs(r1: kdb.Region, r2: kdb.Region, d: int, params: dict) -> list[kdb.EdgePair]:
    """Edge pairs where r1 extends past r2 by less than d, honouring direction flags."""
    out = []
    for ep in r1.enclosing_check(r2, d).each():
        e = ep.first
        horizontal_edge = e.p1.y == e.p2.y
        if params.get("horizontal") and horizontal_edge:      # horizontal extension is measured at vertical edges
            continue
        if params.get("vertical") and not horizontal_edge:
            continue
        if params.get("coincidentAllowed") and ep.distance() == 0:
            continue
        out.append(ep)
    return out


def _via_spacing(r: kdb.Region, n: int, dist: int, sp: int, c2c: bool) -> list:
    """Cuts with >= n neighbours closer than dist must keep spacing sp to them."""
    boxes = [p.bbox() for p in r.each()]
    if len(boxes) < 2:
        return []
    cell = max(dist, sp, 1) + max(max(b.width(), b.height()) for b in boxes)
    grid: dict[tuple[int, int], list[int]] = {}
    for i, b in enumerate(boxes):
        c = b.center()
        grid.setdefault((c.x // cell, c.y // cell), []).append(i)

    def gap(a: kdb.Box, b: kdb.Box) -> float:
        if c2c:
            return math.hypot(a.center().x - b.center().x, a.center().y - b.center().y)
        dx = max(a.left - b.right, b.left - a.right, 0)
        dy = max(a.bottom - b.top, b.bottom - a.top, 0)
        return math.hypot(dx, dy)

    out, seen = [], set()
    for i, b in enumerate(boxes):
        c = b.center()
        near = []
        for gx in range(c.x // cell - 1, c.x // cell + 2):
            for gy in range(c.y // cell - 1, c.y // cell + 2):
                for j in grid.get((gx, gy), ()):
                    if j != i:
                        g = gap(b, boxes[j])
                        if g < dist:
                            near.append((j, g))
        if len(near) < n:
            continue
        for j, g in near:
            if g < sp and (min(i, j), max(i, j)) not in seen:
                seen.add((min(i, j), max(i, j)))
                u = b + boxes[j]
                out.append(((u.left, u.bottom, u.right, u.top), g))
    return out


def _check_rule(rule: Rule, layout: Layout, has_same_net: set, extent: kdb.Box) -> list | None:
    """Return list of (bbox_dbu, measured) markers, or None if the rule is unsupported."""
    dbu = layout.pdk.dbu
    name, L, v, P = rule.name, rule.layers, rule.value, rule.params
    d = (lambda x: int(round(x / dbu)))
    r1 = layout.region_of(*rule.lpps[0]) if L else kdb.Region()
    r2 = layout.region_of(*rule.lpps[1]) if len(L) > 1 else None

    if name not in SUPPORTED or rule.operator == "or" or len(L) > 2:
        return None
    if set(P) - _NEUTRAL - _KNOWN.get(name, set()):
        return None                         # a qualifying parameter we do not understand
    if name == "antennaModel":
        from .antenna import check_antenna
        return check_antenna(layout, v)

    if "Table" in rule.section:
        if len(L) != 1 or not v:
            return None
        idx = P.get("index", [])
        out = []
        if name == "minSpacing" and idx and idx[0] == "width" and (len(idx) == 1 or idx[1] == "length"):
            for key, sp in v:
                w = key[0]
                plen = key[1] if len(key) > 1 and len(idx) > 1 else 0.0
                if not isinstance(sp, float) or sp <= 0:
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
        if name == "minStubInfluenceSpacing" and idx[:1] == ["width"] and (len(idx) == 1 or idx[1] == "distance"):
            stub_w = P.get("width")
            for key, sp in v:
                w = key[0]
                if not isinstance(sp, float) or sp <= 0 or w <= 0:
                    continue
                wide = r1.sized(-(d(w) // 2)).sized(d(w) // 2)
                if wide.is_empty():
                    continue
                parents = r1.interacting(wide)
                stubs = parents - wide
                if isinstance(stub_w, float):           # only stubs up to this width
                    too_wide = stubs.sized(-(d(stub_w) // 2 + 1)).sized(d(stub_w) // 2 + 1)
                    stubs = stubs - stubs.interacting(too_wide)
                if len(key) > 1 and len(idx) > 1:       # influence reaches `distance` from the wide part
                    stubs = stubs & wide.sized(d(key[1]))
                if stubs.is_empty():
                    continue
                stub_edges = stubs.edges()
                for ep in r1.isolated_check(d(sp)).each():
                    # one of the two facing edges has to be an edge of the stub itself
                    # (touching the stub at a corner is not enough)
                    if any((kdb.Edges([e]) & stub_edges).length() > 0 for e in (ep.first, ep.second)):
                        out.append(_ep_marker(ep, dbu))
            return out
        return None

    if name == "minOppExtension":
        if r2 is None or not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, float) for x in v)):
            return None
        a, b = d(v[0]), d(v[1])
        on = r2.overlapping(r1)
        ok = kdb.Region()
        if not P.get("vertical"):
            ok += on.inside(r1.sized(-a, -b, 2))      # a horizontally, b vertically
        if not P.get("horizontal"):
            ok += on.inside(r1.sized(-b, -a, 2))
        return [_poly_marker(p) for p in (on - ok.merged()).each()]
    if not isinstance(v, (int, float)) or not L:
        return None
    if name == "minWidth":
        return [_ep_marker(e, dbu) for e in r1.width_check(d(v)).each()]
    if name == "maxWidth":
        return [_poly_marker(p) for p in r1.sized(-(d(v) // 2 + 1)).sized(d(v) // 2 + 1).each()]
    if name == "viaSpacing" and r2 is None:
        if not isinstance(P.get("numCuts"), float) or not isinstance(P.get("distance"), float):
            return None
        return [(b, round(g * dbu, 6)) for b, g in
                _via_spacing(r1, int(P["numCuts"]), d(P["distance"]), d(v), bool(P.get("centerToCenter")))]
    if name == "minSpacing" and r2 is None:
        eps = list(r1.isolated_check(d(v)).each())
        if rule.lpps[0] not in has_same_net:
            eps += list(r1.notch_check(d(v)).each())
        return [_ep_marker(e, dbu) for e in eps]
    if name in ("minSameNetSpacing", "minNotch") and r2 is None:
        return [_ep_marker(e, dbu) for e in r1.notch_check(d(v)).each()]
    if name in ("minSpacing", "minSameNetSpacing"):
        return [_ep_marker(e, dbu) for e in r1.separation_check(r2, d(v)).each()]
    if name == "minEnclosure" and r2 is not None:
        # value 0 still means "inside": an IN shape crossing the OUT edge has negative enclosure
        out = [_ep_marker(e, dbu) for e in r1.enclosing_check(r2, d(v)).each()] if v > 0 else []
        out += [_poly_marker(p) for p in r2.overlapping(r1).not_inside(r1).each()]
        return out
    if name in ("minExtension", "minExtensionDistance") and r2 is not None:
        out = [_ep_marker(e, dbu) for e in _extension_pairs(r1, r2, d(v), P)] if v > 0 else []
        if layout.pdk.tech.functions.get(L[1]) == "cut":
            out += [_poly_marker(p) for p in r2.overlapping(r1).not_inside(r1).each()]
        return out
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


def effective_rules(pdk) -> tuple[list[Rule], list[str]]:
    """Rules of the selected groups after applying group precedence.
    Returns (rules to check, ids of rules shadowed by an earlier identical constraint)."""
    seen: dict[tuple, Rule] = {}
    active, shadowed = [], []
    for r in pdk.tech.rules_for(pdk.drc_groups):
        qual = tuple(sorted((k, str(v)) for k, v in r.params.items() if k not in _NEUTRAL))
        key = (r.group, r.name, tuple(r.lpps), "Table" in r.section, qual)
        if r.operator == "precedence" and key in seen and r.name != "antennaModel":
            shadowed.append(f"{r.id} = {r.value} (the earlier value {seen[key].value} takes precedence)")
            continue
        seen.setdefault(key, r)
        active.append(r)
    return active, shadowed


def _raw_check(layout: Layout) -> tuple[list[dict], list[str], list[str]]:
    pdk = layout.pdk
    rules, shadowed = effective_rules(pdk)
    has_same_net = {r.lpps[0] for r in rules if r.name == "minSameNetSpacing" and len(r.layers) == 1}
    _, top = layout.build()
    extent = top.bbox()
    out, unsupported = [], []
    for rule in rules:
        markers = _check_rule(rule, layout, has_same_net, extent)
        if markers is None:
            tag = " [table]" if "Table" in rule.section else ""
            extra = sorted(set(rule.params) - _NEUTRAL - _KNOWN.get(rule.name, set()))
            if rule.name in SUPPORTED and extra:
                tag += f" [parameters: {', '.join(extra)}]"
            if rule.operator == "or":
                tag += " [or-group]"
            unsupported.append(rule.id + tag)
            continue
        for bbox, meas in markers:
            out.append({"rule": rule.id, "layers": rule.layers,
                        "required": rule.value if isinstance(rule.value, (int, float, list)) and "Table" not in rule.section
                        and rule.name != "antennaModel" else ("table" if "Table" in rule.section else "model"),
                        "measured": meas, "_b": bbox,
                        **({"ref": rule.params["ref"]} if isinstance(rule.params.get("ref"), str) else {})})
    out += _cut_coverage(layout, rules, out)
    return out, unsupported, shadowed


_ENCLOSURE_RULES = ("minEnclosure", "minExtension", "minExtensionDistance", "minOppExtension")


def _cut_coverage(layout: Layout, rules, found: list[dict]) -> list[dict]:
    """Cuts that are not completely covered by the layers they connect.

    Found by the second agent run (2026-11-15): a contact half outside its metal1
    passed, because the enclosure value in the kit is 0 and the open rule deck has
    no 'contact inside metal1' rule. Which layers a cut connects is taken from the
    enclosure rules of the tech file; layers that are not part of the layer stack
    (implants, wells) do not count."""
    tech, out = layout.pdk.tech, []
    order = {l: i for i, l in enumerate(tech.function_order)}
    sides: dict[str, dict[str, set]] = {}
    for r in rules:
        if r.name in _ENCLOSURE_RULES and len(r.layers) == 2:
            outer, cut = r.layers
            if tech.functions.get(cut) == "cut" and outer in order and cut in order and tech.functions.get(outer) != "cut":
                sides.setdefault(cut, {"above": set(), "below": set()})["above" if order[outer] > order[cut] else "below"].add(outer)
    for cut, ab in sides.items():
        cuts = layout.region_of(cut)
        if cuts.is_empty():
            continue
        for side in ("above", "below"):
            layers = sorted(ab[side], key=order.get)
            if not layers:
                continue
            cover = kdb.Region()
            for l in layers:
                cover += layout.region_of(l)
            for p in cuts.not_inside(cover.merged()).each():
                b = p.bbox()
                if any(m["_b"] == (b.left, b.bottom, b.right, b.top) and m["layers"][-1:] == [cut]
                       and m["layers"][0] in layers for m in found):
                    continue            # already reported by that layer's own enclosure rule
                out.append({"rule": f"cutNotCovered({'|'.join(layers)},{cut})", "layers": [*layers, cut],
                            "required": f"every {cut} shape completely inside " + " or ".join(layers),
                            "measured": None, "_b": (b.left, b.bottom, b.right, b.top)})
    return out


def _master_markers(layout: Layout, master: str) -> list[tuple[str, tuple]]:
    cache = layout.pdk.__dict__.setdefault("_drc_master_cache", {})
    if master not in cache:
        tmp = Layout(layout.pdk, "_m")
        tmp.objects["I1"] = {"id": "I1", "type": "inst", "name": "m", "master": master,
                             "x": 0.0, "y": 0.0, "orient": "R0"}
        v, _, _ = _raw_check(tmp)
        cache[master] = [(m["rule"], m["_b"]) for m in v]
    return cache[master]


def _offgrid_marker(layout: Layout, o: dict, g: int) -> dict | None:
    pts = []
    if o["type"] == "inst":
        pts = [(layout._d(o["x"]), layout._d(o["y"]))]
    elif o["type"] != "label":
        for _, _, poly in layout.object_polygons(o):
            pts += [(p.x, p.y) for p in poly.each_point_hull()]
    bad = [p for p in pts if p[0] % g or p[1] % g]
    if not bad:
        return None
    xs, ys = [p[0] for p in bad], [p[1] for p in bad]
    return {"rule": "OFFGRID", "layers": [o.get("layer", o.get("viadef", o.get("master", "")))],
            "required": layout.pdk.mfg_grid, "measured": None, "object": o["id"],
            "_b": (min(xs), min(ys), max(xs), max(ys))}


def _offgrid(layout: Layout) -> list[dict]:
    """Objects off the manufacturing grid. Each object's verdict is kept until the object
    changes (the layout tells which: Layout.objects.watch), so a check after an edit
    looks again only at what the edit changed."""
    g = max(1, int(round(layout.pdk.mfg_grid / layout.pdk.dbu)))
    st = layout.__dict__.get("_offgrid")
    if st is None or st["objs"] is not layout.objects or st["g"] != g:
        if st is not None and st["objs"] is layout.objects:
            layout.objects.unwatch(st["dirty"])
        st = layout._offgrid = {"objs": layout.objects, "g": g, "bad": {}, "dirty": layout.objects.watch()}
        ids = list(layout.objects)
    else:
        ids = list(st["dirty"])
    st["dirty"].clear()
    for i in ids:
        st["bad"].pop(i, None)
        o = layout.objects.get(i)
        if o is not None:
            m = _offgrid_marker(layout, o, g)
            if m is not None:
                st["bad"][i] = m
    return [dict(st["bad"][i]) for i in sorted(st["bad"], key=_made_order)]


def run_drc(layout: Layout, bbox: list[float] | None = None, limit: int = 200,
            include_library: bool = False, decks: bool = True) -> dict:
    """Run all checks. Violations that are already present inside an unmodified
    library cell (cell checked on its own) are counted under `library_internal`
    and do not make the design dirty; everything else does."""
    pdk = layout.pdk
    dbu = pdk.dbu
    viol, unsupported, shadowed = _raw_check(layout)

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
    design += _offgrid(layout)

    def fmt(m: dict) -> dict:
        b = m.pop("_b")
        m["bbox"] = [round(c * dbu, 6) for c in b]
        return m

    design = [fmt(m) for m in design]
    library = [fmt(m) for m in library]
    deck_status = []
    if decks:                       # rule decks configured in pdk.toml [[drc.decks]]
        from .deck import deck_markers
        d_design, d_base, deck_status = deck_markers(layout)
        design += d_design
        library += d_base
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

    n_rules = len(pdk.tech.rules_for(pdk.drc_groups))
    res = {
        "clean": not [m for m in design if m.get("counts", True)] and not cons,
        "n_violations": len(design),
        "n_by_source": {"techfile": sum(1 for m in design if m.get("source") != "deck"),
                        "deck": sum(1 for m in design if m.get("source") == "deck")},
        "n_constraint_violations": len(cons),
        "summary": summary(design),
        "violations": design[:limit],
        "truncated": len(design) > limit,
        "constraint_violations": cons[:limit],
        "library_internal": {"count": len(library), "summary": summary(library),
                             "note": "already present inside unmodified library cells checked standalone "
                                     "(deck rules: present with the placed cells alone); "
                                     "not counted against the design"},
        "rules_checked": n_rules - len(unsupported) - len(shadowed),
        "unsupported_rules": unsupported,
        "shadowed_rules": shadowed,
        "decks": deck_status,
        "region": bbox,
    }
    if res["n_by_source"]["techfile"] and res["n_by_source"]["deck"]:
        res["note"] = ("the tech-file rules and the rule deck are two independent checks of the same layout: "
                       "one defect is usually reported by both (e.g. minWidth(metal2) and a deck rule on metal2 "
                       "at the same place), so n_violations is about twice the number of places to fix")
    if include_library:
        res["library_internal"]["violations"] = library[:limit]
    return res
