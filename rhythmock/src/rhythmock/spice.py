"""SPICE simulation of a design, from the schematic or from the layout.

source = "schematic"  library cells expanded to transistors through the PDK's
                      CDL netlists, plus primitive devices of the schematic
source = "layout"     devices and their connections extracted from the drawn
                      geometry (the same extraction as transistor-level LVS),
                      plus the wiring's parasitics (parasitics.py): wire and
                      via resistance, capacitance to the substrate and between
                      nets, the transistors' junctions; each kind can be
                      switched off.

The simulator is an external program (ngspice by default) configured in
pdk.toml:

    [spice]
    simulator   = "ngspice"
    models      = ["device_models/NMOS_VTL.inc"]   # .include (default: every model file in device_models/)
    model_libs  = [["corners.lib", "tt"]]                          # .lib file section
    vdd         = 1.1
    temperature = 27
    compat      = ""          # ngspice 'ngbehavior', e.g. "hs" for HSPICE-style model files
    options     = []          # raw lines copied into every deck
    timeout_s   = 120

Times are nanoseconds and voltages are volts in the public interface.
"""
from __future__ import annotations

import itertools
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .cdl import Subckt
from .layout import Layout
from .pdk import Pdk
from .schematic import Schematic


class SpiceError(Exception):
    pass


# ------------------------------------------------------------------ netlists
class _Names:
    """Maps arbitrary net / instance names to simulator-safe, unique ones."""

    def __init__(self):
        self.map: dict[str, str] = {}
        self.used: set[str] = set()

    def __call__(self, name: str) -> str:
        if name not in self.map:
            safe = re.sub(r"[^A-Za-z0-9_]", "_", name).lower() or "n"
            if safe[0].isdigit():
                safe = "n" + safe
            base, k = safe, 1
            while safe in self.used:
                k += 1
                safe = f"{base}_{k}"
            self.used.add(safe)
            self.map[name] = safe
        return self.map[name]


def _expand(pdk: Pdk, sub: Subckt, prefix: str, netmap: dict[str, str], out: list, depth: int = 0):
    if depth > 30:
        raise SpiceError("subcircuit recursion too deep")
    for d in sub.devices:
        nodes = [netmap.get(n, prefix + n) for n in d.nodes]
        if d.kind == "X":
            child = pdk.cdl.get(d.model)
            if child is None:
                raise SpiceError(f"subcircuit '{d.model}' used by {prefix}{d.name} is not in the PDK CDL files")
            _expand(pdk, child, prefix + d.name + "/", dict(zip(child.pins, nodes)), out, depth + 1)
        else:
            out.append((d.kind, prefix + d.name, nodes, d.model, d.params))


def schematic_devices(sch: Schematic) -> list[tuple]:
    """Flat device list: (kind, name, nodes, model, params)."""
    pdk = sch.pdk
    out: list[tuple] = []
    for iname, inst in sorted(sch.instances.items()):
        sub = pdk.cdl.get(inst["master"])
        if sub is None:
            if pdk.signal_pins(inst["master"]):
                raise SpiceError(f"cell {inst['master']} has no transistor netlist in the PDK ([files].cdl)")
            continue        # physical-only cell
        netmap = {p: inst["conns"].get(p, f"{iname}/{p}_nc") for p in sub.pins}
        _expand(pdk, sub, iname + "/", netmap, out)
    for dname, dev in sorted(sch.devices.items()):
        if "nodes" in dev:
            out.append((dev["kind"], dname, list(dev["nodes"]), dev["model"],
                        {} if dev["value"] is None else {"value": f"{dev['value']:g}" + ("P" if dev["kind"] == "D" else "")}))
            continue
        nf = dev.get("nf", 1)               # fingers are separate transistors side by side, as in the layout
        for k in range(nf):
            out.append(("M", dname if nf == 1 else f"{dname}@{k + 1}", [dev["d"], dev["g"], dev["s"], dev["b"]],
                        dev["model"], {"W": f"{dev['w']:.6f}U", "L": f"{dev['l']:.6f}U"}))
    return out


