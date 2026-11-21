# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Status: nothing is half-finished (2026-11-21, v0.21.0)

The last goal (a kit is its folders) is done; see `HANDOFF.md` ("v0.21.0").

**Next, asked for by the owner on 2026-11-21:** token counts per agent run
(whole designs and partial tasks) in the summary and report files, and
verbose-log files with the agent's step-by-step reasoning, for every AI
program (not only Claude Code) where the program reports them. Write the
goal and plan here (template below) and commit before starting.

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
