"""Cell-level LVS: compares the connectivity extracted from the layout's
interconnect layers against the schematic netlist.

Library cells are treated as verified black boxes whose terminals are the
LEF pin shapes (the standard approach for place-and-route LVS).  Devices
are not extracted from poly/diffusion, so hand-drawn transistors are not
recognised - see docs/LIMITATIONS.md.
"""
from __future__ import annotations

from collections import defaultdict

import klayout.db as kdb

from .layout import Layout
from .schematic import Schematic
from .unionfind import UnionFind


def connectivity_layers(layout: Layout) -> tuple[list[str], list[tuple[str, str]]]:
    pdk = layout.pdk
    cfg = pdk.lvs_cfg.get("layers") or []
    stack = pdk.metal_stack()
    if cfg:
        stack = [s for s in stack if s[0] in cfg and s[2] in cfg and s[1] in cfg]
    layers, pairs = [], []
    for lo, cut, hi in stack:
        for l in (lo, cut, hi):
            if l not in layers:
                layers.append(l)
        pairs += [(lo, cut), (cut, hi)]
    return layers, pairs


class Extracted:
    """Net extraction of the flattened layout over the interconnect layers."""

    def __init__(self, layout: Layout):
        self.layout = layout
        self.layers, pairs = connectivity_layers(layout)
        regs = layout.regions()
        self.flat = kdb.Layout()
        self.flat.dbu = layout.pdk.dbu
        top = self.flat.create_cell("FLAT")
        idx = {}
        for k, name in enumerate(self.layers):
            idx[name] = self.flat.layer(k + 1, 0)
            if name in regs:
                top.shapes(idx[name]).insert(regs[name])
        self.l2n = kdb.LayoutToNetlist(kdb.RecursiveShapeIterator(self.flat, top, []))
        self.h = {}
        for name in self.layers:
            self.h[name] = self.l2n.make_polygon_layer(idx[name], name)
            self.l2n.connect(self.h[name])
        for a, b in pairs:
            self.l2n.connect(self.h[a], self.h[b])
        self.l2n.extract_netlist()

    def probe(self, layer: str, x_dbu: int, y_dbu: int):
        if layer not in self.h:
            return None
        net = self.l2n.probe_net(self.h[layer], kdb.Point(x_dbu, y_dbu))
        return None if net is None else net.cluster_id

    def probe_region(self, layer: str, region: kdb.Region) -> set[int]:
        ids = set()
        for trap in region.decompose_trapezoids_to_region().each():
            c = trap.bbox().center()
            i = self.probe(layer, c.x, c.y)
            if i is not None:
                ids.add(i)
        return ids


def _anon_islands(layout: Layout, master: str) -> dict[str, kdb.Region]:
    """Cell-internal interconnect that belongs to no pin (internal nodes)."""
    pdk = layout.pdk
    cache = pdk.__dict__.setdefault("_lvs_anon_cache", {})
    if master in cache:
        return cache[master]
    tmp = Layout(pdk, "_m")
    inst = {"id": "I1", "type": "inst", "name": "m", "master": master, "x": 0.0, "y": 0.0, "orient": "R0"}
    tmp.objects["I1"] = inst
    regs = tmp.regions()
    out = {}
    macro = pdk.lef.macros.get(master)
    layers, _ = connectivity_layers(layout)
    for lay in layers:
        if lay not in regs:
            continue
        pins = kdb.Region()
        if macro:
            for p in macro.pins:
                pins.insert(tmp.pin_region(inst, p).get(lay, kdb.Region()))
        anon = regs[lay].not_interacting(pins)
        if not anon.is_empty():
            out[lay] = anon
    cache[master] = out
    return out


def _cell_devices(pdk) -> str:
    from .celldevices import not_checked
    why = not_checked(pdk)
    return f"NOT checked: {why}" if why else "checked: devices inside placed cells are as the kit made them, or listed"