def layout_devices(layout: Layout, sch: Schematic, parasitics=True
                   ) -> tuple[list[tuple], list[str], dict[str, float], dict]:
    """Devices extracted from the layout, with nets renamed to schematic port
    names where a label identifies them, and the layout's parasitics (parasitics.py:
    True = all kinds, False = none, or a list of kinds). Returns (devices,
    unlabelled ports, wiring capacitance per net in fF, parasitics summary)."""
    from .lvs_devices import DeviceLvsError, extract_devices
    from .parasitics import Extraction, ParasiticsError, chosen
    try:
        kinds = chosen(parasitics)
    except ParasiticsError as e:
        raise SpiceError(str(e)) from e
    try:
        holder, _nl, circ = extract_devices(layout, sch)
    except DeviceLvsError as e:
        raise SpiceError(str(e)) from e
    if circ is None:
        raise SpiceError("no devices could be extracted from the layout")
    sp = Schematic._sp
    wanted = {sp(n).upper(): n for n in list(sch.port_nets()) + sorted(sch.supply_nets())}
    for pname, p in sch.ports.items():
        wanted.setdefault(sp(pname).upper(), p["net"])
    found = set()

    def net_name(net) -> str:
        if net is None:
            return "_floating"
        nm = net.name or ""
        if nm in wanted:
            found.add(wanted[nm])
            return wanted[nm]
        return "x" + net.expanded_name().replace("$", "")

    for net in circ.each_net():                         # which ports have a labelled net
        net_name(net)
    ground = layout.pdk.stdcell.get("ground_net", "VSS")
    ex = None
    if kinds - {"junction_c"}:
        try:
            ex = Extraction(layout, holder, circ, net_name, kinds, ground)
        except ParasiticsError as e:
            raise SpiceError(str(e)) from e
    out = []
    for k, dev in enumerate(circ.each_device()):
        cls = dev.device_class()
        t = {}
        for td in cls.terminal_definitions():
            net = dev.net_for_terminal(td.name)
            t[td.name] = ex.terminal(dev, td.name, net) if ex is not None and net is not None \
                and td.name in ("G", "S", "D") else net_name(net)
        par = {pd.name: dev.parameter(pd.name) for pd in cls.parameter_definitions()}
        params = {"W": f"{par.get('W', 0):.6f}U", "L": f"{par.get('L', 0):.6f}U"}
        if "junction_c" in kinds:
            for key, unit in (("AS", "P"), ("AD", "P"), ("PS", "U"), ("PD", "U")):
                if par.get(key):
                    params[key] = f"{par[key]:.6f}{unit}"
        out.append(("M", f"X{k}", [t.get("D"), t.get("G"), t.get("S"), t.get("B")], cls.name, params))
    caps: dict[str, float] = {}
    summary = {"kinds": sorted(kinds), "resistors": 0, "ground_ff": {}, "coupling_ff": {}}
    if ex is not None:
        out += ex.elements
        summary = ex.summary()
        for name, c in ex.ground_ff.items():
            if name != ground:
                caps[name] = caps.get(name, 0.0) + c
        for (a, b), c in ex.coupling_ff.items():
            for name in (a, b):
                if name != ground:
                    caps[name] = caps.get(name, 0.0) + c
    missing = sorted(set(wanted.values()) - found)
    return out, missing, caps, summary


def _as_subckt(params: dict, info: dict, size_unit: str) -> dict:
    """A transistor's parameters for a model that the kit wraps in a subcircuit: only those it
    declares, and sizes as bare microns for kits that scale them ([spice] size_unit = "um")."""
    out = {}
    for k, v in params.items():
        if k.lower() in info["params"]:
            out[k.lower()] = v.rstrip("UP") if size_unit == "um" else v
    lost = [k for k in ("w", "l") if k in {x.lower() for x in params} and k not in out]
    if lost:            # without them every size would simulate as the subcircuit's default one
        raise SpiceError(f"the model {info['name']} is a subcircuit that takes no W or L ({', '.join(lost)} missing), "
                         "so this transistor's size cannot be given to the simulator")
    return out


def subckt_text(name: str, ports: list[str], devices: list[tuple], names: _Names, pdk: Pdk | None = None) -> str:
    wrapped = {}
    if pdk is not None:
        from .devicelimits import scan_models
        wrapped = {k: m for k, m in scan_models(pdk).items() if m["kind"] == "subckt"}
    unit = str((pdk.cfg.get("spice", {}) if pdk is not None else {}).get("size_unit", ""))
    lines = [f".subckt {names('subckt:' + name)} {' '.join(names(p) for p in ports)}"]
    for kind, dname, nodes, model, params in devices:
        params = dict(params)
        value = params.pop("value", None)
        if kind == "M" and model.upper() in wrapped:
            kind, params = "X", _as_subckt(params, wrapped[model.upper()], unit)
        par = " ".join(f"{k}={v}" for k, v in params.items())
        inst = kind.lower() + names("inst:" + dname)
        if kind in ("R", "C", "L"):             # value first, then an optional model
            body = f"{value or ''} {model}"
        elif kind == "D":                       # model, then the area
            body = f"{model} {'area=' + value if value else ''}"
        else:
            body = model
        lines.append(f"{inst} {' '.join(names(n) for n in nodes)} {body.strip()} {par}".rstrip())
    lines.append(".ends")
    return "\n".join(lines)


