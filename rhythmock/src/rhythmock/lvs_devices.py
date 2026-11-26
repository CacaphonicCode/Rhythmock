"""Transistor-level LVS: MOS devices are extracted from the drawn geometry
(poly over active) of the whole flattened layout - library cells and
hand-drawn shapes alike - and the resulting netlist is compared with the
schematic flattened to transistors (library cells expanded through the
PDK's CDL netlists, plus primitive devices of the schematic).

Layer roles and model names come from pdk.toml [lvs.devices].  Besides MOS
transistors, resistors, diodes and capacitors are extracted when they are
described there:

    [[lvs.devices.resistor]]
    model = "RPOLY"
    on    = "poly"                 # conductor the resistor is made of: poly, nsd, psd or a metal layer
    body  = "poly & resmark"       # region expression for the resistive part
    sheet_resistance = 300.0       # ohms per square
    compare   = "value"            # "value" (within tolerance) | "none"
    tolerance = 0.05
    aliases   = []                 # other model names used in schematics

    [[lvs.devices.diode]]
    model   = "NDIO"
    anode   = "bulk"               # P side
    cathode = "nsd !~ gate"        # N side: n+ diffusion that is not part of a transistor
    compare = "none"               # "area" | "none"

    [[lvs.devices.capacitor]]
    model = "CMIM"
    top = "capmetal"; bottom = "metal5"; area_cap = 1.0e-15      # farads per um2

Several transistor types per polarity (thick oxide, low threshold, ...): the
`nmos` / `pmos` models are the default, the others are told apart by a region:

    [[lvs.devices.mos]]
    type  = "nmos"                 # or "pmos"
    model = "nmos_hv"
    on    = "thickoxide"           # gates inside this region are of this type
    aliases = []

Region expressions combine layer names and the roles nsd, psd, sd, gate,
ngate, pgate, ntap, ptap, bulk, nwell, poly, active, contact from left to
right with  &  (and)  |  (or)  -  (not)  ~  (keep shapes that touch)
!~  (keep shapes that do not touch).  No parentheses.
"""
from __future__ import annotations

import re
from collections import Counter

import klayout.db as kdb

from .layout import Layout
from .schematic import Schematic


class DeviceLvsError(Exception):
    pass


def region_expr(expr: str, names: dict[str, kdb.Region]) -> kdb.Region:
    toks = re.findall(r"!~|[&|~]|\s-\s|[^\s&|~!]+", expr)
    toks = [t.strip() for t in toks]
    if not toks:
        raise DeviceLvsError("empty region expression")

    def val(name):
        if name not in names:
            raise DeviceLvsError(f"region expression '{expr}': unknown layer or role '{name}'")
        return names[name]

    out = val(toks[0])
    for k in range(1, len(toks) - 1, 2):
        op, rhs = toks[k], val(toks[k + 1])
        if op == "&":
            out = out & rhs
        elif op == "|":
            out = out + rhs
        elif op == "-":
            out = out - rhs
        elif op == "~":
            out = out.interacting(rhs)
        elif op == "!~":
            out = out.not_interacting(rhs)
        else:
            raise DeviceLvsError(f"region expression '{expr}': unknown operator '{op}'")
    if len(toks) % 2 == 0:
        raise DeviceLvsError(f"region expression '{expr}' is incomplete")
    return out.merged()


def _first_name(expr: str) -> str:
    return re.split(r"[\s&|~!]", expr.strip(), maxsplit=1)[0]


def device_specs(cfg: dict) -> list[tuple[str, dict]]:
    out = []
    for kind in ("resistor", "diode", "capacitor"):
        for spec in cfg.get(kind, []) or []:
            if not spec.get("model"):
                raise DeviceLvsError(f"[[lvs.devices.{kind}]] needs a model name")
            out.append((kind, spec))
    return out


