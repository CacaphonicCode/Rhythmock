# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-21): unattended agent runs with a final report (v0.17.0)

**Why.** The owner wants to start rhythmock with an AI and a prompt in one
command (blank workspace, or one with a given Verilog file), have it work to
the end without permission questions, watch it in the web UI if they like,
and get a summary of where the design stands at the end (Verilog sim,
schematic sim, DRC, LVS, ...), printed and logged.

**Plan** (tick when committed):

1. [x] Keep check results with each design (`<design>/checks.json`: Verilog
   sim, logic sim, SPICE sim, synthesis parameters) and a `design_report` tool
   (MCP, web UI, CLI) that summarises the state of every design.
2. [x] `rhythmock agent "PROMPT" [-a ASSISTANT] [-m MODEL] [-f FILE] [--workspace DIR]`:
   fresh run folder (default `~/rhythmock-runs/<time>/`, outside the repository
   so agent programs do not read its CLAUDE.md), MCP server + web UI started for
   it, one quiet line per tool call, agent output in `agent.log`, report
   printed and written to `report.txt` / `report.json`. `model_args` in
   assistants.toml. The Assistant tab also runs agents outside the repository.
3. [x] Web UI: activity list for the whole workspace (all designs), Report button.
4. [ ] Tests (stand-in agent that drives the real MCP server), docs, v0.17.0.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and `pixi run test` first.

## Log

(newest first)

* Steps 1-3: check results, design_report, `rhythmock agent`, web UI (commit "Unattended agent runs...").

## Template

    ## Goal (<date>): <what, in one line>

    **Why.** <the reason, in the owner's terms>

    **Plan** (tick when committed; each step is its own commit):

    1. [x] <step>
    2. [x] <step>

    **If you pick this up half-way:** `git log` shows which steps are
    committed. A step that is not ticked here and has no commit has not been
    started, whatever files you find; run `git status` and
    `pixi run test` first.

    ## Log

    (newest first; one line per step with the commit that contains it)
