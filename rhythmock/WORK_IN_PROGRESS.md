# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-12-04): several test battery runs at the same time; CPU time per run

**Why.** The owner: a setting for how many runs go at the same time; and the
CPU time each run used, with the computer's CPU model, in the summaries.

**Plan** (tick when committed; each step is its own commit):

1. [x] `--parallel N` (script) and "runs at the same time" (page). Programs
   connected at the fixed address (Codex, Antigravity, OpenCode, Copilot)
   still run one at a time (they share that address); each other run gets
   its own port range; the grading after a run is one at a time. A stop
   stops every running run and grades none of them half-way.
2. [x] CPU time per run (the agent program, rhythmock's server and the tools
   it ran, on this computer, from the operating system's account of the
   finished process tree; not the AI model's computing at the provider),
   and the CPU model with its core count, in SUMMARY.md, RESULTS.md (a
   column in both tables), a chart, and on the page.
3. [ ] Docs, version 0.45.0, full suite.

**If you pick this up half-way:** `git log` shows which steps are committed. A
step that is not ticked here and has no commit has not been started, whatever
files you find; run `git status` and `pixi run test` first.

## Log

(newest first)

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