def mos_types(cfg: dict) -> list[dict]:
    """The transistor types besides the default nmos / pmos."""
    out = []
    for spec in cfg.get("mos", []) or []:
        if spec.get("type") not in ("nmos", "pmos") or not spec.get("model") or not spec.get("on"):
            raise DeviceLvsError('[[lvs.devices.mos]] needs type ("nmos" or "pmos"), model and on')
        out.append(spec)
    return out


def mos_models(cfg: dict) -> dict[str, str]:
    """model -> "nmos" | "pmos", for every transistor type."""
    out = {cfg.get("nmos", "NMOS"): "nmos", cfg.get("pmos", "PMOS"): "pmos"}
    for spec in mos_types(cfg):
        out[spec["model"]] = spec["type"]
    return out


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
    """Transistors (and the resistors, diodes, capacitors described in pdk.toml) and their
    connections, extracted from the drawn geometry. Returns (holder, netlist, top circuit);
    keep `holder` alive while using the netlist."""
    pdk = layout.pdk
    cfg = pdk.lvs_cfg.get("devices")
    if not cfg:
        raise DeviceLvsError("pdk.toml has no [lvs.devices] section; transistor-level LVS is not configured")
    D, flavours, plans = _device_regions(layout, cfg)
    l2n, flat, H, text_layers = _to_extractor(layout, D)
    _recognise_devices(l2n, H, cfg, flavours, plans)
    _connect(l2n, flat, H, cfg, plans, pdk.metal_stack(), text_layers)
    l2n.extract_netlist()
    nl = l2n.netlist()
    circ = nl.circuit_by_name("TOP")
    if cfg.get("bulk", "assume_supply") == "assume_supply":
        _tie_bulk_to_supplies(pdk, cfg, circ, plans)
    nl.make_top_level_pins()
    nl.purge()
    return {"l2n": l2n, "flat": flat, "layers": H}, nl, nl.circuit_by_name("TOP")


def _device_regions(layout: Layout, cfg: dict):
    """The regions devices are made of, by role (nsd, psd, ngate, pgate, taps, poly, wells,
    contact, the metal stack), the transistor types told apart by marker layers, and the
    resistors, diodes and capacitors of pdk.toml. Returns (regions, flavours, plans)."""
    pdk = layout.pdk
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

    # ---- resistors, diodes, capacitors described in the configuration
    roles = {**{name: kdb.Region() for name in pdk.layer_names()},      # a layer without shapes is empty, not unknown
             **regs, **D, "active": active, "sd": sd, "gate": gate}
    flavours = []                                    # (D key of the gates, type, model)
    for k, spec in enumerate(mos_types(cfg)):
        base, region = ("ngate" if spec["type"] == "nmos" else "pgate"), region_expr(spec["on"], roles)
        D[f"_mos{k}"] = D[base] & region
        D[base] = D[base] - region
        flavours.append((f"_mos{k}", spec["type"], spec["model"]))
    specs = device_specs(cfg)
    plans = []                                       # (kind, spec, {terminal layer role: D key})
    for k, (kind, spec) in enumerate(specs):
        if kind == "resistor":
            on = spec.get("on", "poly")
            if on not in D:
                raise DeviceLvsError(f"resistor {spec['model']}: 'on' must be one of {sorted(D)}")
            body = region_expr(spec["body"], roles)
            D[on] = D[on] - body                     # the resistive part is not a conductor
            D[f"_res{k}"] = body
            plans.append((kind, spec, {"R": f"_res{k}", "C": on}))
        else:
            pair = ("anode", "cathode") if kind == "diode" else ("top", "bottom")
            keys = {}
            for t, role in zip(("P", "N") if kind == "diode" else ("P1", "P2"), pair):
                expr = spec[role].strip()
                if expr in D:
                    keys[t] = expr
                else:
                    D[f"_{kind[:3]}{k}_{role}"] = region_expr(expr, roles)
                    keys[t] = f"_{kind[:3]}{k}_{role}"
            plans.append((kind, spec, keys))
    return D, flavours, plans


