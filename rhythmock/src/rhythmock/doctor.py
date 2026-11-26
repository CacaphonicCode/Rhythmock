"""`rhythmock doctor`: is this kit (pdk.toml + the files it names) ready, and if not, what to do.

Written so that bringing up a new kit, in particular the owner's real one, is a
checklist rather than detective work: every finding names its fix. The checks
only read the kit; nothing is written, and no values from the kit are printed
beyond names and counts.

    rhythmock --pdk mykit doctor            # human-readable
    rhythmock --pdk mykit doctor --json     # for scripts

Levels: FAIL = rhythmock cannot work properly until fixed, WARN = a feature is
missing or approximate, OK = fine. Exit status 1 if there is any FAIL.

`via_cells()` (command `rhythmock via-cells`) lists the custom vias that have no
geometry and writes what is needed to export them from Virtuoso.
"""
from __future__ import annotations

import fnmatch
import shutil
from collections import Counter
from pathlib import Path

from .deck import klayout_app
from .pdk import Pdk


DOCTOR_PCELL_S = 20.0        # seconds for one parametric cell with its default parameters


def _f(level: str, area: str, what: str, do: str = "") -> dict:
    return {"level": level, "area": area, "what": what, "do": do}


def check(pdk_path: str | Path, smoke: bool = True) -> dict:
    """Every check, in the order a new kit is usually fixed. smoke=False skips the ones
    that build something (a library cell with DRC, the kit's parametric cells)."""
    try:
        pdk = Pdk(pdk_path)
    except Exception as e:      # the kit does not even load: say so and stop
        return {"pdk": str(pdk_path), "findings": [_f(
            "FAIL", "config", f"the kit does not load: {type(e).__name__}: {e}",
            "put each file in its kit folder (technology/, cell_library/, ...) and fix pdk.toml "
            "(docs/PDK_GUIDE.md describes every key; USER-DATA/ProcessDesignKit/freepdk45/ is a working example). "
            "A parse error of the tech file with a line number means a construct techfile.py does not know: "
            "add a failing case to tests/test_techfile.py first, then extend the parser.")], "n_fail": 1, "n_warn": 0}
    out: list[dict] = []
    for section in (_files, _rules, _layers, _vias, _library, _devices, _simulation, _decks):
        out += section(pdk)
    if smoke:
        out += _smoke(pdk, any_fail=any(f["level"] == "FAIL" for f in out))
        out += _pcells(pdk)
    n_fail = sum(f["level"] == "FAIL" for f in out)
    n_warn = sum(f["level"] == "WARN" for f in out)
    nxt = ("fix the FAIL items above, then run doctor again" if n_fail else
           "run the whole flow: `rhythmock --pdk <kit> --workspace ws flow examples/mux2.v --top mux2`, then counter4; "
           "then compare against the real tools (docs/BACKLOG.md A3)")
    return {"pdk": pdk.name, "findings": out, "n_fail": n_fail, "n_warn": n_warn, "next": nxt}


def _files(pdk) -> list[dict]:
    """Which files of the kit's folders are read, and which decks are run."""
    out: list[dict] = []
    fd = pdk.found
    if fd["files"] or fd["decks"] or fd["models"]:
        names = [*fd["files"].values(), *[d["file"] for d in fd["decks"]], *fd["models"]]
        flat = [x for n in names for x in (n if isinstance(n, list) else [n])]
        out.append(_f("OK", "files", f"{len(flat)} files read from the kit's folders: {', '.join(flat)}"))
    explicit = sorted(set((pdk.cfg.get("files") or {})) - set(fd["files"]))
    if explicit:
        out.append(_f("OK", "files", f"named in pdk.toml [files] instead: {', '.join(explicit)}"))
    if fd["model_libs_needed"] and not pdk.cfg.get("spice", {}).get("model_libs"):
        out.append(_f("WARN", "files", f"model libraries need a section to be used: {fd['model_libs_needed']}",
                      'add them to pdk.toml [spice] model_libs = [["device_models/x.lib", "tt"]]'))
    configured = {str(d.get("file", "")) for d in pdk.cfg.get("drc", {}).get("decks", [])}
    run = [f for f in fd["reference_decks"] if f in configured]
    kept = [f for f in fd["reference_decks"] if f not in configured]
    if run:
        out.append(_f("OK", "files", f"rule decks run as pdk.toml [[drc.decks]] says: {', '.join(run)}"))
    if kept:
        out.append(_f("OK", "files", f"rule decks kept for reference, not run: {', '.join(kept)}"))
    return out


