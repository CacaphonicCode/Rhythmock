# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-12-04): the test battery for several agent programs at once, and from the page

**Why.** The owner wants to run the whole Verilog test battery for chosen models through
chosen agent programs (Claude Code, Codex, Antigravity, ...) in one go, from a script
or from the web page. `pixi run test-battery` did one program per batch, and only from
the command line.

**Plan** (tick when committed; each step is its own commit):

0. [x] Rename "battery" to "test battery" everywhere (the owner: the bare word is confusing):
   `pixi run test-battery`, `rhythmock/test-battery/`, `docs/TEST_BATTERY.md`,
   `USER-DATA/test-battery/`, `testbattery.py`, `tools/run_test_battery.py`.
1. [x] Guard: a program connected to rhythmock once at the fixed address
   (8765) is refused a run when something else (normally the page,
   `pixi run ui`) holds that address: it would work on the page's open
   workspace instead of the run's.
2. [x] Test battery library and script: several programs in one batch
   (`--use "Claude Code: sonnet,opus @ low,high"`, repeatable); the program is
   part of each run's name and of the results tables; the plan is kept in
   battery.json so `--resume` needs no guessing.
3. [ ] The page: a Test battery section on the AI agents tab (cases, programs with
   their models and effort levels, helpers, limits; list the runs, start, stop,
   progress and results), the same settings as the script; tests.
4. [ ] Docs (TEST_BATTERY.md, README, OWNER_GUIDE, HANDOFF), version 0.44.0, full suite.

**If you pick this up half-way:** `git log` shows which steps are committed. A
step that is not ticked here and has no commit has not been started, whatever
files you find; run `git status` and `pixi run test` first.

## Log

(newest first)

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