def _to_extractor(layout: Layout, D: dict):
    """A flat layout of the regions (and the port labels) for KLayout's extractor.
    Returns (l2n, the flat layout, extractor layer per region, label layers)."""
    flat = kdb.Layout()
    flat.dbu = layout.pdk.dbu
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
    return l2n, flat, H, text_layers


def _recognise_devices(l2n, H: dict, cfg: dict, flavours: list, plans: list):
    """Transistors of each type, then the resistors, diodes and capacitors of pdk.toml."""
    nmos, pmos = cfg.get("nmos", "NMOS"), cfg.get("pmos", "PMOS")
    l2n.extract_devices(kdb.DeviceExtractorMOS4Transistor(nmos),
                        {"SD": H["nsd"], "G": H["ngate"], "P": H["poly"], "W": H["bulk"]})
    l2n.extract_devices(kdb.DeviceExtractorMOS4Transistor(pmos),
                        {"SD": H["psd"], "G": H["pgate"], "P": H["poly"], "W": H["nwell"]})
    for key, mtype, model in flavours:
        sd_, well = ("nsd", "bulk") if mtype == "nmos" else ("psd", "nwell")
        l2n.extract_devices(kdb.DeviceExtractorMOS4Transistor(model),
                            {"SD": H[sd_], "G": H[key], "P": H["poly"], "W": H[well]})
    for kind, spec, keys in plans:
        if kind == "resistor":
            ex = kdb.DeviceExtractorResistor(spec["model"], float(spec.get("sheet_resistance", 1.0)))
        elif kind == "diode":
            ex = kdb.DeviceExtractorDiode(spec["model"])
        else:
            ex = kdb.DeviceExtractorCapacitor(spec["model"], float(spec.get("area_cap", 1.0e-15)))
        l2n.extract_devices(ex, {t: H[key] for t, key in keys.items()})


def _connect(l2n, flat, H: dict, cfg: dict, plans: list, stack: list, text_layers: dict):
    """What conducts into what: diffusion and poly through contacts to the first metal,
    then up the via stack; labels name the nets they sit on."""
    for n in H:
        l2n.connect(H[n])
    for kind, spec, keys in plans:                   # derived terminal regions join their parent conductor
        if kind == "resistor":
            continue
        role_of = {"P": "anode", "N": "cathode", "P1": "top", "P2": "bottom"}
        for t, key in keys.items():
            if key.startswith("_"):
                parent = _first_name(spec[role_of[t]])
                if parent in H:
                    l2n.connect(H[key], H[parent])
                l2n.connect(H[key], H["contact"])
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


def _tie_bulk_to_supplies(pdk, cfg: dict, circ, plans: list):
    """Tap-less libraries: the wells and the substrate are taken as tied to the supply rails."""
    sp = Schematic._sp
    vdd = circ.net_by_name(sp(pdk.stdcell.get("power_net", "VDD")).upper())
    vss = circ.net_by_name(sp(pdk.stdcell.get("ground_net", "VSS")).upper())
    kinds_of = mos_models(cfg)
    for d in circ.each_device():
        cname = d.device_class().name
        if cname in kinds_of:
            net = vss if kinds_of[cname] == "nmos" else vdd
            if net is not None:
                d.connect_terminal("B", net)
    for kind, spec, keys in plans:               # diode sides that sit directly in substrate / well
        if kind != "diode":
            continue
        for term, key in (("A", keys["P"]), ("C", keys["N"])):
            net = vss if key == "bulk" else vdd if key == "nwell" else None
            if net is None:
                continue
            for d in circ.each_device():
                if d.device_class().name == spec["model"]:
                    d.connect_terminal(term, net)


def _alone(pdk, master: str):
    tmp = Layout(pdk, "_alone")
    tmp.objects["I1"] = {"id": "I1", "type": "inst", "name": "m", "master": master, "x": 0.0, "y": 0.0, "orient": "R0"}
    return extract_devices(tmp)