def _rules(pdk) -> list[dict]:
    """The tech-file rules checked by DRC, and those rhythmock cannot check."""
    out: list[dict] = []
    t = pdk.tech
    missing_groups = [g for g in pdk.drc_groups if g not in t.groups]
    if not pdk.drc_groups:
        out.append(_f("FAIL", "rules", "pdk.toml [tech] drc_groups is empty, so no tech-file rule is checked",
                      f"set drc_groups to the foundry constraint group(s); the file has: {t.groups}"))
    elif missing_groups:
        out.append(_f("FAIL", "rules", f"drc_groups names groups the tech file does not have: {missing_groups}",
                      f"use names from: {t.groups}"))
    from .drc import run_drc
    from .layout import Layout
    empty = run_drc(Layout(pdk), decks=False)
    rules = t.rules_for(pdk.drc_groups)
    unsupported = Counter(u.split("(")[0] for u in empty["unsupported_rules"])
    out.append(_f("OK", "rules", f"{len(rules)} rule entries in {pdk.drc_groups}; "
                                 f"{len(rules) - len(empty['unsupported_rules']) - len(empty['shadowed_rules'])} checked, "
                                 f"{len(empty['shadowed_rules'])} shadowed by group precedence"))
    if unsupported:
        out.append(_f("WARN", "rules",
                      f"{sum(unsupported.values())} rule entries are NOT checked; kinds: {dict(unsupported.most_common())}",
                      "for each kind: implement it in src/rhythmock/drc.py (_check_rule, add the name to SUPPORTED and its "
                      "parameters to _KNOWN), add a synthetic case to tests/data/minipdk/mini.tf and tests/test_drc.py, "
                      "and a row to docs/LIMITATIONS.md. `rhythmock --pdk <kit> drc <design>` lists the exact entries under "
                      "unsupported_rules. A kind with an unknown parameter is listed as 'name(layers) [parameter]'."))
    return out


def _layers(pdk) -> list[dict]:
    """GDS numbers and functions of the layers; the metal stack; the router's layers."""
    out: list[dict] = []
    t = pdk.tech
    rules = t.rules_for(pdk.drc_groups)
    used = {l for r in rules for l in r.layers}
    for v in t.via_defs.values():
        used |= {v.layer1, v.layer2, v.cut_layer}
    unmapped = sorted(l for l in used if not any(k[0] == l for k in pdk.layermap))
    if unmapped:
        out.append(_f("FAIL", "layers", f"{len(unmapped)} layers used by rules or vias have no GDS number: {unmapped[:12]}",
                      "give the Virtuoso stream layer map in pdk.toml [files] layermap (the file used for Stream Out), "
                      "or check that the tech file has a streamLayers section"))
    else:
        out.append(_f("OK", "layers", f"{len(pdk.layer_names())} drawable layers, all layers used by rules and vias "
                                      f"have GDS numbers ({len(pdk.layermap)} layer-purpose pairs mapped)"))
    nofunc = sorted(l for l in used if l not in t.functions)
    if nofunc:
        out.append(_f("WARN", "layers", f"{len(nofunc)} rule layers have no layer function in the tech file: {nofunc[:12]}",
                      "harmless for implants and wells. If a metal, cut or poly layer is in this list, the layer stack "
                      "(routing, via coverage check, antenna) will not see it: check layerRules/functions in the tech file"))
    try:
        stack = pdk.metal_stack()
    except Exception as e:
        stack = []
        out.append(_f("FAIL", "stack", f"the metal stack cannot be built: {e}", "see pdk.py _metal_stack"))
    if stack:
        out.append(_f("OK", "stack", f"{len(stack) + 1} routing levels connected by vias: "
                                     + " - ".join([stack[0][0]] + [s[2] for s in stack])))
    else:
        out.append(_f("FAIL", "stack", "no pair of metal layers is connected by a placeable via",
                      "the tech file needs standardViaDefs, or the kit a technology LEF with VIA blocks"))
    r = pdk.routing
    bad = [l for l in list(r.get("layers", [])) + [r.get("pin_layer")] if l and l not in pdk.layer_names()]
    if bad or not r.get("layers") or not r.get("pin_layer"):
        out.append(_f("FAIL", "routing", f"pdk.toml [routing] is incomplete or names unknown layers: {bad}",
                      "set layers = [the metals the helper router may use] and pin_layer = the layer of the cell pins"))
    return out


