# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-20): the web UI does everything the MCP server does, next to a running agent

**Why.** The owner: the UI and the MCP server must not be mutually exclusive.
You open the UI while an agent works, to watch it and to mark areas it cannot
touch. Everything must be possible from the UI: Verilog, schematic, layout,
DRC, LVS, SPICE. The MCP server must not be able to do anything the UI can't,
and vice versa. Pictures must show where (0,0) is. Deliberate exceptions are
permissions, not operations: the agent cannot remove the owner's areas, and
`--no-auto` / `--freeze-constraints` restrict an agent for experiments.

**Plan** (tick when committed; each step is its own commit; branch
`feature/ui-alongside-agent`):

1. [x] Region constraints record who made them (`by`: owner | agent); an agent
   cannot remove the owner's. Areas in older files count as the owner's.
2. [x] The MCP server announces itself in the workspace; the UI shows whether
   an agent server is attached.
3. [x] Rendered pictures (UI and the agent's `render`) show the origin axes
   and a labelled grid.
4. [x] UI flow panels that work from an empty workspace: new design (Verilog
   text or file, netlist, GDS, empty), schematic view, layout helpers with
   their options, DRC, LVS (cell / transistor), SPICE netlist, logic and
   transient simulation with a waveform plot.
5. [x] Parity test: the UI and the MCP server expose the same tools, and
   every control on the page calls one of them. Docs.
6. [x] KLayout application: say clearly when it is too old (Ubuntu 22.04's
   0.26.2 crashes on the deck; 0.30.13 is the version matching the Python
   package). Docs.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and `python -m pytest -q`
first.

## Log

(newest first; one line per step with the commit that contains it)

* step 6: KLayout application checked once, explained in one sentence
* step 5: parity test (UI = MCP server) and docs
* step 4: the UI does the whole flow from an empty workspace
* step 3: pictures show the origin axes and a labelled grid
* step 2: the MCP server announces itself; the UI shows "agent attached"
* step 1: areas belong to whoever made them (this commit, see `git log`)

## Status before this goal: nothing was half-finished (2026-11-20, v0.8.0)

**What to do next is in `docs/BACKLOG.md`.** Pick an item, write its goal and
plan at the top of this file (copy the template below), commit that, then
start. The rules for working on this project are in `../FOR_FUTURE_MODELS.md`.

## Template

    ## Goal (<date>): <what, in one line>

    **Why.** <the reason, in the owner's terms>

    **Plan** (tick when committed; each step is its own commit):

    1. [ ] <step>
    2. [ ] <step>

    **If you pick this up half-way:** `git log` shows which steps are
    committed. A step that is not ticked here and has no commit has not been
    started, whatever files you find; run `git status` and
    `python -m pytest -q` first.

    ## Log

    (newest first; one line per step with the commit that contains it)
