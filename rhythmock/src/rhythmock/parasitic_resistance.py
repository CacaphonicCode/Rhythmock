"""The resistor network of one net: wires (poly and metals) and the contacts and vias between them.

KLayout's extractor (klayout.pex) turns the net's shapes into resistors between ports:
* each transistor gate, on poly;
* each contact on a source/drain diffusion, on the first metal; the transistors that share
  a diffusion share its contacts, which join at one node per diffusion ("<net>.sd<k>");
* the net's label, where the outside world connects (that node keeps the net's own name).
Other nodes are "<net>.r<k>". Resistors below MIN_R join their nodes instead.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import klayout.db as kdb
import klayout.pex as pex

from .parasitic_values import role_layer
from .unionfind import UnionFind

MIN_R = 1e-3            # ohm
FIRST_CUT_INDEX = 100   # extractor layer ids of cuts (conductors are 1, 2, ...)


class ResistanceError(Exception):
    pass


@dataclass
class Network:
    resistors: list[tuple[str, str, float]] = field(default_factory=list)     # in netlist order
    nodes: list[tuple[str, str, kdb.DPoint]] = field(default_factory=list)    # (name, layer, where in um)
    terminals: dict[tuple[int, str], str] = field(default_factory=dict)       # (device id, G|S|D) -> node


@dataclass
class _Ports:
    """What the extractor is given as ports, and whom each one belongs to."""
    gates: list[kdb.Polygon] = field(default_factory=list)
    gate_owner: list[tuple[int, str]] = field(default_factory=list)           # (device id, "G")
    contacts: list[kdb.Polygon] = field(default_factory=list)
    contact_owner: list[tuple[int, list, float]] = field(default_factory=list)   # (diffusion k, devices, ohm)
    label: tuple[int, kdb.Point] | None = None


def network(wiring, net, name: str, values, kinds) -> Network | None:
    """The net's resistor network, or None when it has no wiring or no ports."""
    ids = {l: k for k, l in enumerate(wiring.conductors, start=1)}
    geometry = {ids[l]: wiring.shapes(net, l) for l in wiring.conductors}
    geometry = {i: r for i, r in geometry.items() if not r.is_empty()}
    if not geometry:
        return None
    tech = _tech(wiring, net, values, kinds, ids, geometry)
    ports = _ports(wiring, net, values, kinds, ids, geometry)
    polygon_ports = {}
    if ports.gates:
        polygon_ports[ids[wiring.poly]] = ports.gates
    if ports.contacts:
        polygon_ports.setdefault(ids[wiring.first_metal], []).extend(ports.contacts)
    vertex_ports = {ports.label[0]: [ports.label[1]]} if ports.label else {}
    if not polygon_ports and not vertex_ports:
        return None
    try:
        rn = pex.RNetExtractor(wiring.dbu).extract(tech, geometry, vertex_ports, polygon_ports)
    except Exception as e:                                         # pragma: no cover - reported, not fatal
        raise ResistanceError(f"resistance extraction of net {name} failed: {e}") from None
    return _named(rn, name, ids, _owners(wiring, ids, ports))


def _tech(wiring, net, values, kinds, ids, geometry) -> "pex.RExtractorTech":
    """Sheet resistance per conductor, resistance per cut; cuts are added to `geometry`."""
    tech = pex.RExtractorTech()
    tech.skip_simplify = True       # keep the nodes where wires meet vias: capacitance is shared out over them
    for layer, i in ids.items():
        c = pex.RExtractorTechConductor()
        c.layer, c.resistance = i, (values.sheet.get(layer, 0.0) if "wire_r" in kinds else 0.0)
        tech.add_conductor(c)
    stack = [(wiring.poly, wiring.contact, wiring.first_metal)] if wiring.poly and wiring.contact else []
    for k, (lo, cut, hi) in enumerate(stack + list(wiring.pdk.metal_stack())):
        if lo not in ids or hi not in ids or not wiring.has(cut):
            continue
        cuts = wiring.shapes(net, cut) & wiring.shapes(net, lo) & wiring.shapes(net, hi)
        if cuts.is_empty():
            continue
        i = FIRST_CUT_INDEX + k
        geometry[i] = cuts
        per_cut = values.cut_on.get((cut, lo), values.cut.get(cut, 0.0)) if "via_r" in kinds else 0.0
        v = pex.RExtractorTechVia()
        v.cut_layer, v.bottom_conductor, v.top_conductor = i, ids[lo], ids[hi]
        v.resistance = per_cut * _one_cut_area(cuts, wiring.dbu)       # the extractor wants ohm * um2
        tech.add_via(v)
    return tech


def _ports(wiring, net, values, kinds, ids, geometry) -> _Ports:
    ports = _Ports()
    diffusions: dict[tuple, dict] = {}
    for t in net.each_terminal():
        device, terminal = t.device(), t.terminal_def().name
        if terminal not in ("G", "S", "D"):
            continue
        shape = wiring.terminal_shape(t)
        if terminal == "G":
            if wiring.poly in ids:
                for p in shape.each():
                    ports.gates.append(p)
                    ports.gate_owner.append((device.id(), "G"))
            continue
        for p in shape.each():
            b = p.bbox()
            diffusions.setdefault((b.left, b.bottom, b.right, b.top), {"shape": p, "devices": []}
                                  )["devices"].append((device.id(), terminal))
    if wiring.first_metal in ids and wiring.contact is not None:
        contacts = wiring.shapes(net, wiring.contact) & wiring.shapes(net, wiring.first_metal)
        for k, d in enumerate(diffusions.values()):
            per_cut = _ohm_on_diffusion(wiring, values, d["shape"]) if "via_r" in kinds else 0.0
            for p in (contacts & kdb.Region(d["shape"])).each():
                ports.contacts.append(p)
                ports.contact_owner.append((k, d["devices"], per_cut))
    label = wiring.label(net)
    if label is not None and label[0] in ids and ids[label[0]] in geometry:
        ports.label = (ids[label[0]], label[1])
    return ports


