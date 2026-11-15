"""Minimal CDL/SPICE subcircuit reader (transistor-level views of library cells)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Device:
    name: str
    kind: str                # 'M' mosfet, 'X' subckt, 'R', 'C', ...
    nodes: list[str]
    model: str
    params: dict[str, str] = field(default_factory=dict)


@dataclass
class Subckt:
    name: str
    pins: list[str]
    devices: list[Device] = field(default_factory=list)
    pin_dirs: dict[str, str] = field(default_factory=dict)    # from *.PININFO: input / output / inout


_SUFFIX = (("MEG", 1e6), ("MIL", 25.4e-6), ("T", 1e12), ("G", 1e9), ("K", 1e3), ("M", 1e-3), ("U", 1e-6),
           ("N", 1e-9), ("P", 1e-12), ("F", 1e-15))


def spice_number(text) -> float | None:
    """'4.7K', '100', '1e-12', '0.5U' -> float; None if it is not a number."""
    import re
    m = re.fullmatch(r"\s*([-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)([A-Za-z]*)\s*", str(text))
    if not m:
        return None
    val, suf = float(m.group(1)), m.group(2).upper()
    for key, scale in _SUFFIX:
        if suf.startswith(key):
            return val * scale
    return val


_NODES = {"M": 4, "Q": 3, "J": 3}          # node count by element letter (default 2)
_DIRS = {"I": "input", "O": "output", "B": "inout"}


def _to_microns(value: str, scale: float) -> str:
    """A bare number is in units of `scale` metres (CDL *.SCALE); make it explicit."""
    try:
        return f"{float(value) * scale * 1e6:.6f}U"
    except ValueError:
        return value                        # has a unit suffix or is an expression


def load_cdl(path: str | Path, into: dict[str, Subckt] | None = None) -> dict[str, Subckt]:
    """Reads .SUBCKT (or .SUBCIRCUIT) blocks.  Understands the CDL control
    comments *.PININFO (pin directions) and *.SCALE (unit of bare dimensions),
    `+` continuation lines and `$` annotations at the end of device lines."""
    subs = into if into is not None else {}
    lines: list[str] = []
    scale = 1.0                             # *.SCALE METER (default) | MICRON
    for raw in Path(path).read_text(errors="replace").splitlines():
        s = raw.strip()
        up = s.upper()
        if up.startswith("*.SCALE"):
            scale = 1e-6 if "MICRON" in up else 1.0
            continue
        if up.startswith("*.PININFO"):
            lines.append(s)
            continue
        if not s or s.startswith("*") or s.startswith("$"):
            continue
        if s.startswith("+") and lines:
            lines[-1] += " " + s[1:]
        else:
            lines.append(s)
    cur: Subckt | None = None
    for s in lines:
        p = s.split()
        head = p[0].upper()
        if head.startswith(".SUBC"):
            cur = Subckt(p[1], [x for x in p[2:] if "=" not in x and x != "/"])
            subs[cur.name] = cur
        elif head.startswith(".ENDS"):
            cur = None
        elif head == "*.PININFO":
            if cur is not None:
                for item in p[1:]:
                    pin, _, d = item.rpartition(":")
                    if pin and d.upper() in _DIRS:
                        cur.pin_dirs[pin] = _DIRS[d.upper()]
        elif cur is not None and not head.startswith("."):
            toks = []
            for x in p[1:]:
                if x.startswith("$"):
                    m = x[2:-1] if x.startswith("$[") and x.endswith("]") else None
                    if m:
                        toks.append(m)      # $[model] names the device model
                    continue                # other $ annotations ($X=, $Y=, $SUB=...) are layout hints
                toks.append(x)
            params = dict(x.split("=", 1) for x in toks if "=" in x)
            pos = [x for x in toks if "=" not in x and x != "/"]
            kind = head[0]
            if kind == "X":
                nodes, model = pos[:-1], pos[-1] if pos else ""
            else:
                n = _NODES.get(kind, 2)
                nodes, rest = pos[:n], pos[n:]
                model = ""
                if kind in ("R", "C", "D", "L"):
                    # after the nodes: a model name and/or a bare value (resistance, capacitance, diode area)
                    for tok in rest:
                        if spice_number(tok) is not None and "value" not in params:
                            params["value"] = tok
                        elif not model:
                            model = tok
                else:
                    model = rest[0] if rest else ""
            if scale != 1.0 and kind == "M":
                params = {k: _to_microns(v, scale) if k.upper() in ("W", "L") else v for k, v in params.items()}
            cur.devices.append(Device(p[0], kind, nodes, model, params))
    return subs
