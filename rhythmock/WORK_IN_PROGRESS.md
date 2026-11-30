# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-30): the layer list shows which layers the design uses

**Why.** The owner wants to see at a glance, in the Layers list on the left
of the page, which layers matter for the design being looked at and which
are empty: per layer, how many shapes ("rectangles") the whole chip has on
it and how many of those are in the part of the chip now on screen.

**Plan** (tick when committed; each step is its own commit):

1. [ ] `Layout.shape_counts(bbox)`: shapes drawn per layer, cells opened up,
   labels not counted; the whole design (cached) or what reaches into a box.
2. [ ] The page: the picture's answer carries the counts for exactly the
   area it shows; each row of the Layers list shows "in view / whole chip",
   rows of unused layers are greyed. Agents get the same numbers from
   `layout_query` (the owner's rule: page and MCP tools offer the same).
3. [ ] Docs (OWNER_GUIDE, README, HANDOFF), version 0.35.0, full tests, PR.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and `pixi run test`
first.

**Also still true:** the parasitics work (`docs/BACKLOG.md`, B12) is on
hold by the owner's decision of 2026-11-30: no changes to the capacitance
model or the solvers for now. Proposing it again when it becomes relevant is
fine; the owner's point is not to get buried in technical detail away from
the main problem (AI agents doing layout).

## Log

(newest first; one line per step with the commit that contains it)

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
