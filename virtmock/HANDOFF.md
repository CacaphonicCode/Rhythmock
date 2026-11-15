# Handoff notes

If you are restarting the project on a new machine, read `RESTART_GUIDE.md` first
(setup, private-file rules, ordered work plan); this file is the reference behind it.
`README.md` is the user manual; this file is the developer state.

## What was asked for

A mock Python environment that
1. reads standard Cadence Virtuoso design-rule / design-kit files, swappable by the user;
2. converts a Verilog file to a schematic, then lets a layout be built for it;
3. validates the layout against the kit's rules;
4. is an MCP server so AI agents can do the layout interactively;
5. lets the user add obstacles ("no layers in region X", "do not modify region X")
   to test whether agents can lay out around them, ideally freeform and not
   only with standard cells;
6. ships as one zip from which a new agent can continue.

## State (v0.6.0): all of the above works

Verified by `pytest` (89 tests, Python 3.10 and 3.13, with ngspice, klayout and Chrome present) and by running the flow on the examples:

| design | cells | transistors | result of `virtmock flow` |
|---|---|---|---|
| `mux2` | 1 | 12 | DRC clean, LVS match |
| `adder4` | 20 | 144 | DRC clean, LVS match |
| `counter4` | 16 | 188 | DRC clean, LVS match (also with `examples/constraints_example.json`) |
| `alu8` | 113 | 924 | DRC clean, LVS match at utilisation 0.5 (about 30 s); at 0.7 the helper router leaves 8 nets open |

Transistor-level LVS matches on all of them. The MCP server was exercised
with the official Python client over stdio with SDK 2.3.0 and 1.30.0.

Added in v0.6.0 (first runs of real AI agents; details in the next section):

* `virtmock tools` / `virtmock call` (`client.py`): command-line client of a
  running server over HTTP, for agents and scripts that cannot attach an MCP
  server natively.
* DRC: every cut must be covered by the layers it connects (`cutNotCovered`),
  and an enclosure value of 0 means "inside". Found by an agent's layout.
* Tool answers are compact JSON text; argument errors say how to call the tool;
  `pdk_rules` lists the deck rules; `pdk_info` explains device recognition;
  vias report their pads; a sixth task (`t1b`, obstacle between two pins).

## Agent runs (2026-11-15)

Purpose: check that the **software** works when a language model drives it,
not to rate the models. Each agent got only `TASK.md` and a wrapper around
`virtmock tools` / `virtmock call` (so: the server's usage notes, the tool
descriptions and the tool answers; no source code, no docs). Server flags
`--no-auto --freeze-constraints`. Results were verified with `virtmock score`
and, for the inverter, by simulation and by looking at the picture.

| run | task | model, effort | outcome | logged calls |
|---|---|---|---|---|
| 1 | `t1_connect_two_cells` | Sonnet, medium | done | 11 |
| 2 | `t5_freeform_inverter` (full custom) | Sonnet, medium | reported done, LVS and simulation right, **but two contacts were half outside metal1 and DRC had not noticed** | 9 |
| 3 | `t1b_connect_two_cells_obstacle` | Haiku, medium | done, route over the keep-out on metal3 | 14 |

Records: `examples/agent_runs/` (call logs, layouts, pictures). What each run
changed in the software is listed as F1-F8, G0-G8 and H1-H7 in the three
commits after `eec4650` and pinned by `tests/test_agent_feedback.py` and
`tests/test_client_http.py`. The important ones:

* **G0, a hole in the checker.** `minEnclosure(metal1 contact) 0.0` was read as
  "no check", and the open deck has no "contact inside metal1" rule. Fixed
  (see above). Lesson: an agent's "done" is only as good as the checks; look at
  the picture of anything an agent declares finished.
* A misspelt design name used to be answered with an empty, "DRC clean" layout.
* With MCP SDK 2.x the server ignored `--port` (listened on 8000).
* Answers were pretty-printed with one number per line and got cut off in the
  agent's context; a missing argument produced validation-library text.

Not yet tried: the larger tasks (t2-t4: place and route 4 to 16 cells by
hand), which need many more calls; a native MCP client (Claude Code with
`claude mcp add`) instead of the bridge; models other than Claude.

To repeat a run: `WORK_IN_PROGRESS.md`, section "How to reproduce a run by hand".

Added in v0.5.0 (refinement pass):

* **Tasks** (`tasks/*.json`, `tasks.py`, `virtmock task`): five graded
  starting points with the prompt for the agent; each has a solution in
  `tests/test_tasks.py`. The level-5 task is a full-custom inverter with no
  library cells; its reference solution (in the test) is clean against the
  tech file and the deck and matches at transistor level.
