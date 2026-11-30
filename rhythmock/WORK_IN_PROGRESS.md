# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-30): the open design's Verilog on the Design tab, editable

**Why.** The owner opened counter4, saw the empty "New design" box and took
it for the design's (missing) Verilog: the page shows the Verilog of the open
design nowhere. They want to see it and to be able to change it there
("why would anyone want it read-only?").

**Plan** (tick when committed; each step is its own commit):

1. [x] `Session.verilog_get(design)` and the tool `verilog_get`: the Verilog
   kept with a design, its top module and parameters, and whether the
   schematic was built from exactly this text (`synthesize` now records a
   checksum of the text in the schematic, so an undo is noticed).
2. [ ] The page: a "Verilog of this design" box at the top of the Design
   tab, filled from the state, editable; **Apply** rebuilds the schematic
   with `synthesize` (asks first; the layout starts over unless "keep the
   layout" is ticked; Undo brings both back). Edits not yet applied are
   never overwritten by a refresh.
3. [ ] Docs (OWNER_GUIDE, README, AGENT_GUIDE, HANDOFF), version 0.36.0,
   full tests, PR. Then, in the owner's own workspace (not in git): give
   their counter4 its Verilog back from `rhythmock/examples/counter4.v`,
   after checking that the example still synthesizes to the same schematic.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and `pixi run test`
first.

**Also still true:** the parasitics work (`docs/BACKLOG.md`, B12) is on
hold by the owner's decision of 2026-11-30; proposing it again when it
becomes relevant is fine.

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
