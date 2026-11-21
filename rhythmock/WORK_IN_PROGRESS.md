# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-21): warn about untested agent programs; a way to test them

**Why.** The owner wants a WARNING in the logs, results and summary (or on
screen) whenever an agent program that is still untested is used, and a note
for future models on how to test the other programs in a new context on the
computers where they are installed. (This plan was written after the work had
started on master by mistake; the work was moved to this branch before any
commit.)

**Plan:**

1. [ ] `assistants.trust()` + `verified` per entry, `agentlog.VERIFIED_FORMATS`;
   warnings in agent init, run header, summary/report/verbose files and JSON,
   `report --all`, `rhythmock assistants`, the web UI; `agent verify -a NAME
   [--record]`; tests.
2. [ ] `docs/TESTING_AGENTS.md`, BACKLOG B10, pointers in FOR_FUTURE_MODELS,
   README, OWNER_GUIDE; HANDOFF; v0.23.0.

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
