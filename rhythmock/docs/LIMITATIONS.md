# What the checks do and do not cover

## DRC

Source of rules: every entry of the constraint groups named in
`pdk.toml [tech].drc_groups` (default `foundry`) of the Virtuoso ASCII tech
file. Old-style `physicalRules` sections are read too.

| tech-file constraint | how it is checked |
|---|---|
| `minWidth L` | width of merged L polygons, Euclidean |
| `maxWidth L` | any L region wider than the value in both directions |
| `minSpacing L` | spacing between different merged polygons; also notches if the file has no `minSameNetSpacing L` |
| `minSameNetSpacing L`, `minNotch L` | notch inside one merged polygon |
| `minSameNetSpacing L1 L2` | separation of non-overlapping L1 / L2 shapes, applied to all pairs whatever their nets (DRC has no connectivity), so it can flag different-net pairs the real tool would leave to `minSpacing` |
| `minSpacing L1 L2` | separation of non-overlapping L1 / L2 shapes |
| `minEnclosure OUT IN` | margin where IN lies in OUT, plus IN shapes straddling the OUT edge (also when the value is 0: "must be inside") |
| `cutNotCovered(...)` (not a tech-file name) | every shape on a cut layer must lie completely inside the stack layers above it and below it for which the file has an enclosure/extension rule with that cut (below: any one of them, e.g. active or poly under a contact). Added after an agent's inverter passed with contacts half outside metal1 |
| `minExtension L1 L2`, `minExtensionDistance L1 L2` | L1 must extend past L2 by the value on every side where L2 lies in or crosses L1 (via enclosure, poly end-cap). `'horizontal`, `'vertical`, `'coincidentAllowed` are honoured. If L2 is a cut layer, cuts sticking out of L1 are flagged too |
| `minOppExtension L1 L2 (a b)` | each L2 shape on L1 needs at least `a` on one pair of opposite sides and `b` on the other pair, in either orientation; `'horizontal` / `'vertical` fix the orientation |
| `viaSpacing L 'numCuts n 'distance d` | a cut with at least `n` other cuts closer than `d` must keep the given spacing to them, edge to edge or `'centerToCenter` |
| `spacingTables minStubInfluenceSpacing L` (width, distance) | narrow parts of a shape within `distance` of a part of the same shape at least `width` wide must keep the table spacing to other shapes; `'width` limits the stub width |
| `antennaModels` | per gate: area of each layer connected at that process step divided by gate area, against `areaRatio`, or `diffAreaRatio` (number or piecewise-linear in diffusion area) when the conductor reaches diffusion; cumulative metal and via limits. Needs `[lvs.devices]`. `'side` ratios and the `factors` block are not modelled and make the entry unsupported |
| `minOverlap L1 L2` | minimum overlap dimension |
| `minArea L`, `minHoleArea L` / `minEnclosedArea L` | polygon / hole area |
| `minDensity L`, `maxDensity L` | density over the whole layout bounding box (no stepping window) |
| `spacingTables minSpacing L` | width- and (optionally) parallel-length-dependent spacing |
| manufacturing grid | vertices of drawn shapes and instance origins |
| region constraints | keep-out overlap, geometry outside the keep-in area, locked-region changes |

Anything else in the file (for example `minNumCut`, via stacking limits), and
any rule carrying a qualifying parameter that is not understood (for example
`'cutClass`), is listed under `unsupported_rules` in each DRC report.

Layer purposes: a rule written for `("layer" "purpose")` is checked on that
pair only. A rule written for a bare layer is checked on all purposes in
`pdk.toml [tech].geometry_purposes`.

Group operators: a constraint group is `'precedence` unless it says `'and` or
`'or`. In a precedence group the first of several identical constraints (same
name, layers and qualifying parameters) applies; later ones are listed under
`shadowed_rules`. `'and` groups check every member. `'or` groups are not
interpreted and their rules are reported as unsupported.

The semantics of six of the constraint kinds
(`minExtensionDistance`, `minOppExtension`, two-layer `minSameNetSpacing`,
`minStubInfluenceSpacing`, `viaSpacing`, `antennaModels`) were written from
Cadence's constraint reference and tested only on synthetic shapes. The
stub-influence and antenna checks involve the most interpretation and are
the first to compare against real results.

Known differences from a real Virtuoso session:

