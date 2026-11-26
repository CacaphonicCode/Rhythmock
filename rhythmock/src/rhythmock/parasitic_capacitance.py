"""How much capacitance the wiring has, and where: to the substrate and between nets.

For every conductor layer (poly, then the metals, bottom to top) and every net on it:

* Area. Over a lower layer's wiring it is capacitance to that wiring's net (`over` value),
  and that wiring shields it from the substrate; what no lower wiring covers is
  capacitance to the substrate (area value).
* Fringe: each edge's field spreads outward, up to the halo (8 um in Magic's GF180MCU
  values). Magic's model: of an edge's fringe, a shape lying from `near` to `far` away
  (straight out from the edge) receives the fraction
      F(far) - F(near),   F(d) = (2/pi) atan(alpha d) / ((2/pi) atan(alpha halo)),
  alpha = 0.02 * the pair's area value in aF/um2 (Magic's ExtCouple.c). Scaled so
  that the whole halo is 100 %: an edge with nothing beside it keeps its full value.
  Where the fringe goes, looking out from the edge:
    - the first shape on the edge's own layer stops it (it is that shape's side
      coupling instead, below);
    - lower wiring receives it at the `over` pair's edge value, lower layers nearer
      to the edge shielding farther ones; wiring above it at the `fringe_up` value;
    - what reaches the substrate is capacitance to ground (edge value).
* Side by side on one layer: value * length / (spacing + offset) between facing edges
  of different nets, over the length no other shape lies between them.

A lower layer without an `over` value for the pair is neither a target nor a shield.
In the transistors' models already, so left out: the diffusion's own capacitance (the
junctions; diffusion still counts as a lower layer for the wiring above it), the gate's
area over the channel, the fringe between poly and diffusion (the diffusion shields the
poly's fringe from the substrate instead), and the fringe of a gate's sides (facing the
source and drain) to the substrate. The gates do take the fringe and overlap of the
wiring around them, which their model does not have.

The result is a list of findings; parasitics.py puts them on the resistor network's nodes.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import klayout.db as kdb

ALPHA_PER_AF = 0.02     # Magic: the fringe's spread, per aF/um2 of the pair's area value
FF_TO_AF = 1e3
MIN_FRINGE_FF = 1e-7    # smaller pieces of fringe are not reported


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
    every = {layer: wiring.every_shape(layer).merged() for layer, _nets in planes}
    gates = wiring.gates()
    found: list = []
    for k, (layer, nets) in enumerate(planes):
        if layer == wiring.active:
            continue
        below = [planes[j] for j in range(k - 1, -1, -1)]          # nearest first
        above = planes[k + 1:]                                     # nearest first
        fringe = _Fringe(wiring, values, layer, below, above, every, to_ground)
        for nid, wires in nets.items():
            own = wires - gates if layer == wiring.poly and not gates.is_empty() else wires
            found += _area(wiring, values, layer, nid, own, below, union, to_ground)
            for wire in wires.each():
                found += fringe.of_wire(nid, wire)
        if layer in values.side:
            found += _side_by_side(wiring, values, layer, union[layer], every[layer])
    return found


def _planes(wiring) -> list[tuple[str, dict[int, kdb.Region]]]:
    """(layer, {net id: its shapes}) bottom to top: the diffusion, then the conductors (the
    poly with its gates)."""
    planes = []
    if wiring.active and any(r in wiring.extracted for r in ("nsd", "psd", "ntap", "ptap")):
        planes.append((wiring.active, {n.cluster_id: d for n in wiring.nets if not (d := wiring.diffusion(n)).is_empty()}))
    for layer in wiring.conductors:                 # with the wiring on no net (floating)
        nets = {n.cluster_id: r for n in wiring.all_nets if not (r := wiring.shapes(n, layer)).is_empty()}
        planes.append((layer, nets))
    return planes


# ------------------------------------------------------------------ area
def _area(wiring, values, layer, nid, wires, below, union, to_ground) -> list:
    """One net on one layer: its area over the wiring under it, then what is left over the substrate."""
    dbu = wiring.dbu
    net = wiring.net_by_id[nid]
    found = []
    uncovered = wires
    for lower, lower_nets in below:
        over = values.over.get((layer, lower))
        if over is None:
            continue
        covered = uncovered & union[lower]
        if covered.is_empty():
            continue
        for mid, theirs in _others(lower_nets, nid, covered.bbox()):
            part = covered & theirs
            if not part.is_empty():
                found.append(Between(net, wiring.net_by_id[mid], part.area() * dbu * dbu * over[0],
                                     part.bbox().center(), layer, lower))
        uncovered = uncovered - union[lower]
    area_cap = values.area.get(layer, 0.0)
    if to_ground and area_cap:
        for piece in uncovered.each():
            found.append(ToGround(net, piece.area() * dbu * dbu * area_cap, _whole(piece, wires), layer))
    return found


def _others(nets: dict, nid: int, near: kdb.Box):
    """The other nets' shapes near a box."""
    return ((mid, r) for mid, r in nets.items() if mid != nid and r.bbox().touches(near))


def _whole(piece: kdb.Polygon, wires: kdb.Region) -> kdb.Polygon:
    """The wire a piece of it belongs to (pieces are what shielding leaves)."""
    c = piece.bbox().center()
    return next((w for w in wires.each() if w.bbox().contains(c)), piece)


# ------------------------------------------------------------------ fringe
@dataclass
class _Target:
    """A layer an edge's fringe can reach: its nets, the layers in between (they shield
    it), the fringe's value (fF per um of edge) and its spread (alpha, 1/um)."""
    layer: str | None             # None: the substrate
    nets: dict
    shields: list[str]
    edge_ff: float
    alpha: float


