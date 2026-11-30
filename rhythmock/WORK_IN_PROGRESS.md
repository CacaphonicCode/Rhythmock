# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-30): every applied version of a design's Verilog is kept, and can be put back

**Why.** The owner: if someone edits a design's Verilog, there must be a way
back to how it was when the design was made ("restore previous version", or
a history). Today Apply overwrites `source.v`, and Undo takes back the
schematic but not the text.

**Plan** (tick when committed; each step is its own commit):

1. [x] `synthesize` keeps every text it is given, numbered, in
   `<design>/verilog_versions/` (who, when, top, parameters); a text equal
   to the latest version is not stored again. A design whose Verilog was
   kept before versions existed shows that text as version 1.
   `verilog_get(design, version=N)` returns version N; without it, the list
   of versions comes with the kept text.
2. [x] The page: under the Verilog box, a list of the versions ("1 –
   original") and **Put this version in the box**; then Apply as usual.
3. [ ] Docs, version 0.37.0, full tests, PR.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and `pixi run test`
first.

**Next, waiting for the owner's answers** (asked 2026-11-30): A) a graded
set of Verilog modules with testbenches; B) a definitive check that a
layout's logic matches a Verilog file; C) running an agent on every module
with chosen models and effort levels, with a log, a summary per run and a
table over all runs.

**Also still true:** parasitics work (B12) on hold; for now, no deep or
highly technical changes (the owner, 2026-11-30).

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
