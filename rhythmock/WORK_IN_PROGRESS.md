# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-12-04): verify an agent program from the page

**Why.** The owner: can an agent be verified via the UI? Until now `agent
verify` ran only in a terminal, and for most programs only with the page
stopped (the page holds the fixed address a program might fall back to).

**Plan** (tick when committed; each step is its own commit):

1. [ ] While a verify runs from the page, the page's own MCP server turns away
   agent tool calls (they could only come from a program that ignored its
   run's address) and counts them; the verify then runs with the page open.
   A passed verify is recorded in `USER-DATA/agents/verified.toml`, read with
   whichever agent list is in use (not written into the lists).
2. [ ] The page: a "Verify..." button next to Test; progress, the checks and the
   result; tests; docs; version 0.46.0; full suite.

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
