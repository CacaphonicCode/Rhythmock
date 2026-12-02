# rhythmock

A mock Cadence-Virtuoso-style environment in Python. It takes a Verilog file,
turns it into a schematic, and gives AI agents (or you) a layout canvas that is
checked against the design rules of a real Virtuoso technology file. It runs as
an MCP server, as a command line tool, or as a Python library.

    Verilog --Yosys--> schematic (library cells / transistors)
                          |
                          v
            layout canvas (cells, rects, paths, vias, labels)
                          |
       DRC from the .tf constraint groups + user keep-out / locked regions
       LVS at cell level and at transistor level (device extraction)
                          |
                          v
                     GDSII, PNG, reports

The bundled PDK is FreePDK45 (NCSU's open 45 nm kit, real Virtuoso tech file)
with the Nangate Open Cell Library. The PDK is a folder plus one `pdk.toml`;
swap it for your own kit without touching the code (see `docs/PDK_GUIDE.md`).

## Install

With [pixi](https://pixi.sh) (the supported way; see `../README.md`, "What
you need"):

    pixi run test              # first time: installs Python, the packages, ngspice and the test browser
                               # into ../.pixi/, at the versions pinned in ../pixi.lock; then 142 tests

In this README, commands are written bare (`rhythmock ...`); prefix them with
`pixi run`, or run `pixi shell` once to get a shell where they work as
written.

By hand, without pixi (Python 3.10 or newer; for developers who keep their
own environment, see `RESTART_GUIDE.md`, sections 3.1 to 3.4):

    python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
    pip install -e ".[dev]"
    pytest

Dependencies (all from PyPI, no EDA tools needed): `klayout` (geometry engine,
GDS, rendering), `yowasp-yosys` (synthesis; a native `yosys` on PATH is used
instead if present), `mcp` (server SDK, 1.x or 2.x), `tomli` (Python 3.10 only).

External programs. pixi installs the first and last; by hand, without
them, the rest works and the related tests are skipped (the skip reason says
what is missing):

| program | used for | with pixi | by hand |
|---|---|---|---|
| `ngspice` | the SPICE simulation tools, and the Simulate tab of the web UI | installed (not on Apple-silicon Macs) | `sudo apt install ngspice` |
| Icarus Verilog (`iverilog`, `vvp`) | `verilog_simulate`: Verilog testbenches | installed (not on Apple-silicon Macs) | `sudo apt install iverilog` |
| `klayout`, the application | running rule decks live, as a second rule source in `run_drc` | **not included** (conda-forge's build has no Ruby); optional: the tests replay recorded deck verdicts | a current package from https://www.klayout.de/build.html (tested 0.30.13); Ubuntu 22.04's `apt install klayout` gives 0.26.2, which crashes, and rhythmock then skips the deck and says why |
| Playwright's Chromium | `tests/test_ui_browser.py` and `tests/test_ui_flow_browser.py`, which drive the web UI in a real browser | downloaded by `pixi run test` | `pip install playwright` and `python -m playwright install chromium` |

## Quick start

    rhythmock flow examples/counter4.v --top counter4

    synthesis : {"AND3_X1": 1, "AND4_X1": 2, ... "DFF_X1": 4, ...}
    placement : 16 cells, 6 rows, core [0.0, 0.0, 7.6, 8.4]
    routing   : 20 nets routed, 0 failed
    DRC       : clean {} constraint violations: 0 (library-internal, not counted: 535)
    LVS       : match {}
    GDS       : USER-DATA/workspaces/default/counter4/counter4.gds
    picture   : USER-DATA/workspaces/default/counter4/counter4.png

With obstacles:

    rhythmock flow examples/counter4.v --top counter4 --design c4_obstacles \
             --constraints examples/constraints_example.json

Starting from an existing schematic instead of Verilog:

    rhythmock import my_block.cdl --design my_block            # then place/route by agent or by hand
    rhythmock flow my_block.cdl --design my_block              # or run the automatic flow on it

Other commands: `rhythmock ui`, `rhythmock info`, `rhythmock status <design>`, `rhythmock drc <design>`,
`rhythmock lvs <design>`, `rhythmock render <design>`,
`rhythmock constrain <design> keepout --x 150 350 --y 0 500 [--layers metal2 metal3]`.

## Web UI

    rhythmock ui --workspace workspace --port 8800             # http://127.0.0.1:8800, without an agent
    rhythmock-mcp                                              # the MCP server serves the same UI on 8800 by default

Whenever an agent's program starts the MCP server, the UI comes with it: open
http://127.0.0.1:8800. If that port is taken (for example by a `rhythmock ui`
started earlier), the server starts without its own UI and says so on
stderr; a UI on the same workspace shows the agent's work either way.
`--ui-port N` picks another port, `--ui-port 0` turns it off.

![web UI](docs/ui.png)

**Workspaces and kits panel** (the header's folder button; `/api/workspaces`,
`/api/workspaces/new|open`, `/api/workspace/kit`, `/api/kits/new|check`):
switching restarts the process in place (`restart.py`: `os.execve` with the
same arguments minus `-w`/`--workspace`/`--pdk`, `RHYTHMOCK_WORKSPACE` set,
exit functions run first). `make_handler(..., restart, restart_refusal)`:
`server.py` refuses for stdio (it would cut off the agent program) and
`--fixed-workspace` (`agent prompt` runs); the page also refuses while an
Assistant run is going. These requests deliberately have no MCP tool
(`test_parity.py`). The panel also lists the workspace's runs
(`Workspace.run_rows()`, shared with `report --all`; `/api/runs/file` shows
summary / report / verbose log) and snapshots (`/api/workspaces/snapshot/new
|restore|diverge`; a restore restarts the process in the same workspace, and
asks for "anyway" when an agent called less than a minute ago). The page
waits for a new `server_started` id after a restart. A task from the AI agents
tab writes `runs/<time>-web-<words>/` (`Runner(record_runs=True)`). **Layers**: a checkbox list on the left (hidden layers in
the browser's localStorage), sent as `/img?layers=...`, in chip order
(`Pdk.layer_order()`: the kit's layer list up to the first metal, then the
via-definition chain, then markers; `pdk.toml [layers] order` overrides; agents
get `layer_stack` from `pdk_info`). The picture: wheel zooms, a mostly
sideways scroll pans, right/middle-drag or Space+drag pans.

**AI agents tab** (formerly "Assistant"). Starts an AI agent program from the agent list:
the owner's own `USER-DATA/agents/assistants.toml` if they made one (by adding or
editing an agent on the tab, or `rhythmock assistants add`), else the default list
`USER-DATA/agents/assistants.default.toml`; or `--assistants PATH`. **Add an agent...**,
**Edit the list...** and **Back to the default list** set agents up from the page with your request and what you have open, and shows its
output live (Stop ends it). Any provider: an entry is a name and a command
line with `{prompt}` (one argument, no shell) or the request on standard
input. The program uses the MCP tools like any agent. The web server answers
only its own page (Host and Origin are checked), so other web sites in the
same browser cannot start assistants or change designs.

*Health check* (Check button, or `rhythmock assistants`): for each entry,
whether the program is installed, starts (`--version`) and is connected to
rhythmock (the entry's `check` command mentions "rhythmock", or its command
passes `{mcp_url}` itself). *Test* runs the assistant once with a request to
call `list_designs`, and passes only if that call reaches rhythmock. Every run
lists the agent calls made while it ran and warns when there were none: an
agent program that is not connected, or was refused the tools, normally still
exits 0 (seen with Claude Code 2.1.330).

*Workspaces* (`workspaces.py`): named workspaces in `Rhythmock/workspaces/`
(git-ignored; `RHYTHMOCK_WORKSPACES` moves it). Agent programs read
instruction files such as CLAUDE.md from their folder and the folders above,
so `agent_folder` starts them from a temporary folder below such files. `-w NAME` (= `workspace load NAME`, or `RHYTHMOCK_WORKSPACE`)
chooses one for every command and for `rhythmock-mcp`; `--workspace PATH` is
unchanged. A workspace holds `workspace.json` (name, kit, declared agent),
`inputs/`, one folder per design, `runs/`, `snapshots/`, `activity.jsonl`
and `approvals/`; designs may not take those names. A snapshot copies the
designs and inputs into `snapshots/<name>/files/`; restore snapshots the
current state first, and is refused while an MCP server is attached
(`agent_server.json`) unless `--force`. Diverge makes a new workspace from a
snapshot, `workspace new X --from Y` from another workspace's current state.

*User data* (`userdata.py`): `Rhythmock/USER-DATA/` holds `workspaces/`,
`ProcessDesignKit/`, `agents/assistants.toml` and `kit_records/`; git ignores it
except the READMEs, `agents/assistants.default.toml` (the default agent list) and the
open-source kits in `ProcessDesignKit/` (`freepdk45/`, `gf180mcu/`). `RHYTHMOCK_USER_DATA` moves it (tests use a
temporary one). Without `-w`/`--workspace`, commands use the named workspace
`default`, made the first time a command works on it.

*Command-line tools* (`clitool.py`): `rhythmock tool NAME key=value ...` runs
any tool of `tools.build_tools` as the owner (helpers on, the owner's
obstacles editable, logged with source "cli"); `tool --list [--json]`,
`tool NAME --doc`, `--args JSON`. `tests/test_cli_tools.py` checks that every
MCP tool is listed and does a whole design with it.

*Kits* (`kits.py`): every folder in `USER-DATA/ProcessDesignKit/` is one
kit, named by its folder (`RHYTHMOCK_KITS` moves it); git keeps only
`freepdk45/`. `--pdk` takes a name there or a path. A named workspace records
its kit in `workspace.json` (`workspace new X --pdk KIT`; default
`$RHYTHMOCK_PDK`, else freepdk45; copies and diverges keep it; workspaces from
before v0.19.0 adopt the kit they are first opened with). `kits.for_workspace`
is how every command, the MCP server and `agent prompt` pick the kit, and it
refuses a `--pdk` naming another one. `pdk list | show | use KIT` (`use` only
while the workspace has no designs and no server is attached). `pdk new NAME`
makes a kit folder with `technology/`, `design_rules/`, `cell_library/`,
`device_models/`, `reference/` (a README each) and a settings-only `pdk.toml`.
*A kit is its folders* (`kitlayout.py`): `Pdk` reads the files from them on
every load (technology LEF first by content, a typical Liberty preferred,
every `.lydrc` run, other decks reported as reference, `.lib` models need a
section in `[spice] model_libs`); a choice the folders leave open is an error
naming the files and the `pdk.toml` key that settles it. Explicit `[files]`,
`[spice] models`/`model_libs` and `[[drc.decks]]` still win (flat kits such as
`tests/data/minipdk`). `pdk.toml` is optional for a kit in the folder layout.

*Unattended runs* (`rhythmock [-w NAME] agent prompt "PROMPT" [-a NAME]
[-m MODEL] [-f FILE]...`, `autorun.py`): `agent init` declares the
workspace's agent after a health check; `prompt` uses it (or `-a`), makes a
new workspace when none is chosen, snapshots a non-empty one ("before
<run>"), and keeps `runs/<time>-<words>/` with `prompt.txt`, `report.txt`
(the full log, written as it goes: header, the request sent, then
`[mm:ss] call|agent|wait ...` lines with every MCP call's arguments and
errors from the activity log, the agent's output rendered readably, then the
summary), `report.json`, `verbose-log.txt` / `.jsonl` (the agent's own events
in full: reasoning, text, tool calls and results, with its raw lines),
`summary.txt` / `summary.json` (with `tokens`) and `server.log`.
*Agent output* (`agentlog.py`): an assistants.toml entry's `output` names the
format its command writes (claude-stream-json, codex-json,
gemini-stream-json, opencode-json, json-lines, text); `Runner` feeds every
line through `AgentStream`, which yields events and normalized token totals
(input incl. cache, cache read/write, output, reasoning, cost; raw numbers
kept). `report --all` tabulates a workspace's runs. *Untested programs*:
`assistants.trust(a)` warns when an entry has no `verified` or its format is
not in `agentlog.VERIFIED_FORMATS` (a note when the installed version differs);
the warning is in the run header, every summary/report/verbose file
(`"untested"` in the JSON), `report --all` (`!`), `rhythmock assistants` and
the web UI. `agent verify -a NAME [--record]` runs a small whole design and
checks the integration (`docs/TESTING_AGENTS.md`). It starts `rhythmock.server`
over HTTP on free ports (8765 / 8800 or the next free ones) and starts the
assistant in an empty `agent-workdir/` of the run, or in a temporary folder when the workspace has
instruction files above it (any workspace inside this repository); the
AI agents tab starts in `<workspace>/runs/web/` under the same rule. The preamble says
the run is unattended, covers partial tasks, and lists the stages for a whole
design. Check results are kept in `<design>/checks.json` with a fingerprint
of the schematic and layout, so `design_summary` marks results older than the
last edit. SPICE runs keep their circuit, waveform data and log in
`<design>/sim/spice/`, the Verilog simulation in `<design>/sim/`.

*Approval* ("Ask me before agents change designs"): every agent call to a tool
that is not in `approvals.READ_ONLY` waits until the owner presses Allow or
Deny in a box on the page (10 minutes without an answer = Deny); the agent
gets an error on Deny. It is rhythmock's own check, so it works for every
provider: the agent program is told to trust the rhythmock tools
(`assistants.default.toml` does that per program) and rhythmock asks instead.
Requests are files under `<workspace>/approvals/`; only the page answers them
(there is deliberately no MCP tool for it).

**Editing and saving.** With Select, click a shape, via, label or cell to
select it (click the same spot again for the next object underneath); its
fields appear under "Selected object" and can be changed. Drag it to move it,
drag a corner of a rectangle to resize it; arrow keys nudge it (Shift: ten
steps), Delete removes it. Dragging on an empty part of the picture marks a
region to draw into. Every edit is written to the design at once (that is how
the page and an agent share it) and is one step in its history: **Undo** /
**Redo** in the header (Ctrl+Z, Ctrl+Y) go through those steps, whoever made
them; the "History and saved versions" panel lists them. **Save** (Ctrl+S)
keeps the design as a numbered version; the header says "saved" or how many
changes there are since the last save; **Revert** goes back to it and **Save
as** copies the design under a new name. An agent can undo only its own
changes. The history lives in `workspace/<design>/history/`.

The page can do everything the MCP server can, from an empty workspace. The
picture of the layout is on the left with a **tool strip** above it; the
right-hand panel has a tab per step: **Design** (the open design's Verilog, which can be edited and applied;
a new design from Verilog
typed in or from a file, a netlist, a GDS/OASIS file, or an empty schematic;
the schematic; import and export), **Layout** (the selected object, the
automatic helpers, keep-out and locked areas, the layer legend), **Check**
(DRC; LVS at cell or transistor level), **Simulate** (SPICE netlist, logic
check with a table, transient run with a waveform plot; needs ngspice),
**History**, **Agent** (every tool call) and **All tools**.

**Drawing.** Pick a tool above the picture (or press its key): **Select**
(V), **Rectangle** (R, drag), **Via** (A, click), **Label** (T, click),
**Keep-out** (K, drag), **Locked** (L, drag), **Region** (G, drag). Layer,
net, via type, label text and the area settings sit beside the tools. Esc
returns to Select. The mouse wheel zooms around the pointer; the middle
button, or Space and drag, pans. Every control calls one of
the MCP tools, so what you do is logged like an agent's call, and
`tests/test_parity.py` fails if one side gains an operation the other lacks.

Pictures show the x = 0 and y = 0 axes, a grid and its coordinates in
microns, so you can tell where you are; agents' `render` shows the same.

It also runs **next to a running agent**: start it on the agent's workspace
and the header says "agent attached" (the MCP server keeps
`<workspace>/agent_server.json` fresh while it runs; `list_designs` reports it
too). Region constraints record who made them: the agent cannot remove the
ones you make here, frozen or not.

The page shows the layout, status, DRC and LVS results of a design and
follows the workspace files, so an agent's edits appear within a second or
two. You can drag a region on the picture and then draw a rectangle on a
layer, add a keep-out or locked region, list and delete the objects in it,
place a via or a label at its centre, place an instance at its corner, or
zoom; buttons run the placement and routing helpers, undo, and export GDS. An
activity list shows the tool calls agents make as they happen. The "All tools" panel lists every tool of the MCP server (it is built
from the same list, `src/rhythmock/tools.py`) with a form for its arguments,
so anything an agent can do can also be done from the page. Changes you make are saved to the same files and are seen by the agent
on its next tool call. Region constraints can be edited from the UI even when
they are frozen for agents. It binds to 127.0.0.1 and has no login.

The exported GDS also opens in KLayout or Virtuoso if you prefer those.

## Agent experiments

    rhythmock task list
    rhythmock --workspace ws task setup t3_route_counter_obstacles      # creates the design and ws/<design>/TASK.md
    rhythmock-mcp --workspace ws --no-auto --freeze-constraints          # UI at http://127.0.0.1:8800
    rhythmock --workspace ws score t3_route_counter_obstacles           # after the agent has finished

`tasks/` holds six graded starting points, from connecting two placed cells
to drawing an inverter from individual transistors with no library cells.
Each has a solution in `tests/test_tasks.py`, so every task is known to be
solvable. `TASK.md` is the text to hand to the agent. Every tool call made
through the MCP server or the web UI is appended to
`<workspace>/activity.jsonl`; `score` (also an MCP tool and in the UI)
reports the outcome (done, DRC, constraint and LVS numbers) and the effort
(calls, edits, checks, errors, time), and the UI shows the calls as they happen.

## Simulation

    rhythmock sim counter4 --clock clk --vectors vectors.json      # logic check, layout against schematic

`simulate_logic` applies input vectors (all combinations by default, or one
per clock cycle with `clock`), reads the outputs as 0/1/x and, with
`source="both"`, lists every step where the netlist extracted from the layout
behaves differently from the schematic. `simulate` runs a transient with
stimuli given as levels, clocks, bit patterns or piecewise-linear points and
returns edges, sampled waveforms, `meas` results and average supply power.
With the layout as source the netlist also carries the wiring's parasitics:
wire and via resistance, capacitance to the substrate and between nets, and
the transistors' junctions, from the kit's files or `pdk.toml [parasitics]`.
Each kind can be switched off (`parasitics` = true, false or a list; the web
page has a box for each; `rhythmock sim --parasitics none`).
`spice_netlist` writes the subcircuit used. The simulator command and the
model files are set in `pdk.toml [spice]`. See `docs/LIMITATIONS.md` for
what the simulation does not include (parasitics, above all).

## Schematic input

Three ways to get a schematic:

| source | how | notes |
|---|---|---|
| Verilog RTL | `synthesize` | Yosys maps it to library cells |
| existing netlist | `schematic_import` / `rhythmock import` | SPICE or CDL (`X` cell instances, `M` transistors, hierarchy is flattened), gate-level Verilog of library cells (taken as-is), or rhythmock JSON |
| by hand | `schematic_new` + `schematic_edit` | add cell instances, primitive transistors, ports |

A Virtuoso schematic cellview is an OpenAccess database and cannot be read
directly: export it from Virtuoso with File, Export, CDL and import that.
Cells named in the netlist must exist in the loaded PDK's library;
transistors (`M` lines with W and L) need no library.

## Exchanging files with Virtuoso

Virtuoso stores cellviews in OpenAccess, a binary database that can only be
read or written through the OpenAccess libraries, so rhythmock does not touch
it directly. It uses the formats Virtuoso itself imports and exports:

| direction | what | rhythmock | in Virtuoso |
|---|---|---|---|
| Virtuoso to rhythmock | layout | `rhythmock import-layout chip.gds --design d` | File, Export, Stream (GDSII or OASIS) |
| Virtuoso to rhythmock | schematic | `rhythmock import block.cdl --design d` | File, Export, CDL |
| Virtuoso to rhythmock | technology | `pdk.toml` `techfile =` | Technology File Manager, Dump |
| rhythmock to Virtuoso | layout | `rhythmock export d --format gds` (or `oasis`) | File, Import, Stream |
| rhythmock to Virtuoso | layout, native | `rhythmock export d --format skill --cell-lib <lib>` | `load("d.il")` in the CIW, then call the function it prints |
| rhythmock to Virtuoso | schematic | `rhythmock export d --format cdl` (or `verilog`) | File, Import, Spice / Verilog |

The same operations are in the web UI under "Import / export" (type a file
path, press a button) and are MCP tools (`layout_import`, `export_layout`,
`schematic_import`, `schematic_export`).

Notes:

* On layout import, cells whose names match PDK library cells become
  instances (the PDK's own copy of the cell is used), other hierarchy is
  flattened to polygons, text becomes labels, and layers are translated
  through the PDK layer map; shapes on unmapped layers are counted in the
  result and dropped.
* Stream files carry no instance names. If the design has a schematic,
  instances are renamed to match it by cell type and connectivity so that
  cell-level LVS works. rhythmock's own GDS/OASIS keeps names in property 1.
* The SKILL script creates a real layout cellview with instances of your
  standard-cell library plus rectangles, polygons and labels (vias are
  written as their shapes). It was generated from the documented `db*`
  functions but has not been run in Virtuoso.

Three such runs were made with Claude Sonnet and Haiku (connect two cells;
the same around a keep-out; draw an inverter from polygons). All three finished
in 9 to 14 tool calls; their records are in `examples/agent_runs/`, and what
they revealed about the software, including one hole in the DRC, is in
`HANDOFF.md` under "Agent runs".

An agent that cannot attach an MCP server itself (or a shell script) can use
the same tools through a running HTTP server:

    rhythmock-mcp --workspace ws --no-auto --transport streamable-http --port 8765 &
    rhythmock tools --url http://127.0.0.1:8765/mcp                  # usage notes and tool list
    rhythmock tools run_drc --url ...                                # one tool in full
    rhythmock call design_status '{"design": "t1_connect_two_cells"}' --url ...

(`RHYTHMOCK_URL` can replace `--url`; arguments may be `@file.json`; pictures
are saved to `--out-dir`.)

## MCP server

    rhythmock-mcp --transport streamable-http --port 8765               # HTTP: what `pixi run ui` runs
    rhythmock-mcp --pdk freepdk45 -w default                      # stdio: started by the agent's program

Both also serve the web UI (port 8800). **The usual way** is HTTP: you start
rhythmock (`pixi run ui`), the web UI and the MCP server run in that one
program, and the agent connects to its address. Claude Code, once:

    claude mcp add --transport http rhythmock http://127.0.0.1:8765/mcp

For agent programs that can only start a server themselves (stdio), through
pixi (run `pixi run test` once beforehand, so the first start is not the
installation):

    claude mcp add rhythmock -- pixi run --manifest-path /abs/path/pixi.toml mcp -w default

Generic client config (Claude Desktop, Cursor, ...), through pixi. Give the
full path of `pixi` (`~/.pixi/bin/pixi`, or `which pixi`): these programs do
not read `~/.bashrc`, so a bare `pixi` may not be found.

    {"mcpServers": {"rhythmock": {
        "command": "/home/you/.pixi/bin/pixi",
        "args": ["run", "--manifest-path", "/abs/path/pixi.toml", "mcp", "-w", "default"]}}}

With an environment made by hand, the command is the environment's
`rhythmock-mcp` instead:

    claude mcp add rhythmock -- /abs/path/.venv/bin/rhythmock-mcp --pdk freepdk45 -w default

Options for agent experiments:

| option | effect |
|---|---|
| `--no-auto` | hides `auto_place`, `add_power_straps`, `auto_route`: the agent must do the layout itself |
| `--constraints file.json` | region constraints applied to every new layout |
| `--ui-port N` | port of the web UI the server serves (default 8800; `0` = no UI). A taken port is skipped with a note on stderr |
| `--freeze-constraints` | hides `constraint_add` / `constraint_remove`: the agent cannot change the obstacles |

Tools (all coordinates in microns):

| group | tools |
|---|---|
| PDK | `pdk_info`, `pdk_rules`, `pdk_via_defs`, `pdk_list_cells`, `pdk_cell_info` |
| schematic | `synthesize`, `verilog_get`, `schematic_import`, `schematic_get`, `schematic_export`, `schematic_new`, `schematic_edit` |
| layout | `layout_place`, `layout_add_shapes`, `layout_modify`, `layout_move`, `layout_delete`, `layout_clear`, `layout_query`, `layout_instance_pins`, `layout_net` |
| history and saving | `undo`, `redo` (shared with the web UI; an agent undoes only its own changes), `design_history`, `design_save`, `design_revert`, `design_save_as` |
| helpers | `auto_place`, `add_power_straps`, `auto_route` |
| checks | `run_drc`, `run_lvs` (level `cell` or `transistor`), `design_status`, `design_summary` (one line per stage, from Verilog sim to saving; also `rhythmock summary` and the Summary button) |
| checking against Verilog | `verify_against_verilog` (a Yosys proof, LVS and SPICE: does the layout do what the Verilog says) |
| simulation | `spice_netlist`, `simulate`, `simulate_logic` (SPICE, on the synthesized gates); `verilog_simulate` (the Verilog itself with a testbench, Icarus Verilog) |
| monitoring | `activity`, `score` |
| obstacles | `constraint_list`, `constraint_add`, `constraint_remove` |
| output / exchange | `export_layout`, `export_gds`, `layout_import`, `render`, `list_designs` |

`docs/AGENT_GUIDE.md` is a walkthrough written for the agent that will use them.

## Region constraints (obstacles)

    {"kind": "keepout", "layers": "all",              "x": [150, 350], "y": [0, 500]}
    {"kind": "locked",  "layers": ["metal1","poly"],  "bbox": [x1, y1, x2, y2], "mode": "enforce"}

* `keepout`: no geometry on the listed layers may overlap the region.
* `locked`: geometry on the listed layers inside the region is frozen as it
  was when the constraint was added; adding, changing or deleting is refused,
  and DRC compares against a stored snapshot.
* `mode: notify` (default) lets a keep-out edit through with a warning and
  reports it in DRC, so you can measure whether an agent avoids obstacles.
  `mode: enforce` rejects the edit.

Add them from a file (`--constraints`), the CLI (`rhythmock constrain`), the
MCP tool `constraint_add`, or Python (`Layout.add_constraint`).

## Is Verilog-to-schematic automated?

Yes. Logic synthesis and technology mapping are a solved, deterministic
problem, so Yosys does it: the result is correct by construction and
repeatable, which an LLM cannot promise. Agents can still edit the schematic
(`schematic_edit`) or build one from scratch, including primitive transistors
for full-custom work.

## Using your own kit

    rhythmock --pdk mykit doctor                 # what is missing or unsupported, and what to do
    rhythmock --pdk mykit via-cells --out dir    # script and steps to export custom vias from Virtuoso
    rhythmock --pdk mykit --workspace ws compare --gds ref.gds --calibre ref.drc.results

`doctor` checks a kit configuration (`pdk.toml`, see `docs/PDK_GUIDE.md`) and
prints a fix for every problem. `compare` takes a reference layout and
Calibre's ASCII DRC results for it and reports, by location, where rhythmock
and Calibre agree and differ. The order of work for a real kit is in
`docs/BACKLOG.md`, part A.

## Rule decks

A tech file holds only part of a kit's rules. `pdk.toml [[drc.decks]]` adds
decks written for KLayout's DRC engine as a second rule source: `run_drc`
runs them through the `klayout` program and merges their violations into the
same report (`FreePDK45:METAL1.4`, ...). The bundled FreePDK45 deck was
written independently from the kit's rule manual; it is what showed that the
tech file lacks the kit's via-enclosure rule. Calibre, PVS and Assura decks
cannot be run.

## How faithful is the DRC?

Read `docs/LIMITATIONS.md` before relying on it; it has a table of which
rule kinds were cross-checked against the independent deck and which were
not. In short: rule values and
layers come straight from the constraint groups of the Virtuoso `.tf`, each
rule type has a documented geometric interpretation, and rules that are not
understood are listed in every report under `unsupported_rules`. It has not
been compared against a real Virtuoso or sign-off run, and sign-off decks
(Calibre, PVS, Assura) contain rules a tech file does not.

## Layout of this repository

    src/rhythmock/      the package (see HANDOFF.md for a module map)
    USER-DATA/ProcessDesignKit/freepdk45/    bundled PDK + pdk.toml + licences
    examples/          Verilog examples, constraint file
    tasks/             graded starting points for agent experiments
    tests/             pytest suite, miniature test PDK
    docs/              PDK_GUIDE, FILES_NEEDED, AGENT_GUIDE, LIMITATIONS
    RESTART_GUIDE.md   how to continue the work on another machine (Linux server, WSL, Windows)
    HANDOFF.md         project state, decisions, next steps (start here to continue the work)
    THIRD_PARTY.md     where the bundled files came from and their licences
