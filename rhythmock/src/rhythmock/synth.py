"""Verilog -> schematic using Yosys (conventional logic synthesis).

Uses a native `yosys` binary if one is on PATH, otherwise the pip-installed
WebAssembly build (yowasp-yosys).  The design is flattened and mapped onto
the PDK's Liberty library; the result is a Schematic of library cells.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .pdk import Pdk
from .schematic import Schematic


class SynthError(Exception):
    pass


def yosys_command(script_name: str, quiet: bool = True) -> list[str]:
    """The command that runs a Yosys script (in its folder). The pip package is the
    supported Yosys; a native `yosys` is only the fallback when it is not installed (a
    distribution's yosys can be years older)."""
    flags = (["-q"] if quiet else []) + ["-s", script_name]
    if importlib.util.find_spec("yowasp_yosys") is not None:
        return [sys.executable, "-c", "import sys,yowasp_yosys; sys.exit(yowasp_yosys.run_yosys(sys.argv[1:]))", *flags]
    if shutil.which("yosys"):
        return [shutil.which("yosys"), *flags]
    raise SynthError("no Yosys found: pip install yowasp-yosys (or put a native yosys on PATH)")


def _run_yosys(script: Path, cwd: Path) -> str:
    cmd = yosys_command(script.name)
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    log = (p.stdout + p.stderr).strip()
    if p.returncode != 0:
        raise SynthError(f"yosys failed:\n{log[-3000:]}")
    return log


def _param_value(name: str, v) -> str:
    """A parameter value as Yosys takes it: an integer, or a quoted string."""
    if not re.fullmatch(r"[A-Za-z_]\w*", str(name)):
        raise SynthError(f"bad parameter name {name!r}")
    if isinstance(v, bool) or not isinstance(v, (int, str)):
        raise SynthError(f"parameter {name}: give an integer or a string, not {v!r}")
    if isinstance(v, int) or re.fullmatch(r"-?\d+", v):
        return str(int(v))
    if re.fullmatch(r"\d*'[sS]?[bodhBODH][0-9a-fA-F_xXzZ]+", v):     # a sized literal such as 4'b1010
        return v
    if '"' in v or "\n" in v:
        raise SynthError(f"parameter {name}: unsupported value {v!r}")
    return f'"{v}"'


def synthesize(pdk: Pdk, verilog: str | Path, top: str, is_source_text: bool = False,
               extra_passes: list[str] | None = None, parameters: dict | None = None) -> Schematic:
    """parameters: {NAME: value} overrides of the top module's parameters."""
    if pdk.liberty is None:
        raise SynthError("PDK has no liberty file ([files].liberty in pdk.toml)")
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        if is_source_text:
            (tdp / "design.v").write_text(str(verilog))
            src_name = "<inline>"
        else:
            vp = Path(verilog)
            if not vp.exists():
                raise SynthError(f"verilog file not found: {vp}")
            shutil.copy(vp, tdp / "design.v")
            src_name = str(vp)
        shutil.copy(pdk.liberty, tdp / "cells.lib")
        dont = " ".join(f"-dont_use {c}" for c in pdk.stdcell.get("dont_use", []))
        hi, lo = pdk.stdcell.get("tie_high"), pdk.stdcell.get("tie_low")
        chparam = "".join(f" -chparam {k} {_param_value(k, v)}" for k, v in (parameters or {}).items())
        s = ["read_verilog -sv design.v", f"hierarchy -check -top {top}{chparam}", f"synth -top {top} -flatten",
             f"dfflibmap -liberty cells.lib {dont}", f"abc -liberty cells.lib {dont}"]
        if hi and lo:
            s.append(f"hilomap -hicell {hi[0]} {hi[1]} -locell {lo[0]} {lo[1]}")
        s += (extra_passes or []) + ["opt_clean -purge", "write_json out.json"]
        (tdp / "synth.ys").write_text("\n".join(s) + "\n")
        _run_yosys(tdp / "synth.ys", tdp)
        data = json.loads((tdp / "out.json").read_text())
    if top not in data["modules"]:
        raise SynthError(f"top module '{top}' not produced; modules: {list(data['modules'])}")
    src = {"verilog": src_name, "script": s}
    if parameters:
        src["parameters"] = dict(parameters)
    return schematic_from_yosys(pdk, data["modules"][top], top, src)


def schematic_from_yosys(pdk: Pdk, mod: dict, top: str, source: dict | None = None) -> Schematic:
    sch = Schematic(pdk, top)
    sch.source = source or {}
    bitname: dict = {}
    for pname, p in mod["ports"].items():
        wide = len(p["bits"]) > 1
        for k, b in enumerate(p["bits"]):
            name = f"{pname}[{k + p.get('offset', 0)}]" if wide else pname
            if isinstance(b, str):
                raise SynthError(f"port bit {name} is tied to constant {b}; not supported without tie cells")
            bitname.setdefault(b, name)
            sch.add_port(name, p["direction"], bitname[b])
    for nname, n in sorted(mod.get("netnames", {}).items()):
        if n.get("hide_name"):
            continue
        wide = len(n["bits"]) > 1
        for k, b in enumerate(n["bits"]):
            if not isinstance(b, str):
                bitname.setdefault(b, f"{nname}[{k}]" if wide else nname)
    unmapped = sorted({c["type"] for c in mod["cells"].values() if c["type"] not in pdk.lef.macros})
    if unmapped:
        raise SynthError(f"synthesis left cells that are not in the library: {unmapped}")
    order = sorted(mod["cells"].items(), key=lambda kv: (kv[1]["type"], kv[0]))
    for k, (cname, c) in enumerate(order, 1):
        conns = {}
        for pin, bits in c["connections"].items():
            b = bits[0]
            if isinstance(b, str):
                raise SynthError(f"cell {cname} pin {pin} tied to constant '{b}' (no tie cells configured)")
            conns[pin] = bitname.setdefault(b, f"n{b}")
        sch.add_instance(f"U{k}", c["type"], conns)
    return sch
