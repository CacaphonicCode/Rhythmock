"""Parametric cells: devices that a kit's own program draws from a few parameters.

In a proper kit such a device is placed, not drawn: its simulation model was
measured on exactly the shapes the kit's program makes, so only the parameters
may be chosen. A kit's program is KLayout Python code in its
`parametric_cells/` folder (a `pya.Library` with PCells, as KLayout kits ship
it); `pcell_worker.py` runs it in a process of its own.

pdk.toml:

    [pcells]
    modules      = ["cells"]     # Python modules in parametric_cells/ (default: all of them)
    python       = ""            # another Python with packages the cells need (default: rhythmock's)
    timeout_s    = 60
    env          = { OPTION = "C" }   # environment variables the kit's program reads (added to rhythmock's)
    only         = false         # true: transistors may come from the kit's cells only
    import_names = ["nmos_*"]    # cells of imported layouts that are the kit's devices, kept whole

    [pcells.cells.nmos]          # what a cell is; without it the cell can be placed but is not simulated
    device = "mos"               # "none": no device (a guard ring), nothing to compare
    model  = "nch"               # or { param = "volt", "3.3V" = "nch", "5V" = "nch_5" }
    w = "w"  l = "l"  nf = "nf"  # the parameters that are width, length (um) and number of fingers
    w_is   = "finger"            # what w means: the width of one finger, or of all ("total")
    [pcells.cells.nmos.allowed]  # what may be chosen, if less than the cell itself allows
    l  = [0.28, 0.5]             # a list of values
    nf = { min = 1, max = 8 }    # or a range

A variant (a cell with parameters) is refused when
* a parameter is unknown, read-only, of the wrong type or not among the allowed values;
* the cell's program would silently correct a parameter (many do): it must be asked for
  what it will draw;
* the size is outside what the device's model was measured for (devicelimits.py);
* the transistors measured in the shapes it drew are not the ones the parameters say.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

import klayout.db as kdb

WORKER = Path(__file__).with_name("pcell_worker.py")
EPS = 1e-6


class PcellError(Exception):
    pass


class _Worker:
    """The running kit program; restarted when it dies or hangs."""

    def __init__(self, folder: Path, modules: list[str], python: str, timeout: float, env: dict | None = None):
        self.args = [python or sys.executable, "-I", str(WORKER), str(folder), *modules]
        self.env = {**os.environ, **{str(k): str(v) for k, v in (env or {}).items()}} if env else None
        self.timeout = timeout
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.listing: dict | None = None
        self.said: list[str] = []

    def _start(self):
        try:
            self.proc = subprocess.Popen(self.args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, text=True, encoding="utf-8", env=self.env)
        except OSError as e:
            raise PcellError(f"the kit's parametric-cell program could not be started: {e}") from None
        self.answers: queue.Queue = queue.Queue()
        proc, answers, said = self.proc, self.answers, self.said

        def pump():
            for line in proc.stdout:
                answers.put(line)
            answers.put(None)

        def keep():
            for line in proc.stderr:
                said.append(line.rstrip())
                del said[:-40]
        threading.Thread(target=pump, daemon=True).start()
        threading.Thread(target=keep, daemon=True).start()
        first = self._answer()
        if not first["ok"]:
            self.stop()
            raise PcellError(f"the kit's parametric cells do not load: {first['error']}")
        self.listing = first["cells"]

    def _answer(self) -> dict:
        try:
            line = self.answers.get(timeout=self.timeout)
        except queue.Empty:
            self.stop()
            raise PcellError(f"the kit's parametric-cell program did not answer within {self.timeout:g} s "
                             "(pdk.toml [pcells] timeout_s)") from None
        if line is None:
            self.stop()
            last = "; ".join(self.said[-3:])
            raise PcellError("the kit's parametric-cell program stopped" + (f": {last}" if last else ""))
        return json.loads(line)

    def stop(self):
        p, self.proc = self.proc, None
        if p is not None:
            p.kill()
            p.wait()
            for f in (p.stdin, p.stdout, p.stderr):
                try:
                    f.close()
                except OSError:
                    pass

    def call(self, **req) -> dict:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            if req["cmd"] == "list":
                return {"ok": True, "cells": self.listing}
            try:
                self.proc.stdin.write(json.dumps(req) + "\n")
                self.proc.stdin.flush()
            except OSError:
                self.stop()
                raise PcellError("the kit's parametric-cell program stopped") from None
            res = self._answer()
        if not res["ok"]:
            raise PcellError(res["error"].split("\n")[0])
        return res


def _same(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(a - b) < EPS
    return a == b and isinstance(a, bool) == isinstance(b, bool)


class Pcells:
    def __init__(self, pdk):
        self.pdk = pdk
        self.cfg = pdk.cfg.get("pcells") or {}
        self.folder = pdk.dir / "parametric_cells"
        self.worker = _Worker(self.folder, list(self.cfg.get("modules") or []), str(self.cfg.get("python") or ""),
                              float(self.cfg.get("timeout_s", 60)), dict(self.cfg.get("env") or {}))
        self._variants: dict[str, dict] = {}
        self._lock = threading.RLock()

    # ------------------------------------------------------------ what there is
    def cells(self) -> dict:
        return self.worker.call(cmd="list")["cells"]

    def has(self, cell: str) -> bool:
        return cell in self.cells()

    def mapping(self, cell: str) -> dict | None:
        m = (self.cfg.get("cells") or {}).get(cell)
        return m if m and m.get("device") else None

    def models(self) -> list[str]:
        """Every transistor model a parametric cell of this kit can be."""
        out = []
        for m in (self.cfg.get("cells") or {}).values():
            v = m.get("model")
            out += [x for k, x in v.items() if k != "param"] if isinstance(v, dict) else [v]
        return [x for x in out if x]

    def describe(self, cell: str) -> dict:
        c = self._known(cell)
        m = self.mapping(cell)
        out = {"cell": cell, "library": c["library"],
               "params": [{k: v for k, v in p.items() if k != "hidden" and v not in ("", [])}
                          for p in c["params"] if not p["hidden"]]}
        allowed = ((self.cfg.get("cells") or {}).get(cell) or {}).get("allowed") or {}
        for p in out["params"]:
            if p["name"] in allowed:
                p["allowed"] = allowed[p["name"]]
        if m:
            from .devicelimits import limits
            models = m["model"]
            models = [models] if isinstance(models, str) else [v for k, v in models.items() if k != "param"]
            out["device"] = {k: m[k] for k in ("device", "model", "w", "l", "nf", "w_is") if k in m}
            out["measured_sizes"] = {n: {k: v for k, v in limits(self.pdk, n).items() if v is not None} for n in models}
        else:
            out["device"] = None
            out["note"] = ("this kit's pdk.toml does not say what device this cell is ([pcells.cells." + cell +
                           "]): it can be placed, but LVS and simulation do not know it")
        return out

    def _known(self, cell: str) -> dict:
        cells = self.cells()
        if cell not in cells:
            raise PcellError(f"no parametric cell '{cell}' in this kit; there are: {', '.join(sorted(cells))}")
        return cells[cell]

    # ------------------------------------------------------------ variants
    def _check(self, cell: str, params: dict) -> dict:
        decl = {p["name"]: p for p in self._known(cell)["params"]}
        allowed = ((self.cfg.get("cells") or {}).get(cell) or {}).get("allowed") or {}
        out = {}
        for k, v in (params or {}).items():
            p = decl.get(k)
            if p is None:
                raise PcellError(f"{cell} has no parameter '{k}'; it has: "
                                 f"{', '.join(n for n, q in decl.items() if not q['readonly'] and not q['hidden'])}")
            if p["readonly"]:
                raise PcellError(f"parameter '{k}' of {cell} is computed by the cell and cannot be set")
            kind = p["type"]
            if kind in ("number", "integer"):
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                    raise PcellError(f"parameter '{k}' of {cell} must be a number, got {v!r}")
                if kind == "integer":
                    if v != int(v):
                        raise PcellError(f"parameter '{k}' of {cell} must be a whole number, got {v}")
                    v = int(v)
                else:
                    v = round(float(v), 9)              # 0.6000000000000001 in a file is 0.6
            elif kind == "boolean":
                if v in (0, 1) and not isinstance(v, float):       # kits often declare default=0 (KLayout accepts it)
                    v = bool(v)
                if not isinstance(v, bool):
                    raise PcellError(f"parameter '{k}' of {cell} must be true or false, got {v!r}")
            elif kind in ("layer", "other"):
                raise PcellError(f"parameter '{k}' of {cell} has a kind rhythmock cannot set")
            if p["choices"] and not any(_same(v, c["value"]) for c in p["choices"]):
                raise PcellError(f"parameter '{k}' of {cell} must be one of "
                                 f"{', '.join(str(c['value']) for c in p['choices'])}, got {v!r}")
            if k in allowed:
                a = allowed[k]
                if isinstance(a, dict):
                    if ("min" in a and v < a["min"] - EPS) or ("max" in a and v > a["max"] + EPS):
                        raise PcellError(f"parameter '{k}' of {cell} must be from {a.get('min', '-')} to "
                                         f"{a.get('max', '-')} in this kit, got {v}")
                elif not any(_same(v, x) for x in a):
                    raise PcellError(f"parameter '{k}' of {cell} must be one of {', '.join(map(str, a))} "
                                     f"in this kit, got {v}")
            out[k] = v
        return out

    def _device(self, cell: str, params: dict) -> dict | None:
        """{model, w (of one finger), l, nf} of a variant, from its parameters."""
        m = self.mapping(cell)
        if not m or m["device"] != "mos":
            return None
        model = m["model"]
        if isinstance(model, dict):
            v = str(params.get(model["param"]))
            if v not in model:
                raise PcellError(f"pdk.toml [pcells.cells.{cell}] model says nothing about {model['param']} = {v}")
            model = model[v]
        nf = int(params.get(m["nf"], 1)) if m.get("nf") else 1
        w = float(params[m["w"]])
        return {"model": model, "w": round(w / nf if m.get("w_is") == "total" else w, 6),
                "l": round(float(params[m["l"]]), 6), "nf": nf}

    def variant(self, cell: str, params: dict | None = None) -> dict:
        """The cell with these parameters, made by the kit's program:
        {name, cell, params (all of them), device, shape (hash of its geometry)}. Its
        geometry is then a cell of that name in pdk.lib_layout."""
        params = self._check(cell, params or {})
        key = json.dumps([cell, params], sort_keys=True)
        with self._lock:
            if key in self._variants:
                return self._variants[key]
            res = self.worker.call(cmd="make", cell=cell, params=params, dbu=self.pdk.dbu)
            eff = res["effective"]
            for k, v in params.items():
                if k in eff and not _same(v, eff[k]):
                    raise PcellError(f"{cell} cannot have {k} = {v}: its program would draw {eff[k]} instead. "
                                     f"Ask for {k} = {eff[k]}, or another allowed value")
            decl = {p["name"]: p for p in self._known(cell)["params"]}
            full = {k: round(v, 9) if isinstance(v, float) else v for k, v in eff.items() if not decl[k]["readonly"] and not decl[k]["hidden"]
                    and decl[k]["type"] not in ("layer", "other")}
            self._check(cell, full)                 # the kit's defaults must be allowed, too
            device = self._device(cell, full)
            if device:
                from .devicelimits import problem
                why = problem(self.pdk, device["model"], device["w"], device["l"])
                if why:
                    raise PcellError(f"{cell}: {why}")
            shape = hashlib.sha1(json.dumps([res["shapes"], self.pdk.dbu], sort_keys=True).encode()).hexdigest()[:12]
            name = f"{cell}${hashlib.sha1(json.dumps([cell, full, shape], sort_keys=True).encode()).hexdigest()[:8]}"
            v = {"name": name, "cell": cell, "params": full, "device": device, "shape": shape}
            self._register(name, res["shapes"])
            if device:
                try:
                    self._measure(v)
                except PcellError:
                    self.pdk.lib_layout.delete_cell(self.pdk.lib_layout.cell(name).cell_index())
                    raise
            self._variants[key] = v
            self._variants[json.dumps([cell, full], sort_keys=True)] = v
            return v

    def _register(self, name: str, shapes: dict):
        lib = self.pdk.lib_layout
        if lib.cell(name) is not None:
            return
        c = lib.create_cell(name)
        for key, polys in shapes.items():
            g, d = key.split("/")
            s = c.shapes(lib.layer(int(g), int(d)))
            for pts in polys:
                s.insert(kdb.Polygon([kdb.Point(x, y) for x, y in pts]))

    def _measure(self, v: dict):
        """The transistors in the shapes must be what the parameters say."""
        from .lvs_devices import DeviceLvsError, cell_devices
        try:
            found = cell_devices(self.pdk, v["name"])
        except DeviceLvsError:
            return                              # this kit describes no device extraction
        d = v["device"]
        want = [(d["model"], d["w"], d["l"])] * d["nf"]
        got = sorted((m, round(w, 4), round(l, 4)) for m, w, l in found)
        ok = len(got) == len(want) and all(g[0].upper() == x[0].upper() and abs(g[1] - x[1]) < 1e-3 and abs(g[2] - x[2]) < 1e-3
                                           for g, x in zip(got, want))
        if not ok:
            raise PcellError(f"{v['cell']} with these parameters should be {d['nf']} x {d['model']} W={d['w']:g} "
                             f"L={d['l']:g} um, but the shapes its program drew hold "
                             f"{', '.join(f'{m} W={w:g} L={l:g}' for m, w, l in got) or 'no transistor'}")

    # ------------------------------------------------------------ imports
    def recorded_in(self, path: str | Path) -> dict:
        """Cells of a layout file that KLayout recorded as parametric cells of this kit."""
        return self.worker.call(cmd="read", path=str(path))["found"]


def of(pdk) -> Pcells | None:
    """The kit's parametric cells, or None when it has none."""
    if "_pcells" not in pdk.__dict__:
        f = pdk.dir / "parametric_cells"
        has = f.is_dir() and any(p.suffix == ".py" or (p.is_dir() and (p / "__init__.py").exists())
                                 for p in f.iterdir() if not p.name.startswith((".", "_")))
        pdk.__dict__["_pcells"] = Pcells(pdk) if has else None
    return pdk.__dict__["_pcells"]