def run_lvs(layout: Layout, sch: Schematic) -> dict:
    """Cell-level LVS: the placed cells against the schematic's, then every schematic net
    against the layout's connectivity (opens, shorts), then wiring that lands on a cell's
    internal metal and drawn shapes that change a cell's devices."""
    pdk = layout.pdk
    ex = Extracted(layout)
    placed = {o["name"]: o for o in layout.instances()}
    cells = _instances(pdk, sch, placed)
    terms = _Terminals()
    _cell_pins(layout, sch, ex, placed, cells, terms)
    errors = cells["errors"] + _port_labels(layout, sch, ex, terms)
    not_extracted, opens, shorts, n_ok = _compare_nets(terms)
    errors += not_extracted + opens + shorts + _internal_node_shorts(layout, ex)

    # a cell is only a black box while nothing drawn changes the devices in it
    from . import celldevices
    from . import pcells
    changed = [e for e in celldevices.changes(layout)            # poly wired to a parametric cell's gate is wiring
               if not (e["kind"] == "joined" and e.get("instance") in cells["pcells"])]
    errors = changed + pcells.lvs_errors(layout, sch) + errors
    if sch.devices:
        errors.insert(0, {"type": "devices_not_compared", "devices": sorted(sch.devices)[:50], "n": len(sch.devices),
                          "detail": "cell-level LVS compares library cells only; transistors (parametric cells and "
                                    "drawn ones) are compared by transistor-level LVS: run_lvs level=transistor"})

    summary: dict[str, int] = defaultdict(int)
    for e in errors:
        summary[e["type"]] += 1
    return {"match": not errors, "n_errors": len(errors), "summary": dict(summary),
            "nets_total": len(terms.of_net), "nets_ok": n_ok - len(shorts),
            "physical_only_instances": len(cells["physical_only"]), "errors": errors[:300],
            "cell_devices": _cell_devices(pdk),
            "scope": "cell-level connectivity over layers " + ", ".join(ex.layers)}


def _instances(pdk, sch: Schematic, placed: dict) -> dict:
    """The placed cells against the schematic's: missing, extra, other master; and which
    placed cells have no signal pins (fillers, taps) or are parametric cells (devices,
    compared at transistor level only)."""
    pcell_insts = {n for n, o in placed.items() if o.get("pcell")}
    missing = sorted(set(sch.instances) - set(placed))
    extra = sorted(n for n in set(placed) - set(sch.instances) - pcell_insts if pdk.signal_pins(placed[n]["master"]))
    physical_only = sorted(n for n in set(placed) - set(sch.instances) - pcell_insts
                           if not pdk.signal_pins(placed[n]["master"]))
    mismatch = sorted(n for n in set(placed) & set(sch.instances) if placed[n]["master"] != sch.instances[n]["master"])
    errors = []
    if missing:
        errors.append({"type": "missing_instances", "instances": missing})
    if extra:
        errors.append({"type": "extra_instances", "instances": extra})
    for n in mismatch:
        errors.append({"type": "master_mismatch", "instance": n, "layout": placed[n]["master"],
                       "schematic": sch.instances[n]["master"]})
    return {"errors": errors, "physical_only": physical_only, "mismatch": mismatch, "pcells": pcell_insts}


class _Terminals:
    """Where each terminal of the schematic is in the extracted layout.
    where: (kind, name, pin) -> extracted cluster ids; of_net: net -> its terminals;
    nodes: the clusters that are one node inside a cell (all shapes of one pin)."""

    def __init__(self):
        self.where: dict[tuple[str, str, str], set[int]] = {}
        self.of_net: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
        self.nodes = UnionFind()

    def add(self, key: tuple[str, str, str], net: str, ids: set[int]):
        self.where[key] = ids
        self.of_net[net].append(key)
        ids = list(ids)
        for a in ids[1:]:
            self.nodes.union(ids[0], a)


def _cell_pins(layout: Layout, sch: Schematic, ex: "Extracted", placed: dict, cells: dict, terms: _Terminals):
    """The pins of the schematic's cells, and the supply pins of cells without signal pins
    (fillers, taps still tie into the supply nets)."""
    pdk = layout.pdk

    def found(o, pin) -> set[int]:
        ids = set()
        for lay, reg in layout.pin_region(o, pin).items():
            ids |= ex.probe_region(lay, reg)
        return ids

    for iname, sinst in sch.instances.items():
        o = placed.get(iname)
        if o is None or iname in cells["mismatch"]:
            continue
        for pin, net in sinst["conns"].items():
            terms.add(("pin", iname, pin), net, found(o, pin))
    for iname in cells["physical_only"]:
        o = placed[iname]
        for pin, use in pdk.supply_pins(o["master"]).items():
            net = pdk.stdcell.get("power_net" if use == "POWER" else "ground_net", pin)
            terms.add(("pin", iname, pin), net, found(o, pin))


