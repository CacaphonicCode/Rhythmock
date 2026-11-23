# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-23): snapshots and AI runs in the web UI (BACKLOG B9)

**Why.** What was left of the owner's web UI notes: snapshots and the results
of AI runs (summary, full log, reasoning, tokens) were command line only, and a
task given from the page left no run folder.

**Plan** (each step is its own commit):

1. [x] A task from the AI agents tab writes `runs/<time>-web-<words>/` like
   `agent prompt`: prompt.txt, summary.txt/.json (agent, model, minutes,
   calls, tokens, untested warnings, last words), report.txt, verbose-log
   .txt/.jsonl. The Test button's tiny runs leave none.
2. [ ] The workspace panel lists the AI runs (the `report --all` table:
   agent, minutes, calls, tokens, done, untested) with buttons to read each
   run's summary, full log and reasoning.
3. [ ] Snapshots in the panel: take one, restore one (rhythmock restarts in the
   same workspace, so nothing stale stays in memory; refused where switching
   is), make a new workspace from one.
4. [ ] Docs, v0.25.0.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and
`pixi run test` first.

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