def cell_devices(pdk, master: str) -> list[tuple[str, float, float]]:
    """(model, W, L in microns) of every transistor in a cell, measured in its shapes."""
    _holder, nl, circ = _alone(pdk, master)
    mos = mos_models(pdk.lvs_cfg.get("devices") or {})
    return [(d.device_class().name, d.parameter("W"), d.parameter("L"))
            for d in (circ.each_device() if circ is not None else []) if d.device_class().name in mos]


def cell_terminals(pdk, master: str) -> dict[str, list[tuple[str, kdb.Region]]]:
    """Where a cell of transistors is connected: terminal -> [(layer, region)], one entry per
    piece that is not joined inside the cell. G: every separate gate; S and D: the diffusions,
    alternating along the fingers, starting with S at the left (then the bottom)."""
    holder, _nl, circ = _alone(pdk, master)
    if circ is None:
        return {}
    l2n, H = holder["l2n"], holder["layers"]
    metals = [l for s in pdk.metal_stack() for l in (s[0], s[2])] or \
        [l for l, f in pdk.tech.functions.items() if f == "metal"]
    order = list(dict.fromkeys(metals))

    def shapes(net):
        for group in (order, ["poly"], ["nsd"], ["psd"]):
            out = []
            for l in group:
                if l in H:
                    r = l2n.shapes_of_net(net, H[l], True).merged()
                    if not r.is_empty():
                        out.append((l, r))
            if out:
                return out
        return []

    nets, links, gates = {}, {}, {}
    for d in circ.each_device():
        t = {x.name: d.net_for_terminal(x.name) for x in d.device_class().terminal_definitions()}
        if "G" not in t or t.get("S") is None or t.get("D") is None:
            continue
        if t["G"] is not None:
            gates[t["G"].cluster_id] = t["G"]
        for a, b in (("S", "D"), ("D", "S")):
            nets[t[a].cluster_id] = t[a]
            links.setdefault(t[a].cluster_id, set()).add(t[b].cluster_id)
    parts = {c: shapes(n) for c, n in nets.items()}

    def place(c):
        boxes = [r.bbox() for _l, r in parts[c]]
        return min((b.left, b.bottom) for b in boxes) if boxes else (0, 0)
    side: dict[int, str] = {}
    for start in sorted(nets, key=place):
        if start in side:
            continue
        side[start], todo = "S", [start]
        while todo:
            c = todo.pop()
            for o in links[c]:
                if o not in side:
                    side[o] = "D" if side[c] == "S" else "S"
                    todo.append(o)
    out: dict[str, list] = {"G": [], "S": [], "D": []}
    for c in sorted(gates, key=lambda c: gates[c].cluster_id):
        out["G"] += shapes(gates[c])
    for c in sorted(nets, key=place):
        out[side[c]] += parts[c]
    names = {"poly": (pdk.lvs_cfg.get("devices") or {}).get("poly"), "nsd": None, "psd": None}
    active = (pdk.lvs_cfg.get("devices") or {}).get("active")
    first = lambda v: v if isinstance(v, str) else (v or [None])[0]
    return {t: [(first(names["poly"]) if l == "poly" else first(active) if l in ("nsd", "psd") else l, r)
                for l, r in v] for t, v in out.items() if v}


