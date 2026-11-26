# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-25): validate, test, then clean up the code (v0.31.0)

**Why.** The owner asked for another pass: validate and test as much as
possible, then clean the code up for modularity, clarity of purpose and
readability (clarity first; keep speed where clarity gains little). Also: the
owner asked about the qucsator simulation engine, not the Qucs-S program.

**Plan** (tick when committed; each step is its own commit):

1. [x] qucsator: what the engine can run; try the kits' transistor models in
       it if it can be installed; decide (add as an option or say why not).
2. [ ] Validation against independent tools: the kit's own LVS deck on the
       GF180MCU inverter; the kit's DRC deck against rhythmock's own rules on
       deliberate violations; many parametric-cell sizes through the kit's
       deck; parasitics against another extractor if one can be installed.
       Turn each check that can run without extra programs into a test.
3. [ ] Clean-up of the code touched most (parasitics, pcells, celldevices,
       devicelimits, lvs, spice), then a read through the rest for the same
       problems: long functions split by purpose, names that say what they
       mean, comments on why. Behaviour unchanged; tests before and after.
4. [ ] Docs, HANDOFF, version, PR.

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