* **Activity log and score** (`Session.log_call`, `activity`, `score`): every
  MCP and UI tool call goes to `<workspace>/activity.jsonl`; `score` joins the
  outcome with the effort. The UI lists calls live.
* `design_status` / `done` use transistor-level LVS when the schematic has
  primitive devices (`Session.lvs_summary`); before, such designs could never be done.
* **Wiring capacitance** in the layout netlist for simulation
  (`spice.layout_devices`, `Pdk.wire_caps`): lumped C per net from LEF
  `CPERSQDIST` / `EDGECAPACITANCE` or `pdk.toml [parasitics]`.
* UI: place via / label / instance from the selection. Cell-level LVS is about
  five times faster on the 113-cell example.
* Checks done once by hand, not in the test-suite: ten more flow runs (five new
  designs at two densities) all clean and matching; the extracted layout of a
  4x4 multiplier simulated over all 256 input pairs gives a x b every time.
* A randomised three-way comparison (rule by hand, virtmock, deck) over 120
  cases is in `tests/test_crosscheck_deck.py`.

Added in v0.4.0 (answering "can you verify it, and can you fix vias and LVS"):

* **Rule decks** (`deck.py`, `pdk.toml [[drc.decks]]`): KLayout decks run
  through the `klayout` program and merged into `run_drc`. The FreePDK45 deck
  from OpenROAD is bundled. It exposed that the helper router's pin vias had
  no metal1 enclosure, a rule the tech file does not contain.
* **Router**: pin vias now get the enclosure of the via definition, from the
  pin shape itself or from an added pad if that breaks nothing
  (`route._access_candidates.landing`). All four examples are clean against
  the tech file and the deck.
* **Cross-check tests** (`tests/test_crosscheck_deck.py`): same shapes to the
  tech-file rules and to the deck. Results and caveats are tabulated in
  `docs/LIMITATIONS.md`. Three kinds have no counterpart in any open file
  found: `viaSpacing` with `numCuts`, `minStubInfluenceSpacing`, two-layer
  `minSameNetSpacing`.
* **Web UI driven in a real browser** (`tests/test_ui_browser.py`, Playwright
  with the installed Chrome): mouse selection, drawing, constraints, object
  list, zoom, the tool console, undo, live update from an agent's edit.
* **Fixed-geometry vias**: `customViaDefs` are placeable once their shapes are
  supplied (`Pdk.custom_via_shapes` lists the sources); LEF `VIA` blocks are
  parsed and placeable.
* **Devices beyond MOS** in schematic, import, simulation netlists and
  transistor-level LVS: resistors, diodes, capacitors, recognised through
  region expressions in `[[lvs.devices.*]]`. The LVS reference netlist is now
  built directly as a KLayout netlist (`lvs_devices.reference_netlist`).
* Open kits looked at for reference rules: FreePDK45 (bundled). ASAP7 ships
  only a binary `tech.db`. FreePDK15 has an ASCII tech file but sits behind
  NCSU's licence form; the user could download it.

