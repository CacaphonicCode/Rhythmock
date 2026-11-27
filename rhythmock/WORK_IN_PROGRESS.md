# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-27): Magic itself as a second opinion on the parasitics

**Why.** The owner asked whether any open extractor is more reliable than
FasterCap, and said plainly that Magic may be downloaded. Magic is the
long-established open extractor and the one whose model and numbers
Rhythmock follows, but it has never been run here: "Rhythmock agrees with
Magic" rests on kpex's reimplementation of it. Running Magic itself on the
same test layouts answers two things: does Rhythmock really match Magic, and
does Magic itself have the two gaps the field solver showed (wires alongside
each other on neighbouring layers; side by side at 1 um).

**Plan** (tick when committed; each step is its own commit):

1. [x] Trial outside the repository: build the current Magic (the packaged
   one, 8.3.465 on the conda channel litex-hub, is too old for the kit's
   current technology file, which asks for 8.3.693), run it on the seven
   layouts of `tests/test_second_opinion.py`, compare. No commit.
2. [x] `pixi run build-magic`: Magic from source at a fixed version into
   `.pixi/magic`, with its technology file for GF180MCU made from open_pdks'
   sources at the commit the kit's numbers came from (2fdf40d5). Same
   pattern as `tools/fastercap/build.py`; the folder-with-a-space stop
   applies here too.
3. [ ] Tests: Magic against Rhythmock on the seven layouts, and Magic against
   the field solver on what a change adds (skipped where Magic is not built).
4. [ ] Docs (HANDOFF, LIMITATIONS, BACKLOG B12, THIRD_PARTY,
   FOR_FUTURE_MODELS, README), version 0.34.0, full tests, PR.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and `pixi run test`
first. The trial's files are in a session scratch folder and may be gone;
nothing in the repository depends on them.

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
