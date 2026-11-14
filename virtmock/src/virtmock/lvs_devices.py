"""Transistor-level LVS: MOS devices are extracted from the drawn geometry
(poly over active) of the whole flattened layout - library cells and
hand-drawn shapes alike - and the resulting netlist is compared with the
schematic flattened to transistors (library cells expanded through the
PDK's CDL netlists, plus primitive devices of the schematic).

Layer roles and model names come from pdk.toml [lvs.devices].
"""
from __future__ import annotations

import tempfile
from collections import Counter

import klayout.db as kdb

from .layout import Layout
from .schematic import Schematic


class DeviceLvsError(Exception):
    pass


class _Log(kdb.GenericNetlistCompareLogger):
    def __init__(self):
        super().__init__()
        self.msgs: list[dict] = []

    def _add(self, kind, a, b, msg, namer):
        self.msgs.append({"type": kind, "layout": namer(a) if a is not None else None,
                          "schematic": namer(b) if b is not None else None, **({"detail": msg} if msg else {})})

    def net_mismatch(self, a, b, msg=""):
        self._add("net_mismatch", a, b, msg, lambda n: n.expanded_name())

    def device_mismatch(self, a, b, msg=""):
        self._add("device_mismatch", a, b, msg, lambda d: f"{d.device_class().name}:{d.expanded_name()}")

    def pin_mismatch(self, a, b, msg=""):
        self._add("pin_mismatch", a, b, msg, lambda p: p.expanded_name())

    def device_class_mismatch(self, a, b, msg=""):
        self._add("device_class_mismatch", a, b, msg, lambda c: c.name)


def extract_devices(layout: Layout, sch: Schematic | None = None):
    """Returns (holder, netlist, top circuit); keep `holder` alive while using the netlist."""
    pdk = layout.pdk
    cfg = pdk.lvs_cfg.get("devices")
    if not cfg:
        raise DeviceLvsError("pdk.toml has no [lvs.devices] section; transistor-level LVS is not configured")
    regs = layout.regions()
    E = kdb.Region()
    def g(key):                     # a role may name one layer or a list of layers
        names = cfg.get(key) or []
        out = kdb.Region()
        for n in ([names] if isinstance(names, str) else names):
            out += regs.get(n, E)
        return out.merged()
    active, poly, nimp, pimp, nwell, cont = (g(k) for k in ("active", "poly", "nplus", "pplus", "nwell", "contact"))
    _, top = layout.build()
    if top.bbox().empty():
        raise DeviceLvsError("layout is empty")
    extent = kdb.Region(top.bbox().enlarged(layout._d(1), layout._d(1)))
    gate, sd = active & poly, active - poly
    D = {"nsd": (sd & nimp) - nwell, "psd": (sd & pimp) & nwell, "ngate": gate - nwell, "pgate": gate & nwell,
         "ntap": (active & nimp) & nwell, "ptap": (active & pimp) - nwell,
         "poly": poly, "nwell": nwell, "bulk": extent - nwell, "contact": cont}
    stack = pdk.metal_stack()
    for lo, cut, hi in stack:
        for l in (lo, cut, hi):
            D[l] = regs.get(l, E)
    flat = kdb.Layout()
    flat.dbu = pdk.dbu
    ft = flat.create_cell("TOP")
    idx = {}
    for k, (n, r) in enumerate(D.items()):
        idx[n] = flat.layer(k + 1, 0)
        ft.shapes(idx[n]).insert(r)
    text_layers: dict[str, int] = {}
    sp = Schematic._sp
    for o in layout.objects.values():
        if o["type"] == "label" and o["layer"] in D:
            text_layers.setdefault(o["layer"], flat.layer(500 + len(text_layers), 0))
            ft.shapes(text_layers[o["layer"]]).insert(
                kdb.Text(sp(o["text"]).upper(), layout._d(o["x"]), layout._d(o["y"])))
    l2n = kdb.LayoutToNetlist(kdb.RecursiveShapeIterator(flat, ft, []))
    H = {n: l2n.make_polygon_layer(idx[n], n) for n in D}
    nmos, pmos = cfg.get("nmos", "NMOS"), cfg.get("pmos", "PMOS")
    l2n.extract_devices(kdb.DeviceExtractorMOS4Transistor(nmos),
                        {"SD": H["nsd"], "G": H["ngate"], "P": H["poly"], "W": H["bulk"]})
    l2n.extract_devices(kdb.DeviceExtractorMOS4Transistor(pmos),
                        {"SD": H["psd"], "G": H["pgate"], "P": H["poly"], "W": H["nwell"]})
    for n in H:
        l2n.connect(H[n])
    m0 = stack[0][0] if stack else cfg.get("metal1", "metal1")
    if m0 not in H:
        H[m0] = l2n.make_polygon_layer(flat.layer(400, 0), m0)
    for a, b in (("nsd", "contact"), ("psd", "contact"), ("poly", "contact"), ("ntap", "contact"),
                 ("ptap", "contact"), ("ntap", "nwell"), ("ptap", "bulk")):
        l2n.connect(H[a], H[b])
    l2n.connect(H["contact"], H[m0])
    for lo, cut, hi in stack:
        l2n.connect(H[lo], H[cut])
        l2n.connect(H[cut], H[hi])
    for n, li in text_layers.items():
        l2n.connect(H[n], l2n.make_text_layer(li, "lbl_" + n))
    l2n.extract_netlist()
    nl = l2n.netlist()
    circ = nl.circuit_by_name("TOP")
    if cfg.get("bulk", "assume_supply") == "assume_supply":
        # tap-less libraries: treat wells / substrate as tied to the supply rails
        vdd = circ.net_by_name(sp(pdk.stdcell.get("power_net", "VDD")).upper())
        vss = circ.net_by_name(sp(pdk.stdcell.get("ground_net", "VSS")).upper())
        for d in circ.each_device():
            net = vss if d.device_class().name == nmos else vdd
            if net is not None:
                d.connect_terminal("B", net)
    nl.make_top_level_pins()
    nl.purge()
    return (l2n, flat), nl, nl.circuit_by_name("TOP")