Added in v0.3.0 (second session, working from the user's restart kit):

* DRC for more constraint kinds that virtmock lacked:
  `minExtensionDistance`, `minOppExtension`, two-layer `minSameNetSpacing`,
  `minStubInfluenceSpacing` tables, `viaSpacing` with `numCuts`/`distance`,
  `antennaModels` (`antenna.py`). Rules on `("layer" "purpose")` pairs are
  checked on that pair (`Rule.purposes`, `Layout.region_of`). Constraint-group
  operators: precedence (first identical constraint wins, the rest are
  `shadowed_rules`), `'and`; `'or` is unsupported. Parser: flag parameters,
  `techParam()`, `customViaDefs`. **All of it is tested on synthetic shapes
  only** (`tests/data/minipdk/mini.tf`); none has been compared with the real kit.
* SPICE simulation with ngspice (`spice.py`; tools `spice_netlist`,
  `simulate`, `simulate_logic`; `virtmock sim`), from the schematic or from the
  netlist extracted from the layout. Configured by `pdk.toml [spice]`.
  FreePDK45 nominal models are bundled. No parasitic extraction.
* `tools.py` defines every tool once. `server.py` registers them with the MCP
  SDK and `ui.py` offers all of them in an "All tools" console, so the GUI can
  do whatever the MCP server can (the user's rule; `tests/test_import_ui.py`
  checks the two sets are equal). The console page was checked for script
  syntax and through its HTTP endpoints, not clicked through in a browser.
* CDL reader: `.SUBCIRCUIT`, `*.PININFO` (pin directions), `*.SCALE`,
  `$` annotations, diode/bipolar node counts. Schematic import still accepts
  only `X` and `M` elements.
* Transistor LVS compares MOS only and reports other schematic elements
  (`schematic_elements_not_compared`). `[lvs.devices]` roles accept a list
  of layers.

Added in v0.2.0 on the user's request:

* Python 3.10 support (`tomli` fallback for `tomllib`).
* `schematic_import`: SPICE/CDL, gate-level Verilog or JSON netlist as the
  schematic instead of synthesizing (`netlist_import.py`).
* Web UI (`ui.py`, `virtmock ui`, `virtmock-mcp --ui-port`): live view of a
  design plus manual edits. The page was checked with a headless-Chrome
  screenshot and its HTTP endpoints are tested; mouse interaction (dragging a
  selection) has not been tried in a real browser session.
* Sessions re-read `schematic.json` / `layout.json` when another process has
  written them (`Session._stale`), and write them atomically. This is what
  lets the MCP server, the UI and the CLI share one workspace. There is no
  locking: two writers within the same instant can lose one edit, and undo
  history is per process.
* `docs/FILES_NEEDED.md`: what to collect from a real Cadence installation.
* Virtuoso exchange (`interop.py`): GDSII/OASIS import (`layout_import`) and
  export with instance names in property 1, instance-name matching against the
  schematic by connectivity, and a SKILL export that rebuilds the layout
  natively. GDS/OASIS round trips are tested; **the SKILL script has never
  been run in Virtuoso**, and no file written by a real Virtuoso has been
  imported yet. OpenAccess itself is not read or written.

Not done / not verified:

* No comparison against real Cadence or Calibre results (no licence here).
* Three short runs of real agents were made (section "Agent runs"); the larger tasks
  (t2-t4) have not been tried with an agent.
* Only the FreePDK45 tech file and the hand-written `tests/data/minipdk/mini.tf`
  have been parsed. A commercial `.tf` will contain constraint kinds that end
  up in `unsupported_rules`; that list is the to-do list for a new kit.

## Decisions and why

* **PDK**: FreePDK45 + Nangate, because it is the open kit that ships a
  genuine Virtuoso `.tf`; Cadence's own GPDKs need a Cadence account.
  All kit knowledge lives in `pdks/<kit>/pdk.toml`.
* **DRC source = the `.tf` constraint groups**, not a sign-off deck. The
  FreePDK45 Calibre deck is under the SVRF licence (Calibre use only), and
  SVRF / PVS / Assura are proprietary languages. See `docs/LIMITATIONS.md`.
* **Geometry engine = KLayout's Python module** (`klayout.db`): robust region
  booleans, DRC primitives, net and device extraction, netlist compare, GDS.
* **Verilog to schematic is automated with Yosys** (deterministic, correct by
  construction). The pip package `yowasp-yosys` avoids a native install.
* **Layout is an object list in JSON** (`Layout.objects`), compiled to a
  KLayout layout on demand and cached per revision. Agents get stable ids,
  undo, and plain-JSON persistence in `workspace/<design>/layout.json`.
* **Library-cell violations**: the `.tf` flags the inside of Nangate cells
  (`minSpacing(poly,contact)` mainly). Each master is checked alone once;
  identical markers in the design are reported as `library_internal` and do
  not count. Markers altered by neighbouring geometry do count.
* **Obstacles** are `Layout.constraints` (keep-out / locked, per layer list or
  all), checked at edit time and again in DRC; locked regions keep a geometry
  snapshot so out-of-band changes are caught too.
* **Helpers are baselines, hideable with `--no-auto`**, so the same server
  serves both "agent repairs an automatic layout" and "agent does it all".

## Module map (`src/virtmock/`)

| module | role |
|---|---|
| `techfile.py` | s-expression parser for Virtuoso `.tf`; extracts layers, functions, via defs, routing grids, all constraint entries (`Rule`), stream layers, mfg grid; layer-map reader |
| `lef.py`, `cdl.py` | small LEF (macros, pins, sites, layers) and CDL/SPICE subcircuit readers |
| `pdk.py` | `Pdk`: loads `pdk.toml`, owns tech + library data, layer map, cell layouts |
| `schematic.py` | `Schematic`: instances, ports, primitive devices; SPICE / Verilog / SVG export |
| `synth.py` | Yosys script generation and JSON netlist import |
| `layout.py` | `Layout`: objects, editing with constraint guards, undo, KLayout build, per-layer regions, pin geometry, JSON and GDS |
| `drc.py` | rule interpretation (`_check_rule`), library-internal separation, off-grid, report |
| `lvs.py` | cell-level LVS on the metal/via stack |
| `deck.py` | runs KLayout rule decks and turns their reports into violations |
| `tasks.py` | graded tasks: setup of a starting point and its prompt |
| `antenna.py` | antenna ratio check from `antennaModels` |
| `spice.py` | netlists for simulation, stimuli, ngspice runner, logic sampling |
| `tools.py` | the tool list shared by `server.py` and `ui.py` |
| `lvs_devices.py` | MOS extraction and netlist comparison (transistor-level LVS) |
| `place.py` | row placer with fillers, supply straps |
| `route.py` | grid router: pin access, Dijkstra per net, retry with reordering |
| `render.py` | PNG rendering through `klayout.lay` |
| `netlist_import.py` | SPICE/CDL, structural Verilog and JSON schematic import |
| `interop.py` | GDSII/OASIS import and export, SKILL export, instance-name matching |
| `ui.py` | local web UI (stdlib HTTP server + one HTML page) |
| `api.py` | `Session`: every user-facing operation, returns plain dicts, persists to the workspace |
| `server.py` | registers the functions of `tools.py` with the MCP SDK; answers as compact JSON text; checks argument names before the SDK does (`_guard_arguments`) and logs every call |
| `client.py` | `virtmock tools` / `virtmock call`: MCP client over HTTP for shells and for agents without native MCP |
| `jsonfmt.py` | `compact()`: JSON with short lists and objects on one line |
| `cli.py` | `virtmock` command |

To add a tool: add a method to `Session` in `api.py` and a wrapper in `tools.py`;
it then appears in the MCP server and in the web UI.
To support a new constraint kind: add a branch in `drc._check_rule`, add its
name to `SUPPORTED`, add a case to `tests/test_drc.py` using `mini.tf`.

## Things worth doing next

Real-kit items (see the restart kit's `START_HERE.md` and `kit_data/<confidential kit>_pdk.toml.template`):

* The kit has `customViaDefs`. They become placeable once the user streams
  those via cells out of the Virtuoso technology library (GDS) or their shapes
  are written into `[custom_vias]`; a kit without a technology LEF has nothing else to take them from.
* A kit's cell netlists can contain diodes and resistors. They are compared
  in transistor LVS once `[[lvs.devices.diode]]` / `[[lvs.devices.resistor]]`
  say which layers form them; that needs the real layer names.
* Sign-off decks written for Calibre cannot be run here. A
  KLayout deck for the kit, if one exists or is written, can be.
* Where a kit library has well-tap cells, `[lvs.devices] bulk = "extract"` is the
  right setting there; that path has never been exercised.
* Parasitic extraction for simulation (even area-based capacitance) is not started.
* Simulation of the real kit needs its device models, which the export script
  deliberately leaves out.

00. Virtuoso exchange follow-ups: try the SKILL export and a Virtuoso Stream Out
   in a real session; DEF import/export (keeps instance and net names); a SKILL
   dumper that writes virtmock JSON from inside Virtuoso; schematic drawing via SKILL.

0. When the user supplies real kit files (see `docs/FILES_NEEDED.md`): merge
   several tech libraries if the kit uses `refTechLibs`, implement the
   constraint kinds that show up in `unsupported_rules`, and compare DRC/LVS
   against their reference reports.

1. Run a real agent on the tasks in `tasks/` (setup, score and the activity log
   exist now) and tune tool descriptions and `docs/AGENT_GUIDE.md` from what it
   gets wrong. Done for t1, t1b and t5 (section "Agent runs"); t2-t4 are open.
2. Try a commercial or Cadence GPDK `.tf` and work through `unsupported_rules`
   (likely: `minNumCut`, `minViaSpacing`, `minEndOfLineSpacing`, `minStep`,
   `viaStackingLimits`, one-/two-dimensional tables with other indices, antenna).
3. Cross-check DRC against an independent engine. The OpenROAD flow scripts
   carry a KLayout deck for this kit (`flow/platforms/nangate45/drc/FreePDK45.lydrc`);
   it needs the KLayout application (the pip module has no DRC script engine).
4. Optional reader for an open rule-deck format so sign-off-style rules can be
   added without the proprietary languages.
5. Router: rip-up and re-route, wrong-way jogs, boundary I/O pins, and
   honouring `net` tags of pre-drawn wires. Placer: wirelength-driven swaps.
6. Device LVS: several Vt flavours per polarity, resistors/capacitors, real
   well-tap checking with tap cells (`bulk = "extract"`).
7. Parameterised transistor generator (pcell-like `add_mos` tool) so agents can
   do full-custom layout without drawing every contact by hand.
8. Same-net spacing with real connectivity; density windows.

## Development conventions

* Git identity for this repository: `Local Dev <local@localhost>`.
* The user prefers documented, versioned snapshots of major changes; with git
  in place that means descriptive commits, and this file kept current.
* `pytest` must stay green; add a test with every rule type or tool.
* Kit files are never edited in place and nothing kit-specific goes in code.
