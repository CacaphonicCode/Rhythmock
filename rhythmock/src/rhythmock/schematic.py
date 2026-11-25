"""Schematic cellview: a gate-level netlist of library cells, with an optional
transistor-level expansion through the PDK's CDL netlists."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .pdk import Pdk


class SchematicError(Exception):
    pass


class Schematic:
    def __init__(self, pdk: Pdk, name: str = "top"):
        self.pdk = pdk
        self.name = name
        self.ports: dict[str, dict] = {}        # port name -> {direction, net}
        self.instances: dict[str, dict] = {}    # inst name -> {master, conns{pin: net}}
        self.source: dict = {}                  # provenance (verilog file, yosys stats)
        # primitive devices. MOS: name -> {model, d, g, s, b, w, l} (um); w is one finger's when nf > 1.
        # A parametric cell also has nf and pcell: {cell, params}; model, w, l, nf follow from those.
        # Others: name -> {kind: "R"|"C"|"D", model, nodes: [a, b], value}
        #   value = ohms (R), farads (C), junction area in um2 (D; nodes are anode, cathode); may be None
        self.devices: dict[str, dict] = {}

    # ----------------------------------------------------------- queries
    def nets(self, include_supplies: bool = True) -> dict[str, list[tuple[str, str]]]:
        """net -> [(instance, pin)]"""
        out: dict[str, list[tuple[str, str]]] = defaultdict(list)
        sup = self.supply_nets()
        for iname, inst in self.instances.items():
            for pin, net in inst["conns"].items():
                if include_supplies or net not in sup:
                    out[net].append((iname, pin))
        for dname, dev in self.devices.items():
            terms = [(t.upper(), dev[t]) for t in "dgsb"] if "nodes" not in dev else \
                list(zip(("A", "C") if dev["kind"] == "D" else ("A", "B"), dev["nodes"]))
            for t, net in terms:
                if include_supplies or net not in sup:
                    out[net].append((dname, t))
        for p in self.ports.values():
            out.setdefault(p["net"], [])
        return dict(out)

    def supply_nets(self) -> set[str]:
        return {self.pdk.stdcell.get("power_net", "VDD"), self.pdk.stdcell.get("ground_net", "VSS")}

    def port_nets(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = defaultdict(list)
        for name, p in self.ports.items():
            out[p["net"]].append(name)
        return dict(out)

    def summary(self) -> dict:
        cells: dict[str, int] = defaultdict(int)
        area = 0.0
        for i in self.instances.values():
            cells[i["master"]] += 1
            m = self.pdk.lef.macros.get(i["master"])
            area += m.width * m.height if m else 0.0
        return {"name": self.name, "n_instances": len(self.instances), "n_primitive_devices": len(self.devices),
                **({"parametric_cells": {n: {"cell": d["pcell"]["cell"], "model": d["model"], "w": d["w"], "l": d["l"],
                                             "nf": d["nf"]} for n, d in sorted(self.pcells().items())}}
                   if self.pcells() else {}),
                "n_nets": len(self.nets(include_supplies=False)),          # signal nets
                "supply_nets": sorted(set(self.nets()) - set(self.nets(include_supplies=False))),
                "ports": {k: v["direction"] for k, v in self.ports.items()},
                "cell_counts": dict(sorted(cells.items())), "cell_area_um2": round(area, 4)}

    # ----------------------------------------------------------- editing
    def add_instance(self, name: str, master: str, conns: dict[str, str]):
        if name in self.instances:
            raise SchematicError(f"instance '{name}' exists")
        if master not in self.pdk.lef.macros:
            raise SchematicError(f"unknown library cell '{master}'")
        pins = set(self.pdk.signal_pins(master))
        bad = set(conns) - pins - set(self.pdk.supply_pins(master))
        if bad:
            raise SchematicError(f"cell {master} has no pin(s) {sorted(bad)}; pins: {sorted(pins)}")
        full = dict(conns)
        for pin, use in self.pdk.supply_pins(master).items():
            full.setdefault(pin, self.pdk.stdcell.get("power_net" if use == "POWER" else "ground_net", pin))
        self.instances[name] = {"master": master, "conns": full}

    def remove_instance(self, name: str):
        if name not in self.instances:
            raise SchematicError(f"no instance '{name}'")
        del self.instances[name]

    def connect(self, inst: str, pin: str, net: str):
        if inst not in self.instances:
            raise SchematicError(f"no instance '{inst}'")
        i = self.instances[inst]
        if pin not in self.pdk.lef.macros[i["master"]].pins:
            raise SchematicError(f"cell {i['master']} has no pin '{pin}'")
        i["conns"][pin] = net

    def device_problems(self) -> list[str]:
        """Primitive devices that cannot be (size, model), each in words."""
        from .devicelimits import element_problem, problem
        out = []
        for name, d in sorted(self.devices.items()):
            why = element_problem(d["value"]) if "nodes" in d else \
                problem(self.pdk, d["model"], d["w"], d["l"]) or self._pcell_problem(d)
            if why:
                out.append(f"{name}: {why}")
        return out

    def _pcell_problem(self, d: dict) -> str | None:
        """A parametric cell's device must be the one its parameters make."""
        if not d.get("pcell"):
            return None
        from .pcells import PcellError, require
        try:
            v = require(self.pdk).variant(d["pcell"]["cell"], d["pcell"]["params"])
        except PcellError as e:
            return str(e)
        if not v["device"] or any(d.get(k) != v["device"][k] for k in ("model", "w", "l", "nf")):
            return f"it is the parametric cell {d['pcell']['cell']}, but its size is not what its parameters make"
        return None

    def _variant(self, cell: str, params: dict | None) -> dict:
        from .pcells import PcellError, require
        try:
            v = require(self.pdk).variant(cell, params)
        except PcellError as e:
            raise SchematicError(str(e)) from None
        if not v["device"]:
            raise SchematicError(f"this kit's pdk.toml does not say what device the parametric cell '{cell}' is "
                                 f"([pcells.cells.{cell}]), so it cannot be in a schematic")
        return v

    def add_pcell(self, name: str, cell: str, params: dict | None, d: str, g: str, s: str, b: str):
        """A transistor that is one of the kit's parametric cells."""
        if name in self.devices or name in self.instances:
            raise SchematicError(f"'{name}' exists")
        v = self._variant(cell, params)
        self.devices[name] = {"d": d, "g": g, "s": s, "b": b, **v["device"],
                              "pcell": {"cell": cell, "params": dict(v["params"])}}

    def set_pcell_params(self, name: str, params: dict):
        dev = self.devices.get(name)
        if dev is None or not dev.get("pcell"):
            raise SchematicError(f"no parametric cell '{name}' in this schematic")
        v = self._variant(dev["pcell"]["cell"], {**dev["pcell"]["params"], **(params or {})})
        dev.update(**v["device"], pcell={"cell": dev["pcell"]["cell"], "params": dict(v["params"])})

    def pcells(self) -> dict[str, dict]:
        return {n: d for n, d in self.devices.items() if d.get("pcell")}

    def require_possible_devices(self):
        bad = self.device_problems()
        if bad:
            more = f" (and {len(bad) - 20} more)" if len(bad) > 20 else ""
            raise SchematicError("; ".join(bad[:20]) + more)

    def add_device(self, name: str, model: str, d: str, g: str, s: str, b: str, w: float, l: float,
                   check: bool = True):
        """Primitive MOS transistor (for hand-drawn, transistor-level layout)."""
        if name in self.devices or name in self.instances:
            raise SchematicError(f"'{name}' exists")
        if check:
            from .devicelimits import problem
            why = problem(self.pdk, model, w, l)
            if why:
                raise SchematicError(f"{name}: {why}")
        self.devices[name] = {"model": model, "d": d, "g": g, "s": s, "b": b, "w": float(w), "l": float(l)}

    def add_element(self, name: str, kind: str, model: str, nodes: list[str], value: float | None = None,
                    check: bool = True):
        """Primitive two-terminal device: kind R (ohms), C (farads) or D (anode, cathode; area in um2)."""
        kind = kind.upper()
        if kind not in ("R", "C", "D"):
            raise SchematicError("kind must be R, C or D (use add_device for MOS transistors)")
        if name in self.devices or name in self.instances:
            raise SchematicError(f"'{name}' exists")
        if len(nodes) != 2:
            raise SchematicError(f"a {kind} element has two nodes, got {nodes}")
        if check:
            from .devicelimits import element_problem
            why = element_problem(value)
            if why:
                raise SchematicError(f"{name}: {why}")
        self.devices[name] = {"kind": kind, "model": model or "", "nodes": [str(n) for n in nodes],
                              "value": None if value is None else float(value)}

    def add_port(self, name: str, direction: str, net: str | None = None):
        self.ports[name] = {"direction": direction, "net": net or name}

    # ---------------------------------------------------------------- I/O
    def to_json(self) -> dict:
        return {"format": "rhythmock-schematic-1", "name": self.name, "ports": self.ports,
                "instances": self.instances, "devices": self.devices, "source": self.source}

    @classmethod
    def from_json(cls, pdk: Pdk, data: dict) -> "Schematic":
        s = cls(pdk, data.get("name", "top"))
        s.ports, s.instances, s.source = data.get("ports", {}), data.get("instances", {}), data.get("source", {})
        s.devices = data.get("devices", {})
        return s

    def save(self, path: str | Path):
        Path(path).write_text(json.dumps(self.to_json(), indent=1), encoding="utf-8")

    # ------------------------------------------------------------ exports
    @staticmethod
    def _sp(n: str) -> str:
        return n.replace("[", "<").replace("]", ">").replace("\\", "").replace(" ", "_")

    def to_spice(self, transistor_level: bool = False, elements: set[str] | None = None) -> str:
        """`elements` (transistor level only) keeps just these element letters, e.g. {"M"}."""
        sp = self._sp
        ports = [sp(p["net"]) for p in self.ports.values()]
        seen = set()
        ports = [p for p in ports if not (p in seen or seen.add(p))] + sorted(self.supply_nets())
        lines = [f"* {self.name} - generated by rhythmock"]
        cdl = self.pdk.cdl
        if not transistor_level:
            for master in sorted({i["master"] for i in self.instances.values()}):
                sub = cdl.get(master)
                if sub:
                    lines.append(f".SUBCKT {sub.name} {' '.join(sub.pins)}")
                    for d in sub.devices:
                        par = " ".join(f"{k}={v}" for k, v in d.params.items())
                        lines.append(f"{d.name} {' '.join(d.nodes)} {d.model} {par}".rstrip())
                    lines.append(".ENDS\n")
        lines.append(f".SUBCKT {sp(self.name)} {' '.join(ports)}")
        for iname, inst in sorted(self.instances.items()):
            sub = cdl.get(inst["master"])
            order = sub.pins if sub else list(inst["conns"])
            if transistor_level and sub:
                pinmap = {p: sp(inst["conns"].get(p, f"{iname}_{p}_NC")) for p in sub.pins}
                for d in sub.devices:
                    if elements is not None and d.kind not in elements:
                        continue
                    nodes = [pinmap.get(n, f"{iname}/{n}") for n in d.nodes]
                    par = " ".join(f"{k}={v}" for k, v in d.params.items())
                    lines.append(f"{d.name[0]}{iname}/{d.name} {' '.join(nodes)} {d.model} {par}".rstrip())
            else:
                nodes = [sp(inst["conns"].get(p, f"{iname}_{p}_NC")) for p in order]
                lines.append(f"X{iname} {' '.join(nodes)} {inst['master']}")
        for dname, dev in sorted(self.devices.items()):
            if "nodes" in dev:
                if elements is not None and dev["kind"] not in elements:
                    continue
                val = "" if dev["value"] is None else (f"AREA={dev['value']:g}P" if dev["kind"] == "D"
                                                       else f"{dev['value']:g}")
                a, b = (sp(n) for n in dev["nodes"])
                order = f"{dev['model']} {val}" if dev["kind"] == "D" else f"{val} {dev['model']}"
                lines.append(f"{dev['kind']}{dname} {a} {b} {order}".rstrip())
                continue
            for k in range(dev.get("nf", 1)):           # one line per finger
                lines.append(f"M{dname}{f'_{k + 1}' if dev.get('nf', 1) > 1 else ''} {sp(dev['d'])} {sp(dev['g'])} "
                             f"{sp(dev['s'])} {sp(dev['b'])} {dev['model']} W={dev['w']:.6f}U L={dev['l']:.6f}U")
        lines.append(".ENDS")
        return "\n".join(lines) + "\n"

    def transistor_count(self) -> int:
        cdl = self.pdk.cdl
        return len(self.devices) + sum(len(cdl[i["master"]].devices) for i in self.instances.values()
                                       if i["master"] in cdl)

    def to_verilog(self) -> str:
        esc = lambda n: n if n.replace("_", "a").isalnum() and not n[0].isdigit() else f"\\{n} "
        sup = self.supply_nets()
        lines = [f"module {self.name} ({', '.join(esc(p) for p in self.ports)});"]
        for name, p in self.ports.items():
            lines.append(f"  {p['direction']} {esc(name)};")
        for n in sorted(self.nets(include_supplies=False)):
            if n not in self.ports:
                lines.append(f"  wire {esc(n)};")
        for name, p in self.ports.items():
            if p["net"] != name:
                a, b = (name, p["net"]) if p["direction"] == "output" else (p["net"], name)
                lines.append(f"  assign {esc(a)} = {esc(b)};")
        for iname, inst in sorted(self.instances.items()):
            conns = ", ".join(f".{pin}({esc(net)})" for pin, net in inst["conns"].items() if net not in sup)
            lines.append(f"  {inst['master']} {esc(iname)} ({conns});")
        lines.append("endmodule")
        return "\n".join(lines) + "\n"

    def levels(self) -> dict[str, int]:
        """Topological level of each instance (sequential outputs and ports are sources)."""
        pdk = self.pdk
        driver: dict[str, str] = {}
        for iname, inst in self.instances.items():
            m = pdk.lef.macros[inst["master"]]
            for pin, net in inst["conns"].items():
                if m.pins[pin].direction == "OUTPUT":
                    driver[net] = iname
        level: dict[str, int] = {}

        def visit(i: str, stack: tuple = ()) -> int:
            if i in level:
                return level[i]
            if i in stack:
                return 0
            inst = self.instances[i]
            m = pdk.lef.macros[inst["master"]]
            seq = any(p.upper() in ("CK", "CLK", "GN", "G") for p in inst["conns"])
            lv = 0
            if not seq:
                for pin, net in inst["conns"].items():
                    if m.pins[pin].direction == "INPUT" and net in driver:
                        lv = max(lv, visit(driver[net], stack + (i,)) + 1)
            level[i] = lv
            return lv

        for i in self.instances:
            visit(i)
        return level

    def to_svg(self) -> str:
        """Simple levelised schematic drawing (boxes and orthogonal wires)."""
        pdk = self.pdk
        sup = self.supply_nets()
        lv = self.levels()
        cols: dict[int, list[str]] = defaultdict(list)
        for i in sorted(self.instances):
            cols[lv[i]].append(i)
        CW, BW, RH = 240, 110, 16
        pinpos: dict[tuple[str, str], tuple[float, float, bool]] = {}
        body = []
        maxy = 0
        for c in sorted(cols):
            y = 40
            x = 140 + c * CW
            for iname in cols[c]:
                inst = self.instances[iname]
                m = pdk.lef.macros[inst["master"]]
                ins = [p for p in inst["conns"] if m.pins[p].direction == "INPUT" and inst["conns"][p] not in sup]
                outs = [p for p in inst["conns"] if m.pins[p].direction != "INPUT" and inst["conns"][p] not in sup]
                h = max(len(ins), len(outs), 1) * RH + 22
                body.append(f'<rect x="{x}" y="{y}" width="{BW}" height="{h}" fill="#f4f7fb" stroke="#234"/>')
                body.append(f'<text x="{x + BW / 2}" y="{y + 13}" text-anchor="middle" font-weight="bold">{inst["master"]}</text>')
                body.append(f'<text x="{x + BW / 2}" y="{y + h + 11}" text-anchor="middle" fill="#666">{iname}</text>')
                for k, p in enumerate(ins):
                    py = y + 28 + k * RH
                    pinpos[(iname, p)] = (x, py, True)
                    body.append(f'<text x="{x + 4}" y="{py + 4}">{p}</text>')
                for k, p in enumerate(outs):
                    py = y + 28 + k * RH
                    pinpos[(iname, p)] = (x + BW, py, False)
                    body.append(f'<text x="{x + BW - 4}" y="{py + 4}" text-anchor="end">{p}</text>')
                y += h + 30
            maxy = max(maxy, y)
        width = 140 + (max(cols, default=0) + 1) * CW + 80
        wires = []
        pal = ["#c0392b", "#2980b9", "#27ae60", "#8e44ad", "#d35400", "#16a085", "#7f8c8d", "#b7950b"]
        port_y = 50
        for k, (net, pins) in enumerate(sorted(self.nets(include_supplies=False).items())):
            col = pal[k % len(pal)]
            srcs = [pinpos[p] for p in pins if p in pinpos and not pinpos[p][2]]
            dsts = [pinpos[p] for p in pins if p in pinpos and pinpos[p][2]]
            for pname, p in self.ports.items():
                if p["net"] != net:
                    continue
                if p["direction"] == "input":
                    srcs.append((60, port_y, False))
                    wires.append(f'<text x="56" y="{port_y + 4}" text-anchor="end" fill="{col}">{pname}</text>')
                else:
                    dsts.append((width - 70, port_y, True))
                    wires.append(f'<text x="{width - 66}" y="{port_y + 4}" fill="{col}">{pname}</text>')
                port_y += 22
            if not srcs or not dsts:
                continue
            sx, sy, _ = srcs[0]
            jog = sx + 12 + (k * 7) % 90
            for dx, dy, _ in dsts + srcs[1:]:
                wires.append(f'<polyline points="{sx},{sy} {jog},{sy} {jog},{dy} {dx},{dy}" fill="none" stroke="{col}"><title>{net}</title></polyline>')
        maxy = max(maxy, port_y) + 20
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{maxy}" font-family="monospace" font-size="10">'
                f'<rect width="100%" height="100%" fill="white"/><text x="8" y="16" font-size="13">{self.name} (schematic)</text>'
                + "".join(wires) + "".join(body) + "</svg>")