def _vias(pdk) -> list[dict]:
    """Standard vias, and fixed vias that have (or lack) geometry."""
    out: list[dict] = []
    t = pdk.tech
    fixed = pdk.fixed_vias()
    no_geo = [n for n in t.custom_via_defs if not pdk.custom_via_shapes(n)]
    out.append(_f("OK", "vias", f"{len(t.via_defs)} standard vias, {len(fixed) - len(no_geo)} fixed vias with geometry"))
    if no_geo:
        out.append(_f("WARN", "vias", f"{len(no_geo)} custom vias cannot be placed (no geometry): {no_geo}",
                      "run `rhythmock --pdk <kit> via-cells --out <dir>` and follow the README it writes "
                      "(exports the via cells from Virtuoso as GDS); then add that GDS to pdk.toml [files] gds"))
    return out


def _library(pdk) -> list[dict]:
    """The standard cells: LEF, GDS, netlists, timing, sites, supply and filler cells."""
    out: list[dict] = []
    macros = pdk.lef.macros
    if not macros:
        out.append(_f("WARN", "library", "no LEF macros: there are no standard cells to place",
                      "fine for full-custom work only. Otherwise list the cell LEF in pdk.toml [files] lef"))
    else:
        dont = pdk.stdcell.get("dont_use", [])
        no_gds = sorted(m for m in macros if not pdk.has_cell(m))
        cdl = pdk.cdl
        no_cdl = sorted(m for m in macros if m not in cdl and not any(fnmatch.fnmatch(m, p) for p in dont))
        out.append(_f("OK", "library", f"{len(macros)} LEF macros, {len(macros) - len(no_gds)} with GDS layout, "
                                       f"{len(macros) - len(no_cdl)} with a transistor netlist; sites: {sorted(pdk.lef.sites)}"))
        if no_gds:
            out.append(_f("FAIL", "library", f"{len(no_gds)} macros have no GDS cell: {no_gds[:8]}",
                          "list the library GDS in pdk.toml [files] gds; cell names must equal the LEF macro names"))
        if no_cdl:
            out.append(_f("WARN", "library", f"{len(no_cdl)} macros have no CDL subcircuit: {no_cdl[:8]}",
                          "transistor-level LVS and simulation skip them; list the CDL netlist in [files] cdl"))
        if not pdk.liberty:
            out.append(_f("WARN", "library", "no Liberty file: Verilog cannot be synthesised (schematic import still works)",
                          "set pdk.toml [files] liberty"))
        if not pdk.lef.sites:
            out.append(_f("FAIL", "library", "the LEF defines no SITE, so cells cannot be placed in rows",
                          "add the technology/site LEF to [files] lef"))
        sc = pdk.stdcell
        for key in ("power_net", "ground_net"):
            if not sc.get(key):
                out.append(_f("FAIL", "library", f"pdk.toml [stdcell] {key} is not set", "name of the supply pin of the cells"))
        gone = [c for c in sc.get("fillers", []) if c not in macros] + \
               [v[0] for k in ("tie_high", "tie_low") if (v := sc.get(k)) and v[0] not in macros]
        if gone or not sc.get("fillers"):
            out.append(_f("WARN", "library", f"[stdcell] fillers/tie cells missing or not in the LEF: {gone}",
                          "name the kit's filler cells (widest first) and tie cells; without fillers rows have gaps "
                          "(well and implant spacing violations), without tie cells constants cannot be mapped"))
    return out


