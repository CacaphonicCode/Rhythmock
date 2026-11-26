"""Where the parasitics' numbers come from: per layer, the first source that has a value wins.

  1. pdk.toml [parasitics.<layer>]  (fF and um)
        sheet_res_ohm   = 0.09        # ohm per square (conductors)
        area_cap_ff_um2 = 0.0293      # to the substrate, fF per um2
        edge_cap_ff_um  = 0.0400      # to the substrate, fF per um of edge
        side_cap_ff     = 0.0339      # side by side: fF per um of length * um, divided by
        side_offset_um  = 0.034       #   (spacing + offset)
        over = { Metal1 = [0.059, 0.049] }   # over a lower layer: [fF/um2, fF/um of edge]
        fringe_up = { Metal2 = 0.033 }       # this layer's edges to a layer above, beside them (fF/um)
        res_ohm         = 4.5         # a cut layer: ohm per cut
        res_ohm_on      = { Poly2 = 8.0, Pplus = 5.2 }   # a cut on that layer below (for a contact
                                             #   on diffusion: the implant layer it lies in)
     [parasitics] side_halo_um = 8.0        # how far out from an edge its fringe and its
                                            #   side-by-side neighbours are looked for
  2. the technology file's techLayerProperties: sheetResistance, contactResistance,
     areaCap / perimeterCap (one layer: to the substrate; two: between them). Their unit is
     not written in the file; it is read as attofarads (aF/um2, aF/um), the only one that
     gives sizes like the LEF's (FreePDK45: metal1 over metal2 34 aF/um2).
  3. the LEF: RESISTANCE RPERSQ, CAPACITANCE CPERSQDIST, EDGECAPACITANCE (pF), and a cut
     layer's RESISTANCE (ohm per cut).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

AF_TO_FF = 1e-3
PF_TO_FF = 1e3


@dataclass
class Values:
    sheet: dict[str, float] = field(default_factory=dict)          # ohm/sq
    cut: dict[str, float] = field(default_factory=dict)            # ohm per cut
    cut_on: dict[tuple[str, str], float] = field(default_factory=dict)   # (cut, layer below) -> ohm
    area: dict[str, float] = field(default_factory=dict)           # fF/um2 to the substrate
    edge: dict[str, float] = field(default_factory=dict)           # fF/um to the substrate
    side: dict[str, tuple[float, float]] = field(default_factory=dict)   # (fF, offset um)
    over: dict[tuple[str, str], tuple[float, float]] = field(default_factory=dict)   # (upper, lower) -> (fF/um2, fF/um)
    up: dict[tuple[str, str], float] = field(default_factory=dict)       # (lower, upper) -> fF/um of the lower's edge
    halo_um: float = 8.0
    source: dict[str, set] = field(default_factory=lambda: defaultdict(set))   # source -> layers it gave

    def offer(self, table: dict, key, value: float, source: str):
        """Take a value unless an earlier (stronger) source gave one."""
        if key not in table:
            table[key] = value
            self.source[source].add(key if isinstance(key, str) else key[0])


def values(pdk) -> Values:
    """The kit's values, read once per kit."""
    if "_parasitic_values" not in pdk.__dict__:
        v = Values()
        _from_pdk_toml(v, pdk.cfg.get("parasitics", {}) or {})
        _from_tech_file(v, pdk)
        _from_lef(v, pdk)
        pdk.__dict__["_parasitic_values"] = v
    return pdk.__dict__["_parasitic_values"]


def _from_pdk_toml(v: Values, cfg: dict):
    src = "pdk.toml"
    v.halo_um = float(cfg.get("side_halo_um", 8.0))
    for layer, t in cfg.items():
        if not isinstance(t, dict):
            continue
        if "sheet_res_ohm" in t:
            v.offer(v.sheet, layer, float(t["sheet_res_ohm"]), src)
        if "res_ohm" in t:
            v.offer(v.cut, layer, float(t["res_ohm"]), src)
        for below, r in (t.get("res_ohm_on") or {}).items():
            v.offer(v.cut_on, (layer, below), float(r), src)
        if "area_cap_ff_um2" in t:
            v.offer(v.area, layer, float(t["area_cap_ff_um2"]), src)
        if "edge_cap_ff_um" in t:
            v.offer(v.edge, layer, float(t["edge_cap_ff_um"]), src)
        if "side_cap_ff" in t:
            v.offer(v.side, layer, (float(t["side_cap_ff"]), float(t.get("side_offset_um", 0.0))), src)
        for below, pair in (t.get("over") or {}).items():
            area, edge = (list(pair) + [0.0, 0.0])[:2]
            v.offer(v.over, (layer, below), (float(area), float(edge)), src)
        for above, edge in (t.get("fringe_up") or {}).items():
            v.offer(v.up, (layer, above), float(edge), src)


