# Restart guide

For a new agent (or person) setting this project up on a machine: what it
is, how to install it, how it is organised. The rules for working on it are
in `../FOR_FUTURE_MODELS.md` and win over this file. Everything you need is in
this repository; nothing depends on the conversation that produced it.

## 1. What this is and what the owner wants

`rhythmock` is a Python mock of a Cadence Virtuoso schematic/layout
environment. It reads a real Virtuoso technology file, turns Verilog (or an
imported netlist) into a schematic, offers a layout canvas checked by DRC and
LVS, and exposes all of it as an MCP server so AI agents can do layout.

The owner's goals, in their words and order of importance:

1. Use standard Virtuoso design-rule and design-kit files, **swappable**, never hard-coded.
2. Verilog (or an existing schematic) to schematic to layout, validated against the same rules as the real environment.
3. An MCP server other agents drive, to study whether agents can lay out circuits **around obstacles** (keep-out and locked regions), including freeform layout, not only standard cells.
4. A UI to watch agents and edit by hand; import and export of files Virtuoso can read.
5. Everything reproducible from the repository.

Why you are here: the bundled kit is open (FreePDK45). The owner has, or can
get, real kit files that must not be uploaded to an online chat. Your job is
to make rhythmock accurate for that kit, locally.

## 2. Rules, including those for private kit files

`../FOR_FUTURE_MODELS.md`, section 2 (confidential kit) and section 5 (how to
work). In short: private kits live in `ProcessDesignKit/<name>/` (git-ignored) and
nothing from them goes into code, tests, documents, commits or off the
machine; tests for new rule kinds use the invented kit `tests/data/minipdk/`.

## 3. Setup

Requirements: pixi (below), about 800 MB of disk for `../.pixi/` plus a few
hundred MB for the test browser (Playwright keeps it in `~/.cache/ms-playwright`),
and internet access for the first install. No root, no EDA tools.

Tested: Linux with pixi (Python 3.12 from `pixi.lock`), and by hand with
Python 3.10 and 3.13; native Windows once, by hand (section 3.3), before
pixi. **Not tested: pixi on Windows or macOS, and macOS at all.**

### 3.0 pixi (recommended, every platform)

Install [pixi](https://pixi.sh) once (Linux, WSL, macOS:
`curl -fsSL https://pixi.sh/install.sh | sh`; Windows:
`winget install prefix-dev.pixi`), then open a new terminal: the
installer puts `~/.pixi/bin` on PATH through `~/.bashrc`, which only new
terminals read. pixi sends prefix.dev an anonymous usage message (version,
OS, CPU type); `export PIXI_NO_TELEMETRY=1` turns that off. Then, from the
top folder of the repository:

```sh
pixi run test        # installs everything the first time, then runs all tests
```

`../pixi.toml` lists every dependency (Python, the Python packages, ngspice);
`../pixi.lock` pins their exact versions for Linux, Windows and macOS, so
every machine runs the same ones. pixi installs them into `../.pixi/` and
re-installs by itself when that is missing or out of date. The other
commands (example flow, MCP server, web UI) are in `../README.md`, "Getting
started". The KLayout application is optional (see there, "What you need").

Every command in this guide can be run as `pixi run <command>` from anywhere
inside the repository (`pixi run pytest -q`, `pixi run rhythmock doctor`), or
bare inside `pixi shell`. To change a dependency version: edit
`../pixi.toml`, run `pixi run test`, commit `pixi.toml` and `pixi.lock`
together.

Sections 3.1 to 3.3 are the manual way without pixi: for developers who
want their own environment. Then ngspice comes from the system
(`sudo apt install ngspice`).

### 3.1 Linux server (where Virtuoso runs)

Best option when allowed: the kit never moves.

```sh
ldd --version | head -1          # glibc must be 2.28 or newer for the klayout wheel (RHEL/Rocky 8+, Ubuntu 20.04+)
python3 --version                # need 3.10+
git clone git@github.com:CacaphonicCode/Rhythmock-public.git && cd Rhythmock/rhythmock
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest                           # 142 passed; tests that need ngspice, klayout or a browser are skipped without them
```

If the system Python is older than 3.10 and you have no root, install one in
your home directory with `uv` (`uv venv --python 3.11 .venv`), conda, or
pyenv. If glibc is older than 2.28 (RHEL/CentOS 7), the `klayout` wheel will
not install: use another machine or a container and copy the kit there only
if the owner's licence allows it.

### 3.2 WSL on Windows

```sh
# inside the WSL distribution (Ubuntu 22.04 or newer has Python 3.10+)
sudo apt update && sudo apt install -y python3-venv git ngspice
# KLayout application: Ubuntu's own package is too old on 22.04 (0.26.2 crashes on the deck);
# install the current .deb for your Ubuntu version from https://www.klayout.de/build.html
cd ~ && git clone git@github.com:CacaphonicCode/Rhythmock-public.git && cd Rhythmock/rhythmock
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]" && pytest
```

