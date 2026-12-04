# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Status: nothing is half-finished (2026-12-04, v0.45.0)

Test battery runs at the same time, CPU time per run with the CPU model, and
each run's own address for every agent program (trusted once `agent verify`
has passed for it) (`HANDOFF.md`, v0.45.0). Before that: the test battery
for several programs, from the page, with charts (v0.44.x). Parasitics work
(B12) on hold; for now, no deep or highly technical changes (the owner,
2026-11-30). Write the next goal and plan here (template below) and commit
before starting.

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
