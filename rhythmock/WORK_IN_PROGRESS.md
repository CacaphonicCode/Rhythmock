# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-25): parametric cells

**Why.** In a proper kit a device is often not drawn but placed as a parametric
cell: the kit's own program makes its shapes from a few parameters, and the kit's
simulation models were measured on exactly those shapes. The owner wants them
supported completely: only the parameters can be changed (web UI, CLI and MCP),
never the rectangles, and the simulation uses the measured model for the chosen
parameters. (The first half, protecting devices in placed cells and refusing
impossible sizes, is done: v0.27.0, pull request 22.)

**A free kit that has them** was found: freely licensed, its cells are KLayout
Python cells that need nothing but the `klayout` module rhythmock already has, its models
are plain ngspice models with size ranges, and silicon measurements are published
with it. By the owner's rule no kit but FreePDK45 is named or stored in the
repository, so that kit lives in `USER-DATA/ProcessDesignKit/` (ignored; its
`NOTES.md` says where each file came from), and the tests that need it run on
whatever installed kit has parametric cells, and are skipped where there is
none. The tests that everyone can run use a small invented kit, like `minipdk`:
its sizes and model values are made up, and say so.

**Design.**

* Kit: a labeled folder `parametric_cells/` (KLayout Python cells) and pdk.toml
  `[pcells...]`: what each cell is (the device and which parameters are W, L and fingers).
* The kit's program runs in a separate process (`pcells.py` + `pcell_worker.py`):
  a crash, a hang or a print in it cannot take rhythmock down.
* A placed one is an `inst` object with `pcell: {cell, params}`. Its shapes are made by
  the kit's program, are never stored, and cannot be edited; only parameters can.
  A parameter the program silently corrects is refused, not accepted.
* Sizes are held against the model's measured ranges (`devicelimits.py`).
* Schematic: a device can be a parametric cell; LVS compares the placed cell's
  parameters and, independently, the devices extracted from its shapes.
* Several transistor types per polarity (3.3 V, 6 V ...), and models that are
  subcircuits, as real kits have them.
* Flatten (make the shapes editable, no longer the kit's device): the owner only.
* Import and export keep parametric cells and their parameters.

**Plan** (tick when committed):

1. [ ] The free kit in place, its cells and models tried by hand.
2. [x] Worker, `pdk_pcells` tool, kit folder, invented test kit.
3. [x] Layout: place, change parameters, protected shapes, flatten (owner), import/export.
4. [x] Schematic devices from parametric cells; LVS; transistor types; simulation.
5. [ ] Web UI.
6. [ ] Validation on the free kit: DRC with its own deck, LVS, simulation against its
   measurements; agent check.
7. [ ] Documents, version, full suite, pull request.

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