Keep the repository in the Linux file system (`~/...`), not under `/mnt/c`,
which is slow and loses file permissions. Kit files on the Windows side are
reachable at `/mnt/c/...`; copy them into `ProcessDesignKit/<name>/`. The web UI
on `127.0.0.1:8800` inside WSL opens from a Windows browser at the same
address.

### 3.3 Native Windows (lightly tested)

```bat
py -3.11 -m venv .venv
.venv\Scripts\activate.bat       &REM Command Prompt; in PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m pytest -q
python -m rhythmock flow examples/counter4.v --top counter4
```

Activate the environment in every new window, or `rhythmock` is "not
recognized as an internal or external command". `python -m rhythmock` works
whenever `python` is the environment's Python, even if the `Scripts` folder
is not on `PATH`.

A collaborator ran the suite natively on Windows on 2026-11-20: everything passed
except two tests, both fixed since (one assumed one Yosys version, one needed
the KLayout application without saying so). Things most likely to need
attention:

* file replacement while the MCP server and UI share a workspace (`Session._write` already retries on `PermissionError`);
* text encoding of kit files (readers use `errors="replace"`; Windows defaults to cp1252);
* `tests/test_mcp.py` starts the server as a subprocess over stdio;
* command names: `rhythmock.exe` and `rhythmock-mcp.exe` are in `.venv\Scripts`.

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
pixi run rhythmock flow examples/counter4.v --top counter4      # in rhythmock/; by hand: drop "pixi run"
```

Expected: `20 nets routed, 0 failed`, `DRC : clean`, `LVS : match`, exit code
0. The first synthesis takes up to a minute while Yosys' WebAssembly is
compiled; later runs take a few seconds. Compare with
`examples/reference_output/`.

## 4. Connecting agents

The usual way: start rhythmock with `pixi run ui` (web UI on 8800 and MCP
server over HTTP on 8765, one program), and connect Claude Code to it once:

```sh
claude mcp add --transport http rhythmock http://127.0.0.1:8765/mcp
```

For agent programs that must start the server themselves (stdio), through
pixi, from the top folder (run `pixi run test` once first, so the server does
not start with the installation):

```sh
claude mcp add rhythmock -- pixi run --manifest-path "$PWD/pixi.toml" mcp --workspace "$PWD/workspace"
```

With an environment made by hand, from `rhythmock/` (use absolute paths):

```sh
claude mcp add rhythmock -- "$PWD/.venv/bin/rhythmock-mcp" --pdk "$PWD/ProcessDesignKit/freepdk45" --workspace "$PWD/workspace"
```

On native Windows the command is `.venv\Scripts\rhythmock-mcp.exe`. Other MCP
clients take the same command and arguments in their JSON config (see
`README.md`).

Two different roles use the server; do not mix them up:

* **Developer agent** (you): edits the code, runs `pixi run pytest -q`, uses the CLI. You rarely need the MCP tools yourself.
* **Test-subject agent**: gets only the MCP tools and `docs/AGENT_GUIDE.md`, typically with `--no-auto --freeze-constraints --constraints <file>`, and is judged by `design_status` reporting `done: true`.

Watch either at `http://127.0.0.1:8800`: every MCP server serves the web UI
there by default (`--ui-port N` to move it, `0` to turn it off), whether
started by `pixi run ui` (HTTP) or by an agent's program (stdio).

## 5. Reading order

| file | what it gives you |
|---|---|
| `RESTART_GUIDE.md` | this file |
| `HANDOFF.md` | state, design decisions, module map, agent-run record |
| `docs/BACKLOG.md` | everything left to do, with steps and checks |
| `README.md` | user manual: commands, tools, UI, exchange formats |
| `docs/FILES_NEEDED.md` | which kit files to collect and how to find them |
| `docs/PDK_GUIDE.md` | how a kit is described in `pdk.toml` |
| `docs/LIMITATIONS.md` | exact semantics of every check, known gaps |
| `docs/AGENT_GUIDE.md` | instructions for the test-subject agent |
| `ProcessDesignKit/freepdk45/pdk.toml` | commented reference configuration |
| `tests/` | executable examples of every feature |

## 6. State (v0.19.0)

What works and how it was verified is in `HANDOFF.md` ("State"). In short: the
whole flow (Verilog or netlist in, placed and routed layout out, DRC against
the tech file and an open rule deck, LVS at cell and transistor level, SPICE
simulation, GDS/OASIS/SKILL exchange, MCP server, web UI, command line) works
on the open kit, and three small tasks were completed by real AI agents.

