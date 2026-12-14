<p align="center"><img src="rhythmock/docs/logo/rhythmock-logo.png" alt="Rhythmock logo: an orange letter R with a blue M overlapping its leg" width="226"></p>

# Rhythmock

A test bench for one question: **can modern LLMs (circa Dec 2026) perform fully autonomous chip layout?**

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
> checklists). `runbook.md` has the basics on one page.
>
> **The owner is not a chip designer.** `OWNER_GUIDE.md` explains the project
> and every term in plain words.

## Where things stand

It works today on the open FreePDK45 + Nangate kit (rhythmock v0.58.0, about 530
tests, and 17 more that compare the wiring's capacitance with other
programs: Magic, kpex and the field solver FasterCap), and on the open GF180MCU kit with its own parametric cells, models and
rule deck (full-custom only: no standard cells for it yet): Verilog in, placed and routed layout out, DRC against the technology
file and an open rule deck, LVS at cell and transistor level, SPICE
simulation, GDS/OASIS/SKILL exchange, the MCP server and the web UI. Real AI
agents use it unattended: in a test battery of 28 Verilog designs at four
difficulty levels, Claude Code (Haiku, Sonnet and Opus, each at three effort
levels) left a layout proven or simulated correct in 251 of 252 runs
(`rhythmock/docs/TEST_BATTERY.md`); Codex and Antigravity (Google's Gemini models) are verified with it
too. Details and how each part was verified: `rhythmock/HANDOFF.md`.

Commercial kits work the same way: anyone with one can load it on their own
machine (it stays out of git, see `USER-DATA/` below); none has been tried
yet. What is left, with steps and a check for when each item is done:
`rhythmock/docs/BACKLOG.md`.

## Files

| path | what |
|---|---|
| `README.md` | this file |
| `pixi.toml`, `pixi.lock` | every dependency and its exact version, for every platform (see What you need) |
| `runbook.md` | the basics on one page: what it does, how to use it, how it works |
| `FOR_FUTURE_MODELS.md` | **instructions for models**: rules, reading order, checklists, supervision, pitfalls |
| `OWNER_GUIDE.md` | for the owner: what the project is, glossary, what each open item means, how to start a new model |
| `USER-DATA/` | **everything that is yours, ignored by git**: workspaces, kits (`USER-DATA/ProcessDesignKit/`, one folder each; only the open kits `freepdk45/` and `gf180mcu/` are in git, so a licensed kit goes in its own folder there), your AI-program list (`agents/`). See `USER-DATA/README.md` |
| `rhythmock/` | the mock environment. Start with `rhythmock/docs/BACKLOG.md` (what is left), `HANDOFF.md` (state, module map), `RESTART_GUIDE.md` (installation) |
| `LICENSE` | the GNU General Public License, version 3 |

## What you need

**One program: [pixi](https://pixi.sh).** It installs everything else into
`.pixi/` in this folder (about 800 MB): Python, the Python packages, Yosys,
the ngspice circuit simulator and the Icarus Verilog simulator. `pixi.lock` pins the exact version of every one of
them, so every computer runs the same versions. `pixi run test` also
downloads the browser for the web-UI tests, into `~/.cache/ms-playwright`
(Playwright's usual place). No root, nothing installed system-wide.

| system | install pixi once (per user, no root) |
|---|---|
| Linux, WSL, macOS | `curl -fsSL https://pixi.sh/install.sh \| sh`, then open a new terminal |
| Windows | `winget install prefix-dev.pixi` (or see https://pixi.sh) |

The new terminal matters: the installer adds `~/.pixi/bin` to your PATH in
`~/.bashrc`, which only new terminals read, so `pixi` is "not found" in the
window you installed it from. The installer, and pixi itself, send prefix.dev
(the company behind pixi) an anonymous message with the pixi version,
operating system and processor type; to turn that off, add
`export PIXI_NO_TELEMETRY=1` to `~/.bashrc` (before installing, run it in
the terminal).

Plus git, to get the repository, and internet access the first time.
Supported and tested: Linux. WSL and Windows get the same packages through
pixi but are lightly tested; on Apple-silicon Macs there are no ngspice and
Icarus Verilog packages, so simulation is unavailable there.

**Optional, not needed for anything else:** the KLayout *application*, to run
the open kit's rule deck live as a second opinion in `run_drc`. The tests do
not need it (they replay the deck's recorded verdicts). Linux: the `.deb` for
your Ubuntu version from https://www.klayout.de/build.html (tested 0.30.13;
Ubuntu 22.04's `apt install klayout` gives 0.26.2, which crashes). Without
it, DRC says the deck was not run and why.

## Getting started

Run every command from this folder. The first one installs everything (a
few minutes, needs internet); after that, commands start at once. If the
installed environment ever goes missing or out of date, pixi rebuilds it
from `pixi.lock` by itself. `pixi run rhythmock` alone prints this guide.

| command | what it does |
|---|---|
| `pixi run test` | **Checks the installation.** Runs all automatic tests (about 460; a few minutes). The last line should say `... passed` and no `failed`. |
| `pixi run ui` | **Starts rhythmock**, for you and for AI agents, in one program: the **web UI** at http://127.0.0.1:8800 (open it in a browser once the terminal says `web UI ready`; the first start after an update or a restart can take a minute, and until then the browser says "unable to connect") and the **MCP server** agents connect to at http://127.0.0.1:8765/mcp. Everything can be done in the web UI, step by step from an empty workspace: Verilog, schematic, layout, DRC, LVS and SPICE simulation. An agent connected to it works on the same designs, and you watch it there. Stop with Ctrl+C. |
| `pixi run rhythmock flow rhythmock/examples/counter4.v --top counter4` | **Runs the whole chain once** on an example circuit, a 4-bit counter: Verilog, then schematic, placed and wired layout, DRC, LVS, and a GDS file plus a picture in `workspace/counter4/`. Should end with `DRC : clean` and `LVS : match`. |
| `pixi run mcp` | **The same server, started by an agent's program.** Only for agent programs that cannot connect to a web address and must start the server themselves (it then talks through its input and output, and also serves the web UI at http://127.0.0.1:8800). You don't type this yourself; see "Connecting an AI agent". Options: `pixi run mcp --help`. |
| `pixi run rhythmock agent prompt "design a 4-bit adder" -a claude` | **Lets an AI do a design by itself**, unattended, in a new workspace (see "Letting an AI work alone" below). Prints one line per design step and, at the end, a summary of what passes and what does not. |
| `pixi run test-battery --cases 1 --use "Claude Code: sonnet, opus @ low, high" --dry-run` | **Tests how well AI agents do**, on the 28 Verilog test cases: every case with every agent program, model and effort level you name (`--use` once per program), each run graded by rhythmock against the original Verilog, with a results page and simple charts. `--dry-run` lists the runs; without it they run, one after another, on your AI allowance. The same from the web UI: AI agents tab, **Test battery**. See `rhythmock/docs/TEST_BATTERY.md`. |
| `pixi run rhythmock workspace new NAME` | **Makes a named workspace** for one piece of work; `-w NAME` before any command works in it. Snapshots, input files and agents per workspace: see "Workspaces, snapshots and scripts" below. |
| `pixi run rhythmock task list` | Lists the graded layout tasks that agents are tested on. |
| `pixi run rhythmock --help` | Lists every rhythmock command. |

**Connecting an AI agent.** Start rhythmock with `pixi run ui`, then tell
the agent's program where it is. For Claude Code, once:

    claude mcp add --transport http rhythmock http://127.0.0.1:8765/mcp

From then on, whenever `pixi run ui` is running, the agent can use rhythmock.
Start rhythmock before the agent; if it was not running, start it and
restart the agent.

Agent programs that cannot connect to a web address can start the server
themselves instead (then you do not run `pixi run ui`; the server still
serves the web UI at http://127.0.0.1:8800):

    claude mcp add rhythmock -- pixi run --manifest-path "$PWD/pixi.toml" mcp -w default

Other agent programs, and the server options for experiments (obstacles,
hiding the automatic helpers): `rhythmock/README.md`, "MCP server".

**Watching an agent, and setting it limits.** Keep the web UI open while
the agent works. The header says **ready for agents** while none is
connected and **agent active** once it makes calls; the agent's edits
appear within a second or two, and every tool call it makes is listed. Areas
you mark there (keep-out, keep-in or locked regions) belong to you: the agent sees
them and is warned or stopped by them, but cannot remove them. The UI and
the MCP server offer exactly the same operations, so neither can do anything
the other can't (a test enforces this).

**Asking an AI for help while you work.** The web UI's **AI agents** tab
says how in three steps, lists every AI agent program with whether it is
installed, ready and tested, and starts the one you pick with your task
(and a model, if you name one), showing its reasoning and steps as they come; it works on the design through the same tools as any
agent, so you see its changes and can undo them. rhythmock is not tied to a
provider, and works out of the box: its default list
(`USER-DATA/agents/assistants.default.toml`) has entries for Claude Code,
Codex, Gemini CLI, Antigravity CLI, OpenCode and Copilot CLI, with how each
takes a model and an effort level. **Add an agent...** on the tab sets up any
other program (a name, its command, a few details), **Edit the list...**
changes the list itself (checked before it is saved), and **Back to the
default list** undoes your changes; they are kept in your own
`USER-DATA/agents/assistants.toml` (on the command line: `rhythmock
assistants add | reset | path`). The **Check** button (or `rhythmock
assistants`) shows which are installed and connected here, and **Test** runs
one to make sure it really reaches rhythmock. Tick **Ask me before agents change designs**
to approve each change an agent makes (any provider) in a box on the page.
The MCP server has no matching tools for these: starting an agent is not a
design operation, and an agent must not answer its own approval request.

**Three ways to have an AI agent make a design.** rhythmock itself has no AI: the
agent you pick does the work, through rhythmock's tools. On the **AI agents** tab:

1. *Describe a module in words.* Press **Start from: Describe a module in words**,
   replace NAME and DESCRIBE IT HERE (inputs and outputs, what it computes, any
   clock or reset), and press **Run**. The agent writes the Verilog and a
   self-checking testbench, then takes it to a finished layout that passes every check.
2. *Implement Verilog you have.* Open the design and press **Implement with an AI
   agent...** under its Verilog (on the Design tab), or press **Start from: Implement
   Verilog** and paste the Verilog where it says. The agent keeps what the Verilog
   does and makes it into a checked layout.
3. *Anything else*, in your own words, in the same box.

The filled-in request is yours to change before you press Run. When something
important is left open (say, whether to favour speed, area or power), the agent
can ask you: the question appears at the top of the page with a button per choice
and a box for your own answer. With no page open (a test battery, a run left
alone) it is told at once that nobody is there, chooses itself, and says what it
chose. The same from a terminal:

    pixi run rhythmock agent prompt "Design an 8-bit counter with enable and synchronous reset. Name the design cnt8."
    pixi run rhythmock agent prompt "Implement the provided Verilog file mine.v as a layout that passes every check. Name the design mine." -f mine.v

**Letting an AI work alone.** One command starts rhythmock, gives an AI
agent from `assistants.toml` your request, waits until it is done, and prints
a summary:

    pixi run rhythmock agent prompt -a claude -m opus "Design a fully combinational, fully parametric AxB=R multiplier; implement it as 4-bit x 8-bit to 9-bit"
    pixi run rhythmock agent prompt -a claude -f ./Multiplier.v "Implement and validate the provided Verilog with A=4, B=8, R=9"

Without `-w` this makes a new workspace for the run (named after the time and
the request; `-f` copies a file into it for the agent). The terminal shows
the web UI's address (open it to watch) and one line per design step
(`-v` adds the agent's own words). At the end it prints a summary, one line
per stage:

    Design mult
      Verilog               : kept with the design; top mult; parameters A=4, B=8, R=9
      Verilog sim (Icarus)  : passes: testbench ran to $finish at t=4096, no FAIL/ERROR lines
      Schematic sim (SPICE) : passes: matches the expected values on 64 steps
      DRC                   : passes (clean)
      LVS                   : fails (40 of 42 nets right); first problem: ...
      ...

(an illustration). Everything about the run stays in the workspace, in
`runs/<run>/`: `summary.txt` (with the run's **token use**), `report.txt`
(the **full log**: the request the agent got, everything it did and every
design-tool call with its arguments and errors, in order; `tail -f` it while
the run goes), `verbose-log.txt` (the **agent's own account**, step by step:
its reasoning, what it said, every tool call and result in full, the way
Claude Code shows it on screen), each also as `.json` / `.jsonl`,
`server.log`, and what the run did, so that the folder is complete by itself
(to analyse, or to move to another computer): `activity.jsonl` (its
design-tool calls), `designs/` (the designs it worked on, as they ended) and
`inputs/` (the files it was given). Paths written in these files are relative
to the folder. `rhythmock -w NAME report` prints the latest full log
(`--summary`, `--verbose` for the others), `rhythmock -w NAME report --all`
one line per run (agent, minutes, calls, tokens, success) to compare agents,
and `rhythmock -w NAME summary` where each design stands now (the same as the
Check tab's **Summary** button and the agents' `design_summary` tool).

**Moving the folder.** The project folder can be moved or renamed at any
time with nothing to do afterwards: pixi keeps the installed programs outside
it and sets up fresh ones by itself on the next `pixi run`, and FasterCap and
Magic rebuild themselves when needed. Only, its path must not contain a space.

**Tokens and reasoning, for any AI program.** Each entry of `assistants.toml`
names the output format of its program (`output = ...`, with the program's
JSON flag in its command; the example has them for Claude Code, Codex,
Gemini CLI, OpenCode and Copilot). rhythmock reads the reasoning, the steps
and the token counts from it; a program set to plain text is still logged
line by line, with tokens "unknown". Token counts are those the program
reports, made comparable: input (including what was read from a cache),
output (including reasoning), the cost when the program states it. Claude
Code's format was checked in real runs (a small gate: about 340,000 tokens,
most of them read from cache, $0.01 with Haiku); the others follow their
documentation, so check their first summary once. Claude Code gives its
reasoning as summaries (`--thinking-display summarized`); without that flag
it leaves the text out.

**Untested programs carry a WARNING.** Claude Code, Codex and Antigravity CLI (Google's
Gemini models) have been tested with rhythmock; the separate Gemini CLI has not. Every run of another program says, at the start and at the
top of its summary and logs (and the web UI shows it next to the program's
name), that it is untested: its results, token counts and reasoning log are
not confirmed. To test one on a computer where it is installed: on the page's
AI agents tab, choose it and press **Verify...**, or
`pixi run rhythmock agent verify -a NAME --record` in a terminal (a small
design; it checks the run and marks the program as tested in
`USER-DATA/agents/verified.toml`). The full procedure, for a model
starting fresh on that computer, is `rhythmock/docs/TESTING_AGENTS.md`.
Tried with Claude Code on a small adder (Haiku: about a minute, every stage
passed). The Claude Code entry starts it without your personal Claude
settings and `CLAUDE.md`, so each run is a clean slate. Nothing asks for
permission during the run: the assistants' entries allow the rhythmock tools,
and rhythmock's own approval is off unless you switched it on. Ctrl+C stops
the agent and still writes the summary. `-m` picks the model (the entry's
`model_args` say how; `rhythmock agent models` lists the ones each program
offers, the same list as the page's model menu); `--timeout` (default 3600 s), `--keep-open` (keep the
web UI after the summary), `rhythmock agent --help` for the rest. The exit
code is 0 only when every design is done and no stage failed.

**Workspaces, snapshots and scripts.** For many agents on many tasks, give
each task its own named workspace. They live in `USER-DATA/workspaces/<name>/`
inside this folder (git ignores it). Agent programs read instruction files
such as `CLAUDE.md` from the folders above where they start, so rhythmock
starts them from a temporary folder; they reach the workspace only through
rhythmock:

    pixi run rhythmock workspace new Mult4x8
    pixi run rhythmock -w Mult4x8 inputs add ./Multiplier.v          # or copy files into its inputs/ folder
    pixi run rhythmock -w Mult4x8 snapshot new "Pre-Agent Snapshot"
    pixi run rhythmock -w Mult4x8 agent init claude -m opus          # fails if Claude Code is not ready
    pixi run rhythmock -w Mult4x8 agent prompt "Implement and validate the provided Verilog with A=4, B=8, R=9"
    pixi run rhythmock -w Mult4x8 snapshot restore "Pre-Agent Snapshot"            # undo the agent's work
    pixi run rhythmock -w Mult4x8 snapshot diverge "Pre-Agent Snapshot" Mult4x8_b  # or try again beside it

`workspace load NAME <command>` means the same as `-w NAME <command>`, and
`export RHYTHMOCK_WORKSPACE=NAME` sets it for every command in a script. Every
file in a workspace's `inputs/` is given to its agent. `agent prompt` takes a
snapshot by itself before it starts ("before <run>"), so a run can always be
undone; `snapshot restore` also snapshots the current state first, so a
restore can be undone too. A snapshot holds the designs and inputs; the record
of what happened (runs, activity log) is never rolled back. For a task that is
only one stage, prepare the earlier stages first, e.g.
`rhythmock -w NAME flow design.v --top top --stop-after place` and then
prompt "route it". `rhythmock/examples/agent_batch.sh` is an example script
with three kinds of task. Mistakes exit with code 2 and say what to do;
`workspace list`, `workspace show`, `snapshot list` (`--json` for scripts)
show what there is. `--workspace PATH` still works for a workspace folder
anywhere.

**Workspaces, kits and layers in the web UI.** The folder button at the top
left shows the open workspace and kit and opens a panel to open another
workspace, make a new one (empty or a copy, with a kit), change an empty
workspace's kit, check a kit and make a new kit's folders. Opening another
workspace restarts rhythmock there (a second or two) and the page follows; it
is refused while an AI started from the page is working, in `agent prompt`
runs, and when an AI program started rhythmock itself. The same panel lists
the workspace's AI runs (from the page or `agent prompt`: agent, minutes,
calls, tokens, done) with their summary, full log and reasoning, and takes,
restores and branches off snapshots. A task given from the page leaves a run
folder like `agent prompt` does. The **Layers** list on
the left chooses which layers the picture shows, and says for each layer how
many shapes the design has on it, in view and on the whole chip (unused
layers are greyed).

**Kits.** Every folder in `USER-DATA/ProcessDesignKit/` is one complete kit (its
`pdk.toml` and the files it names); `freepdk45` is the free one and the
default, and git ignores every other folder there. Each workspace uses one kit,
picked when it is made and remembered:

    pixi run rhythmock pdk list                                  # the kits, and which are ready to use
    pixi run rhythmock workspace new MyWork --pdk mykit          # this workspace uses USER-DATA/ProcessDesignKit/mykit
    pixi run rhythmock -w MyWork pdk show                        # which kit a workspace uses
    pixi run rhythmock -w MyWork pdk use freepdk45               # switch, only while it has no designs

Every command on the workspace (and the web UI, and agents) then uses its kit.
A `--pdk` that names a different kit is refused, because a layout made with
one kit means nothing in another; copies (`--from`) and `snapshot diverge`
keep the kit. To add a kit:

    pixi run rhythmock pdk new mykit            # USER-DATA/ProcessDesignKit/mykit/ with labeled folders:
                                                #   technology/ design_rules/ cell_library/ device_models/ reference/
                                                # copy each file into its folder: that is all, they are read from there
    pixi run rhythmock --pdk mykit doctor       # what is still missing, and how to fix it

A kit is stored as those folders (the free kit too); its `pdk.toml` holds only
the settings that cannot be found by looking at the files.

**Your own data: `USER-DATA/`.** Workspaces (`USER-DATA/workspaces/`, with
`default/` for commands that name none), kits (`USER-DATA/ProcessDesignKit/`),
and your own AI-program list, if you made one (`USER-DATA/agents/assistants.toml`), are
all in one folder, which git ignores except its READMEs, the example AI-program
list and the open kits.

**Every tool from the command line.** Anything an AI agent can do through
MCP, a script can do with `rhythmock tool`: the same 47 tools, with the same
checks. `pixi run rhythmock tool --list` lists them, `tool NAME --doc` explains
one, and the result is printed as JSON:

    pixi run rhythmock -w MyWork tool synthesize design=and2 top=and2 verilog_path=and2.v
    pixi run rhythmock -w MyWork tool auto_place design=and2
    pixi run rhythmock -w MyWork tool layout_place design=and2 instance=U1 x=0 y=0 orient=MX
    pixi run rhythmock -w MyWork tool layout_add_shapes design=and2 shapes='[{"type":"rect","layer":"metal2","bbox":[0,0,1,0.07]}]'
    pixi run rhythmock -w MyWork tool run_drc design=and2

Values are JSON when they are valid JSON (numbers, `true`, `[lists]`,
`{objects}`), else text; `key=@file.json` reads one from a file. A whole design
from Verilog to a clean, matching, simulated GDS can be done this way (the test
`rhythmock/tests/test_cli_tools.py` does it), and so can any single step.

**Undo and saving.** Edits (yours and the agent's) are written to the design
at once and can be undone one by one in the UI (Ctrl+Z), whoever made them;
an agent can only undo its own. Nothing is kept as a version until you press
**Save**; the header shows how many changes there are since the last save,
and **Revert** goes back to it.

**Changing a version** (for whoever maintains this): edit `pixi.toml` (or
`pixi add` / `pixi update`), run `pixi run test`, and commit `pixi.toml`
together with `pixi.lock`. Setting up by hand without pixi:
`rhythmock/RESTART_GUIDE.md`.

## Licence

Copyright (C) 2026 CacaphonicCode.

Rhythmock is free software: you can redistribute it and/or modify it under the
terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version (`SPDX-License-Identifier: GPL-3.0-or-later`). It is distributed in the
hope that it will be useful, but WITHOUT ANY WARRANTY; see `LICENSE` for the
full text.

The bundled open kit files keep their own licences (`rhythmock/THIRD_PARTY.md`).
