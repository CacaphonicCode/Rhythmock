# Runbook

## What it does

Rhythmock is a test bench for one question: **can AI models do chip layout?**
It is a stand-in ("mock") for Cadence Virtuoso, written in Python: it reads a
chip kit's files, turns Verilog into a schematic, and lets an AI agent (or a
person, in a web page) draw the layout, which it checks with DRC (the design
rules) and LVS (is it the intended circuit), and can simulate. Agents connect
through an MCP server. Two open kits come with it: FreePDK45 (with the Nangate
cell library) and GF180MCU (with its parametric cells). Licence: GPL-3.0-or-later
(`LICENSE`); the bundled kits keep their own (`rhythmock/THIRD_PARTY.md`).

## How to use it

Needs only [pixi](https://pixi.sh); it installs everything else (Python,
Yosys, ngspice, Icarus Verilog, the test browser) into its own storage on the
first run. Run these in the top folder:

    pixi run test                                                   # the full test suite (installs everything the first time)
    pixi run ui                                                     # the web UI (http://127.0.0.1:8800) and the MCP server for agents (http://127.0.0.1:8765/mcp)
    pixi run rhythmock flow rhythmock/examples/counter4.v --top counter4   # the whole chain on the open kit
    pixi run rhythmock pdk list                                     # the kits
    pixi run rhythmock --pdk gf180mcu doctor                        # check a kit
    pixi run rhythmock tool --list                                  # every tool an agent has, for scripts too
    pixi run test-battery --cases 1 --models sonnet --dry-run       # the AI test battery: what would run (drop --dry-run to run; costs tokens)
    pixi run test-battery --cases 2 --models opus --queue-add       # queue it instead; then: pixi run test-battery --queue (one after another, waits at usage limits)
    pixi run test-battery --pause                                   # pause the queue (running runs are kept as paused, continue later); --pause NAME for one battery

More: `README.md` (user manual), `rhythmock/README.md` (command reference),
`rhythmock/RESTART_GUIDE.md` (installing by hand, other platforms).

## How it works

* `rhythmock/src/rhythmock/`: the program. `pdk.py` and `techfile.py` read a
  kit; `layout.py` holds a layout; `drc.py`, `lvs.py`, `lvs_devices.py` check
  it; `place.py`, `route.py` are the helper placer and router; `spice.py`
  simulates; `tools.py` defines every tool once, and both `server.py` (MCP)
  and `ui.py` (web page) take their tools from it; `api.py` is the session
  that stores designs. Module map: `rhythmock/HANDOFF.md`.
* Geometry is done by KLayout's `klayout.db` module, synthesis by Yosys
  (`yowasp-yosys`), simulation by ngspice.
* **Data:** `USER-DATA/` holds everything that is yours: workspaces
  (`USER-DATA/workspaces/<name>/`, one folder per design with `layout.json`,
  `schematic.json` and its undo history in `history/`), kits
  (`USER-DATA/ProcessDesignKit/<kit>/`, each with a `pdk.toml` of the settings
  that cannot be found by looking), your AI-program list and the price list used
  for test-battery prices (`USER-DATA/agents/`), and test-battery results
  (`USER-DATA/test-battery/`). Git ignores all of it except the READMEs, the
  default AI-program and price lists and the open kits.
* **Large layouts** (20,000 objects or more) also have `layout.journal` next to
  `layout.json`: the edits since it was last written whole (`designfiles.py`).
* **Logs:** each agent run keeps its own folder under its workspace's `runs/`
  (summary, full log, tool calls); test-run logs go to `rhythmock/.tests/`.

## Testing

* **Full suite:** `pixi run test` (about 500 tests and 30 skipped comparisons;
  6 to 12 minutes). Run it before finishing a version.
* **Short suite**, the default while working: `pixi run test-short` (everything
  but the agent runs, the test battery, SPICE, MCP and the browser tests: about
  350 tests in 1.5 minutes). Say which one ran.
* Optional, slower comparisons with other programs: `pixi run -e extract test-extract`
  (needs `pixi run build-magic` and `pixi run build-fastercap` once).

## Context

* **Planned, not implemented:** the rest of scaling to billions of rectangles:
  rhythmock's own DRC and LVS on windows, less memory per object, cells of the
  design placed as arrays (`rhythmock/docs/BACKLOG.md`, item B13). Done in
  v0.49.0: edits, undo and queries of a large layout cost what they change. Items for a commercial kit (bring-up, agreement
  with Calibre) wait for someone who has one: backlog part A. Noted by the
  owner, not started: power/performance/area targets in the Verilog and the
  web UI (B14), six test-battery tiers up to a small RISC-V CPU (B15), PPA in
  test results (B16, low priority), a "should fail" category of intentionally
  impossible circuits to see how agents respond (B17).
* **Deliberately left out:** parsing or running sign-off rule decks in licensed
  languages (Calibre, PVS, Assura): only their results are compared
  (`rhythmock compare`). Licensed kits never go into the repository.
* **Open decisions:** prices for models other than Claude's (Codex, Gemini,
  Antigravity) are not in `USER-DATA/agents/prices.default.toml`: their runs so far
  used the program's own default model, which they do not name, so there was
  nothing to price; add a model there (or in your own `prices.toml`) when one is
  chosen. The backlog says per item what else is undecided.

## Known problems

`rhythmock/docs/LIMITATIONS.md` lists what is checked and what is not.
