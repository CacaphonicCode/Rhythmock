# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-21): workspaces inside the project folder, not the home folder

**Why.** The owner asked for workspaces in "their own workspace subdirectory";
v0.18.0 put them in a new `~/rhythmock-workspaces/` instead (and the web UI's
AI tab still uses `~/rhythmock-runs/assistant`). Nothing outside the project
folder should be created by default. The reason given for the home folder
(agent programs read CLAUDE.md etc. from folders above) is already handled:
the agent is started from a temporary folder when such a file is above.

**Plan** (one commit after the plan):

1. [ ] Default root `Rhythmock/workspaces/` (git-ignored); the web UI's AI tab
   starts in `<workspace>/runs/web/` (or a temporary folder when an
   instruction file is above); tests; docs; v0.18.1.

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