def _ohm_on_diffusion(wiring, values, diffusion: kdb.Polygon) -> float:
    """Ohm per contact on a diffusion: the value for its implant (`res_ohm_on` the n+ or p+
    layer) where the kit gives one, else the contact's own."""
    here = kdb.Region(diffusion)
    for role in ("pplus", "nplus"):
        implant = role_layer(wiring.pdk, role)
        if (wiring.contact, implant) in values.cut_on and not (wiring.every_shape(implant) & here).is_empty():
            return values.cut_on[(wiring.contact, implant)]
    return values.cut.get(wiring.contact, 0.0)


def _owners(wiring, ids, ports: _Ports) -> dict[tuple[int, int], tuple]:
    """(extractor layer, port number) -> ("G", owner) | ("SD", owner). Ports are numbered
    per layer in the order given (gates first where poly were the first metal)."""
    out = {}
    poly = ids.get(wiring.poly)
    if poly is not None:
        for k, o in enumerate(ports.gate_owner):
            out[(poly, k)] = ("G", o)
    if ports.contacts:
        metal = ids[wiring.first_metal]
        offset = len(ports.gates) if poly == metal else 0
        for k, o in enumerate(ports.contact_owner):
            out[(metal, offset + k)] = ("SD", o)
    return out


def _named(rn, base: str, ids: dict, owners: dict) -> Network:
    """The extracted network with simulator node names; tiny resistors join their nodes."""
    layer_of = {i: l for l, i in ids.items()}
    # the extractor's own order changes from run to run: sort, so a layout gives the same netlist
    # (rarely, a few internal nodes still come out numbered differently: same circuit, other names)
    nodes = sorted(rn.each_node(), key=_node_order)
    elements = [e for e in rn.each_element() if math.isfinite(e.resistance())]
    join = UnionFind()
    for e in elements:
        if e.resistance() < MIN_R:
            join.union(e.a().object_id(), e.b().object_id())
    _join_across_open_links(rn, elements, join)
    roots = list(dict.fromkeys(join.find(n.object_id()) for n in nodes))       # in the order met
    label = next((join.find(n.object_id()) for n in nodes if n.type() == pex.RNodeType.VertexPort), None)
    own = label if label is not None else roots[0]          # the node that keeps the net's own name
    names, k = {}, 0
    for root in roots:
        if root == own:
            names[root] = base
        else:
            k += 1
            names[root] = f"{base}.r{k}"
    net = Network()
    diffusion_node: dict[int, str] = {}
    seen = set()
    for n in nodes:
        name = names[join.find(n.object_id())]
        where = n.location().center()
        seen.add((name, layer_of.get(n.layer(), ""), (where.x, where.y)))
        if n.type() != pex.RNodeType.PolygonPort:
            continue
        owner = owners.get((n.layer(), n.port_index()))
        if owner is None:
            continue
        if owner[0] == "G":
            net.terminals.setdefault(owner[1], name)
            continue
        k, devices, per_cut = owner[1]
        d = diffusion_node.setdefault(k, f"{base}.sd{k + 1}")      # the diffusion under the contacts
        for dt in devices:
            net.terminals[dt] = d
        net.resistors.append((d, name, max(per_cut, MIN_R)))
    wires = []
    for e in elements:
        a, b = names[join.find(e.a().object_id())], names[join.find(e.b().object_id())]
        if a != b and e.resistance() >= MIN_R:
            wires.append((*sorted((a, b)), e.resistance()))
    net.resistors += sorted(wires)
    net.nodes = [(a, layer, kdb.DPoint(*xy)) for a, layer, xy in sorted(seen, key=lambda x: (x[0] != base, x))]
    return net


def _join_across_open_links(rn, finite: list, join: UnionFind):
    """The extractor gives an infinite resistance where two of its pieces of a wire meet along
    an edge of zero width (found 2026-12-06: a contact whose edge lines up with an inside corner
    of the metal around it). Such a resistor carries no current, so it is left out; but where it
    was the only link between two parts of the net, the shapes are still one piece (the net's
    connectivity says so), and the two parts are joined instead of leaving one floating."""
    linked = UnionFind()
    for e in finite:
        linked.union(e.a().object_id(), e.b().object_id())
    for e in rn.each_element():
        if math.isfinite(e.resistance()):
            continue
        a, b = e.a().object_id(), e.b().object_id()
        if linked.find(a) != linked.find(b):
            linked.union(a, b)
            join.union(a, b)


def _node_order(n):
    b = n.location()
    return (n.type().to_i(), n.layer(), n.port_index(), b.left, b.bottom, b.right, b.top)


def _one_cut_area(cuts: kdb.Region, dbu: float) -> float:
    """The area of one cut (um2): vias are drawn as separate squares; the extractor takes
    resistance * area per via, so a merged block keeps its count's worth."""
    areas = [p.area() for p in cuts.each()]
    return (min(areas) if areas else 0.0) * dbu * dbu
