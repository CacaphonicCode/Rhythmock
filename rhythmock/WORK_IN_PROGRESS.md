# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-26): a second opinion on the parasitics, from tools Rhythmock did not write

**Why.** Rhythmock's parasitics (v0.30.0) have been checked against hand
calculations only. The owner wants them compared with independent extractors,
without Magic: first kpex (an open-source extractor built on KLayout, with its
own "2.5D" engine), then FasterCap (a 3D field solver, the strongest check of
the capacitance values themselves). Neither may change the normal install: they
live in their own optional pixi environments, and their tests skip elsewhere.

**Plan** (tick when committed; each step is its own commit):

1. [x] pixi environment `extract` with kpex (PyPI `kpex`, GPL-3.0, run as a
       separate program, never imported by Rhythmock's own code); THIRD_PARTY.md.
2. [x] Compare kpex's 2.5D engine with Rhythmock on the GF180MCU test layouts
       (inverter, wires side by side, wire over wire, poly feed); a test in the
       `extract` environment that skips without kpex; results in HANDOFF.md.
       First run (scratch, 7 layouts): the big numbers agree within 0.2-4.5 %
       (long wires to ground, side by side); three gaps found:
   2a. [x] Magic's fringe model: an edge's fringe to the substrate and to
       wiring beside it (not under it), (2/pi)(atan(a*far) - atan(a*near)),
       a = 0.02 * the pair's area value, scaled to 100 % at the 8 um halo
       (open_pdks `sidehalo 8`, `fringeshieldhalo 8`); the first shape on the
       edge's own layer stops it; `defaultsideoverlap` values into pdk.toml.
       Today a close neighbour does not shield the fringe (+12-20 % on dense
       wires) and wiring beside a wire on another layer is missed.
   2b. [x] Floating metal: a piece of wiring on no net is dropped (its
       capacitance between the nets it lies between is lost, -22 % in the
       shield case). Keep it and remove its node exactly (series of
       capacitors: C_ij += C_ki C_kj / sum C_k).
3. [ ] pixi environment `fieldsolver` that builds FasterCap (iic-jku fork,
       LGPL-2.1, pinned commit) from source with conda-forge's compilers,
       wxWidgets (base only, headless) and BLAS; Linux first, then say what
       Mac/Windows need.
4. [ ] Compare FasterCap with Rhythmock on the capacitance cases (through kpex's
       FasterCap engine if it works on our kit, else our own geometry writer);
       a skipping test; results in HANDOFF.md, LIMITATIONS, version bump.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and
`pixi run test` first.

## Log

(newest first)

* 2, 2b: floating metal (found in parasitic_wiring.py, node removed in
  parasitics.py); p+ contacts 5.2 ohm; `tests/test_second_opinion.py` (7
  layouts against kpex, nets within 4 %). Resistance: kpex's wire network is
  the same to six digits (both use KLayout's extractor: no independent check);
  kpex has 5.9 ohm per poly contact where open_pdks, our source, says 8.

* 2a: fringe model; gates take the wiring's fringe and overlap; capacitors
  added up per node pair. kpex on 7 layouts: every net and pair within 3 %,
  except VDD/VSS to the gate net beside a long neighbour (-17 to -20 %,
  0.008 fF) and the floating-strip case (step 2b).
* 1: environment `extract` (commit 1372875).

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