# ------------------------------------------------------------------- stimuli
def _level(v, vdd: float) -> float | None:
    if isinstance(v, bool):
        return vdd if v else 0.0
    if v in (0, 1, "0", "1"):
        return vdd * int(v)
    return None


def _source(node: str, spec, vdd: float, slew: float) -> str:
    """One voltage source line. Times in the spec are ns."""
    lv = _level(spec, vdd)
    if lv is not None:
        return f"V{node} {node} 0 DC {lv:g}"
    if not isinstance(spec, dict):
        raise SpiceError(f"stimulus must be 0, 1 or an object, got {spec!r}")
    if "volts" in spec:
        return f"V{node} {node} 0 DC {float(spec['volts']):g}"
    if "level" in spec:
        return f"V{node} {node} 0 DC {vdd * int(spec['level']):g}"
    if "clock" in spec or "pulse" in spec:
        c = spec.get("clock") or spec.get("pulse")
        per = float(c["period_ns"])
        v1, v2 = float(c.get("v1", 0.0)), float(c.get("v2", vdd))
        width = float(c.get("width_ns", per / 2)) - slew
        return (f"V{node} {node} 0 PULSE({v1:g} {v2:g} {float(c.get('delay_ns', 0)):g}n {slew:g}n {slew:g}n "
                f"{max(width, slew):g}n {per:g}n)")
    if "bits" in spec:
        per = float(spec["period_ns"])
        pts, prev = [], None
        for k, ch in enumerate(str(spec["bits"])):
            v = vdd if ch == "1" else 0.0
            t = k * per + float(spec.get("delay_ns", 0))
            if prev is None:
                pts.append((0.0, v))
            elif v != prev:
                pts += [(t, prev), (t + slew, v)]
            prev = v
        return f"V{node} {node} 0 PWL({' '.join(f'{t:g}n {v:g}' for t, v in pts)})"
    if "pwl" in spec:
        pts = [(float(t), float(v)) for t, v in spec["pwl"]]
        return f"V{node} {node} 0 PWL({' '.join(f'{t:g}n {v:g}' for t, v in pts)})"
    raise SpiceError(f"unknown stimulus {spec!r}; use 0/1, volts, clock, pulse, bits or pwl")


# -------------------------------------------------------------------- runner
def simulator_path(pdk: Pdk) -> str:
    cfg = pdk.cfg.get("spice", {})
    exe = cfg.get("simulator", "ngspice")
    path = shutil.which(exe)
    if not path:
        raise SpiceError(f"simulator '{exe}' not found on PATH. Start rhythmock through pixi "
                         f"(`pixi run ...`), which includes ngspice except on Apple-silicon Macs; "
                         f"without pixi, install it (Debian/Ubuntu/WSL: sudo apt install ngspice); "
                         f"or set [spice].simulator in pdk.toml")
    return path


def _model_lines(pdk: Pdk, kit_link: str | None = None) -> list[str]:
    """.include / .lib lines of the kit's models. With kit_link, files of the kit are named through
    that link (a path without spaces: ngspice cuts a .lib path at the first space, quoted or not)."""
    cfg = pdk.cfg.get("spice", {})
    home = pdk.dir.resolve()

    def ref(p: Path) -> str:
        if kit_link:
            try:
                return f"{kit_link}/{p.relative_to(home).as_posix()}"
            except ValueError:
                pass
        return str(p)
    lines = []
    for f in cfg.get("models", []):
        p = (pdk.dir / f).resolve()
        if not p.exists():
            raise SpiceError(f"model file listed in pdk.toml [spice].models not found: {p}")
        lines.append(f'.include "{ref(p)}"')
    for f, section in cfg.get("model_libs", []):
        p = (pdk.dir / f).resolve()
        if not p.exists():
            raise SpiceError(f"model library listed in pdk.toml [spice].model_libs not found: {p}")
        lines.append(f'.lib "{ref(p)}" {section}')
    if not lines:
        raise SpiceError("no transistor models configured: set [spice].models or [spice].model_libs in pdk.toml")
    return lines


