"""Parasitics of a layout for simulation: what the wiring adds to the transistors.

Kinds, each switched on or off on its own (`chosen()`):

  wire_r      resistance of the wires (poly and metals): a resistor network per net
              (parasitic_resistance.py)
  via_r       resistance of contacts and vias (per cut)
  ground_c    capacitance of the wiring to the substrate, where no other wiring lies
              below it (parasitic_capacitance.py)
  coupling_c  capacitance between different nets: a wire over another one and side by
              side on one layer. Switched off, it goes to ground on both nets instead
              (the usual "decoupled" extraction)
  junction_c  the source/drain junctions of the transistors (their area and perimeter
              are given to the transistor model, which computes the capacitance)

Not here: the transistors' own capacitances (gate, overlap) are in their models; the
diffusion's resistance between contact and channel is left to the model too.

Where the numbers come from: parasitic_values.py. This module puts it together: the
resistor networks, and each capacitance on the network node nearest to where it is (a
wire's capacitance to ground is shared by the nodes on it: half at each end of a straight
wire, the pi model, whose Elmore delay is the distributed wire's).

Wiring on no net (floating metal) takes capacitance like any other; its node is then
removed exactly (capacitors in series: between each two of its neighbours i and j,
C_ki * C_kj / the sum of all its C_k), so the nets it lies between are coupled through
it and the netlist has no node without a path to ground.
"""
from __future__ import annotations

from collections import defaultdict

import klayout.db as kdb

from . import parasitic_capacitance as capacitance
from . import parasitic_resistance as resistance
from .parasitic_values import conductors, cut_layers, describe, values          # noqa: F401  (the public face)
from .parasitic_wiring import FloatingNet, Wiring

KINDS = {
    "wire_r": "resistance of the wires (poly and metal)",
    "via_r": "resistance of contacts and vias",
    "ground_c": "capacitance of the wiring to the substrate",
    "coupling_c": "capacitance between different nets (off: it goes to ground)",
    "junction_c": "source/drain junctions of the transistors",
}
MIN_C = 1e-5            # fF: smaller capacitors are left out
MIN_R = resistance.MIN_R


class ParasiticsError(Exception):
    pass


def chosen(arg) -> frozenset[str]:
    """The kinds asked for: True/None/"all" = all, False/"none" = none, or a list /
    comma-separated text / {kind: bool} of KINDS."""
    if arg is None or arg is True:
        return frozenset(KINDS)
    if arg is False:
        return frozenset()
    if isinstance(arg, str):
        arg = [x.strip() for x in arg.split(",") if x.strip()]
        if arg in (["all"], ["true"]):
            return frozenset(KINDS)
        if arg in (["none"], ["false"]):
            return frozenset()
    if isinstance(arg, dict):
        _known(arg)
        return frozenset(k for k, on in arg.items() if on)
    _known(arg)
    return frozenset(arg)


def _known(kinds):
    bad = sorted(set(kinds) - set(KINDS))
    if bad:
        raise ParasiticsError(f"unknown parasitics {bad}; kinds: {sorted(KINDS)} (or true / false)")


