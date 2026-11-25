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
    pdk = layout.pdk
    ex = Extracted(layout)
    errors: list[dict] = []
    linst = {o["name"]: o for o in layout.instances()}

    missing = sorted(set(sch.instances) - set(linst))
    extra = sorted(n for n in set(linst) - set(sch.instances) if not linst[n].get("pcell")
                   and pdk.signal_pins(linst[n]["master"]))
    pcell_insts = {n for n, o in linst.items() if o.get("pcell")}     # devices: compared at transistor level only
    physical_only = sorted(n for n in set(linst) - set(sch.instances) - pcell_insts
                           if not pdk.signal_pins(linst[n]["master"]))
    mismatch = sorted(n for n in set(linst) & set(sch.instances) if linst[n]["master"] != sch.instances[n]["master"])
    if missing:
        errors.append({"type": "missing_instances", "instances": missing})
    if extra:
        errors.append({"type": "extra_instances", "instances": extra})
    for n in mismatch:
        errors.append({"type": "master_mismatch", "instance": n, "layout": linst[n]["master"],
                       "schematic": sch.instances[n]["master"]})

    parent: dict[int, int] = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        parent[find(a)] = find(b)

    # terminals: (kind, name) -> cluster ids
    term: dict[tuple[str, str, str], set[int]] = {}
    net_terms: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for iname, sinst in sch.instances.items():
        o = linst.get(iname)
        if o is None or iname in mismatch:
            continue
        for pin, net in sinst["conns"].items():
            ids = set()
            for lay, reg in layout.pin_region(o, pin).items():
                ids |= ex.probe_region(lay, reg)
            key = ("pin", iname, pin)
            term[key] = ids
            net_terms[net].append(key)
            ids = list(ids)
            for a in ids[1:]:
                union(ids[0], a)        # one pin = one node inside the cell
    # physical-only cells (fillers, taps) still tie into the supply nets
    for iname in physical_only:
        o = linst[iname]
        for pin, use in pdk.supply_pins(o["master"]).items():
            net = pdk.stdcell.get("power_net" if use == "POWER" else "ground_net", pin)
            ids = set()
            for lay, reg in layout.pin_region(o, pin).items():
                ids |= ex.probe_region(lay, reg)
            key = ("pin", iname, pin)
            term[key] = ids
            net_terms[net].append(key)
            ids = list(ids)
            for a in ids[1:]:
                union(ids[0], a)

    # top-level port labels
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
        key = ("port", o["text"], o["id"])
        term[key] = {cid}
        net_terms[port_nets[o["text"]]].append(key)
        labelled.add(o["text"])
    for pname in port_nets:
        if pname not in labelled:
            errors.append({"type": "missing_port_label", "port": pname, "net": port_nets[pname],
                           "hint": "add a label with the port name on a shape of this net"})

    # compare
    root_nets: dict[int, set[str]] = defaultdict(set)
    opens, n_ok = [], 0
    for net, keys in sorted(net_terms.items()):
        groups: dict[int | None, list[str]] = defaultdict(list)
        for key in keys:
            ids = term[key]
            label = f"{key[1]}.{key[2]}" if key[0] == "pin" else f"port:{key[1]}"
            if not ids:
                errors.append({"type": "terminal_not_extracted", "net": net, "terminal": label})
                continue
            r = find(next(iter(ids)))
            groups[r].append(label)
            root_nets[r].add(net)
        if len(groups) > 1:
            opens.append({"type": "open", "net": net, "n_pieces": len(groups),
                          "pieces": sorted(groups.values(), key=len, reverse=True)})
        elif groups:
            n_ok += 1
    errors += opens
    seen = set()
    for r, nets in root_nets.items():
        if len(nets) > 1 and frozenset(nets) not in seen:
            seen.add(frozenset(nets))
            errors.append({"type": "short", "nets": sorted(nets)})

    # routing that lands on internal (non-pin) nodes of a cell
    top_regs = layout.regions(top_only=True)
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

    # a cell is only a black box while nothing drawn changes the devices in it
    from . import celldevices
    from . import pcells
    changed = [e for e in celldevices.changes(layout)            # poly wired to a parametric cell's gate is wiring
               if not (e["kind"] == "joined" and e.get("instance") in pcell_insts)]
    errors = changed + pcells.lvs_errors(layout, sch) + errors
    if sch.devices:
        errors.insert(0, {"type": "devices_not_compared", "devices": sorted(sch.devices)[:50], "n": len(sch.devices),
                          "detail": "cell-level LVS compares library cells only; transistors (parametric cells and "
                                    "drawn ones) are compared by transistor-level LVS: run_lvs level=transistor"})

    summary: dict[str, int] = defaultdict(int)
    for e in errors:
        summary[e["type"]] += 1
    return {"match": not errors, "n_errors": len(errors), "summary": dict(summary),
            "nets_total": len(net_terms), "nets_ok": n_ok - sum(1 for e in errors if e["type"] == "short"),
            "physical_only_instances": len(physical_only), "errors": errors[:300],
            "cell_devices": _cell_devices(pdk),
            "scope": "cell-level connectivity over layers " + ", ".join(ex.layers)}


def connectivity_pairs(layout: Layout) -> set[tuple[str, str]]:
    return set(connectivity_layers(layout)[1])