def lvs_errors(layout, sch) -> list[dict]:
    """Parametric cells of the layout against the schematic's: same cells, same parameters."""
    out = []
    placed = {o["name"]: o for o in layout.instances() if o.get("pcell")}
    wanted = sch.pcells()
    for n, d in sorted(wanted.items()):
        o, want = placed.get(n), d["pcell"]
        if o is None:
            out.append({"type": "parametric_cell_missing", "instance": n, "detail": f"the schematic's {n} is the parametric "
                        f"cell {want['cell']}; place it with layout_place"})
        elif o["pcell"]["cell"] != want["cell"] or o["pcell"]["params"] != want["params"]:
            diff = {k: [o["pcell"]["params"].get(k), v] for k, v in want["params"].items()
                    if o["pcell"]["params"].get(k) != v}
            out.append({"type": "parametric_cell_differs", "instance": n, "layout_schematic": diff or
                        [o["pcell"]["cell"], want["cell"]], "detail": "change the layout's parameters (layout_modify "
                        "params, or layout_place again) or the schematic's (schematic_edit set_params)"})
    for n, o in sorted(placed.items()):
        known = mapping_of(layout.pdk, o["pcell"]["cell"])
        if n not in wanted and not (known and known["device"] == "none"):
            known = known and known["device"] == "mos"
            out.append({"type": "parametric_cell_not_in_schematic" if known else "parametric_cell_not_compared",
                        "instance": n, "cell": o["pcell"]["cell"],
                        "detail": "add it with schematic_edit add_pcell, under the same name" if known else
                        "the kit's pdk.toml does not say what device this cell is, so LVS cannot compare it"})
        if o["pcell"].get("shape_when_placed"):
            out.append({"type": "parametric_cell_changed_in_kit", "instance": n, "cell": o["pcell"]["cell"],
                        "detail": "the kit's program now draws other shapes for these parameters than when it was placed; "
                                  "check it, then set its parameters again to accept them"})
    return out


def mapping_of(pdk, cell: str) -> dict | None:
    m = ((pdk.cfg.get("pcells") or {}).get("cells") or {}).get(cell)
    return m if m and m.get("device") else None


def variants(pdk) -> list[dict]:
    """The variants made so far."""
    p = pdk.__dict__.get("_pcells")
    return list(p._variants.values()) if p else []


def require(pdk) -> Pcells:
    p = of(pdk)
    if p is None:
        raise PcellError("this kit has no parametric cells (a kit's are KLayout Python cells in its "
                         "parametric_cells/ folder)")
    return p
