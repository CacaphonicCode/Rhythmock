# Rhythmock

A test bench for one question: **can AI models do chip layout?**

The software in `rhythmock/` is a mock of Cadence Virtuoso. It is a Python
environment with an MCP server that AI agents use to lay out circuits. It:

* reads a Cadence kit (technology file, layer map, LEF, Liberty, CDL);
* turns Verilog into a schematic, then lets an agent build the layout;
* checks the layout with **DRC and LVS** (the rule and connectivity checks
  the real tools run);
* supports obstacles ("keep out of region X") to test whether agents cope;
* offers everything an agent can do in a web UI as well, so a person can watch
  and edit.

> **Models: read `FOR_FUTURE_MODELS.md` first** (rules, reading order,
> checklists). Then `REMINDERS.md`: the owner's open items, which you mention
> at the start of every session and after each task.
>
> **The owner is not a chip designer.** `OWNER_GUIDE.md` explains the project
> and every term in plain words; `FILES_TO_COLLECT.md` tells them, step by
> step, which files to fetch from the university machine and how.

## Where things stand

It works today on the open FreePDK45 + Nangate kit (rhythmock v0.9.0, 121
tests): Verilog in, placed and routed layout out, DRC against the technology
file and an open rule deck, LVS at cell and transistor level, SPICE
simulation, GDS/OASIS/SKILL exchange, the MCP server and the web UI. Real AI
agents (Claude Sonnet and Haiku) have finished three small layout tasks with
it. Details and how each part was verified: `rhythmock/HANDOFF.md`.

**The goal now is to match a real kit:** an <confidential kit> kit used on the owner's
university Cadence machine, covered by a confidentiality agreement (NDA).
Every needed kit file has been located there, and its structure (no values)
is summarised in `kit_data/`. What is open:

* the owner's four items in `REMINDERS.md` (rule-deck path, NDA clearance and
  export, reference results from Calibre, custom via cells);
* everything else, with steps and a check for when it is done:
  `rhythmock/docs/BACKLOG.md`.

## Files

| path | what |
|---|---|
| `README.md` | this file |
| `launcher.py` | the launcher: runs rhythmock, building or repairing its environment `RhythmockVirtEnv/` first when needed (see Getting started) |
| `FOR_FUTURE_MODELS.md` | **instructions for models**: rules, reading order, checklists, supervision, pitfalls |
| `OWNER_GUIDE.md` | for the owner: what the project is, glossary, what each open item means, how to start a new model |
| `FILES_TO_COLLECT.md` | for the owner: every file and fact to fetch from the university machine by hand, with commands and checks |
| `REMINDERS.md` | the owner's open items, and the `--nda-ok` deck fix to make before the export |
| `rhythmock/` | the mock environment. Start with `rhythmock/docs/BACKLOG.md` (what is left), `HANDOFF.md` (state, module map), `RESTART_GUIDE.md` (installation) |
| `VM-PDK-Exporter.py` | runs on the university machine. Summarises the real kit without revealing NDA data, or (`--nda-ok`) exports it after clearance |
| `test_VM-PDK-Exporter.sh` | regression test for `VM-PDK-Exporter.py` (`bash test_VM-PDK-Exporter.sh`, expect 43 passed) |
| `VM-PDK-Exporter.md` | guide to `VM-PDK-Exporter.py`, and everything known about the real kit |
| `kit_data/kit_summary_v10.txt` | latest summary of the real kit, produced on the university machine by v10 |
| `kit_data/<confidential kit>_pdk.toml.template` | the real kit's configuration, ready to copy into `rhythmock/pdks/private/<confidential kit>/` after clearance; lines marked TODO need values from the real files |

Files travel to and from the university machine with the file-transfer helper, which lives
in its own repository (cloned next to this one).

## What you need (Linux or WSL)

Supported for now: Linux on a real machine, or WSL on Windows (Ubuntu 22.04
or newer). Native Windows and macOS may work but are not looked after.

