# Using your own PDK

A PDK is one folder in `USER-DATA/ProcessDesignKit/` (git ignores every folder
there except the open-source kits named in `.gitignore`). `rhythmock pdk new NAME` makes it. **The kit is
stored in its labeled folders**, and rhythmock reads the files from them every
time it loads the kit; putting a file in its folder is all it takes:

    <kit>/
        technology/      .tf (required), layer map (.map / .layermap), display file (.drf)
        design_rules/    every KLayout deck (.lydrc) is run; other decks are kept for reference only
        cell_library/    LEF (.lef; the technology LEF is read first), layouts (.gds / .oas),
                         netlists (.cdl / .sp / .spi), timing (.lib; a "typ" one is preferred)
        device_models/   SPICE models: .inc / .mdl / .scs / .l / .pm are included; a .lib corner
                         library needs its section in [spice] model_libs
        parametric_cells/  parametric cells: KLayout Python modules; rhythmock runs them
        reference/       manuals, licences, notes; never read
        pdk.toml         the settings that cannot be found by looking (optional)

When the folders leave a choice open (two technology files, say), loading
stops with a message naming the files; keep one (move the others to
`reference/`) or name it in `pdk.toml` `[files]`. The `[files]` keys below
also let a kit keep its files elsewhere (flat, like `tests/data/minipdk`):
an explicit entry always wins. Point the tools at it by its folder name (`--pdk mykit`), a path
(`--pdk <dir>`), or the `RHYTHMOCK_PDK` environment variable (the default for
new workspaces); a named workspace remembers its kit (`workspace new NAME
--pdk mykit`, `pdk list | show | use`). For the settings, start from
`USER-DATA/ProcessDesignKit/freepdk45/pdk.toml`; its comments describe every key.

**Layer order.** The web UI lists layers from the top of the chip down to the
silicon. rhythmock takes the order from the kit's technology file (its layer
list up to the first metal, then the metals and vias as the via definitions
chain them); layers after the top metal are shown as markers. If the kit's
layer list is not in that order, give it in `pdk.toml`, bottom to top:

    [layers]
    order = ["nwell", "active", "poly", "contact", "metal1", "via1", "metal2"]

## Files

| key in `[files]` (normally found in the folders) | what | needed for |
|---|---|---|
| `techfile` | Virtuoso ASCII technology file (`.tf`) | everything (layers, vias, rules, grids) |
| `layermap` | Virtuoso stream layer map (`layer purpose gdsLayer gdsDatatype`) | GDS in/out; optional if the `.tf` has `streamLayers` |
| `liberty` | `.lib` of the cell library | `synthesize` |
| `lef` | tech LEF + macro LEF | cell sizes, pins, sites, placement, cell-level LVS |
| `gds` | cell layouts | real cell geometry in DRC and export |
| `cdl` | transistor netlists of the cells | transistor-level schematic and LVS |
| `display` | `display.drf` | kept for reference, not read |

Only `techfile` is mandatory: with nothing else you still get a rule-checked
canvas for freeform drawing (`tests/data/minipdk` is such a kit).

Things to set for a new kit:

* `[tech] drc_groups`: which constraint groups of the `.tf` are enforced.
  `rhythmock --pdk <dir> info` lists the groups found.
* `[tech] dbu`, `mfg_grid`.
* `[stdcell]`: supply net names, filler cells, tie cells, cells not to use.
* `[routing]`: layers for the helper router (bottom first), pin layer, track offset.
* `[lvs.devices]`: layer roles and model names for transistor-level LVS and
  the antenna check. A role may be one layer name or a list of layers.
* `[[lvs.devices.resistor]]`, `[[lvs.devices.diode]]`, `[[lvs.devices.capacitor]]`:
  how to recognise non-MOS devices in the layout (see the header of
  `src/rhythmock/lvs_devices.py` for the keys and the region-expression syntax).
