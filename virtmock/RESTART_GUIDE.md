# Restart guide

For a new agent (or person) continuing this project on a machine where the
real design-kit files can stay private. Read this file first, then
`HANDOFF.md`. Everything you need is in this repository; nothing depends on
the conversation that produced it.

## 1. What this is and what the owner wants

`virtmock` is a Python mock of a Cadence Virtuoso schematic/layout
environment. It reads a real Virtuoso technology file, turns Verilog (or an
imported netlist) into a schematic, offers a layout canvas checked by DRC and
LVS, and exposes all of it as an MCP server so AI agents can do layout.

The owner's goals, in their words and order of importance:

1. Use standard Virtuoso design-rule and design-kit files, **swappable**, never hard-coded.
2. Verilog (or an existing schematic) to schematic to layout, validated against the same rules as the real environment.
3. An MCP server other agents drive, to study whether agents can lay out circuits **around obstacles** (keep-out and locked regions), including freeform layout, not only standard cells.
4. A UI to watch agents and edit by hand; import and export of files Virtuoso can read.
5. Everything reproducible from the zip.

Why you are here: the bundled kit is open (FreePDK45). The owner has, or can
get, real kit files that must not be uploaded to an online chat. Your job is
to make virtmock accurate for that kit, locally.

Working agreements:

* Git identity `Local Dev <local@localhost>` (already in `.git/config`). Commit in small, described steps.
* The owner likes major changes documented: goal, what changed, why, open ideas. Keep `HANDOFF.md` current instead of separate snapshot folders, since git is in use.
* Be plain about what is verified and what is not. Several things below are untested; say so until you have tested them.

## 2. Rules for private kit files

These override convenience.

* Put private kits under `pdks/private/<name>/`. That path is in `.gitignore`. Never `git add -f` it.
* Do not copy rule values, layer names, cell names or file excerpts from a private kit into code, tests, docs, commit messages, or anything sent off the machine. Refer to constraint **kinds** (`minEndOfLineSpacing`), not values.
* Tests for new rule kinds use the synthetic `tests/data/minipdk/mini.tf` (invent layers and numbers), never the private file.
* Do not send kit content to web tools, pastebins or issue trackers. If you need outside documentation, search for the generic Cadence constraint name only.
* Sign-off decks (Calibre SVRF, PVS, Assura) are not read by virtmock and carry their own licences. Listing their names and sizes is fine; do not parse or transcribe them without the owner's say-so.
* Third-party files under `pdks/freepdk45/` stay unmodified.

## 3. Setup

Requirements: Python 3.10 or newer, about 300 MB of disk, internet access to
PyPI for the first install (or a wheel folder, see 3.4). No EDA tools.

Tested: Linux, Python 3.10 and 3.13. **Not tested: native Windows, macOS.**

### 3.1 Linux server (where Virtuoso runs)

Best option when allowed: the kit never moves.

```sh
ldd --version | head -1          # glibc must be 2.28 or newer for the klayout wheel (RHEL/Rocky 8+, Ubuntu 20.04+)
python3 --version                # need 3.10+
unzip virtmock.zip && cd virtmock
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest                           # 73 passed; tests that need ngspice, klayout or a browser are skipped without them
```

If the system Python is older than 3.10 and you have no root, install one in
your home directory with `uv` (`uv venv --python 3.11 .venv`), conda, or
pyenv. If glibc is older than 2.28 (RHEL/CentOS 7), the `klayout` wheel will
not install: use another machine or a container and copy the kit there only
if the owner's licence allows it.

### 3.2 WSL on Windows

```sh
# inside the WSL distribution (Ubuntu 22.04 or newer has Python 3.10+)
sudo apt update && sudo apt install -y python3-venv unzip git ngspice klayout
cp /mnt/c/Users/<you>/Downloads/virtmock.zip ~ && cd ~ && unzip virtmock.zip && cd virtmock
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]" && pytest
```

Keep the repository in the Linux file system (`~/...`), not under `/mnt/c`,
which is slow and loses file permissions. Kit files on the Windows side are
reachable at `/mnt/c/...`; copy them into `pdks/private/<name>/`. The web UI
on `127.0.0.1:8800` inside WSL opens from a Windows browser at the same
address.