def _from_tech_file(v: Values, pdk):
    src = "technology file"
    rank = {l: k for k, l in enumerate(pdk.tech.function_order)}       # bottom to top
    pair_area, pair_edge = {}, {}
    for prop, l1, l2, val in pdk.tech.layer_properties:
        if prop == "sheetResistance" and l2 is None:
            v.offer(v.sheet, l1, val, src)
        elif prop == "contactResistance" and l2 is None:
            v.offer(v.cut, l1, val, src)
        elif prop in ("areaCap", "perimeterCap", "fringeCap", "edgeCap"):
            is_area = prop == "areaCap"
            if l2 is None:
                v.offer(v.area if is_area else v.edge, l1, val * AF_TO_FF, src)
            else:
                upper, lower = (l1, l2) if rank.get(l1, -1) > rank.get(l2, -1) else (l2, l1)
                (pair_area if is_area else pair_edge)[(upper, lower)] = val * AF_TO_FF
    for key in set(pair_area) | set(pair_edge):
        v.offer(v.over, key, (pair_area.get(key, 0.0), pair_edge.get(key, 0.0)), src)


def _from_lef(v: Values, pdk):
    src = "LEF"
    for layer, p in pdk.lef.layers.items():
        if p.get("rpersq") is not None:
            v.offer(v.sheet, layer, float(p["rpersq"]), src)
        if p.get("resistance") is not None:
            v.offer(v.cut, layer, float(p["resistance"]), src)
        if p.get("cpersqdist") is not None:
            v.offer(v.area, layer, float(p["cpersqdist"]) * PF_TO_FF, src)
        if p.get("edgecapacitance") is not None:
            v.offer(v.edge, layer, float(p["edgecapacitance"]) * PF_TO_FF, src)


# ----------------------------------------------------------------- the stack
def device_roles(pdk) -> dict:
    """pdk.toml [lvs.devices]: which layers are active, poly, contact, ..."""
    return (pdk.lvs_cfg or {}).get("devices") or {}


def role_layer(pdk, role: str) -> str | None:
    name = device_roles(pdk).get(role)
    return name if isinstance(name, str) else None


def conductors(pdk) -> list[str]:
    """The wiring layers that carry current: poly and the metals, bottom to top."""
    out = [role_layer(pdk, "poly")] if role_layer(pdk, "poly") else []
    for lo, _cut, hi in pdk.metal_stack():
        out += [l for l in (lo, hi) if l not in out]
    return out


def cut_layers(pdk) -> list[str]:
    """The contact (poly or diffusion to the first metal) and the vias."""
    out = [role_layer(pdk, "contact")] if role_layer(pdk, "contact") else []
    return out + [cut for _lo, cut, _hi in pdk.metal_stack() if cut not in out]


def describe(pdk) -> dict:
    """What the kit gives values for, by kind, and from where (for pdk_info and doctor)."""
    v = values(pdk)
    cond, cuts = conductors(pdk), cut_layers(pdk)
    return {
        "wire_r": {"layers": {l: v.sheet[l] for l in cond if l in v.sheet},
                   "missing": [l for l in cond if l not in v.sheet], "unit": "ohm per square"},
        "via_r": {"layers": {c: v.cut[c] for c in cuts if c in v.cut},
                  "on": {f"{c} on {b}": r for (c, b), r in v.cut_on.items()},
                  "missing": [c for c in cuts if c not in v.cut], "unit": "ohm per cut"},
        "ground_c": {"layers": {l: [v.area.get(l, 0.0), v.edge.get(l, 0.0)] for l in cond
                                if l in v.area or l in v.edge},
                     "missing": [l for l in cond if l not in v.area and l not in v.edge],
                     "unit": "[fF/um2, fF/um]"},
        "coupling_c": {"over": {f"{a} over {b}": list(x) for (a, b), x in v.over.items()},
                       "fringe_up": {f"{a} edge to {b} above": x for (a, b), x in v.up.items()},
                       "side": {l: {"cap_ff": k, "offset_um": o} for l, (k, o) in v.side.items()},
                       "side_missing": [l for l in cond if l not in v.side],
                       "side_halo_um": v.halo_um},
        "junction_c": {"note": "from the transistor model, given each transistor's diffusion area and perimeter"},
        "sources": {k: sorted(s) for k, s in v.source.items()},
    }