def run_device_lvs(layout: Layout, sch: Schematic, limit: int = 100) -> dict:
    pdk = layout.pdk
    cfg = pdk.lvs_cfg.get("devices") or {}
    _holder, nl, circ = extract_devices(layout, sch)
    if circ is None:
        return {"match": False, "level": "transistor", "errors": [{"type": "no_devices_extracted"}],
                "layout_devices": {}, "schematic_devices": {}}
    ref = kdb.Netlist()
    with tempfile.NamedTemporaryFile("w", suffix=".sp", delete=False) as f:
        f.write(sch.to_spice(transistor_level=True, elements={"M"}))
        fn = f.name
    ref.read(fn, kdb.NetlistSpiceReader())
    ref.purge()
    rc = next(iter(ref.each_circuit()), None)
    if rc is None:
        return {"match": False, "level": "transistor", "errors": [{"type": "schematic_has_no_devices"}],
                "layout_devices": {}, "schematic_devices": {}}
    log = _Log()
    cmp = kdb.NetlistComparer(log)
    cmp.same_circuits(circ, rc)
    for key in ("nmos", "pmos"):
        mine = nl.device_class_by_name(cfg.get(key, key.upper()))
        for other in cfg.get(key + "_aliases", []):
            oc = ref.device_class_by_name(other.upper()) or ref.device_class_by_name(other)
            if mine is not None and oc is not None:
                cmp.same_device_classes(mine, oc)
    ok = cmp.compare(nl, ref)

    def stats(c):
        return dict(sorted(Counter(d.device_class().name for d in c.each_device()).items()))

    missing_labels = [p for p in list(sch.ports) + sorted(sch.supply_nets())
                      if circ.net_by_name(Schematic._sp(p).upper()) is None]
    other: Counter = Counter()
    for inst in sch.instances.values():
        sub = pdk.cdl.get(inst["master"])
        other.update(d.kind for d in (sub.devices if sub else []) if d.kind not in ("M", "X"))
    return {"match": bool(ok), "level": "transistor",
            "schematic_elements_not_compared": dict(other),      # diodes, resistors, ...: only MOS is extracted
            "layout_devices": stats(circ), "schematic_devices": stats(rc),
            "layout_pins": circ.pin_count(), "schematic_pins": rc.pin_count(),
            "unlabelled_ports": missing_labels,
            "n_errors": len(log.msgs), "errors": log.msgs[:limit],
            "bulk_handling": cfg.get("bulk", "assume_supply"),
            "scope": "MOS devices extracted from geometry and compared with the transistor-level schematic"}