| what | needed for | how to get it (Ubuntu / Debian / WSL) |
|---|---|---|
| Python 3.10+ with venv, and git | everything | `sudo apt install python3 python3-venv git` |
| internet access, the first time | the launcher downloads the Python packages and the test browser | - |
| **ngspice** (optional) | SPICE simulation: `simulate`, `simulate_logic`, section 5 of the web UI | `sudo apt install ngspice` |
| **KLayout application** (optional), 0.30 (tested: 0.30.13) | rule decks in `run_drc` (a second, independent rule check) and the deck tests | download the `.deb` for your Ubuntu version from https://www.klayout.de/build.html, then `sudo apt install ./klayout_<version>_amd64.deb`. Ubuntu 22.04's own `sudo apt install klayout` gives 0.26.2, which crashes |

Everything else (the Python packages, Yosys, the browser for the web-UI
tests) is installed by the launcher into `RhythmockVirtEnv/`; nothing else
needs root. Without an optional program rhythmock still works; only the
features named above are unavailable, and they say so. To see what is
installed and what is missing: `./launcher.py --check` (it also lists them
after every build and with `--test`, and prints one line on other starts if
something is missing).

## Getting started

Everything runs through `launcher.py` in this folder; nothing has to be
installed or activated by hand. You need Python 3.10 or newer. The first
command builds the program's own environment in `RhythmockVirtEnv/` (about
3 minutes, needs internet); after that every command starts in about a
second. If the environment ever breaks, is moved, or the package list
changes, the launcher deletes and rebuilds it by itself.

On Windows type the commands as shown. On Linux, macOS and WSL write
`./launcher.py` where it says `python launcher.py` (on many Linux systems
`python` does not exist, only `python3`).

| command | what it does |
|---|---|
| `python launcher.py --test` | **Checks the installation.** Runs all automatic tests (99, about 20 s). The last line should say `... passed, ... skipped` and no `failed`. Skipped tests need optional programs (`ngspice`, the KLayout application, Chrome) and can be ignored. |
| `python launcher.py flow rhythmock/examples/counter4.v --top counter4` | **Runs the whole chain once** on an example circuit, a 4-bit counter: Verilog, then schematic, placed and wired layout, DRC, LVS, and a GDS file plus a picture in `workspace/counter4/`. Should end with `DRC : clean` and `LVS : match`. |
| `python launcher.py mcp` | **Starts the MCP server**, which is how AI agents use rhythmock. It then waits silently for an agent; stop it with Ctrl+C. Normally the agent's program starts it for you (below). Add `--ui-port 8800` to watch what the agent does in a browser. |
| `python launcher.py ui` | **Opens the web UI** at http://127.0.0.1:8800. Everything can be done there, step by step from an empty workspace: Verilog, schematic, layout, DRC, LVS and SPICE simulation. It also works **while an agent is running** (see below). Stop with Ctrl+C. |
| `python launcher.py task list` | Lists the graded layout tasks that agents are tested on. |
| `python launcher.py --help` | Lists every rhythmock command (`python launcher.py` alone explains the launcher). |
| `python launcher.py --rebuild` | Deletes the environment and builds it again from scratch. |

**Watching an agent, and setting it limits.** Start the agent as usual (below),
then run `python launcher.py ui` in a second window, in this same folder, so
both use the same `workspace/`. The UI's header then says **agent attached**;
the agent's edits appear within a second or two, and every tool call it makes
is listed. Areas you mark there (keep-out or locked regions) belong to you:
the agent sees them and is warned or stopped by them, but cannot remove them.
The UI and the MCP server offer exactly the same operations, so neither can do
anything the other can't (a test enforces this).

**Connecting an AI agent.** For Claude Code, run this once in this folder;
from then on Claude Code starts the server itself:

    claude mcp add rhythmock -- "$PWD/launcher.py" mcp --workspace "$PWD/workspace"

On Windows use `python` and the full path to `launcher.py` instead. Run any
launcher command once beforehand, so the agent's first start is not the
3-minute build. Other agent programs, and the server options for experiments
(obstacles, hiding the automatic helpers): `rhythmock/README.md`, "MCP server".

Setting up by hand instead of with the launcher, per platform:
`rhythmock/RESTART_GUIDE.md`.

## Licence

Licensed under the GNU GPL, version 3 or later; see `LICENSE`. The bundled open kit files keep their own
licences (`rhythmock/THIRD_PARTY.md`).