* `[[drc.decks]]`: KLayout rule decks to run besides the tech-file rules
  (`file`, `name`, the deck's input and report variable names, `counts`).
  `reach_um`: how far the deck's farthest-looking rule looks. With it, a large
  layout (20,000 objects or more) has the deck run again only on a window
  around what changed (`src/rhythmock/deck.py`). Give it only to a deck whose
  every rule is local: no density, antenna or connectivity checks.
* `[custom_vias.<name>]`: shapes for a `customViaDef` (`shapes = [["layer",
  [x1, y1, x2, y2]], ...]`, or `lef_via = "<LEF via name>"`, or `cell = "<GDS
  cell name>"`). Without one of these, or a GDS/LEF via of the same name, a
  custom via cannot be placed.
* `[spice]`: simulator command, model files (`models` are `.include`d,
  `model_libs` are `.lib file section` pairs), supply voltage, temperature,
  `compat` (ngspice `ngbehavior`, e.g. `"hs"` for HSPICE-style model files).
* `[[lvs.devices.mos]]`: the transistor types besides the default ones (thick
  oxide, ...): `type`, `model`, `on` (the marker region its gates lie in).
* `[spice] size_unit = "um"`: for kits whose models take sizes as bare microns
  (they set `.option scale`). A transistor whose model is a subcircuit is
  simulated as one; if that subcircuit takes no W or L, simulation is refused.
* `[devices.<model>]`: the sizes a transistor model is valid for, when the
  model files do not state them (`lmin`/`lmax`/`wmin`/`wmax`) or state more
  than you want used: `w = [min, max]`, `l = [min, max]` in microns, or
  `sizes = [[W, L], ...]` when the device exists only in those. Without
  either, the kit's minWidth rules of the active and poly layers give the
  minimum.
* `[tech] geometry_purposes`: the purposes that are mask geometry. Kits with
  many custom purposes need this list filled in; rules written for a specific
  `("layer" "purpose")` pair are checked on that pair regardless.
* LEF layer names must match the tech-file layer names.

Check a new kit with `rhythmock --pdk <dir> doctor` (it names what is missing and
how to fix it; `docs/BACKLOG.md` A1), then `rhythmock --pdk <dir> info`, then run `rhythmock flow` on
a small example and look at `unsupported_rules` in `drc_report.json`.

## Parametric cells

Devices the kit draws itself from a few parameters. A kit's are KLayout Python
modules (a `pya.Library` with PCells) in `parametric_cells/`. They run in a
process of their own, **with your rights: put only code you trust there.**
They may be chosen and changed by parameter only, in the web UI, with the
command line (`rhythmock tool pdk_pcells`, `schematic_edit op=add_pcell`,
`layout_place`, `layout_modify changes={"params": {...}}`) and by agents; their
shapes cannot be edited, drawing over them is refused, and only the owner can
flatten one (`layout_flatten`). `pdk.toml`:

    [pcells]
    modules      = ["cells"]      # modules in parametric_cells/ (default: all)
    python       = ""             # another Python that has packages the cells need
    timeout_s    = 60
    env          = { GF_PDK_OPTION = "C" }   # environment variables the kit's program reads
    only         = false          # true: transistors may only come from parametric cells
    import_names = ["nmos_*"]     # names in imported layouts that mean "a kit device"

    [pcells.cells.nmos]           # what the cell is, for LVS and simulation
    device = "mos"                # "none": a cell with no device (a guard ring)
    model  = { param = "volt", "3.3V" = "nch", "5V" = "nch_5" }    # or one model name
    w = "w"
    l = "l"
    nf = "nf"
    w_is = "finger"               # or "total"
    [pcells.cells.nmos.allowed]   # fewer choices than the cell itself allows
    l  = [0.28, 0.5]
    nf = { min = 1, max = 8 }

A choice is refused when the parameter is not allowed, when the cell's program
would silently correct it, when the size is outside what the model was measured
for, or when the transistors measured in the drawn shapes are not what the
parameters say. `rhythmock --pdk <kit> doctor` makes every cell once. Example:
`tests/data/pcellkit` (invented).

## Parasitics

Simulations of the layout add the wiring's resistance and capacitance
(`src/rhythmock/parasitics.py` lists the kinds). Values per layer come from,
first to last: `pdk.toml`, the technology file's `techLayerProperties`
(`sheetResistance`, `contactResistance`, `areaCap`, `perimeterCap`, read as
attofarads), the LEF (`RESISTANCE RPERSQ`, `CAPACITANCE CPERSQDIST`,
`EDGECAPACITANCE`, a cut layer's `RESISTANCE`). In `pdk.toml`, in fF and um:

    [parasitics]
    side_halo_um = 8.0               # how far out from an edge its fringe and side-by-side
                                     # neighbours are looked for (Magic's sidehalo)
    [parasitics.Metal1]
    sheet_res_ohm   = 0.09           # ohm per square
    area_cap_ff_um2 = 0.0293         # to the substrate
    edge_cap_ff_um  = 0.0400
    side_cap_ff     = 0.0339         # side by side: side_cap_ff * length / (spacing + side_offset_um)
    side_offset_um  = 0.034
    over = { Poly2 = [0.0514, 0.0467] }   # over a lower layer: [fF/um2, fF/um of edge]
    fringe_up = { Metal2 = 0.0329 }       # its edges to a layer above, beside them (fF/um)
    [parasitics.Contact]
    res_ohm    = 6.3                 # per cut
    res_ohm_on = { Poly2 = 8.0, Pplus = 5.2 }   # a cut on that layer below; for a contact on
                                     # diffusion, the implant layer (n+ or p+) it lies in

The edge values are the full fringe of an edge with nothing beside it. How it
is shared out over what lies beside the edge (Magic's model, with its numbers
these values fit): `src/rhythmock/parasitic_capacitance.py`. With Magic's
extraction file of a kit (`*-extract.tech`), the values are: `defaultareacap`
and `defaultperimeter` (to the substrate), `defaultoverlap` and
`defaultsideoverlap` (a pair: the upper layer's edge to the lower layer is the
second number of `over`, the lower layer's edge to the upper one is
`fringe_up`), `defaultsidewall` (side by side), all in aF.

`rhythmock doctor` says which kinds have values for which layers and where
they came from. `USER-DATA/ProcessDesignKit/gf180mcu/pdk.toml` is a complete
example, with its source.

## Where to get the files

* **From an existing Virtuoso installation.** The technology library holds
  the tech file in binary form (`tech.db`). Dump it to ASCII from the CIW:
  Tools, Technology File Manager, Dump (or the SKILL technology-file dump
  function). The stream layer map is usually shipped in the PDK as
  `*.layermap` or `*.map`; LEF, Liberty, GDS and CDL come with the standard
  cell library.
* **Cadence generic PDKs** (GPDK045, GPDK090, GPDK180 and the matching
  `gsclib` cell libraries) are made for teaching and tool evaluation and
  ship Virtuoso tech files plus Assura/PVS decks. They are downloaded from
  Cadence Support with an account tied to a licence, typically through an
  employer or a university programme.
* **Open kits**: FreePDK45 (bundled; full kit from NCSU EDA), FreePDK15,
  ASAP7 (Arizona State), SkyWater SKY130 and GlobalFoundries GF180MCU
  (Google open PDKs; these come with KLayout/Magic tech rather than a
  Virtuoso `.tf`).
* **Foundry PDKs** (TSMC, GlobalFoundries, Samsung, ...) are under NDA.
  Keep them on machines covered by that agreement; this tool runs fully
  offline, so nothing has to leave them.

Sign-off decks (Calibre SVRF, PVS, Assura) are not read; see `LIMITATIONS.md`.