* **Not cross-checked against Cadence tools.** No licence was available, so
  agreement with Virtuoso DRD, Assura, PVS or Calibre on the same layout is
  untested.
* **Cross-checked against an independent open deck, in part.**
  `tests/test_crosscheck_deck.py` gives identical shapes to the tech-file
  rules and to the FreePDK45 KLayout deck (written by others from the kit's
  rule manual) and compares the verdicts case by case:

  | constraint kind | deck rule used | result |
  |---|---|---|
  | `minWidth`, `minSpacing` | METAL1.1, METAL1.2 | agree |
  | `minOppExtension` | METAL1.4, enclosure on two opposite sides | agree on 8 cases |
  | `minExtensionDistance` | POLY.4, active past gate | agree on 4 cases |
  | `spacingTables minSpacing` (width, length) | METAL1.5, wide metal | agree when both shapes are wide; a wide shape next to a narrow one is flagged by the tech-file table (as in LEF) and not by the deck |
  | `antennaModels` `areaRatio` | METAL1_ANTENNA 300:1 | agree on a single-layer case; the deck connects all layers at once, rhythmock per process step |
  | `viaSpacing` with `numCuts`, `minStubInfluenceSpacing`, two-layer `minSameNetSpacing`, cumulative and diffusion antenna ratios | none: no open kit file found that states such a rule | synthetic tests only |

  Caveats: both sides use KLayout's geometry kernel, so this checks the
  interpretation of the rules, not the kernel. The deck's authors mark its
  two-sided via-enclosure rules as unreliable in a comment. At exactly the
  limit the deck's wide-metal rule flags a legal spacing, because its width
  classification moves edges by half a database unit.
* **A real finding from that deck:** FreePDK45 requires metal1 to enclose
  via1 by 35 nm on two opposite sides. The tech file has no such constraint,
  so a layout can pass every tech-file rule and still break it. The deck is
  therefore run as a second rule source (next section).
* **Tech file rules are not the sign-off deck.** A foundry's Calibre / PVS /
  Assura deck has conditional rules, derived layers, density windows and
  antenna checks that never appear in the `.tf`. Those decks are written in
  proprietary languages and are not read. For FreePDK45 the Calibre deck is
  under Mentor's SVRF licence, which limits its use to Calibre, so it is
  neither bundled nor interpreted.
* **"Same net" is approximated** by "same merged polygon"; DRC does not use
  extracted connectivity.
* **Purposes**: only the purposes in `pdk.toml [tech].geometry_purposes`
  (default `drawing`) count as mask geometry.
* The **FreePDK45 tech file itself** has quirks you will see: its `M2_M1`
  via definition draws a 0.065 metal2 pad although `minWidth(metal2)` is
  0.07, and its `minSpacing(poly,contact) 0.09` flags the inside of most
  Nangate cells. Violations found inside an untouched library cell (checked
  on its own) are counted separately as `library_internal` and do not make a
  design dirty.

## Rule decks

`pdk.toml [[drc.decks]]` lists decks that `run_drc` runs in addition to the
tech-file rules. Only decks for KLayout's DRC engine are supported (an open
language); Calibre, PVS and Assura decks are not. Deck violations appear in
the same report with the deck name as prefix (`FreePDK45:METAL1.4`) and,
unless `counts = false`, make the design not clean. Violations that the
placed cells produce on their own are counted as `library_internal`. The
`klayout` program must be installed; if it is not, the report's `decks`
entry says so and only the tech-file rules decide.

## Vias

* Standard vias (`standardViaDefs`) are generated from their parameters.
* Fixed-geometry vias are `customViaDefs` of the tech file and `VIA` blocks
  of the LEF. A custom via only names a Virtuoso cellview, so it is placeable
  only if its shapes are supplied: a `[custom_vias.<name>]` table in
  `pdk.toml` (`shapes = [...]` or `lef_via = "..."`), a LEF via of the same
  name, or a cell of that name in a GDS file of the PDK. `pdk_via_defs` shows
  which are placeable. For FreePDK45 the 27 LEF vias are placeable; the 14
  custom vias point at cells of the NCSU OpenAccess library, which is not
  among the open files used here.

## LVS

* `level="cell"` (default; used by `design_status`): library cells are black
  boxes with LEF pins. Connectivity is extracted over the metal/via stack and
  compared net by net; it reports opens, shorts, missing or extra instances,
  wrong masters, missing port labels and routing that touches a cell's
  internal (non-pin) metal.
