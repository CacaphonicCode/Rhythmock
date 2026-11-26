"""What sizes and models a device of a kit can have.

A simulation model describes a device only over the sizes it was measured
(and fitted) for; outside them the simulator's answer means nothing, or it
refuses. Limits of a MOS model, strongest first:

1. pdk.toml   [devices.<model>]   w = [min, max], l = [min, max] (microns),
              or sizes = [[W, L], ...] when only certain sizes exist;
2. the ranges the model files state: lmin / lmax / wmin / wmax of `.model`
   cards (a binned model has one card per range), also inside the subcircuit
   that wraps a model;
3. the kit's own rules: W cannot be below minWidth of the active layer, nor L
   below minWidth of poly ([lvs.devices] names the layers).

Where a kit states nothing, nothing is made up: only sizes that cannot exist
(zero, negative, off the manufacturing grid) are refused. Values in a model file
that are expressions are not evaluated; such a range counts as not stated.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from .cdl import spice_number
from .pdk import Pdk

_INC = re.compile(r"""^\.inc(?:lude)?\s+["']?([^"']+?)["']?\s*$""", re.I)
_LIB = re.compile(r"""^\.lib\s+(?:["']([^"']+)["']|(\S+))(?:\s+(\S+))?\s*$""", re.I)
_RANGE = ("lmin", "lmax", "wmin", "wmax")
EPS = 1e-6                  # um


def _logical_lines(path: Path):
    cur = None
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = raw.strip()
        if not s or s[0] in "*$;":
            continue
        if s.startswith("+"):
            if cur is not None:
                cur += " " + s[1:]
            continue
        if cur is not None:
            yield cur
        cur = s
    if cur is not None:
        yield cur


def _um(text: str) -> float | None:
    v = spice_number(text)
    return None if v is None else round(v * 1e6, 9)


def _model_card(line: str):
    """(name, type, bin or None) of a `.model` line."""
    text = re.sub(r"[()]", " ", line)
    text = re.sub(r"\s*=\s*", "=", text)
    toks = text.split()
    if len(toks) < 3:
        return None
    rng = {}
    for t in toks[3:]:
        k, _, v = t.partition("=")
        if k.lower() in _RANGE and v:
            rng[k.lower()] = _um(v)
    full = all(rng.get(k) is not None for k in _RANGE)
    return toks[1], toks[2].lower(), rng if full else None


def scan_models(pdk: Pdk) -> dict[str, dict]:
    """Every model and subcircuit of the kit's model files: NAME -> {name, kind, bins,
    params, nodes}. kind is the model's type (nmos, pmos, r, ...) or "subckt"; bins are
    the stated size ranges in microns, empty when the files state none."""
    if "_device_models" not in pdk.__dict__:
        reader = _ModelFiles()
        spice = pdk.cfg.get("spice", {})
        for f in spice.get("models", []):
            reader.read(pdk.dir / f, None)
        for entry in spice.get("model_libs", []):
            reader.read(pdk.dir / entry[0], entry[1])
        pdk.__dict__["_device_models"] = reader.result()
    return pdk.__dict__["_device_models"]


class _ModelFiles:
    """Reads SPICE model files: .include, .lib sections, .subckt (with the parameters they
    take and the transistor model inside), .model cards with their size ranges."""

    def __init__(self):
        self.out: dict[str, dict] = {}
        self.seen: set = set()
        self.uses: dict[str, str] = {}         # subcircuit -> the model of the transistor in it

    def result(self) -> dict[str, dict]:
        for name, inner in self.uses.items():   # a subcircuit is measured where the model in it is
            if not self.out[name]["bins"] and inner in self.out:
                self.out[name]["bins"] = list(self.out[inner]["bins"])
        return self.out

    def _note(self, name, kind, rng):
        e = self.out.setdefault(name.upper(), {"name": name, "kind": kind, "bins": [], "params": set(), "nodes": 0})
        if kind == "subckt":                    # a subcircuit may have the name of the model it wraps
            e["kind"] = kind
        if rng and rng not in e["bins"]:
            e["bins"].append(rng)

    def read(self, path: Path, section: str | None, depth: int = 0):
        """One file; with a section, only the lines between `.lib SECTION` and `.endl`."""
        path = path.resolve()
        if (path, section) in self.seen or depth > 40 or not path.is_file():
            return
        self.seen.add((path, section))
        active = section is None
        sub = None                              # the subcircuit being read
        for s in _logical_lines(path):
            low = s.lower()
            if low.startswith(".endl"):
                if section is not None:
                    active = False
                continue
            m = _LIB.match(s)
            if m:
                fname, sec = m.group(1) or m.group(2), m.group(3)
                if sec is None:                 # `.lib NAME` opens a section
                    if section is not None:
                        active = fname.lower() == section.lower()
                elif active:                    # `.lib FILE SECTION` reads one of another file
                    self.read(path.parent / fname, sec, depth + 1)
                continue
            if not active:
                continue
            m = _INC.match(s)
            if m:
                self.read(path.parent / m.group(1), None, depth + 1)
            elif low.startswith(".subckt"):
                sub = self._subckt(s) or sub
            elif low.startswith(".ends"):
                sub = None
            elif sub is not None and low.startswith(".param"):      # some kits declare them in the body
                self.out[sub.upper()]["params"] |= {k.lower() for k in re.findall(r"([A-Za-z_]\w*)\s*=", s)}
            elif sub is not None and low[0] == "m" and len(s.split()) > 5:
                self.uses.setdefault(sub.upper(), s.split()[5].upper())
            elif low.startswith(".model"):
                self._model(s, sub)

    def _subckt(self, line: str) -> str | None:
        toks = line.split()
        if len(toks) < 2:
            return None
        sub = toks[1]
        self._note(sub, "subckt", None)
        rest = [t for t in re.sub(r"\s*=\s*", "=", line).split()[2:] if t.lower() != "params:"]
        e = self.out[sub.upper()]
        e["params"] |= {t.split("=")[0].lower() for t in rest if "=" in t}
        e["nodes"] = e["nodes"] or sum("=" not in t for t in rest)
        return sub

    def _model(self, line: str, sub: str | None):
        card = _model_card(line)
        if not card:
            return
        name, kind, rng = card
        if sub is not None:                     # a model private to a subcircuit states the subcircuit's range
            if rng and kind in ("nmos", "pmos"):
                self._note(sub, "subckt", rng)
            return
        base, _, k = name.rpartition(".")
        if base and k.isdigit():                # nch.3 is a range of the binned model nch
            name = base
        self._note(name, kind, rng)


def _settings(pdk: Pdk, model: str) -> dict:
    for name, t in (pdk.cfg.get("devices") or {}).items():
        if name.upper() == model.upper() and isinstance(t, dict):
            return t
    return {}


def known_models(pdk: Pdk) -> dict[str, str]:
    """NAME -> the name as the kit writes it, from everything the kit says about devices."""
    cfg = (pdk.lvs_cfg or {}).get("devices") or {}
    names = [cfg[k] for k in ("nmos", "pmos") if cfg.get(k)]
    for k in ("nmos_aliases", "pmos_aliases"):
        names += cfg.get(k) or []
    for kind in ("mos", "resistor", "diode", "capacitor"):
        for spec in cfg.get(kind) or []:
            names += [spec.get("model")] + list(spec.get("aliases") or [])
    names += list(pdk.cfg.get("devices") or {})
    for m in ((pdk.cfg.get("pcells") or {}).get("cells") or {}).values():
        v = m.get("model")
        names += [x for k, x in v.items() if k != "param"] if isinstance(v, dict) else [v]
    names += [m["name"] for m in scan_models(pdk).values()]
    for sub in pdk.cdl.values():
        names += [d.model for d in sub.devices if d.kind != "X"]
    return {n.upper(): n for n in reversed([n for n in names if n])}


def _first(v):
    return v if isinstance(v, str) else (v[0] if v else None)


def limits(pdk: Pdk, model: str) -> dict:
    """{w_min, w_max, l_min, l_max (microns or None), sizes, bins, source} of a MOS model."""
    out = {"w_min": None, "w_max": None, "l_min": None, "l_max": None, "sizes": None, "bins": None, "source": ""}
    t = _settings(pdk, model)
    if t.get("sizes") or t.get("w") or t.get("l"):
        if t.get("sizes"):
            out["sizes"] = [[float(w), float(l)] for w, l in t["sizes"]]
        for k in "wl":
            if t.get(k):
                out[f"{k}_min"], out[f"{k}_max"] = float(t[k][0]), float(t[k][1])
        out["source"] = f"pdk.toml [devices.{model}]"
        return out
    bins = scan_models(pdk).get(model.upper(), {}).get("bins")
    if bins:
        out.update(bins=[dict(b) for b in bins], source="the size ranges in the kit's model file",
                   w_min=min(b["wmin"] for b in bins), w_max=max(b["wmax"] for b in bins),
                   l_min=min(b["lmin"] for b in bins), l_max=max(b["lmax"] for b in bins))
        return out
    cfg = (pdk.lvs_cfg or {}).get("devices") or {}
    src = []
    for k, role in (("w", "active"), ("l", "poly")):
        layer = _first(cfg.get(role))
        v = pdk.rule_value("minWidth", layer) if layer else None
        if v is not None:
            out[f"{k}_min"] = float(v)
            src.append(f"{k.upper()}: minWidth({layer})")
    out["source"] = "the kit's rules (" + ", ".join(src) + ")" if src else "none stated by the kit"
    return out


def _bad_number(v) -> bool:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return True
    return not math.isfinite(v) or v <= 0


def outside(pdk: Pdk, model: str, w: float, l: float) -> str | None:
    """Why a size is outside what the model covers, or None."""
    lim = limits(pdk, model)
    size = f"W={w:g} L={l:g} um"
    if lim["sizes"] is not None:
        if any(abs(w - a) < EPS and abs(l - b) < EPS for a, b in lim["sizes"]):
            return None
        shown = ", ".join(f"{a:g}/{b:g}" for a, b in lim["sizes"][:20])
        return f"{size} is not one of the sizes {model} exists in (W/L): {shown} ({lim['source']})"
    for k, v in (("w", w), ("l", l)):
        lo, hi = lim[f"{k}_min"], lim[f"{k}_max"]
        if (lo is not None and v < lo - EPS) or (hi is not None and v > hi + EPS):
            rng = f"{lo:g} or more" if hi is None else f"{lo:g} to {hi:g}"
            return f"{size}: {k.upper()} of {model} must be {rng} um ({lim['source']})"
    if lim["bins"] and not any(b["wmin"] - EPS <= w <= b["wmax"] + EPS and b["lmin"] - EPS <= l <= b["lmax"] + EPS
                               for b in lim["bins"]):
        return f"{size}: no size range of {model} covers it ({lim['source']})"
    return None


def problem(pdk: Pdk, model: str, w, l) -> str | None:
    """Why a MOS device of this model and size cannot be, or None."""
    for k, v in (("W", w), ("L", l)):
        try:
            float(v)
        except (TypeError, ValueError):
            return f"{k} must be a number of microns, got {v!r}"
        if _bad_number(v):
            return f"{k} must be a positive number of microns, got {v}"
    w, l = float(w), float(l)
    known = known_models(pdk)
    if known and str(model).upper() not in known:
        return f"unknown model '{model}'; this kit's models: {_some(known)}"
    why = outside(pdk, model, w, l)
    if why:
        return why
    g = pdk.mfg_grid
    for k, v in (("W", w), ("L", l)):
        if g and abs(v / g - round(v / g)) * g > EPS:
            return f"{k}={v:g} um is not a multiple of the manufacturing grid ({g:g} um), so it cannot be drawn"
    return None


def element_problem(value) -> str | None:
    """Why an R, C or D element cannot be, or None. Its model name is not checked: netlists name
    models of elements a kit does not describe, and LVS lists those as not compared."""
    if value is not None and _bad_number(value):
        return f"the value must be a positive number, got {value}"
    return None


def _some(known: dict) -> str:
    names = sorted(set(known.values()))
    return ", ".join(names[:30]) + (f" and {len(names) - 30} more" if len(names) > 30 else "")


def simulated_outside(pdk: Pdk, devices: list[tuple]) -> list[str]:
    """Devices of a simulation that are outside what their model covers, in words."""
    from .netlist_import import spice_length_um
    out = []
    for kind, name, _nodes, model, params in devices:
        if kind != "M":
            continue
        par = {k.upper(): v for k, v in params.items()}
        try:
            why = outside(pdk, model, spice_length_um(par.get("W", "0")), spice_length_um(par.get("L", "0")))
        except Exception:           # a size written as an expression: nothing to compare
            continue
        if why:
            out.append(f"{name}: {why}")
    return out