### 3.3 Native Windows (untested)

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
```

Run `pytest` before anything else and fix what fails; report the results in
`HANDOFF.md`. Things most likely to need attention:

* file replacement while the MCP server and UI share a workspace (`Session._write` already retries on `PermissionError`);
* text encoding of kit files (readers use `errors="replace"`; Windows defaults to cp1252);
* `tests/test_mcp.py` starts the server as a subprocess over stdio;
* command names: `virtmock.exe` and `virtmock-mcp.exe` are in `.venv\Scripts`.

### 3.4 No internet on the target machine

On a connected machine with the same OS family and Python minor version:

```sh
pip download -d wheels klayout yowasp-yosys mcp pytest setuptools "tomli; python_version<'3.11'"
```

Copy `wheels/` across, then `pip install --no-index --find-links wheels -e ".[dev]"`.
If `yowasp-yosys` will not install, a native `yosys` on `PATH` is used
instead automatically (`synth._run_yosys`).

### 3.5 Check the install

```sh
virtmock flow examples/counter4.v --top counter4
```

Expected: `20 nets routed, 0 failed`, `DRC : clean`, `LVS : match`, exit code
0. The first synthesis takes up to a minute while Yosys' WebAssembly is
compiled; later runs take a few seconds. Compare with
`examples/reference_output/`.

## 4. Connecting agents

Claude Code, from the repository root (use absolute paths):

```sh
claude mcp add virtmock -- "$PWD/.venv/bin/virtmock-mcp" --pdk "$PWD/pdks/freepdk45" --workspace "$PWD/workspace" --ui-port 8800
```

On native Windows the command is `.venv\Scripts\virtmock-mcp.exe`. Other MCP
clients take the same command and arguments in their JSON config (see
`README.md`).

Two different roles use the server; do not mix them up:

* **Developer agent** (you): edits the code, runs `pytest`, uses the CLI. You rarely need the MCP tools yourself.
* **Test-subject agent**: gets only the MCP tools and `docs/AGENT_GUIDE.md`, typically with `--no-auto --freeze-constraints --constraints <file>`, and is judged by `design_status` reporting `done: true`.

Watch either at `http://127.0.0.1:8800` (`virtmock ui` or `--ui-port`).

## 5. Reading order

| file | what it gives you |
|---|---|
| `RESTART_GUIDE.md` | this file |
| `HANDOFF.md` | state, design decisions, module map, backlog |
| `README.md` | user manual: commands, tools, UI, exchange formats |
| `docs/FILES_NEEDED.md` | which kit files to collect and how to find them |
| `docs/PDK_GUIDE.md` | how a kit is described in `pdk.toml` |
| `docs/LIMITATIONS.md` | exact semantics of every check, known gaps |
| `docs/AGENT_GUIDE.md` | instructions for the test-subject agent |
| `pdks/freepdk45/pdk.toml` | commented reference configuration |
| `tests/` | executable examples of every feature |

## 6. State at handover (v0.2.0)

Working and tested on Linux:

* tech-file parser, layer map, LEF, CDL readers; kit described by `pdk.toml`;
* synthesis with Yosys; schematic import from SPICE/CDL, gate-level Verilog, JSON; hand-built schematics including primitive transistors;
* layout canvas with instances, rectangles, paths, polygons, vias, labels, undo;
* DRC for the constraint kinds listed in `docs/LIMITATIONS.md`, manufacturing grid, keep-out and locked regions; unknown kinds are reported under `unsupported_rules`;
* LVS at cell level and transistor level;
* baseline placer, power straps, grid router;
* MCP server (SDK 1.x and 2.x), CLI, web UI, shared workspace between processes;
* GDSII/OASIS import and export, SKILL export.

Not verified, in rough order of risk:

1. Agreement of DRC and LVS with real Cadence or Calibre results. Never compared.
2. Any technology file other than FreePDK45 and the synthetic `mini.tf`. A commercial file will use constructs the parser or checker has not seen.
3. The SKILL export has never been loaded in Virtuoso. No file written by Virtuoso has been imported.
4. Real agents have only done the three small tasks (HANDOFF.md, "Agent runs"); the larger tasks t2-t4 are untried.
5. Native Windows and macOS.
6. The web UI's mouse interaction (only a screenshot and its HTTP endpoints were checked).

