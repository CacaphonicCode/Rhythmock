# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-21): named workspaces, snapshots and a scriptable agent command line (v0.18.0)

**Why.** The owner wants to set up many agents on many tasks (whole designs from
scratch, or one stage of a half-finished design) with plain shell scripts, and to
undo or branch off an agent's work. Everything a task produces (Verilog inputs,
designs, simulations, the agent's logs and summaries) should live inside that
task's own workspace folder. "report" is renamed "summary"; "report" now means
the full log of a run.

**Design.**

- Named workspaces live in `~/rhythmock-workspaces/<name>/` (outside the
  repository, because agent programs read instruction files such as CLAUDE.md
  from their folder and every folder above it; `RHYTHMOCK_WORKSPACES` moves
  the root). `-w NAME` (or `workspace load NAME ...`, or the environment
  variable `RHYTHMOCK_WORKSPACE`) chooses one for any command; `--workspace
  PATH` keeps working as before.
- A workspace folder: `workspace.json` (name, declared agent), `inputs/`
  (every file there is given to the agent; copy files in or use `inputs
  add`), one folder per design (as now, simulations included), `runs/<run>/`
  (`report.txt`/`report.json` = full log, `summary.txt`/`summary.json`,
  `server.log`), `snapshots/<name>/`, `activity.jsonl`, `approvals/`.
- `workspace new|list|show|delete`, `inputs add|list`,
  `snapshot new|list|restore|diverge|delete` (restore first snapshots the
  current state, so it can be undone; refused while an agent server is
  attached), `agent init|show|prompt`, `summary`, `report`.
- `agent prompt` without a workspace makes a new one (the old one-shot
  `rhythmock agent "..."`); with one, it snapshots first ("before <run>").
- MCP tool `design_report` becomes `design_summary`; the web UI button too.

**Plan** (tick when committed; each step is its own commit):

1. [x] Workspaces, inputs and snapshots (`workspaces.py`, CLI, server `-w`), with tests.
2. [x] Agent init/show/prompt into `runs/`, report = full log, summary rename,
       SPICE results kept with the design, with tests.
3. [ ] Docs, version 0.18.0, full test suite, PR.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and `pixi run test` first.

## Log

(newest first)

- Step 2: agent init/show/prompt, report = full log, summary rename, SPICE results kept.
- Step 1: workspaces, inputs, snapshots (b42a375).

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
