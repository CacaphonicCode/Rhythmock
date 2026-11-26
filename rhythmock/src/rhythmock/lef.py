"""Minimal LEF reader: macros (size, pins, obstructions), sites, layer info."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class LefPin:
    name: str
    direction: str = "INOUT"
    use: str = "SIGNAL"
    shapes: list[tuple[str, list[tuple[float, float]]]] = field(default_factory=list)  # (layer, polygon pts)


@dataclass
class LefMacro:
    name: str
    cls: str = ""
    width: float = 0.0
    height: float = 0.0
    site: str = ""
    pins: dict[str, LefPin] = field(default_factory=dict)
    obs: list[tuple[str, list[tuple[float, float]]]] = field(default_factory=list)


@dataclass
class LefData:
    macros: dict[str, LefMacro] = field(default_factory=dict)
    sites: dict[str, tuple[float, float]] = field(default_factory=dict)
    layers: dict[str, dict] = field(default_factory=dict)
    mfg_grid: float | None = None
    vias: dict[str, list[tuple[str, list[float]]]] = field(default_factory=dict)   # VIA name -> [(layer, rect)]


def _tokens(text: str):
    for line in text.splitlines():
        line = line.split("#")[0]
        yield from line.replace(";", " ; ").split()


def load_lef(path: str | Path, into: LefData | None = None) -> LefData:
    lef = into or LefData()
    tok = list(_tokens(Path(path).read_text(errors="replace")))
    n = len(tok)
    i = 0
    stack: list[tuple[str, str]] = []
    macro: LefMacro | None = None
    pin: LefPin | None = None
    layer_props: dict | None = None
    cur_layer = ""
    origin = (0.0, 0.0)
    named_top = {"MACRO", "SITE", "LAYER", "VIA", "VIARULE", "NONDEFAULTRULE"}
    unnamed_top = {"UNITS", "PROPERTYDEFINITIONS", "SPACING"}

    def stmt(start: int) -> tuple[list[str], int]:
        j = start
        while j < n and tok[j] != ";":
            j += 1
        return tok[start:j], j + 1

    while i < n:
        t = tok[i]
        ctx = stack[-1][0] if stack else ""
        if t == "END":
            if not stack:
                break  # END LIBRARY
            kind, name = stack.pop()
            i += 2 if (name and i + 1 < n and tok[i + 1] == name) or kind in unnamed_top else 1
            if kind == "MACRO":
                macro = None
            elif kind == "PIN":
                pin = None
            elif kind == "LAYER":
                layer_props = None
            continue
        if not stack and t in named_top:
            name = tok[i + 1]
            stack.append((t, name))
            i += 2
            if t == "MACRO":
                macro = lef.macros[name] = LefMacro(name)
                origin = (0.0, 0.0)
            elif t == "LAYER":
                layer_props = lef.layers.setdefault(name, {})
            elif t == "VIA":
                lef.vias[name] = []
            continue
        if not stack and t in unnamed_top:
            stack.append((t, ""))
            i += 1
            continue
        if ctx == "MACRO" and t == "PIN":
            pin = macro.pins[tok[i + 1]] = LefPin(tok[i + 1])
            stack.append(("PIN", tok[i + 1]))
            i += 2
            continue
        if ctx == "MACRO" and t == "OBS":
            stack.append(("OBS", ""))
            i += 1
            continue
        if ctx == "PIN" and t == "PORT":
            stack.append(("PORT", ""))
            i += 1
            continue
        s, i = stmt(i)
        if not s:
            continue
        k = s[0]
        if not stack:
            if k == "MANUFACTURINGGRID":
                lef.mfg_grid = float(s[1])
        elif ctx == "VIA":
            if k in ("DEFAULT", "GENERATE") and len(s) > 1:      # "VIA name DEFAULT" runs into the first statement
                s = s[1:]
                k = s[0]
            if k == "LAYER":
                cur_layer = s[1]
            elif k == "RECT" and len(s) >= 5:
                try:
                    lef.vias[stack[-1][1]].append((cur_layer, [float(x) for x in s[1:5]]))
                except ValueError:
                    pass
        elif ctx == "SITE":
            if k == "SIZE":
                lef.sites[stack[-1][1]] = (float(s[1]), float(s[3]))
        elif ctx == "LAYER" and layer_props is not None:
            if k in ("TYPE", "DIRECTION"):
                layer_props[k.lower()] = s[1]
            elif k == "CAPACITANCE" and len(s) >= 3 and s[1] == "CPERSQDIST":
                layer_props["cpersqdist"] = float(s[2])            # pF per um2
            elif k == "EDGECAPACITANCE" and len(s) >= 2:
                layer_props["edgecapacitance"] = float(s[1])       # pF per um
            elif k == "RESISTANCE" and len(s) >= 3 and s[1] == "RPERSQ":
                layer_props["rpersq"] = float(s[2])                # ohms per square
            elif k == "RESISTANCE" and len(s) >= 2 and s[1] != "RPERSQ":
                try:
                    layer_props["resistance"] = float(s[1])        # a cut layer: ohms per cut
                except ValueError:
                    pass
            elif k in ("PITCH", "WIDTH", "OFFSET") and len(s) >= 2:
                try:
                    layer_props[k.lower()] = [float(x) for x in s[1:]]
                except ValueError:
                    pass
        elif ctx == "MACRO":
            if k == "SIZE":
                macro.width, macro.height = float(s[1]), float(s[3])
            elif k == "CLASS":
                macro.cls = " ".join(s[1:])
            elif k == "SITE":
                macro.site = s[1]
            elif k == "ORIGIN":
                origin = (float(s[1]), float(s[2]))
        elif ctx == "PIN" and pin is not None:
            if k == "DIRECTION":
                pin.direction = s[1]
            elif k == "USE":
                pin.use = s[1].upper()
        elif ctx in ("PORT", "OBS"):
            if k == "LAYER":
                cur_layer = s[1]
            elif k in ("RECT", "POLYGON"):
                nums = [float(x) for x in s[1:] if x.replace(".", "").replace("-", "").replace("e", "").isdigit()]
                if k == "RECT" and len(nums) >= 4:
                    x1, y1, x2, y2 = nums[:4]
                    pts = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
                else:
                    pts = list(zip(nums[0::2], nums[1::2]))
                pts = [(x + origin[0], y + origin[1]) for x, y in pts]
                (pin.shapes if ctx == "PORT" else macro.obs).append((cur_layer, pts))
    return lef
