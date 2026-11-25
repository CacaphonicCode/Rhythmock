# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal 1 (2026-11-25): a real open kit with parametric cells, in the repository (v0.29.0)

**Why.** The owner allowed (2026-11-25) running GF180MCU's own cell program, after
the code was read (it only draws shapes with KLayout), and allowed open-source
kits in the repository. Until now parametric cells were only tested on an invented
kit; a real kit's cells, rule deck and models are the proof that they work.

**Plan** (tick when committed; each step is its own commit):

1. [x] Rules: open-source kits may be in the repository (FOR_FUTURE_MODELS.md,
       .gitignore, docs); the confidential kit's rules are unchanged.
2. [x] `USER-DATA/ProcessDesignKit/gf180mcu/`: the kit's cell program, models and
       KLayout rule deck copied unmodified (Apache-2.0, licence and source
       recorded), a technology file written from its published layers and rules,
       pdk.toml. `rhythmock doctor` is clean for it.
3. [x] An inverter made of the kit's own nmos/pmos cells: passes the kit's DRC
       deck, LVS and simulation; tests (they skip when KLayout's application is
       missing); fix what the real kit shows to be wrong.
4. [x] Docs, HANDOFF, version 0.29.0, PR.

## Goal 2 (2026-11-25): all relevant parasitics, each switchable (v0.30.0)

**Why.** The owner asked for every relevant parasitic in simulations from the
layout, each one switchable. Until now there was only one capacitor to ground
per net.

**Plan:**

1. [ ] Wire and via/contact resistance (KLayout's resistance extractor), coupling
       capacitance between nets (overlap and side by side), capacitance to ground
       that is shielded where other wiring lies below; values from the LEF or pdk.toml.
2. [ ] Switches per kind in the API, MCP tools, CLI and web UI; the default stays
       as before unless the owner says otherwise.
3. [ ] Values for FreePDK45 and GF180MCU from their published files; tests against
       hand calculations; docs, version 0.30.0, PR.

Not planned: QUCS (reasons in HANDOFF.md once written).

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