Not verified, in rough order of risk:

1. Agreement of DRC and LVS with real Cadence or Calibre results. The tool for it exists (`rhythmock compare`) but has never read a real results file.
2. Any technology file other than FreePDK45 and the synthetic `mini.tf`. A commercial file may use constructs the parser or checker has not seen; `rhythmock doctor` reports them.
3. Nothing written by rhythmock has been loaded in Virtuoso (GDS, SKILL), and no file written by Virtuoso has been imported.
4. Real agents have only done the three small tasks; the larger tasks t2-t4 are untried.
5. Native Windows and macOS.

## 7. Work plan

1. **Baseline.** Install, run `pixi run test` and the `counter4` flow (section 3.5). If
   anything fails on this machine, fix that before touching a private kit.
2. **Then follow `docs/BACKLOG.md`.** Part A is the owner's real kit, in order
   (bring-up with `rhythmock doctor`, custom vias, comparison with Calibre, rule
   gaps); part B is work that needs no kit; part C needs Virtuoso or another
   operating system. Every item there has steps and a "done when" check.
3. Before each item write the goal into `WORK_IN_PROGRESS.md`; afterwards
   commit with a message that says what and why, and update `HANDOFF.md`.

## 8. How the code is organised

Details are in the module map in `HANDOFF.md`. The short version:

* `Pdk` (`pdk.py`) holds everything read from the kit. `Session` (`api.py`) holds designs and is the only layer the MCP server, CLI and UI call.
* A design is two JSON files in `workspace/<design>/`: `schematic.json` and `layout.json`, the live working copy. Sessions reload them when another process changes them. Every change through `Session._save` is also recorded as an undo step in `workspace/<design>/history/` (`history.py`), which also holds the explicitly saved versions.
* `Layout.objects` is the source of truth; `Layout.build()` and `Layout.regions()` compile it to KLayout geometry, cached until the next edit.
* To add a user-facing operation: method on `Session` (`api.py`), wrapper in `tools.py` (which feeds both the MCP server and the web UI), optionally a CLI subcommand, and a test.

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
| `pixi: command not found` right after installing it | open a new terminal (the installer edits `~/.bashrc`), or run `~/.pixi/bin/pixi` |
| `could not find pixi.toml` | you are outside the repository, or on a branch from before v0.10.0 (`git switch master`) |
| MCP client cannot start `pixi` | the client does not read `~/.bashrc`; give the full path, `~/.pixi/bin/pixi` |
| `pip install` fails on `klayout` (by hand) | Python older than 3.10, glibc older than 2.28, or an unusual CPU architecture; check `python --version` and `ldd --version` |
| first `synthesize` seems to hang | WebAssembly compile on first use, up to a minute; later runs take seconds |
| synthesis picks other cells than on another machine (e.g. an `XNOR2_X1` in `counter4`) | Yosys versions differ, and 0.65 maps `counter4` differently from 0.40–0.60 and 0.70–0.71. With pixi both machines get the version in `pixi.lock` (`pixi list yowasp-yosys`); by hand compare `pip show yowasp-yosys`; without the package a native `yosys` on `PATH` is used |
| `yosys failed` with a Liberty error | the `.lib` uses constructs Yosys rejects; try another corner file, or synthesize elsewhere and use `rhythmock import` |
| `No PDK given` | pass `--pdk` or set `RHYTHMOCK_PDK`; the bundled kit is found only when running from the repository |
| MCP client shows no tools | run the server command by hand and read stderr; paths in the client config must be absolute |
| UI shows "server not reachable" | the process that served it has exited (Ctrl+C in the `pixi run ui` window, or, with stdio, the agent's program stopped its server). Start `pixi run ui` again |
| the agent says the rhythmock tools are unavailable | with the HTTP connection, `pixi run ui` must be running before the agent starts; start it, then restart the agent |
| nothing at http://127.0.0.1:8800 while an agent runs | the port was taken when the server started (it says so on stderr, in the agent program's MCP log), or the server was started with `--ui-port 0`; `list_designs` shows the server's `ui_port` |
| UI and agent disagree | both read the workspace files; check they were started with the same `--workspace` |
| `auto_route` leaves nets open | lower `utilization` in `auto_place`; the router is a baseline without rip-up |
| DRC full of violations inside cells | compare with `library_internal`; for a new kit this usually means a misread rule (step 4) |

## 10. Prompt to start the next agent

Open the session in the repository's top folder (`Rhythmock/`) and paste:

> Read FOR_FUTURE_MODELS.md first and follow it. Then tell me, in plain
> language and in five sentences or fewer, what state the project is in and
> what you suggest doing next. I am not a chip designer: explain every term
> you use, give me exact commands to copy, and do not ask me to decide
> technical questions you can decide yourself.
