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


def load_cdl(path: str | Path, into: dict[str, Subckt] | None = None) -> dict[str, Subckt]:
    subs = into if into is not None else {}
    lines: list[str] = []
    for raw in Path(path).read_text(errors="replace").splitlines():
        s = raw.strip()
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
        if head == ".SUBCKT":
            cur = Subckt(p[1], [x for x in p[2:] if "=" not in x])
            subs[cur.name] = cur
        elif head == ".ENDS":
            cur = None
        elif cur is not None and not head.startswith("."):
            params = dict(x.split("=", 1) for x in p[1:] if "=" in x)
            pos = [x for x in p[1:] if "=" not in x and x != "/"]
            kind = head[0]
            if kind == "M":
                nodes, model = pos[:4], pos[4] if len(pos) > 4 else ""
            elif kind == "X":
                nodes, model = pos[:-1], pos[-1]
            else:
                nodes, model = pos[:2], pos[2] if len(pos) > 2 else ""
            cur.devices.append(Device(p[0], kind, nodes, model, params))
    return subs
