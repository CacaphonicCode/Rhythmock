# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-12-02): moving the project folder needs no maintenance

**Why.** The project was moved to another folder; its pixi environments then
refused to run ("non-relocatable") and the FasterCap and Magic builds pointed
at the old place (12 tests failed). The owner: it should not need active
maintenance every time it is moved; it should stay fixed.

**Plan** (tick when committed; each step is its own commit):

1. [ ] `.pixi/config.toml` (committed; the rest of `.pixi/` stays ignored):
   `detached-environments = true`. Pixi keeps the environments in its own
   storage, named after the project's path; after a move it makes new ones by
   itself on the next `pixi run` (tried: it does).
2. [ ] FasterCap and Magic repair themselves: before use, a quick start;
   if the program does not start, it is rebuilt automatically (once per
   process). Magic is given its own folder at run time (CAD_ROOT), so a moved
   build still finds its files. An agent run remembers its assistants.toml
   relative to USER-DATA.
3. [ ] Tried for real: the project folder renamed and back, tests run in both
   places. Docs, version 0.42.0, full tests, PR (with the Antigravity work).

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and `pixi run test`
first.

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