class _Fringe:
    """The fringe of the edges of one layer's wiring (see the module's notes)."""

    def __init__(self, wiring, values, layer, below, above, every, to_ground):
        self.wiring, self.layer, self.every = wiring, layer, every
        self.dbu = wiring.dbu
        self.gate_sides = wiring.gates().edges() if layer == wiring.poly else kdb.Edges()
        self.halo = int(round(values.halo_um / self.dbu))
        self.targets: list[_Target] = []
        shields = []
        for lower, nets in below:                                  # nearest first
            over = values.over.get((layer, lower))
            if over is None:
                continue
            self.targets.append(_Target(lower, nets, list(shields), over[1], ALPHA_PER_AF * over[0] * FF_TO_AF))
            shields.append(lower)
        if to_ground and values.edge.get(layer):
            alpha = ALPHA_PER_AF * values.area.get(layer, 0.0) * FF_TO_AF
            device = [wiring.active] if layer == wiring.poly and wiring.active in every else []
            self.targets.append(_Target(None, {}, list(shields) + device, values.edge[layer], alpha))
        between = []
        for upper, nets in above:                                  # nearest first
            up, over = values.up.get((layer, upper)), values.over.get((upper, layer))
            if up and over:
                self.targets.append(_Target(upper, nets, list(between), up, ALPHA_PER_AF * over[0] * FF_TO_AF))
            between.append(upper)

    def of_wire(self, nid: int, wire: kdb.Polygon) -> list:
        """The fringe of one wire's edges: to the substrate (one finding for the wire) and to other nets."""
        if not self.targets or self.halo <= 0:
            return []
        net = self.wiring.net_by_id[nid]
        found, ground = [], 0.0
        for edge, with_ground in self._edges(wire):
            to_ground, between = self._of_edge(nid, edge, with_ground)
            ground += to_ground
            found += [Between(net, self.wiring.net_by_id[mid], ff, at, self.layer, layer)
                      for mid, ff, at, layer in between]
        if ground > 0:
            found.insert(0, ToGround(net, ground, wire, self.layer))
        return found

    def _edges(self, wire: kdb.Polygon):
        """(edge, whether its fringe to the substrate counts): a gate's sides do not (their
        model has it); the edges keep their direction (outside on the left)."""
        for edge in wire.each_edge():
            if self.gate_sides.is_empty():
                yield edge, True
                continue
            one = kdb.Edges([edge])
            for piece in (one - self.gate_sides).each():
                yield piece, True
            for piece in (one & self.gate_sides).each():
                yield piece, False

    def _of_edge(self, nid: int, edge: kdb.Edge, with_ground: bool = True):
        length = edge.length()
        if length == 0:
            return 0.0, []
        to_local = _edge_frame(edge)
        to_global = to_local.inverted()
        strip = kdb.Region(to_global * kdb.Polygon(kdb.Box(0, 0, length, self.halo)))

        def local(region):
            return (region & strip).transformed(to_local)

        reach = kdb.Region(kdb.Box(0, 0, length, self.halo)) - _shadow(local(self.every[self.layer]), self.halo)
        ground, between = 0.0, []
        for t in self.targets:
            if reach.is_empty():
                break
            visible = reach
            for s in t.shields:
                visible = visible - local(self.every[s])
            if visible.is_empty():
                continue
            if t.layer is None:
                ground += self._ff(visible, t) if with_ground else 0.0
                continue
            for mid, theirs in t.nets.items():
                if mid == nid or not theirs.bbox().touches(strip.bbox()):
                    continue
                part = local(theirs) & visible
                ff = self._ff(part, t) if not part.is_empty() else 0.0
                if ff > MIN_FRINGE_FF:
                    between.append((mid, ff, to_global * part.bbox().center(), t.layer))
        return ground, between

    def _ff(self, part: kdb.Region, t: _Target) -> float:
        """The fringe (fF) a region in the edge's frame receives (y = distance from the edge)."""
        if t.alpha <= 0:              # no spread known: only what lies against the edge, in full
            return sum(p.bbox().width() for p in part.each() if p.bbox().bottom == 0) * self.dbu * t.edge_ff
        full = math.atan(t.alpha * self.halo * self.dbu)
        out = 0.0
        for p in part.each():
            for tz in (p.decompose_trapezoids(0) if not p.is_box() else [p]):
                b = tz.bbox()
                if b.height() == 0:
                    continue
                width = tz.area() / b.height() * self.dbu       # mean width of a trapezoid
                near, far = b.bottom * self.dbu, b.top * self.dbu
                out += width * t.edge_ff * (math.atan(t.alpha * far) - math.atan(t.alpha * near)) / full
        return out


def _edge_frame(edge: kdb.Edge) -> kdb.ICplxTrans:
    """The transformation that puts an edge on the x axis from the origin, its outside up (+y).
    Edges of merged polygons run clockwise: the outside is on their left."""
    angle = math.degrees(math.atan2(edge.dy(), edge.dx()))
    rotate = kdb.ICplxTrans(1.0, -angle, False, 0, 0)
    start = rotate * edge.p1
    return kdb.ICplxTrans(1.0, -angle, False, -start.x, -start.y)


def _shadow(blockers: kdb.Region, halo: int) -> kdb.Region:
    """Everything behind the blockers, seen from the edge (y = 0): the fringe stops at the first one."""
    out = kdb.Region()
    for p in blockers.each():
        b = p.bbox()
        out.insert(kdb.Box(b.left, b.bottom, b.right, halo))
    return out.merged()


# ------------------------------------------------------------------ side by side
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
