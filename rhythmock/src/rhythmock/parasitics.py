"""Parasitics of a layout for simulation: what the wiring adds to the transistors.

Kinds, each switched on or off on its own (`chosen()`):

  wire_r      resistance of the wires (poly and metals): a resistor network per net,
              from KLayout's extractor (klayout.pex), between the transistors' gates,
              the contacts on their sources and drains, and the port label
  via_r       resistance of contacts and vias (per cut)
  ground_c    capacitance of the wiring to the substrate: area and edge of each layer,
              where no other wiring lies below it (that wiring shields it)
  coupling_c  capacitance between different nets: a wire over another one (area and
              edge) and side by side on one layer (value / (spacing + offset)).
              Switched off, these capacitances go to ground instead (the usual
              "decoupled" extraction)
  junction_c  the source/drain junctions of the transistors (area and perimeter given
              to the transistor model; the model computes the capacitance)

Not here: the transistors' own capacitances (gate, overlap) are in their models;
the diffusion's resistance between contact and channel is left to the model too.

Values, per layer, the first source that has one wins:
  1. pdk.toml [parasitics.<layer>]
        sheet_res_ohm   = 0.09        # ohm per square (conductors)
        area_cap_ff_um2 = 0.0293      # to the substrate, fF per um2
        edge_cap_ff_um  = 0.0400      # to the substrate, fF per um of edge
        side_cap_ff     = 0.0339      # side by side: fF per um of length * um, divided by
        side_offset_um  = 0.034       #   (spacing + offset)
        over = { Metal1 = [0.059, 0.049] }   # over a lower layer: [fF/um2, fF/um of edge]
        res_ohm         = 4.5         # a cut layer: ohm per cut
        res_ohm_on      = { Poly2 = 8.0 }    # a cut on that layer below
     [parasitics] side_halo_um = 2.0        # farthest side-by-side neighbour considered
  2. the technology file's techLayerProperties: sheetResistance, contactResistance,
     areaCap / perimeterCap (one layer: to the substrate; two: between them). Their unit
     is not written in the file; it is read as attofarads (aF/um2, aF/um), the only one
     that gives sizes like the LEF's (FreePDK45: metal1 over metal2 34 aF/um2).
  3. the LEF: RESISTANCE RPERSQ, CAPACITANCE CPERSQDIST, EDGECAPACITANCE (pF), and a cut
     layer's RESISTANCE (ohm per cut).
A kind without values for a layer leaves that layer out of it; `describe()` says so.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field

import klayout.db as kdb

KINDS = {
    "wire_r": "resistance of the wires (poly and metal)",
    "via_r": "resistance of contacts and vias",
    "ground_c": "capacitance of the wiring to the substrate",
    "coupling_c": "capacitance between different nets (off: it goes to ground)",
    "junction_c": "source/drain junctions of the transistors",
}
MIN_R = 1e-3            # ohm: a resistor smaller than this joins its nodes
MIN_C = 1e-5            # fF: smaller capacitors are left out


class ParasiticsError(Exception):
    pass


def chosen(arg) -> frozenset[str]:
    """The kinds asked for: True/None = all, False = none, or a list / comma-separated
    text / {kind: bool} of KINDS."""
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
        bad = sorted(set(arg) - set(KINDS))
        if bad:
            raise ParasiticsError(f"unknown parasitics {bad}; kinds: {sorted(KINDS)}")
        return frozenset(k for k, v in arg.items() if v)
    out = set(arg)
    bad = sorted(out - set(KINDS))
    if bad:
        raise ParasiticsError(f"unknown parasitics {bad}; kinds: {sorted(KINDS)} (or true / false)")
    return frozenset(out)


# ------------------------------------------------------------------- values
@dataclass
class Values:
    sheet: dict[str, float] = field(default_factory=dict)          # ohm/sq
    cut: dict[str, float] = field(default_factory=dict)            # ohm per cut
    cut_on: dict[tuple[str, str], float] = field(default_factory=dict)
    area: dict[str, float] = field(default_factory=dict)           # fF/um2 to substrate
    edge: dict[str, float] = field(default_factory=dict)           # fF/um to substrate
    side: dict[str, tuple[float, float]] = field(default_factory=dict)   # (fF, offset um)
    over: dict[tuple[str, str], tuple[float, float]] = field(default_factory=dict)   # (upper, lower)
    halo_um: float = 2.0
    source: dict[str, set] = field(default_factory=lambda: defaultdict(set))


def values(pdk) -> Values:
    if "_parasitic_values" in pdk.__dict__:
        return pdk.__dict__["_parasitic_values"]
    v = Values()
    order = list(pdk.tech.function_order)
    rank = {l: k for k, l in enumerate(order)}

    def put(table, key, val, src):
        if key not in table:
            table[key] = val
            v.source[src].add(key if isinstance(key, str) else key[0])

    # 1. pdk.toml
    cfg = pdk.cfg.get("parasitics", {}) or {}
    v.halo_um = float(cfg.get("side_halo_um", 2.0))
    for layer, t in cfg.items():
        if not isinstance(t, dict):
            continue
        if "sheet_res_ohm" in t:
            put(v.sheet, layer, float(t["sheet_res_ohm"]), "pdk.toml")
        if "res_ohm" in t:
            put(v.cut, layer, float(t["res_ohm"]), "pdk.toml")
        for below, r in (t.get("res_ohm_on") or {}).items():
            put(v.cut_on, (layer, below), float(r), "pdk.toml")
        if "area_cap_ff_um2" in t:
            put(v.area, layer, float(t["area_cap_ff_um2"]), "pdk.toml")
        if "edge_cap_ff_um" in t:
            put(v.edge, layer, float(t["edge_cap_ff_um"]), "pdk.toml")
        if "side_cap_ff" in t:
            put(v.side, layer, (float(t["side_cap_ff"]), float(t.get("side_offset_um", 0.0))), "pdk.toml")
        for below, pair in (t.get("over") or {}).items():
            a, e = (list(pair) + [0.0, 0.0])[:2]
            put(v.over, (layer, below), (float(a), float(e)), "pdk.toml")
    # 2. technology file (attofarads)
    pairs_area, pairs_edge = {}, {}
    for prop, l1, l2, val in pdk.tech.layer_properties:
        if prop == "sheetResistance" and l2 is None:
            put(v.sheet, l1, val, "technology file")
        elif prop == "contactResistance" and l2 is None:
            put(v.cut, l1, val, "technology file")
        elif prop in ("areaCap", "perimeterCap", "fringeCap", "edgeCap"):
            table = pairs_area if prop == "areaCap" else pairs_edge
            if l2 is None:
                put(v.area if prop == "areaCap" else v.edge, l1, val / 1000.0, "technology file")
            else:
                hi, lo = (l1, l2) if rank.get(l1, -1) > rank.get(l2, -1) else (l2, l1)
                table[(hi, lo)] = val / 1000.0
    for key in set(pairs_area) | set(pairs_edge):
        put(v.over, key, (pairs_area.get(key, 0.0), pairs_edge.get(key, 0.0)), "technology file")
    # 3. LEF (pF)
    for layer, p in pdk.lef.layers.items():
        if p.get("rpersq") is not None:
            put(v.sheet, layer, float(p["rpersq"]), "LEF")
        if p.get("resistance") is not None:
            put(v.cut, layer, float(p["resistance"]), "LEF")
        if p.get("cpersqdist") is not None:
            put(v.area, layer, float(p["cpersqdist"]) * 1000.0, "LEF")
        if p.get("edgecapacitance") is not None:
            put(v.edge, layer, float(p["edgecapacitance"]) * 1000.0, "LEF")
    pdk.__dict__["_parasitic_values"] = v
    return v


def describe(pdk) -> dict:
    """What the kit gives values for, by kind, and from where (for pdk_info and doctor)."""
    v = values(pdk)
    cond = conductors(pdk)
    cuts = [c for c in cut_layers(pdk)]
    out = {
        "wire_r": {"layers": {l: v.sheet[l] for l in cond if l in v.sheet},
                   "missing": [l for l in cond if l not in v.sheet], "unit": "ohm per square"},
        "via_r": {"layers": {c: v.cut[c] for c in cuts if c in v.cut},
                  "on": {f"{c} on {b}": r for (c, b), r in v.cut_on.items()},
                  "missing": [c for c in cuts if c not in v.cut], "unit": "ohm per cut"},
        "ground_c": {"layers": {l: [v.area.get(l, 0.0), v.edge.get(l, 0.0)] for l in cond
                                if l in v.area or l in v.edge},
                     "missing": [l for l in cond if l not in v.area and l not in v.edge],
                     "unit": "[fF/um2, fF/um]"},
        "coupling_c": {"over": {f"{a} over {b}": list(x) for (a, b), x in v.over.items()},
                       "side": {l: {"cap_ff": k, "offset_um": o} for l, (k, o) in v.side.items()},
                       "side_missing": [l for l in cond if l not in v.side],
                       "side_halo_um": v.halo_um},
        "junction_c": {"note": "from the transistor model, given each transistor's diffusion area and perimeter"},
        "sources": {k: sorted(s) for k, s in v.source.items()},
    }
    return out


# ----------------------------------------------------------------- the stack
def _dev(pdk) -> dict:
    return (pdk.lvs_cfg or {}).get("devices") or {}


def conductors(pdk) -> list[str]:
    """Poly and the metals, bottom to top."""
    out = []
    poly = _dev(pdk).get("poly")
    if isinstance(poly, str):
        out.append(poly)
    for lo, _cut, hi in pdk.metal_stack():
        for l in (lo, hi):
            if l not in out:
                out.append(l)
    return out


def cut_layers(pdk) -> list[str]:
    out = []
    c = _dev(pdk).get("contact")
    if isinstance(c, str):
        out.append(c)
    out += [cut for _lo, cut, _hi in pdk.metal_stack() if cut not in out]
    return out


# ----------------------------------------------------------------- extraction
class Extraction:
    """The parasitics of an extracted layout (lvs_devices.extract_devices).

    terminal(device, "G"|"S"|"D", net) gives the simulator node a transistor terminal
    connects to; `elements` are ("R" | "C", name, [a, b], "", {"value": ...})."""

    def __init__(self, layout, holder, circ, net_name, kinds: frozenset[str], ground: str):
        self.layout, self.pdk = layout, layout.pdk
        self.kinds, self.ground = kinds, ground
        self.l2n, self.H = holder["l2n"], holder["layers"]
        self.circ, self.net_name = circ, net_name
        self.v = values(self.pdk)
        self.dbu = self.pdk.dbu
        self.elements: list[tuple] = []
        self.ground_ff: dict[str, float] = defaultdict(float)
        self.coupling_ff: dict[tuple[str, str], float] = defaultdict(float)
        self.n_resistors = 0
        self.term_node: dict[tuple[int, str], str] = {}        # (device id, terminal) -> node
        self.nodes: dict[int, list[tuple[str, str, kdb.DPoint]]] = {}   # net -> [(node, layer, where in um)]
        dev = _dev(self.pdk)
        self.poly = dev.get("poly") if isinstance(dev.get("poly"), str) else None
        self.contact = dev.get("contact") if isinstance(dev.get("contact"), str) else None
        self.m0 = self.pdk.metal_stack()[0][0] if self.pdk.metal_stack() else None
        self.cond = [l for l in conductors(self.pdk) if self._key(l) in self.H]
        self.nets = list(circ.each_net())
        self.by_id = {n.cluster_id: n for n in self.nets}
        self._shapes: dict[tuple[int, str], kdb.Region] = {}
        self.labels = self._labels()
        if {"wire_r", "via_r"} & kinds:
            for n in self.nets:
                self._r_network(n)
        if {"ground_c", "coupling_c"} & kinds:
            self._caps()

    # the extraction names poly and the contact by their role, metals by their names
    def _key(self, layer: str) -> str:
        if layer == self.poly:
            return "poly"
        if layer == self.contact:
            return "contact"
        return layer

    def shapes(self, net, layer: str) -> kdb.Region:
        k = (net.cluster_id, layer)
        if k not in self._shapes:
            key = self._key(layer)
            self._shapes[k] = (self.l2n.shapes_of_net(net, self.H[key], True).merged()
                               if key in self.H else kdb.Region())
        return self._shapes[k]

    def node(self, net, at: kdb.Point | None = None, layer: str | None = None) -> str:
        """The simulator node of `net` nearest to `at` (dbu; on `layer` if it has nodes there)."""
        name = self.net_name(net)
        nodes = self.nodes.get(net.cluster_id) if net is not None else None
        if not nodes:
            return name
        if at is None:
            return nodes[0][0]
        p = kdb.DPoint(at.x * self.dbu, at.y * self.dbu)
        cand = [n for n in nodes if n[1] == layer] or nodes
        return min(cand, key=lambda n: n[2].sq_distance(p))[0]

    def terminal(self, device, tname: str, net) -> str:
        return self.term_node.get((device.id(), tname)) or self.node(net)

    def _labels(self) -> dict[int, tuple[str, kdb.Point]]:
        out = {}
        for o in self.layout.objects.values():
            if o["type"] != "label":
                continue
            key = self._key(o["layer"])
            if key not in self.H:
                continue
            pt = kdb.Point(self.layout._d(o["x"]), self.layout._d(o["y"]))
            found = self.l2n.probe_net(self.H[key], pt)
            if found is not None and found.cluster_id not in out:
                out[found.cluster_id] = (o["layer"], pt)
        return out

    # ---------------------------------------------------------- resistance
    def _r_network(self, net):
        import klayout.pex as pex
        v, kinds = self.v, self.kinds
        layers = {l: k for k, l in enumerate(self.cond, start=1)}
        geo = {layers[l]: self.shapes(net, l) for l in self.cond}
        geo = {i: r for i, r in geo.items() if not r.is_empty()}
        if not geo:
            return
        tech = pex.RExtractorTech()
        tech.skip_simplify = True       # keep the nodes where wires meet vias: capacitance is shared out over them
        for l, i in layers.items():
            c = pex.RExtractorTechConductor()
            c.layer, c.resistance = i, (v.sheet.get(l, 0.0) if "wire_r" in kinds else 0.0)
            tech.add_conductor(c)
        stack = [(self.poly, self.contact, self.m0)] if self.poly and self.contact and self.m0 else []
        stack += list(self.pdk.metal_stack())
        for k, (lo, cut, hi) in enumerate(stack):
            if lo not in layers or hi not in layers or self._key(cut) not in self.H:
                continue
            reg = self.shapes(net, cut) & self.shapes(net, lo) & self.shapes(net, hi)
            if reg.is_empty():
                continue
            i = 100 + k
            geo[i] = reg
            per_cut = v.cut_on.get((cut, lo), v.cut.get(cut, 0.0)) if "via_r" in kinds else 0.0
            w = pex.RExtractorTechVia()
            w.cut_layer, w.bottom_conductor, w.top_conductor = i, layers[lo], layers[hi]
            w.resistance = per_cut * _typical_cut_area(reg, self.dbu)        # ohm * um2
            tech.add_via(w)
        # ports: each gate (on poly); the contacts on each source/drain diffusion (on the
        # first metal; transistors that share a diffusion share its contacts); the label
        gate_ports, gate_owner = [], []
        sd: dict[tuple, dict] = {}
        for t in net.each_terminal():
            d, tname = t.device(), t.terminal_def().name
            if tname not in ("G", "S", "D"):
                continue
            shape = kdb.Region()
            for _li, r in self.l2n.shapes_of_terminal(t, kdb.ICplxTrans()).items():
                shape += r
            shape.merge()
            if tname == "G":
                if self.poly in layers:
                    for p in shape.each():
                        gate_ports.append(p)
                        gate_owner.append((d.id(), "G"))
                continue
            for p in shape.each():
                g = sd.setdefault((p.bbox().left, p.bbox().bottom, p.bbox().right, p.bbox().top),
                                  {"shape": p, "devs": []})
                g["devs"].append((d.id(), tname))
        m0_ports, m0_owner = [], []
        if self.m0 in layers and self.contact is not None:
            conts = self.shapes(net, self.contact) & self.shapes(net, self.m0)
            per_cut = v.cut.get(self.contact, 0.0) if "via_r" in kinds else 0.0
            for k, g in enumerate(sd.values()):
                for p in (conts & kdb.Region(g["shape"])).each():
                    m0_ports.append(p)
                    m0_owner.append((k, g["devs"], per_cut))
        polys = {}
        if gate_ports:
            polys[layers[self.poly]] = gate_ports
        if m0_ports:
            polys.setdefault(layers[self.m0], []).extend(m0_ports)
        verts = {}
        label = self.labels.get(net.cluster_id)
        if label is not None and label[0] in layers and layers[label[0]] in geo:
            verts[layers[label[0]]] = [label[1]]
        if not polys and not verts:
            return
        try:
            rn = pex.RNetExtractor(self.dbu).extract(tech, geo, verts, polys)
        except Exception as e:                                 # pragma: no cover - reported, not fatal
            raise ParasiticsError(f"resistance extraction of net {self.net_name(net)} failed: {e}") from None
        poly_layer = layers.get(self.poly)
        # on one layer the ports are numbered in the order given: gates first if poly is the first metal
        owners = {}
        if poly_layer is not None:
            for k, o in enumerate(gate_owner):
                owners[(poly_layer, k)] = ("G", o)
        if m0_ports:
            off = len(gate_ports) if poly_layer == layers[self.m0] else 0
            for k, o in enumerate(m0_owner):
                owners[(layers[self.m0], off + k)] = ("SD", o)
        self._emit(net, rn, layers, owners)

    def _emit(self, net, rn, layers, owners):
        import klayout.pex as pex
        base = self.net_name(net)
        inv = {i: l for l, i in layers.items()}
        parent: dict = {}

        def find(a):
            parent.setdefault(a, a)
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        nodes = list(rn.each_node())
        elems = list(rn.each_element())
        for e in elems:
            if e.resistance() < MIN_R:
                ra, rb = find(e.a().object_id()), find(e.b().object_id())
                if ra != rb:
                    parent[ra] = rb
        label_root = next((find(nd.object_id()) for nd in nodes if nd.type() == pex.RNodeType.VertexPort), None)
        names: dict = {}
        k = 0
        for nd in nodes:
            r = find(nd.object_id())
            if r in names:
                continue
            if r == label_root or (label_root is None and not names):
                names[r] = base
            else:
                k += 1
                names[r] = f"{base}.r{k}"
        if label_root is not None and names.get(label_root) != base:      # pragma: no cover
            names[label_root] = base
        here = []
        sd_node: dict[int, str] = {}
        for nd in nodes:
            nm = names[find(nd.object_id())]
            loc = nd.location()
            here.append((nm, inv.get(nd.layer(), ""), loc.center()))
            if nd.type() != pex.RNodeType.PolygonPort:
                continue
            owner = owners.get((nd.layer(), nd.port_index()))
            if owner is None:
                continue
            if owner[0] == "G":
                self.term_node.setdefault(owner[1], nm)
                continue
            group, devs, per_cut = owner[1]
            dn = sd_node.setdefault(group, f"{base}.sd{group + 1}")      # the diffusion under the contacts
            for dt in devs:
                self.term_node[dt] = dn
            self._r(dn, nm, max(per_cut, MIN_R))
        for e in elems:
            a, b = names[find(e.a().object_id())], names[find(e.b().object_id())]
            if a != b and e.resistance() >= MIN_R:
                self._r(a, b, e.resistance())
        self.nodes[net.cluster_id] = sorted(set((a, b, (c.x, c.y)) for a, b, c in here), key=lambda x: (x[0] != base, x[0]))
        self.nodes[net.cluster_id] = [(a, b, kdb.DPoint(*c)) for a, b, c in self.nodes[net.cluster_id]]

    def _r(self, a, b, ohm):
        self.n_resistors += 1
        self.elements.append(("R", f"rp{self.n_resistors}", [a, b], "", {"value": f"{ohm:.6g}"}))

    def _c(self, a, b, ff):
        if ff < MIN_C or a == b:
            return
        self.elements.append(("C", f"cp{len(self.elements)}", [a, b], "", {"value": f"{ff:.6g}f"}))

    # ---------------------------------------------------------- capacitance
    def _caps(self):
        v, kinds, dbu = self.v, self.kinds, self.dbu
        dev = _dev(self.pdk)
        dkey = [k for k in ("nsd", "psd", "ntap", "ptap") if k in self.H]
        active = dev.get("active") if isinstance(dev.get("active"), str) else None
        planes: list[tuple[str, dict[int, kdb.Region]]] = []
        if dkey and active:
            d = {}
            for n in self.nets:
                r = kdb.Region()
                for k in dkey:
                    r += self.l2n.shapes_of_net(n, self.H[k], True)
                if not r.is_empty():
                    d[n.cluster_id] = r.merged()
            planes.append((active, d))
        regs = self.layout.regions()
        gates = (regs.get(active, kdb.Region()) & regs.get(self.poly, kdb.Region())) if active and self.poly \
            else kdb.Region()
        for l in self.cond:
            d = {}
            for n in self.nets:
                r = self.shapes(n, l)
                if l == self.poly and not gates.is_empty():
                    r = r - gates                       # the gate's capacitance is in the transistor model
                if not r.is_empty():
                    d[n.cluster_id] = r
            planes.append((l, d))
        union = {l: _union(d) for l, d in planes}
        coupled = "coupling_c" in kinds
        for k, (L, nets) in enumerate(planes):
            if L == active:
                continue                                # diffusion: the junction model
            below = [planes[j] for j in range(k - 1, -1, -1)]
            for nid, R in nets.items():
                net = self.by_id[nid]
                remaining = R
                edges = R.edges()
                for M, mnets in below:
                    ov = v.over.get((L, M))
                    if ov is None:
                        continue                        # no value: this layer is not taken as a shield
                    shade = remaining & union[M]
                    if not shade.is_empty():
                        for mid, MR in mnets.items():
                            if mid == nid or not MR.bbox().touches(shade.bbox()):
                                continue
                            part = shade & MR
                            if not part.is_empty():
                                self._pair(net, self.by_id[mid], part.area() * dbu * dbu * ov[0],
                                           part.bbox().center(), L, M, coupled)
                        remaining = remaining - union[M]
                    e_in = edges & union[M]
                    if not e_in.is_empty():
                        if ov[1]:
                            for mid, MR in mnets.items():
                                if mid == nid or not MR.bbox().touches(e_in.bbox()):
                                    continue
                                part = e_in & MR
                                if not part.is_empty():
                                    self._pair(net, self.by_id[mid], part.length() * dbu * ov[1],
                                               part.bbox().center(), L, M, coupled)
                        edges = edges - union[M]
                if "ground_c" in kinds:
                    area_c, edge_c = v.area.get(L, 0.0), v.edge.get(L, 0.0)
                    for p in remaining.each():
                        c = p.area() * dbu * dbu * area_c + (edges & kdb.Region(p).sized(1)).length() * dbu * edge_c
                        self._ground_spread(net, c, _whole(p, R), L)
            if L in v.side:
                every = regs.get(L, kdb.Region())          # any shape shields, a floating one too
                if L == self.poly and not gates.is_empty():
                    every = every - gates
                self._side(L, nets, union[L], every.merged(), coupled)

    def _ground_spread(self, net, ff, poly: kdb.Polygon, layer: str):
        """A wire's capacitance to ground, shared equally by the network nodes on it:
        a straight wire between two nodes gets half at each end (the pi model, whose Elmore
        delay is the distributed wire's). Without nodes on it, the nearest node takes it all."""
        nodes = self.nodes.get(net.cluster_id) or []
        box = poly.bbox()
        dbu = self.dbu
        on = sorted({n[0] for n in nodes if n[1] == layer and
                     box.contains(kdb.Point(round(n[2].x / dbu), round(n[2].y / dbu)))})
        if len(on) < 2:
            self._ground(net, ff, box.center(), layer)
            return
        for name in on:
            self._ground(net, ff / len(on), None, layer, node=name)

    def _ground(self, net, ff, at, layer, node: str | None = None):
        if ff <= 0:
            return
        name = self.net_name(net)
        self.ground_ff[name] += ff
        if name != self.ground:
            self._c(node or self.node(net, at, layer), self.ground, ff)

    def _pair(self, a, b, ff, at, la, lb, coupled):
        """A capacitance between two nets; decoupled (coupling_c off), each side to ground."""
        if ff <= 0:
            return
        if not coupled:
            if "ground_c" in self.kinds:
                self._ground(a, ff, at, la)
                self._ground(b, ff, at, lb)
            return
        na, nb = self.net_name(a), self.net_name(b)
        self.coupling_ff[tuple(sorted((na, nb)))] += ff
        self._c(self.node(a, at, la), self.node(b, at, lb), ff)

    def _side(self, L, nets, union, every, coupled):
        k_ff, off = self.v.side[L]
        halo = int(round(self.v.halo_um / self.dbu))
        key = self._key(L)
        for ep in union.isolated_check(halo, False, kdb.Metrics.Projection).each():
            a, b = self._net_at(key, ep.first), self._net_at(key, ep.second)
            if a is None or b is None or a.cluster_id == b.cluster_id:
                continue
            length = _unshielded(ep, every) * self.dbu   # where another shape lies between, it shields
            if length <= 0:
                continue
            c = k_ff * length / (ep.distance() * self.dbu + off)
            self._pair(a, b, c, ep.bbox().center(), L, L, coupled)       # each pair is reported once

    def _net_at(self, key, edge):
        """The net of the polygon an edge belongs to."""
        mid = kdb.Point((edge.p1.x + edge.p2.x) // 2, (edge.p1.y + edge.p2.y) // 2)
        dx, dy = edge.dx(), edge.dy()
        n = math.hypot(dx, dy) or 1.0
        for s in (1, -1):
            p = kdb.Point(mid.x + int(round(s * dy / n)), mid.y - int(round(s * dx / n)))
            found = self.l2n.probe_net(self.H[key], p)
            if found is not None:
                return found
        return None

    def summary(self) -> dict:
        return {"kinds": sorted(self.kinds), "resistors": self.n_resistors,
                "ground_ff": {k: round(c, 5) for k, c in sorted(self.ground_ff.items())},
                "coupling_ff": {f"{a} | {b}": round(c, 5) for (a, b), c in sorted(self.coupling_ff.items())}}


def _whole(piece: kdb.Polygon, wires: kdb.Region) -> kdb.Polygon:
    """The wire a piece of it belongs to (pieces are what is left after shielding)."""
    box = piece.bbox()
    return next((w for w in wires.each() if w.bbox().contains(box.center())), piece)


def _unshielded(ep, every: kdb.Region) -> float:
    """The length (dbu) along which two facing edges see each other: their common
    projection, less the stretches where some other shape lies in the gap."""
    e = ep.first
    dx, dy = e.dx(), e.dy()
    n = math.hypot(dx, dy)
    if n == 0:
        return 0.0
    ux, uy = dx / n, dy / n
    along = lambda p: p.x * ux + p.y * uy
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


def _union(d: dict[int, kdb.Region]) -> kdb.Region:
    out = kdb.Region()
    for r in d.values():
        out += r
    return out.merged()


def _typical_cut_area(reg: kdb.Region, dbu: float) -> float:
    """The area of one cut (um2): vias are drawn as separate squares; the extractor takes
    resistance * area per via, so a merged block keeps its count's worth."""
    areas = [p.area() for p in reg.each()]
    return (min(areas) if areas else 0.0) * dbu * dbu
