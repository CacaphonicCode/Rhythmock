"""PDK bundle: one `pdk.toml` pointing at swappable kit files."""
from __future__ import annotations

import fnmatch
from functools import cached_property
from pathlib import Path

import klayout.db as kdb

try:
    import tomllib
except ModuleNotFoundError:          # Python 3.10
    import tomli as tomllib

from .cdl import Subckt, load_cdl
from .lef import LefData, load_lef
from .techfile import TechFile, load_layermap, load_techfile


class PdkError(Exception):
    pass


class Pdk:
    def __init__(self, config_path: str | Path):
        from .kitlayout import LayoutError, effective_config, is_laid_out
        self.config_path = Path(config_path).resolve()
        if self.config_path.is_dir():
            self.config_path = self.config_path / "pdk.toml"
        self.dir = self.config_path.parent
        if self.config_path.exists():
            raw = tomllib.loads(self.config_path.read_text(encoding="utf-8"))
        elif is_laid_out(self.dir):
            raw = {}                                    # a kit can be its folders alone
        else:
            raise PdkError(f"no kit at {self.dir}: neither a pdk.toml nor the kit folders "
                           "(technology/, cell_library/, ...; `rhythmock pdk new NAME` makes them)")
        try:
            # the files are read from the kit's labeled folders; pdk.toml may name others
            self.cfg, self.found = effective_config(self.dir, raw)
        except LayoutError as e:
            raise PdkError(str(e)) from None
        self.name = self.cfg.get("name", self.dir.name)
        files = self.cfg.get("files", {})
        if not files.get("techfile"):
            raise PdkError("no technology file: put the kit's .tf in technology/ "
                           "(or name it in pdk.toml [files] techfile)")
        self.tech: TechFile = load_techfile(self._p(files["techfile"]))
        tcfg = self.cfg.get("tech", {})
        self.dbu: float = float(tcfg.get("dbu", 0.001))
        self.drc_groups: list[str] = list(tcfg.get("drc_groups", []))
        self.geometry_purposes: list[str] = list(tcfg.get("geometry_purposes", ["drawing"]))

        # layer map: (layer, purpose) -> (gds layer, datatype)
        entries = list(self.tech.stream_layers)
        if files.get("layermap"):
            entries = load_layermap(self._p(files["layermap"])) or entries
        if not entries:
            entries = [(l, "drawing", n, 0) for l, n in self.tech.layers.items() if n is not None]
        self.layermap: dict[tuple[str, str], tuple[int, int]] = {(l, p): (g, d) for l, p, g, d in entries}
        self.gds_to_lpp = {v: k for k, v in self.layermap.items()}

        self.lef = LefData()
        for f in _as_list(files.get("lef")):
            load_lef(self._p(f), self.lef)
        self.liberty = self._p(files["liberty"]) if files.get("liberty") else None
        self.gds_files = [self._p(f) for f in _as_list(files.get("gds"))]
        self.cdl_files = [self._p(f) for f in _as_list(files.get("cdl"))]
        self.mfg_grid: float = float(tcfg.get("mfg_grid") or self.tech.mfg_grid or self.lef.mfg_grid or self.dbu)
        self.stdcell = self.cfg.get("stdcell", {})
        self.routing = self.cfg.get("routing", {})
        self.lvs_cfg = self.cfg.get("lvs", {})

    # ------------------------------------------------------------------
    def _p(self, rel: str) -> Path:
        p = (self.dir / rel).resolve()
        if not p.exists():
            raise PdkError(f"kit file not found: {p}")
        return p

    def to_dbu(self, v: float) -> int:
        return int(round(v / self.dbu))

    def layer_names(self) -> list[str]:
        """Layers that can be drawn: those with a GDS mapping for a geometry purpose."""
        return sorted({l for (l, p) in self.layermap if p in self.geometry_purposes})

    def gds_of(self, layer: str, purpose: str = "drawing") -> tuple[int, int]:
        if (layer, purpose) in self.layermap:
            return self.layermap[(layer, purpose)]
        if (layer, "drawing") in self.layermap:
            return self.layermap[(layer, "drawing")]
        raise PdkError(f"layer '{layer}' has no stream mapping; known: {self.layer_names()}")

    @cached_property
    def cdl(self) -> dict[str, Subckt]:
        subs: dict[str, Subckt] = {}
        for f in self.cdl_files:
            load_cdl(f, subs)
        return subs

    @cached_property
    def lib_layout(self) -> kdb.Layout:
        """All library cell layouts in one klayout Layout (at self.dbu)."""
        lay = kdb.Layout()
        lay.dbu = self.dbu
        for f in self.gds_files:
            src = kdb.Layout()
            src.read(str(f))
            for c in src.each_cell():
                if lay.cell(c.name) is None:
                    lay.create_cell(c.name).copy_tree(c)
        return lay

    def has_cell(self, name: str) -> bool:
        return name in self.lef.macros or self.lib_layout.cell(name) is not None

    def is_dont_use(self, cell: str) -> bool:
        return any(fnmatch.fnmatch(cell, pat) for pat in self.stdcell.get("dont_use", []))

    def signal_pins(self, master: str) -> list[str]:
        m = self.lef.macros.get(master)
        return [p.name for p in m.pins.values() if p.use not in ("POWER", "GROUND")] if m else []

    def supply_pins(self, master: str) -> dict[str, str]:
        """pin name -> 'POWER' | 'GROUND'"""
        m = self.lef.macros.get(master)
        return {p.name: p.use for p in m.pins.values() if p.use in ("POWER", "GROUND")} if m else {}

    def layer_order(self) -> list[dict]:
        """The drawable layers from the bottom of the chip to the top, then the marker
        layers that are not part of it: [{"layer", "on_chip"}]. The kit's own layer list
        (the tech file's techLayers) up to the first metal (wells, implants, active, poly,
        contact), then the metal/via chain of the via definitions, then the rest as
        markers. pdk.toml [layers] order = [bottom, ..., top] overrides it."""
        drawable = self.layer_names()
        given = (self.cfg.get("layers") or {}).get("order")
        if given:
            onchip = [l for l in given if l in drawable]
            return [{"layer": l, "on_chip": True} for l in onchip] + \
                [{"layer": l, "on_chip": False} for l in drawable if l not in onchip]
        tech = [l for l in self.tech.layers if l in drawable] + sorted(l for l in drawable if l not in self.tech.layers)
        up = {}
        for lo, cut, hi in self.metal_stack():
            up.setdefault(lo, (cut, hi))
        chain = []
        uppers = {hi for _c, hi in up.values()}
        bottom = next((l for l in tech if l in up and l not in uppers), None)
        if bottom:
            chain = [bottom]
            while chain[-1] in up and up[chain[-1]][1] not in chain:
                chain += list(up[chain[-1]])
        if not chain:                                  # no metal stack known: the kit's own order
            return [{"layer": l, "on_chip": True} for l in tech]
        first = tech.index(chain[0])
        below = [l for l in tech[:first] if l not in chain]
        rest = [l for l in tech if l not in chain and l not in below]
        return [{"layer": l, "on_chip": True} for l in below + chain] + [{"layer": l, "on_chip": False} for l in rest]

    def metal_stack(self) -> list[tuple[str, str, str]]:
        """(lower, cut, upper) triples derived from the via definitions, metal-to-metal only."""
        if "_metal_stack" not in self.__dict__:
            self.__dict__["_metal_stack"] = self._metal_stack()
        return list(self.__dict__["_metal_stack"])

    def _metal_stack(self) -> list[tuple[str, str, str]]:
        fn = self.tech.functions
        seen, out = set(), []
        for vd in self.tech.via_defs.values():
            if fn.get(vd.layer1) == "metal" and fn.get(vd.layer2) == "metal":
                key = (vd.layer1, vd.cut_layer, vd.layer2)
                if key not in seen:
                    seen.add(key)
                    out.append(key)
        # fixed-geometry vias whose shapes are known connect their metals through their cut layer(s)
        order = self.tech.function_order
        for name in list(self.tech.custom_via_defs) + list(self.lef.vias):
            layers = {lay for lay, _, _ in self.custom_via_shapes(name) or []}
            metals = sorted((l for l in layers if fn.get(l) == "metal"),
                            key=lambda l: order.index(l) if l in order else 0)
            if len(metals) == 2:
                for cut in sorted(l for l in layers if fn.get(l) == "cut"):
                    key = (metals[0], cut, metals[1])
                    if key not in seen:
                        seen.add(key)
                        out.append(key)
        return out

    def wire_caps(self) -> dict[str, tuple[float, float]]:
        """Wire capacitance to ground per layer: (fF per um2 of area, fF per um of edge).
        From pdk.toml  [parasitics.<layer>] area_cap_ff_um2 / edge_cap_ff_um,  else from the
        LEF layer properties CAPACITANCE CPERSQDIST and EDGECAPACITANCE."""
        out: dict[str, tuple[float, float]] = {}
        for layer, props in self.lef.layers.items():
            a, e = props.get("cpersqdist"), props.get("edgecapacitance")
            if a is not None or e is not None:
                out[layer] = ((a or 0.0) * 1000.0, (e or 0.0) * 1000.0)        # pF -> fF
        for layer, t in self.cfg.get("parasitics", {}).items():
            if isinstance(t, dict):
                out[layer] = (float(t.get("area_cap_ff_um2", 0.0)), float(t.get("edge_cap_ff_um", 0.0)))
        return out

    def fixed_vias(self) -> dict[str, dict]:
        """Vias with fixed geometry: customViaDefs of the tech file and VIA blocks of the LEF.
        name -> {source, placeable, [lib, cell, view, layer1, layer2]}"""
        out: dict[str, dict] = {}
        for name, c in self.tech.custom_via_defs.items():
            if name not in self.tech.via_defs:
                out[name] = {"source": "customViaDefs", **c}
        for name in self.lef.vias:
            if name not in self.tech.via_defs and name not in out:
                out[name] = {"source": "LEF VIA"}
        for name, info in out.items():
            info["placeable"] = self.custom_via_shapes(name) is not None
        return out

    def custom_via_shapes(self, name: str) -> list[tuple[str, str, kdb.Polygon]] | None:
        """Geometry of a fixed via as (layer, purpose, polygon in dbu) around the via origin.

        A customViaDef only names an OpenAccess cellview in the tech file, so its
        shapes have to come from somewhere else. Sources, in this order:
          1. pdk.toml  [custom_vias.<name>]  shapes = [["metal1", [x1, y1, x2, y2]], ...]   (microns)
          2. pdk.toml  [custom_vias.<name>]  lef_via = "<LEF VIA name>"
          3. a LEF VIA block of the same name
          4. a cell of that name (or [custom_vias.<name>] cell = "...") in the PDK's GDS files,
             e.g. the via cells streamed out of the Virtuoso technology library
        Returns None when none of them exists."""
        cache = self.__dict__.setdefault("_custom_via_cache", {})
        if name in cache:
            return cache[name]
        cdef = self.tech.custom_via_defs.get(name)
        table = self.cfg.get("custom_vias", {}).get(name) or {}
        shapes: list = []
        boxes = table.get("shapes") or self.lef.vias.get(table.get("lef_via", name))
        if boxes:
            for entry in boxes:
                layer, box = entry[0], entry[1]
                purpose = entry[2] if len(entry) > 2 else "drawing"
                self.gds_of(layer, purpose)        # raises for an unknown layer
                shapes.append((layer, purpose, kdb.Polygon(kdb.Box(*[self.to_dbu(v) for v in box]))))
        elif (cdef is not None or table.get("cell")) and self.gds_files:
            cell = self.lib_layout.cell(table.get("cell") or cdef["cell"])
            if cell is not None:
                lib = self.lib_layout
                for li in lib.layer_indexes():
                    info = lib.get_info(li)
                    lpp = self.gds_to_lpp.get((info.layer, info.datatype))
                    if lpp:
                        for poly in kdb.Region(cell.begin_shapes_rec(li)).each():
                            shapes.append((lpp[0], lpp[1], poly))
        cache[name] = shapes or None
        return cache[name]

    def via_between(self, l1: str, l2: str):
        for vd in self.tech.via_defs.values():
            if {vd.layer1, vd.layer2} == {l1, l2}:
                return vd
        return None

    def rule_value(self, name: str, *layers: str, default: float | None = None) -> float | None:
        best = None
        for r in self.tech.rules_for(self.drc_groups):
            if r.name == name and r.layers == list(layers) and isinstance(r.value, (int, float)):
                best = max(best, r.value) if best is not None else r.value
        return default if best is None else best

    def info(self) -> dict:
        t = self.tech
        return {
            "name": self.name, "config": str(self.config_path), "dbu_um": self.dbu,
            "layer_stack": [l["layer"] for l in self.layer_order() if l["on_chip"]],     # bottom to top
            "marker_layers": [l["layer"] for l in self.layer_order() if not l["on_chip"]],
            "mfg_grid_um": self.mfg_grid, "techfile": t.path,
            "constraint_groups": t.groups, "drc_groups": self.drc_groups,
            "n_rules_checked": len(t.rules_for(self.drc_groups)),
            "drawable_layers": self.layer_names(),
            "layer_functions": t.functions, "routing_directions": t.routing_dirs,
            "routing_grids": t.routing_grids,
            "via_defs": sorted(t.via_defs), "n_library_cells": len(self.lef.macros),
            "sites": self.lef.sites, "stdcell": self.stdcell, "routing": self.routing,
        }


def _as_list(x) -> list:
    if x is None:
        return []
    return list(x) if isinstance(x, (list, tuple)) else [x]


def find_default_pdk() -> Path:
    """The default kit: $RHYTHMOCK_PDK (a name in ProcessDesignKit/ or a path), else
    ProcessDesignKit/freepdk45. Commands on a workspace use kits.for_workspace."""
    from . import kits
    try:
        return kits.resolve(kits.default_name())
    except kits.KitError as e:
        raise PdkError(f"{e}. Pass --pdk <kit name, dir or pdk.toml> or set RHYTHMOCK_PDK.") from None
