# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-25): transistors inside placed cells cannot be changed unnoticed; impossible device sizes are refused

**Why.** The owner asked whether cells whose behaviour was measured (parametric
cells, library cells) are protected from having their shapes changed. They are
not: drawing `active` over a placed library cell made its transistor wider, DRC
was clean, LVS matched and the design was "done" (reproduced through the
Python API, the CLI and the MCP server). Cell-level LVS treats a cell as a
verified black box but never checked that the box is unchanged. The schematic
also accepted W = -1, L = 0 and unknown models.

**Plan** (tick when committed; each step is its own commit):

1. [x] LVS (cell and transistor level) reports `cell_device_changed` when anything
   drawn changes a device of a placed cell, and when cells' devices overlap, so
   "done" is false everywhere that uses LVS, imports included. Test first.
2. [x] Drawing, moving or changing something so that it would do that is refused
   (web UI, CLI and MCP share the code). Imports are not refused: they report it.
   `layout_modify` refuses fields that do not apply to the object.
3. [x] Schematic devices: impossible sizes, sizes off the manufacturing grid,
   unknown models and sizes outside the kit's limits are refused. Limits: the
   kit's rules, the ranges its model files state, and pdk.toml.
4. [x] Documents, version, full test suite, pull request.

**Next goal (the owner asked for it, after this one): parametric cells.** Find a
freely available kit that has them; implement, test and validate placing
them by parameter, read-only shapes, and simulation with their measured models.
Only if no such kit exists: make one for testing, its "measurements" invented
and labeled so.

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
