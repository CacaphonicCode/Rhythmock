"""The extracted layout's wiring, by net and by layer, for the parasitics.

Built on the device extraction (lvs_devices.extract_devices), which names poly, the
contact and the diffusions by their role ("poly", "contact", "nsd", ...) and metals by
their own names; here every layer is asked for by the name the kit uses.

The extraction keeps only nets with a device or a pin. Wiring on no net (floating
metal: a shield, a dummy piece) still takes capacitance from the nets around it, so it
is found here from the shapes no net has (`floating`; pieces joined by a via are one).
"""
from __future__ import annotations

import math

import klayout.db as kdb

from .parasitic_values import conductors, role_layer
from .unionfind import UnionFind

DIFFUSION_ROLES = ("nsd", "psd", "ntap", "ptap")


class FloatingNet:
    """Wiring connected to nothing: the nets' stand-in for it (ids below zero)."""

    def __init__(self, cluster_id: int, name: str, shapes: dict[str, kdb.Region]):
        self.cluster_id, self.name, self.layer_shapes = cluster_id, name, shapes

    def each_terminal(self):
        return iter(())


class Wiring:
    def __init__(self, layout, holder, circ):
        self.layout, self.pdk = layout, layout.pdk
        self.dbu = self.pdk.dbu
        self.l2n, self.extracted = holder["l2n"], holder["layers"]
        self.poly = role_layer(self.pdk, "poly")
        self.contact = role_layer(self.pdk, "contact")
        self.active = role_layer(self.pdk, "active")
        stack = self.pdk.metal_stack()
        self.first_metal = stack[0][0] if stack else None
        self.conductors = [l for l in conductors(self.pdk) if self.has(l)]
        self.nets = list(circ.each_net())                   # the circuit's nets
        self._shapes: dict[tuple[int, str], kdb.Region] = {}
        self._labels = self._find_labels()
        self.floating = self._find_floating()
        self.all_nets = self.nets + self.floating
        self.net_by_id = {n.cluster_id: n for n in self.all_nets}

    def _key(self, layer: str) -> str:
        if layer == self.poly:
            return "poly"
        if layer == self.contact:
            return "contact"
        return layer

    def has(self, layer: str | None) -> bool:
        return layer is not None and self._key(layer) in self.extracted

    def shapes(self, net, layer: str) -> kdb.Region:
        """A net's shapes on a layer, merged (cached)."""
        if isinstance(net, FloatingNet):
            return net.layer_shapes.get(layer, kdb.Region())
        k = (net.cluster_id, layer)
        if k not in self._shapes:
            self._shapes[k] = (self.l2n.shapes_of_net(net, self.extracted[self._key(layer)], True).merged()
                               if self.has(layer) else kdb.Region())
        return self._shapes[k]

    def diffusion(self, net) -> kdb.Region:
        """A net's source/drain and tap diffusion."""
        r = kdb.Region()
        for role in DIFFUSION_ROLES:
            if role in self.extracted:
                r += self.l2n.shapes_of_net(net, self.extracted[role], True)
        return r.merged()

    def gates(self) -> kdb.Region:
        """Where poly crosses the active area: the transistors' own capacitance (in their model)."""
        regs = self.layout.regions()
        if not (self.active and self.poly):
            return kdb.Region()
        return regs.get(self.active, kdb.Region()) & regs.get(self.poly, kdb.Region())

    def every_shape(self, layer: str) -> kdb.Region:
        """All shapes on a layer, of any net or none (a floating piece shields too)."""
        return self.layout.regions().get(layer, kdb.Region())

    def terminal_shape(self, terminal_ref) -> kdb.Region:
        out = kdb.Region()
        for _layer_index, r in self.l2n.shapes_of_terminal(terminal_ref, kdb.ICplxTrans()).items():
            out += r
        return out.merged()

    def label(self, net) -> tuple[str, kdb.Point] | None:
        """The first label on the net: (layer, point in dbu)."""
        return self._labels.get(net.cluster_id)

    def _find_labels(self) -> dict[int, tuple[str, kdb.Point]]:
        out = {}
        for o in self.layout.objects.values():
            if o["type"] != "label" or not self.has(o["layer"]):
                continue
            pt = kdb.Point(self.layout._d(o["x"]), self.layout._d(o["y"]))
            net = self.l2n.probe_net(self.extracted[self._key(o["layer"])], pt)
            if net is not None and net.cluster_id not in out:
                out[net.cluster_id] = (o["layer"], pt)
        return out

    def net_beside(self, layer: str, edge: kdb.Edge):
        """The net of the shape an edge belongs to (probed one database unit to either side)."""
        mid = kdb.Point((edge.p1.x + edge.p2.x) // 2, (edge.p1.y + edge.p2.y) // 2)
        n = math.hypot(edge.dx(), edge.dy()) or 1.0
        for side in (1, -1):
            p = kdb.Point(mid.x + int(round(side * edge.dy() / n)), mid.y - int(round(side * edge.dx() / n)))
            found = self.l2n.probe_net(self.extracted[self._key(layer)], p)
            if found is not None and found.cluster_id in self.net_by_id:
                return self.net_by_id[found.cluster_id]
            spot = kdb.Region(kdb.Box(p, p).enlarged(1))
            for f in self.floating:
                if not (self.shapes(f, layer) & spot).is_empty():
                    return f
        return None

    def _find_floating(self) -> list[FloatingNet]:
        """The wiring no net has, per piece; pieces joined by a contact or via are one."""
        pieces: list[tuple[str, kdb.Polygon]] = []
        for layer in self.conductors:
            taken = kdb.Region()
            for net in self.nets:
                taken += self.shapes(net, layer)
            pieces += [(layer, p) for p in (self.every_shape(layer) - taken).merged().each()]
        if not pieces:
            return []
        join = UnionFind()
        stack = [(self.poly, self.contact, self.first_metal)] if self.poly and self.contact else []
        for lo, cut, hi in stack + list(self.pdk.metal_stack()):
            for c in self.every_shape(cut).each() if cut else []:
                cr = kdb.Region(c)
                touching = [k for k, (layer, p) in enumerate(pieces)
                            if layer in (lo, hi) and not (kdb.Region(p) & cr).is_empty()]
                for k in touching[1:]:
                    join.union(touching[0], k)
        groups: dict[int, list[int]] = {}
        for k in range(len(pieces)):
            groups.setdefault(join.find(k), []).append(k)
        order = {l: i for i, l in enumerate(self.conductors)}
        ordered = sorted(groups.values(), key=lambda ks: min((order[pieces[k][0]], pieces[k][1].bbox().left,
                                                              pieces[k][1].bbox().bottom) for k in ks))
        out = []
        for i, ks in enumerate(ordered, start=1):
            shapes: dict[str, kdb.Region] = {}
            for k in ks:
                shapes.setdefault(pieces[k][0], kdb.Region()).insert(pieces[k][1])
            out.append(FloatingNet(-i, f"floating{i}", {l: r.merged() for l, r in shapes.items()}))
        return out
