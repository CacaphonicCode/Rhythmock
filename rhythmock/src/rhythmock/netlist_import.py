"""Import an existing schematic instead of synthesizing Verilog.

Supported sources
* SPICE / CDL netlist (what Virtuoso writes with File > Export > CDL):
  `X` instances of library cells become schematic instances, `M` lines become
  primitive transistors, user subcircuits are flattened.
* Structural (gate-level) Verilog that already instantiates library cells:
  read as-is through Yosys, no re-synthesis, hierarchy flattened.
* rhythmock schematic JSON (`schematic_export fmt=json`).

Virtuoso's native schematic database (OpenAccess) cannot be read directly;
export a netlist from Virtuoso first.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path

from .cdl import Subckt, load_cdl
from .pdk import Pdk
from .schematic import Schematic, SchematicError
from .synth import SynthError, _run_yosys, schematic_from_yosys

_SUFFIX = {"T": 1e12, "G": 1e9, "MEG": 1e6, "K": 1e3, "M": 1e-3, "U": 1e-6, "N": 1e-9, "P": 1e-12, "F": 1e-15}


def spice_length_um(text: str) -> float:
    """'0.415U', '415n', '4.15e-07' (metres) -> microns."""
    m = re.fullmatch(r"\s*([-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)\s*([A-Za-z]*)\s*", str(text))
    if not m:
        raise SchematicError(f"cannot read dimension '{text}'")
    val, suf = float(m.group(1)), m.group(2).upper()
    if suf.startswith("MEG"):
        scale = 1e6
    elif suf:
        scale = _SUFFIX.get(suf[0], 1.0)
    else:
        scale = 1.0
    return round(val * scale * 1e6, 6)


def detect_format(path: str | Path | None, text: str | None = None) -> str:
    ext = Path(path).suffix.lower() if path else ""
    if ext in (".sp", ".spi", ".spice", ".cdl", ".cir", ".ckt", ".net"):
        return "spice"
    if ext == ".json":
        return "json"
    if ext in (".v", ".vg", ".sv"):
        return "verilog"
    t = (text or "").lstrip()
    if t.startswith("{"):
        return "json"
    if re.search(r"^\s*\.subckt\b", text or "", re.I | re.M):
        return "spice"
    return "verilog"


def _wrapped(pdk: Pdk, d) -> bool:
    from .devicelimits import scan_models
    m = scan_models(pdk).get(d.model.upper())
    return bool(m and m["kind"] == "subckt" and len(d.nodes) == 4
                and {"W", "L"} <= {k.upper() for k in d.params})


def import_spice(pdk: Pdk, path: str | Path, top: str | None = None, name: str | None = None) -> Schematic:
    subs: dict[str, Subckt] = load_cdl(path, {})
    if not subs:
        raise SchematicError("no .SUBCKT found in the netlist")
    lib = pdk.lef.macros
    used = {d.model for s in subs.values() for d in s.devices if d.kind == "X"}
    if top is None:
        cands = [n for n in subs if n not in used and n not in lib]
        if not cands:
            raise SchematicError("cannot tell which subcircuit is the top; pass top=")
        top = cands[-1]
    by_upper = {n.upper(): n for n in subs}
    if top not in subs:
        if top.upper() not in by_upper:
            raise SchematicError(f"top subcircuit '{top}' not found; available: {sorted(subs)}")
        top = by_upper[top.upper()]
    lib_upper = {n.upper(): n for n in lib}
    sup = {pdk.stdcell.get("power_net", "VDD"), pdk.stdcell.get("ground_net", "VSS")}
    sch = Schematic(pdk, name or top)
    sch.source = {"netlist": str(path), "top": top, "format": "spice"}
    for p in subs[top].pins:
        if p not in sup:
            sch.add_port(p, subs[top].pin_dirs.get(p, "inout"))      # direction from *.PININFO if given

    def expand(sub: Subckt, prefix: str, netmap: dict[str, str], depth: int = 0):
        if depth > 50:
            raise SchematicError("subcircuit recursion too deep")
        net = lambda n: netmap.get(n, n if n in sup else prefix + n)
        for d in sub.devices:
            dname = prefix + d.name
            if d.kind == "M":
                if "W" not in {k.upper() for k in d.params} or "L" not in {k.upper() for k in d.params}:
                    raise SchematicError(f"transistor {dname} has no W/L")
                par = {k.upper(): v for k, v in d.params.items()}
                w = spice_length_um(par["W"])
                dd, g, s, b = (net(n) for n in d.nodes[:4])
                sch.add_device(dname, d.model, dd, g, s, b, w, spice_length_um(par["L"]), check=False)
            elif d.kind == "X":
                cell = lib_upper.get(d.model.upper())
                if cell:
                    order = pdk.cdl[cell].pins if cell in pdk.cdl else \
                        (subs[d.model].pins if d.model in subs else list(lib[cell].pins))
                    if len(order) != len(d.nodes):
                        raise SchematicError(f"{dname}: cell {cell} has pins {order} but {len(d.nodes)} nodes are given")
                    sch.add_instance(dname[1:] if not prefix and len(dname) > 1 and dname[1].isalpha() else dname, cell,
                                     {p: net(n) for p, n in zip(order, d.nodes)})
                elif d.model in subs or d.model.upper() in by_upper:
                    child = subs.get(d.model) or subs[by_upper[d.model.upper()]]
                    if len(child.pins) != len(d.nodes):
                        raise SchematicError(f"{dname}: subcircuit {child.name} pin count mismatch")
                    expand(child, dname + "/", {p: net(n) for p, n in zip(child.pins, d.nodes)}, depth + 1)
                elif _wrapped(pdk, d):                  # a transistor the kit's models wrap in a subcircuit
                    par = {k.upper(): v for k, v in d.params.items()}
                    dd, g, s, b = (net(n) for n in d.nodes[:4])
                    sch.add_device(dname, d.model, dd, g, s, b, spice_length_um(par["W"]),
                                   spice_length_um(par["L"]), check=False)
                else:
                    raise SchematicError(f"{dname}: '{d.model}' is neither a library cell nor a subcircuit in the file")
            elif d.kind in ("R", "C", "D"):
                from .cdl import spice_number
                par = {k.upper(): v for k, v in d.params.items()}
                raw = par.get("VALUE") or par.get(d.kind) or par.get("AREA") or par.get("A")
                val = spice_number(raw) if raw is not None else None
                if d.kind == "D" and val is not None and val < 1e-3:
                    val *= 1e12                 # a diode area given in m2 -> um2
                sch.add_element(dname, d.kind, d.model, [net(n) for n in d.nodes[:2]], val, check=False)
            else:
                raise SchematicError(f"{dname}: element type '{d.kind}' is not supported "
                                     f"(X cells/subcircuits, M, R, C and D are)")

    expand(subs[top], "", {p: p for p in subs[top].pins})
    if not sch.instances and not sch.devices:
        raise SchematicError(f"subcircuit {top} is empty")
    sch.require_possible_devices()              # all problems at once, not one per attempt
    return sch


def import_structural_verilog(pdk: Pdk, path: str | Path, top: str, name: str | None = None) -> Schematic:
    if pdk.liberty is None:
        raise SynthError("PDK has no liberty file; it is needed to know the library cells")
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        shutil.copy(path, tdp / "design.v")
        shutil.copy(pdk.liberty, tdp / "cells.lib")
        script = ["read_liberty -lib cells.lib", "read_verilog -sv design.v", f"hierarchy -check -top {top}",
                  "proc", "flatten", "opt_clean -purge", "write_json out.json"]
        (tdp / "import.ys").write_text("\n".join(script) + "\n")
        _run_yosys(tdp / "import.ys", tdp)
        data = json.loads((tdp / "out.json").read_text())
    mod = data["modules"].get(top)
    if mod is None:
        raise SynthError(f"module '{top}' not found")
    try:
        sch = schematic_from_yosys(pdk, mod, top, {"netlist": str(path), "format": "verilog", "script": script})
    except SynthError as e:
        raise SynthError(f"{e}. The file is not a pure netlist of library cells - use synthesize instead.") from e
    sch.name = name or top
    return sch


def import_schematic(pdk: Pdk, path: str | Path, fmt: str = "auto", top: str | None = None,
                     name: str | None = None) -> Schematic:
    path = Path(path)
    if not path.exists():
        raise SchematicError(f"file not found: {path}")
    if fmt == "auto":
        fmt = detect_format(path, path.read_text(errors="replace")[:20000])
    if fmt in ("spice", "cdl"):
        return import_spice(pdk, path, top, name)
    if fmt == "json":
        sch = Schematic.from_json(pdk, json.loads(path.read_text()))
        bad = sorted({i["master"] for i in sch.instances.values()} - set(pdk.lef.macros))
        if bad:
            raise SchematicError(f"cells not in this PDK: {bad}")
        sch.require_possible_devices()
        sch.name = name or sch.name
        return sch
    if fmt in ("verilog", "verilog_netlist"):
        if not top:
            raise SchematicError("top= (module name) is required for a Verilog netlist")
        return import_structural_verilog(pdk, path, top, name)
    raise SchematicError("fmt must be auto | spice | cdl | verilog | json")
