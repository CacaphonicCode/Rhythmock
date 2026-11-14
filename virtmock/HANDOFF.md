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

## State (v0.2.0): all of the above works

Verified by `pytest` (38 tests, run on Python 3.10 and 3.13) and by running the flow on the examples:

| design | cells | transistors | result of `virtmock flow` |
|---|---|---|---|
| `mux2` | 1 | 12 | DRC clean, LVS match |
| `adder4` | 20 | 144 | DRC clean, LVS match |
| `counter4` | 16 | 188 | DRC clean, LVS match (also with `examples/constraints_example.json`) |
| `alu8` | 113 | 924 | DRC clean, LVS match at utilisation 0.5 (about 30 s); at 0.7 the helper router leaves 8 nets open |

Transistor-level LVS matches on all of them. The MCP server was exercised
with the official Python client over stdio with SDK 2.3.0 and 1.30.0.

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
* No LLM agent has driven the server yet; only scripted clients
  (`tests/test_mcp.py`, `tests/test_flow.py::test_manual_agent_style_layout`).
  Tool descriptions and `docs/AGENT_GUIDE.md` are therefore untuned.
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
| `lvs_devices.py` | MOS extraction and netlist comparison (transistor-level LVS) |
| `place.py` | row placer with fillers, supply straps |
| `route.py` | grid router: pin access, Dijkstra per net, retry with reordering |
| `render.py` | PNG rendering through `klayout.lay` |
| `netlist_import.py` | SPICE/CDL, structural Verilog and JSON schematic import |
| `interop.py` | GDSII/OASIS import and export, SKILL export, instance-name matching |
| `ui.py` | local web UI (stdlib HTTP server + one HTML page) |
| `api.py` | `Session`: every user-facing operation, returns plain dicts, persists to the workspace |
| `server.py` | MCP tool registration (thin wrappers over `Session`) |
| `cli.py` | `virtmock` command |

To add a tool: add a method to `Session` in `api.py`, wrap it in `server.py`.
To support a new constraint kind: add a branch in `drc._check_rule`, add its
name to `SUPPORTED`, add a case to `tests/test_drc.py` using `mini.tf`.

## Things worth doing next

00. Virtuoso exchange follow-ups: try the SKILL export and a Virtuoso Stream Out
   in a real session; DEF import/export (keeps instance and net names); a SKILL
   dumper that writes virtmock JSON from inside Virtuoso; schematic drawing via SKILL.

0. When the user supplies real kit files (see `docs/FILES_NEEDED.md`): merge
   several tech libraries if the kit uses `refTechLibs`, implement the
   constraint kinds that show up in `unsupported_rules`, and compare DRC/LVS
   against their reference reports.

1. Put a real agent on the server with `--no-auto --freeze-constraints` and a
   constraint file; tune tool descriptions from what it gets wrong. A small
   scoring script (done flag, violation counts, tool calls used) would turn
   this into the benchmark the user is after.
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