## 7. Work plan

Do these in order. Commit after each step and update `HANDOFF.md`.

### Step 1: baseline

Install, run `pytest` and the `counter4` flow (section 3.5). If anything
fails on this machine, fix that before touching a private kit.

### Step 2: bring in the kit

Follow `docs/FILES_NEEDED.md` with the owner. Then:

```sh
mkdir -p pdks/private/mykit
cp pdks/freepdk45/pdk.toml pdks/private/mykit/      # then edit every path and name in it
virtmock --pdk pdks/private/mykit info
```

`info` must list sensible `drawable_layers`, `constraint_groups`,
`via_defs` and a non-zero `n_rules_checked`. Typical problems and where to
look:

| symptom | likely cause | where |
|---|---|---|
| parse error "unbalanced" | a token form the tokenizer does not know | `techfile._TOKEN`, `parse_sexpr` |
| no rules found | rules live in groups not named `foundry` | set `[tech] drc_groups`; groups are listed by `info` |
| no rules found, file mentions `refTechLibs` | kit split over several technology libraries | dump each; add merging in `load_techfile` (not implemented) |
| layers missing | layer map uses other purposes or the `.tf` has no `techLayers` | `pdk.py` layer-map handling, `[tech] geometry_purposes` |
| via definitions missing | kit uses `customViaDefs` or `viaSpecs` only | `techfile.load_techfile` (only `standardViaDefs` is read) |
| cells not found | LEF layer names differ from tech-file names | add a name map in `pdk.py` (not implemented) |
| transistor LVS finds no devices | different layer roles or model names | `[lvs.devices]` in `pdk.toml` |

### Step 3: close the rule gaps

```sh
virtmock --pdk pdks/private/mykit --workspace ws flow examples/counter4.v --top counter4   # or draw a few shapes if there is no cell library
python - <<'EOF'
import json; d = json.load(open("ws/counter4/drc_report.json"))
print(d["rules_checked"], "checked,", len(d["unsupported_rules"]), "unsupported")
print(sorted({u.split("(")[0] for u in d["unsupported_rules"]}))
EOF
```

For each unsupported constraint kind:

1. Look up its meaning in the Cadence "Virtuoso Technology Data Constraints Reference" (the owner has access through their Cadence documentation).
2. Add a branch to `drc._check_rule` and the name to `drc.SUPPORTED`. Geometry primitives come from `klayout.db.Region` (`width_check`, `space_check`, `separation_check`, `enclosing_check`, `overlap_check`, `sized`, boolean operators).
3. If the entry carries parameters (`'key value` pairs, tables), check how `techfile._parse_rule_entry` stored them in `Rule.params` / `Rule.value`.
4. Add the kind to `tests/data/minipdk/mini.tf` with invented numbers and a passing and a failing case in `tests/test_drc.py`.
5. Add a row to the table in `docs/LIMITATIONS.md`.

A rule must end up either checked or listed in `unsupported_rules`; never
silently ignored.

### Step 4: compare with the real tools

With the reference layouts and reports from `docs/FILES_NEEDED.md` item 3:

```sh
virtmock --pdk pdks/private/mykit --workspace ws import-layout ref1.gds --design ref1
virtmock --pdk pdks/private/mykit --workspace ws drc ref1 > ref1_virtmock.json
```

Compare rule by rule and location by location with the real report. For
each difference decide: wrong interpretation in `_check_rule` (fix it), rule
exists only in the sign-off deck (record it in `docs/LIMITATIONS.md`), or
different counting of the same violation (note it). Keep a table of results
in `HANDOFF.md` using rule kinds, not values. Do the same for LVS with a CDL
export and `virtmock lvs`.

Violations inside untouched library cells are separated as
`library_internal`; if the real tool reports the library cells clean, those
markers point at misinterpreted rules and are the first thing to examine.

### Step 5: Virtuoso exchange