def _port_labels(layout: Layout, sch: Schematic, ex: "Extracted", terms: _Terminals) -> list[dict]:
    """The top level's port labels as terminals; labels that name no port or sit on nothing,
    and ports without a label, are errors."""
    errors = []
    port_nets = {name: p["net"] for name, p in sch.ports.items()}
    for s in sch.supply_nets():
        port_nets.setdefault(s, s)
    labelled = set()
    for o in layout.objects.values():
        if o["type"] != "label":
            continue
        cid = ex.probe(o["layer"], layout._d(o["x"]), layout._d(o["y"]))
        if o["text"] not in port_nets:
            errors.append({"type": "unknown_label", "label": o["text"], "id": o["id"],
                           "hint": "label text must be a schematic port name"})
            continue
        if cid is None:
            errors.append({"type": "label_not_on_shape", "label": o["text"], "id": o["id"], "layer": o["layer"],
                           "at": [o["x"], o["y"]]})
            continue
        terms.add(("port", o["text"], o["id"]), port_nets[o["text"]], {cid})
        labelled.add(o["text"])
    for pname in port_nets:
        if pname not in labelled:
            errors.append({"type": "missing_port_label", "port": pname, "net": port_nets[pname],
                           "hint": "add a label with the port name on a shape of this net"})
    return errors


def _compare_nets(terms: _Terminals) -> tuple[list[dict], list[dict], list[dict], int]:
    """Each schematic net must be one piece in the layout (else: open), and each piece of
    the layout one net (else: short). Returns (terminals not found, opens, shorts, nets ok)."""
    not_extracted, opens, n_ok = [], [], 0
    nets_of_piece: dict[int, set[str]] = defaultdict(set)
    for net, keys in sorted(terms.of_net.items()):
        pieces: dict[int, list[str]] = defaultdict(list)
        for key in keys:
            ids = terms.where[key]
            label = f"{key[1]}.{key[2]}" if key[0] == "pin" else f"port:{key[1]}"
            if not ids:
                not_extracted.append({"type": "terminal_not_extracted", "net": net, "terminal": label})
                continue
            piece = terms.nodes.find(next(iter(ids)))
            pieces[piece].append(label)
            nets_of_piece[piece].add(net)
        if len(pieces) > 1:
            opens.append({"type": "open", "net": net, "n_pieces": len(pieces),
                          "pieces": sorted(pieces.values(), key=len, reverse=True)})
        elif pieces:
            n_ok += 1
    shorts, seen = [], set()
    for nets in nets_of_piece.values():
        if len(nets) > 1 and frozenset(nets) not in seen:
            seen.add(frozenset(nets))
            shorts.append({"type": "short", "nets": sorted(nets)})
    return not_extracted, opens, shorts, n_ok


def _internal_node_shorts(layout: Layout, ex: "Extracted") -> list[dict]:
    """Drawn wiring that lands on a cell's internal (non-pin) metal."""
    pairs = connectivity_pairs(layout)
    anon_all: dict[str, kdb.Region] = defaultdict(kdb.Region)
    boxes = []
    for o in layout.instances():
        if o.get("pcell"):          # not a black box: its terminals are wired directly, LVS of transistors follows them
            continue
        tr = layout.trans(o)
        islands = _anon_islands(layout, o["master"])
        if islands:
            boxes.append((o["name"], kdb.Box(*[layout._d(v) for v in layout.object_bbox(o)])))
        for lay, anon in islands.items():
            anon_all[lay].insert(anon.transformed(tr))
    errors = []
    if not anon_all:
        return errors                                   # no cell has internal nodes: nothing to land on
    top_regs = layout.regions(top_only=True)            # the drawn shapes (merged): only when needed
    for lay, anon in anon_all.items():
        for other in ex.layers:
            top_r = top_regs.get(other)
            if top_r is None:
                continue
            if other == lay:
                hit = top_r.interacting(anon)           # same layer: touching is a connection
            elif (lay, other) in pairs or (other, lay) in pairs:
                hit = top_r & anon                      # a cut or the layer it connects to, on top of the node
            else:
                continue
            for p in hit.each():
                b = p.bbox()
                inst = next((n for n, bb in boxes if bb.touches(b)), "?")
                errors.append({"type": "short_to_cell_internal_node", "instance": inst,
                               "cell_layer": lay, "routing_layer": other,
                               "bbox": [layout._u(b.left), layout._u(b.bottom), layout._u(b.right), layout._u(b.top)]})
    return errors


def connectivity_pairs(layout: Layout) -> set[tuple[str, str]]:
    return set(connectivity_layers(layout)[1])