class Extraction:
    """The parasitics of an extracted layout (lvs_devices.extract_devices).

    `terminal(device, "G"|"S"|"D", net)` is the node a transistor terminal connects to;
    `elements` are netlist lines ("R" | "C", name, [a, b], "", {"value": ...})."""

    def __init__(self, layout, holder, circ, net_name, kinds: frozenset[str], ground: str):
        self.kinds, self.ground = kinds, ground
        self.net_name = lambda net: net.name if isinstance(net, FloatingNet) else net_name(net)
        self.wiring = Wiring(layout, holder, circ)
        self.values = values(layout.pdk)
        self.elements: list[tuple] = []
        self.ground_ff: dict[str, float] = defaultdict(float)
        self.coupling_ff: dict[tuple[str, str], float] = defaultdict(float)
        self.n_resistors = 0
        # capacitance found: (node, node, to ground?) -> fF, in the order first met; the
        # ground's own node is `ground`. `_net_of` says which net a node belongs to.
        self._caps: dict[tuple[str, str, bool], float] = {}
        self._net_of: dict[str, str] = {ground: ground}
        self.networks: dict[int, resistance.Network] = {}
        if {"wire_r", "via_r"} & kinds:
            for net in self.wiring.nets:
                try:
                    nw = resistance.network(self.wiring, net, net_name(net), self.values, kinds)
                except resistance.ResistanceError as e:
                    raise ParasiticsError(str(e)) from None
                if nw is not None:
                    self.networks[net.cluster_id] = nw
                    for a, b, ohm in nw.resistors:
                        self._resistor(a, b, ohm)
        if {"ground_c", "coupling_c"} & kinds:
            for f in capacitance.measure(self.wiring, self.values, to_ground="ground_c" in kinds):
                if isinstance(f, capacitance.ToGround):
                    self._to_ground_shared(f)
                else:
                    self._between(f)
        self._remove_floating_nodes()
        self._summarise()
        self._write_capacitors()

    # ---------------------------------------------------------------- nodes
    def terminal(self, device, terminal: str, net) -> str:
        nw = self.networks.get(net.cluster_id)
        return (nw.terminals.get((device.id(), terminal)) if nw else None) or self.node(net)

    def node(self, net, at: kdb.Point | None = None, layer: str | None = None) -> str:
        """The node of `net` nearest to `at` (dbu), on `layer` if the net has nodes there."""
        nw = self.networks.get(net.cluster_id) if net is not None else None
        if nw is None or not nw.nodes:
            return self.net_name(net)
        if at is None:
            return nw.nodes[0][0]
        p = kdb.DPoint(at.x * self.wiring.dbu, at.y * self.wiring.dbu)
        candidates = [n for n in nw.nodes if n[1] == layer] or nw.nodes
        return min(candidates, key=lambda n: n[2].sq_distance(p))[0]

    def _nodes_on(self, net, wire: kdb.Polygon, layer: str) -> list[str]:
        nw = self.networks.get(net.cluster_id)
        if nw is None:
            return []
        box, dbu = wire.bbox(), self.wiring.dbu
        return sorted({name for name, l, p in nw.nodes
                       if l == layer and box.contains(kdb.Point(round(p.x / dbu), round(p.y / dbu)))})

    # ---------------------------------------------------------- placement
    def _to_ground_shared(self, f: capacitance.ToGround):
        on = self._nodes_on(f.net, f.wire, f.layer)
        if len(on) < 2:
            self._to_ground(f.net, f.ff, self.node(f.net, f.wire.bbox().center(), f.layer))
        else:
            for name in on:
                self._to_ground(f.net, f.ff / len(on), name)

    def _between(self, f: capacitance.Between):
        if f.ff <= 0:
            return
        if "coupling_c" not in self.kinds:                   # decoupled: each side to ground
            if "ground_c" in self.kinds:
                self._to_ground(f.a, f.ff, self.node(f.a, f.at, f.layer_a))
                self._to_ground(f.b, f.ff, self.node(f.b, f.at, f.layer_b))
            return
        self._capacitance(f.a, self.node(f.a, f.at, f.layer_a), f.b, self.node(f.b, f.at, f.layer_b), f.ff)

    def _to_ground(self, net, ff: float, node: str):
        self._net_of[node] = self.net_name(net)
        key = (node, self.ground, True)
        self._caps[key] = self._caps.get(key, 0.0) + ff

    def _capacitance(self, net_a, node_a: str, net_b, node_b: str, ff: float):
        """Capacitance between two nets' nodes; what lands on the same pair is added up."""
        self._net_of[node_a], self._net_of[node_b] = self.net_name(net_a), self.net_name(net_b)
        key = (node_a, node_b, False) if (node_b, node_a, False) not in self._caps else (node_b, node_a, False)
        self._caps[key] = self._caps.get(key, 0.0) + ff

    def _resistor(self, a, b, ohm):
        self.n_resistors += 1
        self.elements.append(("R", f"rp{self.n_resistors}", [a, b], "", {"value": f"{ohm:.6g}"}))

    # ------------------------------------------------------------- the result
    def _remove_floating_nodes(self):
        """Each floating net's node, replaced by the capacitance its neighbours have through it."""
        for name in [f.name for f in self.wiring.floating]:
            mine = {k: c for k, c in self._caps.items() if name in k[:2]}
            for k in mine:
                del self._caps[k]
            # its neighbours: (node, is the ground) -> fF
            beside: dict[tuple[str, bool], float] = defaultdict(float)
            for (a, b, to_ground), c in mine.items():
                if a != b:
                    beside[(b if a == name else a, to_ground)] += c
            total = sum(beside.values())
            around = list(beside.items())
            for i, ((a, a_ground), ca) in enumerate(around):
                for (b, b_ground), cb in around[i + 1:]:
                    if a == b:
                        continue
                    through = ca * cb / total
                    if a_ground or b_ground:              # the ground's node is always second
                        key = (b, a, True) if a_ground else (a, b, True)
                    else:
                        key = (a, b, False) if (b, a, False) not in self._caps else (b, a, False)
                    self._caps[key] = self._caps.get(key, 0.0) + through
            self._net_of.pop(name, None)

    def _summarise(self):
        """Per net: capacitance to ground and to each other net (fF)."""
        for (a, b, to_ground), ff in self._caps.items():
            net_a, net_b = self._net_of[a], self._net_of[b]
            if to_ground:
                self.ground_ff[net_a] += ff
            elif net_a != net_b:
                self.coupling_ff[tuple(sorted((net_a, net_b)))] += ff

    def _write_capacitors(self):
        """One capacitor per pair of nodes; the ground net's own capacitance to ground is none."""
        total: dict[tuple[str, str], float] = {}
        for (a, b, to_ground), ff in self._caps.items():
            if a == b or (to_ground and self._net_of[a] == self.ground):
                continue
            key = (a, b) if (b, a) not in total else (b, a)
            total[key] = total.get(key, 0.0) + ff
        for (a, b), ff in total.items():
            if ff >= MIN_C:
                self.elements.append(("C", f"cp{len(self.elements)}", [a, b], "", {"value": f"{ff:.6g}f"}))

    def summary(self) -> dict:
        return {"kinds": sorted(self.kinds), "resistors": self.n_resistors,
                "ground_ff": {k: round(c, 5) for k, c in sorted(self.ground_ff.items())},
                "coupling_ff": {f"{a} | {b}": round(c, 5) for (a, b), c in sorted(self.coupling_ff.items())}}
