# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Status: nothing is half-finished (2026-11-30, v0.37.0)

Earlier versions of a design's Verilog can be put back (`HANDOFF.md`,
v0.37.0).

**Next, waiting for the owner's answers** (asked 2026-11-30): A) a graded
set of Verilog modules with testbenches; B) a definitive check that a
layout's logic matches a Verilog file; C) running an agent on every module
with chosen models and effort levels, with a log, a summary per run and a
table over all runs. Do not start these before the owner has answered the
questions put to them.

**Also still true:** parasitics work (B12) on hold; for now, no deep or
highly technical changes (the owner, 2026-11-30).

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