def _devices(pdk) -> list[dict]:
    """pdk.toml [lvs.devices]: what transistor-level LVS and layout simulation need."""
    out: list[dict] = []
    dv = pdk.lvs_cfg.get("devices", {})
    need = ("active", "poly", "contact", "nplus", "pplus", "nmos", "pmos")
    if not dv:
        out.append(_f("WARN", "devices", "no [lvs.devices]: transistor-level LVS, full-custom tasks and layout simulation are off",
                      "copy the block from USER-DATA/ProcessDesignKit/freepdk45/pdk.toml and put in the kit's layer and model names"))
    else:
        miss = [k for k in need if not dv.get(k)]
        lay_keys = [k for k in ("active", "poly", "contact", "nplus", "pplus", "nwell") if dv.get(k)]
        unknown = sorted({l for k in lay_keys for l in ([dv[k]] if isinstance(dv[k], str) else dv[k])
                          if l not in pdk.layer_names()})
        if miss or unknown:
            out.append(_f("FAIL", "devices", f"[lvs.devices] missing keys {miss}, unknown layers {unknown}",
                          "every role must name a layer of the tech file (a list of layers is allowed)"))
        models, kinds = Counter(), Counter()
        for sub in pdk.cdl.values():
            for d in sub.devices:
                kinds[d.kind] += 1
                if d.kind == "M":
                    models[d.model] += 1
        known = {dv.get("nmos"), dv.get("pmos"), *dv.get("nmos_aliases", []), *dv.get("pmos_aliases", [])}
        strange = sorted(m for m in models if m not in known)
        if strange:
            out.append(_f("FAIL", "devices", f"the cell netlists use MOS models that [lvs.devices] does not name: {strange}",
                          "add each to nmos_aliases or pmos_aliases (several threshold flavours per polarity are compared as "
                          "one device type; see docs/BACKLOG.md B6 if they must be told apart)"))
        for kind, key in (("D", "diode"), ("R", "resistor"), ("C", "capacitor")):
            if kinds.get(kind) and not dv.get(key):
                out.append(_f("WARN", "devices", f"the cell netlists contain {kinds[kind]} '{kind}' elements but there is no "
                                                 f"[[lvs.devices.{key}]]: they are left out of transistor LVS",
                              f"add a [[lvs.devices.{key}]] table (docs/PDK_GUIDE.md; example: the diode in "
                              "USER-DATA/ProcessDesignKit/freepdk45/pdk.toml is commented there) naming the layers that form the device"))
        if dv.get("bulk", "assume_supply") == "assume_supply":
            out.append(_f("OK", "devices", "bulk = \"assume_supply\": wells are taken as tied to the supplies, taps are not checked"))
    return out


def _simulation(pdk) -> list[dict]:
    """The simulator and the kit's models."""
    out: list[dict] = []
    sp = pdk.cfg.get("spice", {})
    if sp:
        if not shutil.which(sp.get("simulator", "ngspice")):
            out.append(_f("WARN", "simulation", f"simulator '{sp.get('simulator', 'ngspice')}' is not on PATH",
                          "start rhythmock through pixi (`pixi run ...`), which includes ngspice; without pixi, "
                          "install it (Linux: sudo apt install ngspice); the simulate tools report an error until then"))
        gone = [m for m in sp.get("models", []) if not (pdk.dir / m).exists()] + \
               [m[0] for m in sp.get("model_libs", []) if not (pdk.dir / m[0]).exists()]
        if gone or not (sp.get("models") or sp.get("model_libs")):
            out.append(_f("WARN", "simulation", f"device model files missing: {gone or 'none configured'}",
                          "simulation needs the kit's SPICE models ([spice] models / model_libs); they stay on your machine"))
        out += _parasitics(pdk)
    else:
        out.append(_f("WARN", "simulation", "no [spice] section: the simulate tools are off", "see USER-DATA/ProcessDesignKit/freepdk45/pdk.toml"))
    return out


