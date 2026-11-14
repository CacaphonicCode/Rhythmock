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
| `minSpacing L1 L2` | separation of non-overlapping L1 / L2 shapes |
| `minEnclosure OUT IN` | margin where IN lies in OUT, plus IN shapes straddling the OUT edge; value 0 is skipped |
| `minExtension L1 L2` | L1 must extend past L2 (end-cap) |
| `minOverlap L1 L2` | minimum overlap dimension |
| `minArea L`, `minHoleArea L` / `minEnclosedArea L` | polygon / hole area |
| `minDensity L`, `maxDensity L` | density over the whole layout bounding box (no stepping window) |
| `spacingTables minSpacing L` | width- and (optionally) parallel-length-dependent spacing |
| manufacturing grid | vertices of drawn shapes and instance origins |
| region constraints | keep-out overlap, locked-region changes |

Anything else in the file (for example `minNumCut`, antenna models, via
stacking limits) is listed under `unsupported_rules` in each DRC report.

Known differences from a real Virtuoso session:

* **Not cross-checked against Cadence tools.** No licence was available, so
  agreement with Virtuoso DRD, Assura, PVS or Calibre on the same layout is
  untested. The per-rule tests in `tests/test_drc.py` check the intended
  geometry only.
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

## LVS

* `level="cell"` (default; used by `design_status`): library cells are black
  boxes with LEF pins. Connectivity is extracted over the metal/via stack and
  compared net by net; it reports opens, shorts, missing or extra instances,
  wrong masters, missing port labels and routing that touches a cell's
  internal (non-pin) metal.
* `level="transistor"`: MOS devices are recognised from poly over active
  (n/p by implant and n-well, as configured in `[lvs.devices]`), a netlist is
  extracted over contact and the metal stack, and it is compared with the
  schematic expanded to transistors (W and L included). Hand-drawn
  transistors are covered. Limits: one model name per polarity, MOS devices
  only (no resistors, capacitors, diodes), and with `bulk = "assume_supply"`
  the well/substrate terminals are assumed tied to the rails, because the
  Nangate cells contain no well taps.

## Synthesis and helpers

* Yosys flattens the design and maps to the Liberty library; there is no
  timing optimisation, buffering or clock tree.
* `auto_place`, `add_power_straps` and `auto_route` are simple baselines
  (row packing; a sequential grid router with retries). On the bundled
  examples they produce DRC-clean, LVS-matching layouts, but dense designs
  need lower utilisation and may leave nets for the agent to finish.
  There are no I/O pins on the boundary: a port is a label on its net.