class Bench:
    """A design wrapped in a test bench."""

    def __init__(self, pdk: Pdk, sch: Schematic, layout: Layout | None, source: str, parasitics=True):
        if source not in ("schematic", "layout"):
            raise SpiceError("source must be 'schematic' or 'layout'")
        self.pdk, self.sch, self.source = pdk, sch, source
        self.cfg = pdk.cfg.get("spice", {})
        self.vdd = float(self.cfg.get("vdd", 1.0))
        self.unlabelled: list[str] = []
        self.wire_caps_ff: dict[str, float] = {}
        self.parasitics: dict = {}
        if source == "schematic":
            self.devices = schematic_devices(sch)
        else:
            if layout is None:
                raise SpiceError("no layout")
            self.devices, self.unlabelled, self.wire_caps_ff, self.parasitics = \
                layout_devices(layout, sch, parasitics)
        if not self.devices:
            raise SpiceError(f"the {source} contains no devices to simulate")
        self.power = pdk.stdcell.get("power_net", "VDD")
        self.ground = pdk.stdcell.get("ground_net", "VSS")
        port_nets = []
        for p in sch.ports.values():
            if p["net"] not in port_nets:
                port_nets.append(p["net"])
        self.port_nets = port_nets
        self.names = _Names()
        self.subckt = subckt_text(sch.name, port_nets + [self.power, self.ground], self.devices, self.names, pdk)
        self.node = {net: f"p{k}" for k, net in enumerate(port_nets)}       # test-bench node per port net

    def node_of(self, port: str) -> str:
        if port in self.sch.ports:
            return self.node[self.sch.ports[port]["net"]]
        if port in self.node:
            return self.node[port]
        raise SpiceError(f"'{port}' is not a port of the design; ports: {sorted(self.sch.ports)}")

    def deck(self, inputs: dict, record: list[str], tstop: float, tstep: float, load_ff: float,
             measures: dict | None, data_file: str, kit_link: str | None = None) -> str:
        slew = float(self.cfg.get("slew_ns", 0.02))
        L = [f"* {self.sch.name} ({self.source}) - generated by rhythmock",
             *([f"* {kit_link}/ is a link to the kit: {self.pdk.dir.resolve()}"] if kit_link else []),
             *_model_lines(self.pdk, kit_link),
             f".temp {self.cfg.get('temperature', 27)}", *self.cfg.get("options", []), self.subckt,
             f"xdut {' '.join(self.node[n] for n in self.port_nets)} vdd 0 {self.names('subckt:' + self.sch.name)}",
             f"Vvdd vdd 0 DC {self.vdd:g}"]
        driven = set()
        for port, spec in inputs.items():
            node = self.node_of(port)
            if node in driven:
                raise SpiceError(f"port {port} shares a net with another driven port")
            driven.add(node)
            L.append(_source(node, spec, self.vdd, slew))
        for port in record:
            node = self.node_of(port)
            if node not in driven and load_ff > 0:
                L.append(f"Cload_{node} {node} 0 {load_ff:g}f")
        vecs = " ".join(f"v({self.node_of(p)})" for p in record)
        L += [".control", "set wr_singlescale", "set wr_vecnames", f"tran {tstep:g}n {tstop:g}n"]
        for name, expr in (measures or {}).items():
            expr = re.sub(r"\b([vV])\(([^)]+)\)", lambda m: f"v({self.node_of(m.group(2).strip())})", expr)
            L.append(f"meas tran {re.sub(r'[^A-Za-z0-9_]', '_', name)} {expr}")
        L += [f"wrdata {data_file} {vecs} i(Vvdd)", ".endc", ".end", ""]
        return "\n".join(L)

    def run(self, inputs: dict, record: list[str], tstop: float, tstep: float | None = None,
            load_ff: float = 1.0, measures: dict | None = None, keep: Path | None = None) -> dict:
        exe = simulator_path(self.pdk)
        tstep = tstep or tstop / 400.0
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            link = None
            if re.search(r"\s", str(self.pdk.dir.resolve())):        # e.g. a kit in ".../mock environment files/..."
                try:
                    (tdp / "kit").symlink_to(self.pdk.dir.resolve(), target_is_directory=True)
                    link = "kit"
                except OSError:                     # no links here (Windows without the right): try as it is
                    pass
            deck = self.deck(inputs, record, tstop, tstep, load_ff, measures, "out.txt", link)
            (tdp / "deck.cir").write_text(deck)
            if keep is not None:
                keep.write_text(deck)
            cmd = [exe, "-b"]
            if self.cfg.get("compat"):
                cmd += ["-D", f"ngbehavior={self.cfg['compat']}"]
            try:
                p = subprocess.run(cmd + ["deck.cir"], cwd=tdp, capture_output=True, text=True,
                                   timeout=float(self.cfg.get("timeout_s", 120)))
            except subprocess.TimeoutExpired:
                raise SpiceError("simulation timed out; shorten it or raise [spice].timeout_s") from None
            log = p.stdout + p.stderr
            data = tdp / "out.txt"
            if keep is not None:            # kept with the design: the simulator's log and the waveforms
                keep.with_name(keep.stem + ".log").write_text(log)
                if data.exists():
                    shutil.copy2(data, keep.with_name(keep.stem + ".data.txt"))
            if not data.exists():
                tail = "\n".join(l for l in log.splitlines() if l.strip())[-1500:]
                raise SpiceError(f"simulation failed:\n{tail}")
            rows = [l.split() for l in data.read_text().splitlines()[1:] if l.strip()]
        cols = list(zip(*[[float(x) for x in r] for r in rows])) if rows else []
        if len(cols) < len(record) + 2:
            raise SpiceError("simulation produced no data")
        res = {"time_ns": [t * 1e9 for t in cols[0]],
               "signals": {port: list(cols[1 + k]) for k, port in enumerate(record)},
               "supply_current_a": [-i for i in cols[1 + len(record)]], "measures": {}}
        for name in (measures or {}):
            key = re.sub(r"[^A-Za-z0-9_]", "_", name).lower()
            m = re.search(rf"^{key}\s*=\s*([-+0-9.eE]+)", log, re.M)
            res["measures"][name] = float(m.group(1)) if m else None
        return res