def _parasitics(pdk) -> list[dict]:
    """Which parasitics the kit has values for, and where they came from."""
    out: list[dict] = []
    from .parasitics import describe
    par = describe(pdk)
    gaps = {k: par[k].get("missing") or par[k].get("side_missing") for k in ("wire_r", "via_r", "ground_c")}
    gaps["coupling_c (side by side)"] = par["coupling_c"]["side_missing"]
    gaps = {k: v for k, v in gaps.items() if v}
    have = sorted(k for k in ("wire_r", "via_r", "ground_c") if par[k]["layers"])
    if par["coupling_c"]["over"] or par["coupling_c"]["side"]:
        have.append("coupling_c")
    src = ", ".join(f"{k}" for k in par["sources"]) or "nowhere"
    out.append(_f("OK" if not gaps else "WARN", "parasitics",
                  f"values for {', '.join(have) or 'nothing'} (from {src})" +
                  ("" if not gaps else "; none for " + "; ".join(f"{k}: {', '.join(v)}" for k, v in gaps.items())),
                  "" if not gaps else "missing values leave that layer out of that kind; add them in pdk.toml "
                  "[parasitics.<layer>] if the kit's documents give them (docs/PDK_GUIDE.md)"))
    return out


def _decks(pdk) -> list[dict]:
    """Rule decks configured in pdk.toml, and whether KLayout can run them."""
    out: list[dict] = []
    decks = pdk.cfg.get("drc", {}).get("decks", [])
    if not decks:
        out.append(_f("WARN", "decks", "no rule deck configured: DRC is the tech-file rules only",
                      "a tech file holds only part of a foundry's rules. Sign-off decks in Calibre/PVS/Assura formats cannot "
                      "be run here; a KLayout deck for the kit can ([[drc.decks]]). Otherwise compare against the real tool "
                      "with `rhythmock compare-drc` (docs/BACKLOG.md A3)"))
    for d in decks:
        if not (pdk.dir / d["file"]).exists():
            out.append(_f("FAIL", "decks", f"rule deck file not found: {d['file']}", "fix the path in [[drc.decks]]"))
        elif not klayout_app(d.get("program", "klayout"))["works"]:
            out.append(_f("WARN", "decks", "configured decks are skipped: "
                          + klayout_app(d.get("program", "klayout"))["reason"].split(". Install")[0],
                          "install a current KLayout from https://www.klayout.de/build.html (tested: 0.30.13)"))
    return out


def _smoke(pdk, any_fail: bool) -> list[dict]:
    """One library cell placed on its own must be DRC clean (skipped after a FAIL)."""
    out: list[dict] = []
    from .drc import run_drc
    from .layout import Layout
    macros = pdk.lef.macros
    if macros and not any_fail:
        try:
            cells = sorted((m for m in macros if pdk.has_cell(m) and not pdk.is_dont_use(m) and pdk.signal_pins(m)),
                           key=lambda m: macros[m].width)
            lay = Layout(pdk)
            lay.add({"type": "inst", "name": "u1", "master": cells[0], "x": 0.0, "y": 0.0})
            d = run_drc(lay, decks=False)
            n_lib = d["library_internal"]["count"]
            if d["n_violations"]:
                out.append(_f("FAIL", "smoke", f"one {cells[0]} placed alone gives {d['n_violations']} DRC violations outside "
                                               f"the library-internal count: {d['summary']}", "report this; it should be 0"))
            elif n_lib > 20:
                out.append(_f("WARN", "smoke",
                              f"one {cells[0]} placed alone has {n_lib} violations inside the cell: "
                              f"{dict(Counter(d['library_internal']['summary']).most_common(6))}",
                              "a foundry cell should be nearly clean. Many violations of one rule usually mean the rule is "
                              "misread for this kit: wrong [tech] geometry_purposes (shapes on non-mask purposes counted as "
                              "geometry), a rule that needs a parameter rhythmock ignores, or the wrong drc_groups. Compare "
                              "that rule in the tech file with docs/LIMITATIONS.md"))
            else:
                out.append(_f("OK", "smoke", f"one {cells[0]} placed alone: 0 design violations, {n_lib} inside the cell"))
        except Exception as e:
            out.append(_f("FAIL", "smoke", f"placing one library cell and running DRC failed: {type(e).__name__}: {e}",
                          "run `rhythmock --pdk <kit> flow examples/mux2.v --top mux2` for the full traceback"))
    return out


