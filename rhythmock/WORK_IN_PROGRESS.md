# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Status: nothing is half-finished (2026-11-30, v0.35.0)

The Layers list on the page shows, per layer, the shapes in view and on the
whole chip (`HANDOFF.md`, v0.35.0). The parasitics work (`docs/BACKLOG.md`,
B12) is on hold by the owner's decision of 2026-11-30: no changes to the
capacitance model or the solvers for now; proposing it again when it becomes
relevant is fine. Write the next goal and plan here (template below) and
commit before starting.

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