# ------------------------------------------------------------------- results
def summarise(vdd: float, time_ns: list[float], volts: list[float], max_edges: int = 20) -> dict:
    half = vdd / 2
    edges = []
    for k in range(1, len(volts)):
        a, b = volts[k - 1], volts[k]
        if (a < half) != (b < half) and a != b:
            t = time_ns[k - 1] + (half - a) / (b - a) * (time_ns[k] - time_ns[k - 1])
            edges.append({"t_ns": round(t, 4), "dir": "rise" if b > a else "fall"})
    return {"min_v": round(min(volts), 4), "max_v": round(max(volts), 4), "final_v": round(volts[-1], 4),
            "n_edges": len(edges), "edges": edges[:max_edges]}


def logic_at(vdd: float, time_ns: list[float], volts: list[float], t: float):
    """0, 1 or 'x' at time t (thresholds 30 % / 70 % of the supply)."""
    lo, hi = 0, len(time_ns) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if time_ns[mid] < t:
            lo = mid + 1
        else:
            hi = mid
    v = volts[lo]
    return 1 if v > 0.7 * vdd else 0 if v < 0.3 * vdd else "x"


def decimate(xs: list[float], n: int) -> list[float]:
    if len(xs) <= n:
        return xs
    step = (len(xs) - 1) / (n - 1)
    return [xs[int(round(k * step))] for k in range(n)]


def logic_vectors(sch: Schematic, inputs: list[str], vectors: list[dict] | None, clock: str | None,
                  limit: int = 256) -> list[dict]:
    if vectors:
        return [{k: int(v) for k, v in vec.items()} for vec in vectors]
    data_in = [p for p in inputs if p != clock]
    if 2 ** len(data_in) > limit:
        raise SpiceError(f"{len(data_in)} inputs give more than {limit} combinations; pass vectors=[{{port: 0|1}}, ...]")
    return [dict(zip(data_in, bits)) for bits in itertools.product((0, 1), repeat=len(data_in))]


def logic_stimuli(vdd: float, inputs: list[str], vectors: list[dict], clock: str | None, period: float) -> dict:
    """PWL sources: data changes 10 % into each step; the clock is high from 50 % to 90 %."""
    slew = min(0.02, period / 50)
    stim = {}
    state = {p: 0 for p in inputs if p != clock}
    for p in state:
        pts, prev = [], None
        for k, vec in enumerate(vectors):
            if p in vec:
                state[p] = vec[p]
            v = vdd * state[p]
            t = k * period + 0.1 * period
            if prev is None:
                pts.append([0.0, v])
            elif v != prev:
                pts += [[t, prev], [t + slew, v]]
            prev = v
        stim[p] = {"pwl": pts}
    if clock:
        pts = [[0.0, 0.0]]
        for k in range(len(vectors)):
            t0 = k * period
            pts += [[t0 + 0.5 * period, 0.0], [t0 + 0.5 * period + slew, vdd],
                    [t0 + 0.9 * period, vdd], [t0 + 0.9 * period + slew, 0.0]]
        stim[clock] = {"pwl": pts}
    return stim
