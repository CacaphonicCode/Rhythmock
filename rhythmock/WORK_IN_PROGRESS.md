# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-12-04): run folders that can be moved and analysed on their own

**Why.** The owner: every result of an agent's run should be in its own folder,
easy to analyse and to move between devices. Test battery runs were
self-contained but their summaries name absolute paths (wrong after a move);
a single run's folder lacks the design and the tool-call log (they stay in the
workspace).

**Plan** (tick when committed; each step is its own commit):

1. [ ] Paths written into result files are relative to the folder they are in
   (test battery: result.json, SUMMARY.md, RESULTS.md; agent runs:
   summary.json, report.json); older absolute ones still read.
2. [ ] At the end of every agent run, its own folder gets the run's tool-call
   log (activity.jsonl, this run's lines), the designs it worked on, as they
   ended, and the files it was given.
3. [ ] Docs, version 0.47.0, full suite.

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