def _pcells(pdk) -> list[dict]:
    """Each of the kit's parametric cells, made with its default parameters."""
    out: list[dict] = []
    from . import pcells
    P = pcells.of(pdk)
    if P is not None:
        try:
            names = sorted(P.cells())
            made, bad = [], []
            w = P.worker
            limit, w.timeout = w.timeout, min(w.timeout, DOCTOR_PCELL_S)    # one slow cell must not stall the check
            try:
                for n in names:
                    try:
                        P.variant(n)
                        made.append(n)
                    except pcells.PcellError as e:
                        bad.append(f"{n}: {e}")
            finally:
                w.timeout = limit
            unknown = [n for n in names if P.mapping(n) is None]
            out.append(_f("OK" if made else "FAIL", "pcells", f"{len(made)} of {len(names)} parametric cells can be made "
                                                              "with their default parameters"))
            for b in bad[:10]:
                out.append(_f("WARN", "pcells", b, "other parameters may work; if none do, check pdk.toml [pcells.cells.*] "
                                                   "and [lvs.devices] (layers and transistor types)"))
            if unknown:
                out.append(_f("WARN", "pcells", f"pdk.toml does not say what device these are: {', '.join(unknown[:20])}",
                              'add [pcells.cells.<name>] (docs/PDK_GUIDE.md); device = "none" for cells with no device'))
        except pcells.PcellError as e:
            out.append(_f("FAIL", "pcells", str(e), "the kit's Python in parametric_cells/ does not run"))
    return out


def render(res: dict) -> str:
    lines = [f"rhythmock doctor: {res['pdk']}", ""]
    for f in res["findings"]:
        lines.append(f"[{f['level']:4}] {f['area']}: {f['what']}")
        if f["do"]:
            lines.append(f"       -> {f['do']}")
    lines += ["", f"{res['n_fail']} FAIL, {res['n_warn']} WARN. Next: {res.get('next', 'fix the kit configuration')}"]
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------ via cells

_SKILL = """; Written by `rhythmock via-cells`. NOT yet tried in a real Virtuoso session (see README_via_cells.md).
; Makes a scratch layout cell that contains each custom via of the technology once, so that one
; Stream Out of that cell writes all via cells into one GDS file.
;   load("via_cells.il")  in the CIW, then  rhythmockViaCells("<your work library>")
procedure( rhythmockViaCells(workLib @optional (cellName "rhythmock_via_cells"))
  let( (cv tech x names def)
    names = list(%(names)s)
    cv = dbOpenCellViewByType(workLib cellName "layout" "maskLayout" "w")
    tech = techGetTechFile(cv)
    x = 0.0
    foreach(name names
      def = techFindViaDefByName(tech name)
      if(def then
        dbCreateVia(cv def list(x 0.0) "R0")
        x = x + %(pitch)s
      else
        printf("rhythmock: no via definition named %%s in the technology of %%s\\n" name workLib)
      )
    )
    dbSave(cv)
    dbClose(cv)
    printf("rhythmock: wrote %%s/%%s/layout. Now: File > Export > Stream, library %%s, top cell %%s.\\n" workLib cellName workLib cellName)
    t
  )
)
"""