def reference_netlist(sch: Schematic, kinds: set[str]) -> tuple[kdb.Netlist, kdb.Circuit, Counter]:
    """The schematic, flattened to primitive devices, as a KLayout netlist.
    Only element letters in `kinds` are included; the rest is counted."""
    from .cdl import spice_number
    from .netlist_import import spice_length_um
    from .spice import schematic_devices
    sp = Schematic._sp
    ref = kdb.Netlist()
    rc = kdb.Circuit()
    rc.name = "TOP"
    ref.add(rc)
    nets: dict[str, kdb.Net] = {}

    def net(name: str) -> kdb.Net:
        key = sp(name).upper()
        if key not in nets:
            nets[key] = rc.create_net(key)
        return nets[key]

    classes: dict[tuple[str, str], kdb.DeviceClass] = {}
    make = {"M": kdb.DeviceClassMOS4Transistor, "R": kdb.DeviceClassResistor, "D": kdb.DeviceClassDiode,
            "C": kdb.DeviceClassCapacitor}
    default_name = {"R": "RES", "C": "CAP", "D": "DIODE"}

    def cls(kind: str, model: str) -> kdb.DeviceClass:
        name = model or default_name.get(kind, kind)
        if (kind, name) not in classes:
            c = make[kind]()
            c.name = name
            ref.add(c)
            classes[(kind, name)] = c
        return classes[(kind, name)]

    skipped: Counter = Counter()
    for kind, dname, nodes, model, params in schematic_devices(sch):
        if kind not in kinds or kind not in make:
            skipped[kind] += 1
            continue
        par = {k.upper(): v for k, v in params.items()}
        dev = rc.create_device(cls(kind, model), dname)
        if kind == "M":
            for t, n in zip(("D", "G", "S", "B"), nodes):
                dev.connect_terminal(t, net(n))
            dev.set_parameter("W", spice_length_um(par.get("W", "0")))
            dev.set_parameter("L", spice_length_um(par.get("L", "0")))
        else:
            for t, n in zip(("A", "C") if kind == "D" else ("A", "B"), nodes):
                dev.connect_terminal(t, net(n))
            raw = par.get("VALUE") or par.get(kind) or par.get("AREA") or par.get("A")
            val = spice_number(raw) if raw is not None else None
            if val is not None:
                if kind == "D":
                    dev.set_parameter("A", val * 1e12 if val < 1e-3 else val)     # m2 -> um2
                else:
                    dev.set_parameter(kind, val)
    for name in list(sch.port_nets()) + sorted(sch.supply_nets()):
        key = sp(name).upper()
        if key in nets:
            rc.connect_pin(rc.create_pin(key), nets[key])
    return ref, rc, skipped


