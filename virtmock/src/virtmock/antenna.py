"""Antenna check from the tech file's antennaModels.

For every interconnect layer in process order (poly, contact, metal1, via1,
...), the layout is netted using only the layers that exist at that point.
For each piece of conductor that is connected to transistor gates:

    partial ratio = area of this layer in the piece / connected gate area

It is compared with `areaRatio`, or with `diffAreaRatio` (a number or a
piecewise-linear function of the connected diffusion area) when the piece
also reaches diffusion.  Ratios of successive metal layers (and of
successive cut layers) are summed per gate and compared with the
cumulative limits.

Not modelled: 'side (sidewall area needs conductor thickness) and the
`factors` block; rules using them are skipped and say so.
"""
from __future__ import annotations

import klayout.db as kdb

from .layout import Layout


def _limit(spec, diff_area_um2: float) -> float | None:
    """Value of an areaRatio / diffAreaRatio entry."""
    if spec is None or spec.get("side"):
        return None
    v = spec.get("value")
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, list) and v:
        pts = sorted(v)
        if diff_area_um2 <= pts[0][0]:
            return pts[0][1]
        for (a0, r0), (a1, r1) in zip(pts, pts[1:]):
            if diff_area_um2 <= a1:
                return r0 + (r1 - r0) * (diff_area_um2 - a0) / (a1 - a0) if a1 > a0 else r1
        return pts[-1][1]
    return None


def check_antenna(layout: Layout, model: dict) -> list | None:
    pdk = layout.pdk
    cfg = pdk.lvs_cfg.get("devices")
    if not cfg or model.get("other"):
        return None
    regs = layout.regions()
    E = kdb.Region()
    def g(key):
        names = cfg.get(key) or []
        out = kdb.Region()
        for n in ([names] if isinstance(names, str) else names):
            out += regs.get(n, E)
        return out.merged()
    active, poly, cont = g("active"), g("poly"), g("contact")
    gate, sd = (active & poly).merged(), (active - poly).merged()
    if gate.is_empty():
        return []
    dbu2 = pdk.dbu ** 2
    fn = pdk.tech.functions
    stages = [(cfg["poly"], "metal", None), (cfg["contact"], "cut", cfg["poly"])]
    prev = None
    for lo, cut, hi in pdk.metal_stack():
        if prev is None:
            stages.append((lo, "metal", cfg["contact"]))
        stages += [(cut, "cut", lo), (hi, "metal", cut)]
        prev = hi

    flat = kdb.Layout()
    flat.dbu = pdk.dbu
    top = flat.create_cell("A")
    idx: dict[str, int] = {}

    def put(name: str, region: kdb.Region):
        idx[name] = flat.layer(len(idx) + 1, 0)
        top.shapes(idx[name]).insert(region)

    put("_gate", gate)
    put("_sd", sd)
    for name, _, _ in stages:
        if name not in idx:
            put(name, poly if name == cfg["poly"] else cont if name == cfg["contact"] else regs.get(name, E))

    gate_boxes = [p.bbox() for p in gate.each()]
    cum = {"metal": [0.0] * len(gate_boxes), "cut": [0.0] * len(gate_boxes)}
    out = []
    lim_cum = {"metal": model.get("cumulativeMetal", {}), "cut": model.get("cumulativeVia", {})}
    for k, (name, kind, _) in enumerate(stages):
        spec = model.get("layers", {}).get(name)
        l2n = kdb.LayoutToNetlist(kdb.RecursiveShapeIterator(flat, top, []))
        H = {n: l2n.make_polygon_layer(idx[n], n) for n in ["_gate", "_sd"] + [s[0] for s in stages[:k + 1]]}
        for h in H.values():
            l2n.connect(h)
        l2n.connect(H["_gate"], H[cfg["poly"]])
        if cfg["contact"] in H:
            l2n.connect(H["_sd"], H[cfg["contact"]])
        for n, _, below in stages[1:k + 1]:
            l2n.connect(H[below], H[n])
        l2n.extract_netlist()
        circuit = l2n.netlist().circuit_by_name("A")
        if circuit is None:
            continue
        for net in circuit.each_net():
            ga = l2n.shapes_of_net(net, H["_gate"], True)
            if ga.is_empty():
                continue
            area = l2n.shapes_of_net(net, H[name], True).area() * dbu2
            gate_area = ga.area() * dbu2
            diff = l2n.shapes_of_net(net, H["_sd"], True).area() * dbu2
            ratio = area / gate_area
            members = [i for i, b in enumerate(gate_boxes) if not (ga & kdb.Region(b)).is_empty()]
            for i in members:
                cum[kind][i] += ratio
            bb = ga.bbox()
            box = (bb.left, bb.bottom, bb.right, bb.top)
            if spec:
                lim = _limit(spec.get("diffAreaRatio"), diff) if diff > 0 and "diffAreaRatio" in spec \
                    else _limit(spec.get("areaRatio"), diff)
                if lim is not None and ratio > lim + 1e-9:
                    out.append((box, round(ratio, 3)))
            lc = lim_cum[kind]
            if lc and members:
                lim = _limit(lc.get("diffAreaRatio"), diff) if diff > 0 and "diffAreaRatio" in lc \
                    else _limit(lc.get("areaRatio"), diff)
                worst = max(cum[kind][i] for i in members)
                if lim is not None and worst > lim + 1e-9:
                    out.append((box, round(worst, 3)))
        del l2n
    # one marker per gate group is enough
    seen, uniq = set(), []
    for box, val in out:
        if box not in seen:
            seen.add(box)
            uniq.append((box, val))
    return uniq