_README = """# Exporting the custom via cells from Virtuoso

Written by `rhythmock via-cells` for the kit "%(pdk)s".

## Why

The technology file defines %(n_all)d custom vias. For a custom via the ASCII
tech file only says "this via is the cell <library>/<cell>/<view>"; the
rectangles are in the technology library's database. %(n)d of them have no
geometry available to rhythmock, so they cannot be placed:

%(table)s

## What to do (about 10 minutes in Virtuoso)

1. Copy `via_cells.il` to the machine with Virtuoso. In the CIW:

       load("via_cells.il")
       rhythmockViaCells("<a library of yours that is attached to this technology>")

   It creates the cell `rhythmock_via_cells` with every via in the list placed once.
   The script has not been tried in Virtuoso yet. If it fails, do the same by hand:
   new layout cell, then Create > Via and place each via definition of the list once.
2. CIW: File > Export > Stream. Library = that library, top cell =
   `rhythmock_via_cells`, view = layout, output file = `via_cells.gds`, and the kit's
   normal stream layer map. (Command line: `strmout -library <lib> -topCell
   rhythmock_via_cells -view layout -strmFile via_cells.gds -layerMap <map file>`.)
3. Bring `via_cells.gds` to the machine with rhythmock, put it next to `pdk.toml`,
   and add it to the list in `pdk.toml`:  `[files] gds = [..., "via_cells.gds"]`.
4. `rhythmock --pdk <kit> doctor` must then report no custom vias without geometry,
   and `rhythmock --pdk <kit> via-cells` an empty list.

rhythmock looks for a GDS cell with the **cell name** in the table. If Stream Out
renamed a cell (it can, when names clash or a name map is used), say which GDS
cell belongs to which via:

    [custom_vias.<via name>]
    cell = "<GDS cell name>"

## Without Stream Out

Open each via cell, read off its rectangles relative to the origin, and write
them into `pdk.toml` (microns):

    [custom_vias.<via name>]
    shapes = [["<layer1>", [x1, y1, x2, y2]], ["<cut layer>", [x1, y1, x2, y2]], ["<layer2>", [x1, y1, x2, y2]]]

These files contain names from the kit. Keep them where the kit is allowed to be.
"""


def via_cells(pdk_path: str | Path, out_dir: str | Path | None = None) -> dict:
    """Custom vias without geometry; with `out_dir`, write via_cells.il and README_via_cells.md there."""
    pdk = Pdk(pdk_path)
    defs = pdk.tech.custom_via_defs
    missing = [{"via": n, **{k: d.get(k) for k in ("lib", "cell", "view", "layer1", "layer2")}}
               for n, d in defs.items() if not pdk.custom_via_shapes(n)]
    res = {"pdk": pdk.name, "n_custom_vias": len(defs), "without_geometry": missing}
    if out_dir is not None and missing:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        widths = [pdk.rule_value("minWidth", m[k]) or 0.0 for m in missing for k in ("layer1", "layer2")]
        pitch = max(5.0, 50 * max(widths, default=0.1))        # generous: the cells only must not touch
        (out / "via_cells.il").write_text(_SKILL % {"names": " ".join(f'"{m["via"]}"' for m in missing),
                                                    "pitch": f"{pitch:g}"}, encoding="utf-8")
        table = "\n".join(["| via | library | cell | view | joins |", "|---|---|---|---|---|"] +
                          [f"| {m['via']} | {m['lib']} | {m['cell']} | {m['view']} | {m['layer1']} - {m['layer2']} |"
                           for m in missing])
        (out / "README_via_cells.md").write_text(_README % {"pdk": pdk.name, "n_all": len(defs), "n": len(missing),
                                                            "table": table}, encoding="utf-8")
        res["written"] = [str(out / "via_cells.il"), str(out / "README_via_cells.md")]
    return res