def run_device_lvs(layout: Layout, sch: Schematic, limit: int = 100) -> dict:
    pdk = layout.pdk
    cfg = pdk.lvs_cfg.get("devices") or {}
    _holder, nl, circ = extract_devices(layout, sch)
    specs = device_specs(cfg)
    letter = {"resistor": "R", "diode": "D", "capacitor": "C"}
    kinds = {"M"} | {letter[k] for k, _ in specs}
    ref, rc, skipped = reference_netlist(sch, kinds)
    if circ is None or not any(True for _ in circ.each_device()):
        from . import pcells
        return {"match": False, "level": "transistor",
                "errors": pcells.lvs_errors(layout, sch) + [{"type": "no_devices_extracted"}],
                "layout_devices": {}, "schematic_devices": {}}
    if not any(True for _ in rc.each_device()):
        return {"match": False, "level": "transistor", "errors": [{"type": "schematic_has_no_devices"}],
                "layout_devices": {}, "schematic_devices": {}}
    log = _Log()
    cmp = kdb.NetlistComparer(log)
    cmp.same_circuits(circ, rc)

    def both(name: str):
        return [c for c in (nl.device_class_by_name(name), ref.device_class_by_name(name)) if c is not None]

    for key in ("nmos", "pmos"):
        mine = nl.device_class_by_name(cfg.get(key, key.upper()))
        for other in cfg.get(key + "_aliases", []):
            oc = ref.device_class_by_name(other)
            if mine is not None and oc is not None:
                cmp.same_device_classes(mine, oc)
    for spec in mos_types(cfg):
        mine = nl.device_class_by_name(spec["model"])
        for other in spec.get("aliases", []):
            oc = ref.device_class_by_name(other)
            if mine is not None and oc is not None:
                cmp.same_device_classes(mine, oc)
    main_param = {"resistor": "R", "diode": "A", "capacitor": "C"}
    for kind, spec in specs:
        mine = nl.device_class_by_name(spec["model"])
        for other in spec.get("aliases", []):
            oc = ref.device_class_by_name(other)
            if mine is not None and oc is not None:
                cmp.same_device_classes(mine, oc)
        mode = spec.get("compare", "value" if kind != "diode" else "none")
        for c in both(spec["model"]) + [x for o in spec.get("aliases", []) for x in both(o)]:
            eq = None
            for pd in c.parameter_definitions():
                if mode != "none" and pd.name == main_param[kind]:
                    term = kdb.EqualDeviceParameters(pd.id(), 0.0, float(spec.get("tolerance", 0.05)))
                else:
                    term = kdb.EqualDeviceParameters.ignore(pd.id())
                eq = term if eq is None else eq + term
            if eq is not None:
                c.equal_parameters = eq
    ok = cmp.compare(nl, ref)

    def stats(c):
        return dict(sorted(Counter(d.device_class().name for d in c.each_device()).items()))

    missing_labels = [p for p in list(sch.ports) + sorted(sch.supply_nets())
                      if circ.net_by_name(Schematic._sp(p).upper()) is None]
    used = set(stats(circ)) | set(stats(rc))
    # a device type the kit knows but neither side has is not a difference (the comparer names it all the same)
    errors = [m for m in log.msgs if not (m["type"] == "device_class_mismatch"
                                          and (m["layout"] or m["schematic"]) not in used)]
    from . import celldevices
    changed = celldevices.changes(layout, joined=False)
    # a schematic saved before sizes were checked, or edited by hand
    impossible = [{"type": "schematic_device_impossible", "detail": p} for p in sch.device_problems()]
    from . import pcells
    cells = pcells.lvs_errors(layout, sch)
    errors = changed + impossible + cells + errors
    if not ok and cfg.get("bulk", "assume_supply") != "assume_supply":
        # bulk = "extract": the usual reason for a mismatch is a well or the substrate without a tap,
        # which the comparer only reports as nets that do not match. Say it in plain words, first.
        sp = Schematic._sp
        want = {cfg.get("nmos"): (sp(pdk.stdcell.get("ground_net", "VSS")).upper(), "the substrate",
                                  f"a p+ tap: {cfg.get('active')} inside {cfg.get('pplus')} and outside {cfg.get('nwell')}"),
                cfg.get("pmos"): (sp(pdk.stdcell.get("power_net", "VDD")).upper(), "its n-well",
                                  f"an n+ tap: {cfg.get('active')} inside {cfg.get('nplus')} and inside the same {cfg.get('nwell')}")}
        for spec in mos_types(cfg):
            want[spec["model"]] = want[cfg.get(spec["type"])]
        untied: Counter = Counter()
        for d in circ.each_device():
            cname = d.device_class().name
            if cname in want:
                net = d.net_for_terminal("B")
                if net is None or (net.name or "").upper() != want[cname][0]:
                    untied[cname] += 1
        for cname, n in untied.items():
            supply, where, tap = want[cname]
            errors.insert(0, {"type": "bulk_not_tied", "model": cname, "devices": n, "expected_net": supply,
                              "hint": f"{where} of {n} {cname} device(s) is not connected to {supply}. With bulk = "
                                      f"\"extract\" every well and the substrate need a tap: draw {tap}, with a contact "
                                      f"and metal joined to {supply}"})
    return {"match": bool(ok) and not changed and not impossible and not cells, "level": "transistor",
            "device_kinds_compared": sorted(kinds),
            "schematic_elements_not_compared": dict(skipped),    # kinds with no extraction rule in [lvs.devices]
            "layout_devices": stats(circ), "schematic_devices": stats(rc),
            "layout_pins": circ.pin_count(), "schematic_pins": rc.pin_count(),
            "unlabelled_ports": missing_labels,
            "n_errors": len(errors), "errors": errors[:limit],
            "bulk_handling": cfg.get("bulk", "assume_supply"),
            "scope": "devices extracted from geometry and compared with the transistor-level schematic"}