* Cell level cannot compare transistors (parametric cells or drawn ones):
  a design that has them gets `devices_not_compared` and no match there;
  transistor level compares them (and `design_status` uses it for such
  designs). A parametric cell is not a black box at cell level: its terminals
  are wired directly (poly to a kit's bare gate is wiring, not a change).
* Both levels report `cell_device_changed` when something drawn changes a
  device inside a placed cell (its gate, diffusion, doping or contacts), or
  when the devices of two placed cells overlap; cell level also when poly is
  joined to a cell's poly, which it cannot follow. Edits that would do that are
  refused; imports are taken and list it. Wiring over a cell is never a change.
  Limits: the layers are those of `[lvs.devices]` (without `active` and `poly`
  nothing is checked, and the LVS answer says so in `cell_devices`); a kit
  whose cells get their well from shapes drawn outside the cell would be
  reported falsely.
* A schematic device's size and model must be possible: positive, on the
  manufacturing grid, a transistor model the kit has, and inside the limits of
  `pdk.toml [devices.<model>]`, else of the model files (`lmin`... of every
  `.model` card; expressions are not evaluated), else of the kit's minWidth
  rules. Model names of resistors, capacitors and diodes are not checked.
* Parametric cells: LVS compares the placed cell's parameters with the
  schematic's and, separately, the transistors extracted from its shapes. Only
  transistors can be schematic devices; resistor, capacitor, diode and bipolar
  cells can be placed, and LVS says they are not compared (`device = "none"` in
  pdk.toml for cells without a device). `auto_place` and `auto_route` do not
  handle parametric cells. GDS from other tools carries no parameters: such
  cells become drawn shapes, and the import says so. The SKILL export of
  parametric cells has never been loaded into Virtuoso, and parameter names of a
  kit's Virtuoso cells may differ from those of its KLayout cells. Cells
  written for Virtuoso (SKILL) cannot run in rhythmock.
* `level="transistor"`: MOS devices always; resistors, diodes and capacitors
  when `[[lvs.devices.resistor]]`, `[[lvs.devices.diode]]` or
  `[[lvs.devices.capacitor]]` describe how to recognise them (region
  expressions over layers, see `lvs_devices.py`). Element kinds without such
  a rule are counted in `schematic_elements_not_compared` and left out of
  the comparison. Bipolars and inductors are not handled. Tested on the open
  library's antenna-diode cell and on a hand-drawn poly resistor; the
  capacitor path is untested. MOS devices are recognised from poly over active
  (n/p by implant and n-well, as configured in `[lvs.devices]`), a netlist is
  extracted over contact and the metal stack, and it is compared with the
  schematic expanded to transistors (W and L included). Hand-drawn
  transistors are covered. Limits: with `bulk = "assume_supply"`
  the well/substrate terminals are assumed tied to the rails, because the
  Nangate cells contain no well taps.

## Simulation

* `simulate` and `simulate_logic` run ngspice on the schematic (cells expanded
  to transistors) or on the netlist extracted from the layout.
* The netlist extracted from the layout has the devices, their connections
  and the wiring's parasitics (`parasitics.py`), each kind switchable:
  wire resistance (a resistor network per net, KLayout's extractor), contact
  and via resistance, capacitance to the substrate (where no lower wiring
  shields it), coupling between nets (one wire over another; each edge's
  fringe to the wiring beside it, below and above, with Magic's model; side
  by side on one layer, value / (spacing + offset), shielded by shapes
  between), and the transistors' junctions. Each kind is checked against hand
  calculations (`tests/test_parasitics.py`); the capacitance also against
  three other programs on GF180MCU layouts (`tests/test_second_opinion.py`;
  each is optional and built or installed on request): Magic itself, whose
  model this is, and kpex's 2.5D engine, which follows the same model (every
  net within 4 % of each), and FasterCap, a 3D field solver, which follows
  none (what a wire adds: to ground and beside a close neighbour within 5 %,
  about 10 % low at 1 um spacing and through floating metal).
* **add_power_straps and a region that cuts every row in two:** it puts a strap at each
  side of the placed rows and joins them through rows that run the whole width. When a
  keep-out (or the edge of a keep-in) splits every row, nothing joins the two sides, so the
  rows on the side without the supply label float and LVS reports the supplies open. A hole
  that leaves some rows whole (above or below it) is fine. The way round today: join the
  two sides' straps with a wire round the region (layout tools), or place on one side only.
* **Known gap, measured with the field solver:** wires on neighbouring layers
  that run alongside each other without overlapping couple about three times
  more than the model says (40 um of Metal2 0.8 um beside a Metal1 wire:
  0.48 fF here and in kpex's 2.5D engine, 0.45 fF in Magic itself, 1.45 fF in
  FasterCap). It is a limit of the rule-based model (Magic's, confirmed by
  running Magic), not of its numbers; the nets' whole capacitance is still
  within a few percent there, their crosstalk is not.
  A second 3D model of the same layouts, built for this check and not kept,
  gave 1.49 fF, and 1.91 fF for the neighbour at 1 um (rule model 1.67).
  Not compared: Calibre xRC, Quantus/QRC (no open extractor was found that
  has a published comparison with them).
* **Where Magic itself differs a little from rhythmock** (and from kpex's
  2.5D engine, which agrees with rhythmock): between nets at the transistors
  Magic has 0.01 to 0.02 fF less (the inverter's input to output: 0.086
  against 0.104 fF), and 7 % less for the Metal2 wire alongside a Metal1
  one. The cause was not looked for.
* **The field solver is a referee for wiring, not the extractor** (decided in
  v0.33.0 after trying it as one). It is right in the limit, and it sees what
  no rule has, but: (1) its tolerance is the change between two mesh
  refinements, not the error. The result comes from below: on a cube and a
  square plate it is 3 to 6 % low at 0.05, 1 to 3 % at 0.01
  (`tests/test_fastercap.py`); the 4 % it sits under the rule model on a plain
  wire is mostly that: a finer mesh moved it up to 1 % under the rule model.
  (2) Its automatic mode judges the whole layout at once: with a 100 um wire
  in the layout it stopped while the small shapes at the transistors were
  still 12 % off; at 0.02 and 0.05 it stopped more than 25 % off there. Trustworthy
  numbers need a mesh that is controlled shape by shape, which is work of
  its own. (3) At the transistors the answer depends on what is taken to be
  inside the transistor model (gate to contact, contact to contact), which no
  solver can decide. (4) One inverter takes 2 to 130 s where the rule model
  takes milliseconds.
* The wire resistance network comes from KLayout's extractor and has no
  independent check beyond hand calculations on straight wires (kpex uses the
  same extractor, and gives the same network).
* Simplifications: one value per layer (no width or density dependence; real
  extractors use tables); everything within `side_halo_um` (8 um in GF180MCU)
  of an edge is looked at, nothing beyond; the diffusion's own resistance and
  the gate's capacitances are left to the transistor model; a well is ground
  (no capacitance or resistance of its own). A kit gives values only for what
  its files hold: FreePDK45 has no side-by-side coupling, no fringe to wiring
  above, and no poly capacitance to the substrate (`rhythmock doctor` and
  `pdk_info` say which are missing).
* Wiring on no net (floating metal) takes capacitance from the nets around it;
  its node is removed exactly, so those nets are coupled through it.
* A layout gives the same netlist each time, except that in rare cases a few
  internal resistor-network nodes of one net are numbered differently (KLayout's
  extractor places them so; the circuit is the same).
* A wire's capacitance is shared over the network nodes on it (half at each end
  of a straight wire, the pi model): right for Elmore delay, an approximation of
  a long wire's distributed delay (a 5 kohm poly feed: 64 ps simulated, about
  75 ps by a hand estimate for the distributed wire; not compared with a finer model).
* `outside_model_range` in the answer names devices whose size the kit's
  model does not cover; the numbers for those mean nothing.
* Results are only as good as the model files in `[spice]`. The bundled
  FreePDK45 models are the nominal corner.
* `simulate_logic` reads outputs as 0 / 1 / x at 30 % and 70 % of the supply,
  at the end of each step. State before a reset is whatever the simulator's
  operating point gives.
* Layout simulation needs a label for every port and supply, like LVS.

## Synthesis and helpers

* Yosys flattens the design and maps to the Liberty library; there is no
  timing optimisation, buffering or clock tree.
* `auto_place`, `add_power_straps` and `auto_route` are simple baselines
  (row packing; a sequential grid router with retries). On the bundled
  examples they produce DRC-clean, LVS-matching layouts, but dense designs
  need lower utilisation and may leave nets for the agent to finish.
  There are no I/O pins on the boundary: a port is a label on its net.