* Load a SKILL export (`virtmock export <design> --format skill --cell-lib <lib>`) in Virtuoso and fix `interop.export_skill` as needed.
* Import a Virtuoso Stream Out and a CDL export; fix `interop.import_stream` and `netlist_import.py` as needed.
* Candidates after that: DEF import/export (keeps instance and net names), a SKILL dumper that writes virtmock JSON from inside Virtuoso.

### Step 6: agent experiments

Run a test-subject agent with `--no-auto --freeze-constraints --constraints <file>`
on `examples/mux2.v`, then `counter4.v`. Record whether it reaches
`done: true`, how many tool calls it needs and which tools confuse it; then
improve tool descriptions in `server.py` and `docs/AGENT_GUIDE.md`. A small
scoring script over `design_status` would make runs comparable.

The rest of the backlog is in `HANDOFF.md` under "Things worth doing next".

## 8. How the code is organised

Details are in the module map in `HANDOFF.md`. The short version:

* `Pdk` (`pdk.py`) holds everything read from the kit. `Session` (`api.py`) holds designs and is the only layer the MCP server, CLI and UI call.
* A design is two JSON files in `workspace/<design>/`: `schematic.json` and `layout.json`. Sessions reload them when another process changes them.
* `Layout.objects` is the source of truth; `Layout.build()` and `Layout.regions()` compile it to KLayout geometry, cached until the next edit.
* To add a user-facing operation: method on `Session`, wrapper in `server.py`, optionally a CLI subcommand and a name in `ui.ALLOWED`, and a test.

Things learned the hard way:

* KLayout objects die with their owner. Keep the `LayoutToNetlist` object alive while using its netlist (`lvs_devices.extract_devices` returns a holder for this reason).
* `Trans.rot` is a code 0 to 7 that includes mirroring; use `angle` and `is_mirror()`. Transform a `Point`, not a `Vector`, when the displacement must apply.
* MCP SDK 2.x renamed `FastMCP` to `MCPServer`; `server.py` imports whichever exists. Raise `ToolError` so the agent sees the message.
* The FreePDK45 technology file is not self-consistent: its `M2_M1` via draws a metal pad narrower than the metal's minimum width, and its poly-to-contact spacing flags the library cells. Do not "fix" the checker to hide such things; the router passes its own via enclosures instead.
* Standard-cell rows are not on the routing grid in y, and some pins only take a via slightly off the track centre; see `route._access_candidates`.
* Stream files carry no instance names; `interop.match_instance_names` recovers them from connectivity.
* DRC treats "same net" as "same merged polygon". Spacing-table handling was written from the documented format and has only been exercised by `mini.tf`.

## 9. Troubleshooting

| problem | fix |
|---|---|
| `pip install` fails on `klayout` | Python older than 3.10, glibc older than 2.28, or an unusual CPU architecture; check `python --version` and `ldd --version` |
| first `synthesize` seems to hang | WebAssembly compile on first use, up to a minute; or install a native `yosys` |
| `yosys failed` with a Liberty error | the `.lib` uses constructs Yosys rejects; try another corner file, or synthesize elsewhere and use `virtmock import` |
| `No PDK given` | pass `--pdk` or set `VIRTMOCK_PDK`; the bundled kit is found only when running from the repository |
| MCP client shows no tools | run the server command by hand and read stderr; paths in the client config must be absolute |
| UI shows "server not reachable" | the process that served it has exited; with `--ui-port` it lives only while the MCP client keeps the server running |
| UI and agent disagree | both read the workspace files; check they were started with the same `--workspace` |
| `auto_route` leaves nets open | lower `utilization` in `auto_place`; the router is a baseline without rip-up |
| DRC full of violations inside cells | compare with `library_internal`; for a new kit this usually means a misread rule (step 4) |

## 10. Prompt to start the next agent

Paste this into a new Claude Code session opened in the repository root:

> Read RESTART_GUIDE.md, then HANDOFF.md. Set up the environment for this
> machine as described in section 3 and confirm that pytest passes and the
> counter4 flow is clean. Then tell me what you need from me to start
> section 7, step 2. Follow the rules for private kit files in section 2
> throughout: nothing from the kit goes into git, tests, docs, or off this
> machine.
