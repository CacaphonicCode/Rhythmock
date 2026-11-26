"""How much capacitance the wiring has, and where: to the substrate and between nets.

For every conductor layer (poly, then the metals, bottom to top) and every net on it:
* area over a lower layer's wiring is capacitance to that wiring's net (`over` value), and
  that wiring shields the area from the substrate; edges over it likewise (edge value);
* what no lower wiring covers is capacitance to the substrate (area and edge values);
* side by side on one layer: value * length / (spacing + offset) between facing edges of
  different nets, over the length no other shape lies between them.
A lower layer without an `over` value for the pair is not taken as a shield. Diffusion
counts as a lower layer (its own capacitance is the transistor's junction, in its model);
the gates' poly is left out (the transistor's own capacitance, in its model).

The result is a list of findings; parasitics.py puts them on the resistor network's nodes.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import klayout.db as kdb


@dataclass
class ToGround:
    net: object
    ff: float
    wire: kdb.Polygon         # the whole wire the capacitance belongs to (shared out over its nodes)
    layer: str


@dataclass
class Between:
    a: object
    b: object
    ff: float
    at: kdb.Point             # where (dbu): each side attaches at its node nearest to it
    layer_a: str
    layer_b: str


def measure(wiring, values, to_ground: bool = True) -> list:
    """All findings, in a fixed order (layer by layer, bottom to top)."""
    planes = _planes(wiring)
    union = {layer: _union(nets) for layer, nets in planes}
    gates = wiring.gates()
    found: list = []
    for k, (layer, nets) in enumerate(planes):
        if layer == wiring.active:
            continue
        below = [planes[j] for j in range(k - 1, -1, -1)]          # nearest first
        for nid, wires in nets.items():
            found += _over_lower_wiring(wiring, values, layer, nid, wires, below, union, to_ground)
        if layer in values.side:
            every = wiring.every_shape(layer)
            if layer == wiring.poly and not gates.is_empty():
                every = every - gates
            found += _side_by_side(wiring, values, layer, union[layer], every.merged())
    return found


def _planes(wiring) -> list[tuple[str, dict[int, kdb.Region]]]:
    """(layer, {net id: its shapes}) bottom to top: the diffusion, then the conductors."""
    planes = []
    if wiring.active and any(r in wiring.extracted for r in ("nsd", "psd", "ntap", "ptap")):
        planes.append((wiring.active, {n.cluster_id: d for n in wiring.nets if not (d := wiring.diffusion(n)).is_empty()}))
    gates = wiring.gates()
    for layer in wiring.conductors:
        nets = {}
        for n in wiring.nets:
            r = wiring.shapes(n, layer)
            if layer == wiring.poly and not gates.is_empty():
                r = r - gates
            if not r.is_empty():
                nets[n.cluster_id] = r
        planes.append((layer, nets))
    return planes


def _over_lower_wiring(wiring, values, layer, nid, wires, below, union, to_ground) -> list:
    """One net on one layer: coupling to the wiring under it, then what is left to the substrate."""
    dbu = wiring.dbu
    net = wiring.net_by_id[nid]
    found = []
    uncovered, edges = wires, wires.edges()
    for lower, lower_nets in below:
        over = values.over.get((layer, lower))
        if over is None:
            continue
        area_cap, edge_cap = over
        covered = uncovered & union[lower]
        if not covered.is_empty():
            for mid, theirs in _others(lower_nets, nid, covered.bbox()):
                part = covered & theirs
                if not part.is_empty():
                    found.append(Between(net, wiring.net_by_id[mid], part.area() * dbu * dbu * area_cap,
                                         part.bbox().center(), layer, lower))
            uncovered = uncovered - union[lower]
        edges_over = edges & union[lower]
        if not edges_over.is_empty():
            if edge_cap:
                for mid, theirs in _others(lower_nets, nid, edges_over.bbox()):
                    part = edges_over & theirs
                    if not part.is_empty():
                        found.append(Between(net, wiring.net_by_id[mid], part.length() * dbu * edge_cap,
                                             part.bbox().center(), layer, lower))
            edges = edges - union[lower]
    if to_ground:
        area_cap, edge_cap = values.area.get(layer, 0.0), values.edge.get(layer, 0.0)
        for piece in uncovered.each():
            own_edges = edges & kdb.Region(piece).sized(1)
            ff = piece.area() * dbu * dbu * area_cap + own_edges.length() * dbu * edge_cap
            if ff > 0:
                found.append(ToGround(net, ff, _whole(piece, wires), layer))
    return found


def _others(nets: dict, nid: int, near: kdb.Box):
    """The other nets' shapes near a box."""
    return ((mid, r) for mid, r in nets.items() if mid != nid and r.bbox().touches(near))


def _side_by_side(wiring, values, layer, union, every) -> list:
    k_ff, offset = values.side[layer]
    halo = int(round(values.halo_um / wiring.dbu))
    found = []
    for ep in union.isolated_check(halo, False, kdb.Metrics.Projection).each():    # each pair once
        a, b = wiring.net_beside(layer, ep.first), wiring.net_beside(layer, ep.second)
        if a is None or b is None or a.cluster_id == b.cluster_id:
            continue
        length = _unshielded(ep, every) * wiring.dbu
        if length > 0:
            found.append(Between(a, b, k_ff * length / (ep.distance() * wiring.dbu + offset),
                                 ep.bbox().center(), layer, layer))
    return found


def _whole(piece: kdb.Polygon, wires: kdb.Region) -> kdb.Polygon:
    """The wire a piece of it belongs to (pieces are what shielding leaves)."""
    c = piece.bbox().center()
    return next((w for w in wires.each() if w.bbox().contains(c)), piece)


def _unshielded(ep, every: kdb.Region) -> float:
    """The length (dbu) along which two facing edges see each other: their common
    projection, less the stretches where some other shape lies in the gap."""
    e = ep.first
    n = math.hypot(e.dx(), e.dy())
    if n == 0:
        return 0.0
    ux, uy = e.dx() / n, e.dy() / n

    def along(p):
        return p.x * ux + p.y * uy

    lo = max(min(along(e.p1), along(e.p2)), min(along(ep.second.p1), along(ep.second.p2)))
    hi = min(max(along(e.p1), along(e.p2)), max(along(ep.second.p1), along(ep.second.p2)))
    if hi <= lo:
        return 0.0
    gap = kdb.Region(ep.polygon(0)).sized(-1)
    spans = []
    for p in (gap & every).each():
        xs = [along(q) for q in p.each_point_hull()]
        spans.append((max(min(xs), lo), min(max(xs), hi)))
    covered, end = 0.0, lo
    for a, b in sorted(spans):
        a = max(a, end)
        if b > a:
            covered += b - a
            end = b
    return max(hi - lo - covered, 0.0)


def _union(nets: dict[int, kdb.Region]) -> kdb.Region:
    out = kdb.Region()
    for r in nets.values():
        out += r
    return out.merged()
