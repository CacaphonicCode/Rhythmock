# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-23): say clearly when the web UI is ready

**Why.** The owner ran `pixi run ui`, opened http://127.0.0.1:8800 and got
"unable to connect": pixi took about a minute before it started rhythmock
(cause not found; it did not recur: 0.3 s afterwards), and meanwhile the only
line on screen was the task's description, which already names the address.
rhythmock itself is listening within about a second once started.

**Plan:**

1. [ ] The `ui`/`mcp` task descriptions say to wait for "web UI ready" (the
   first start can take a minute); the server prints "web UI ready: open ...
   in your browser" once the page answers; README and OWNER_GUIDE mention it.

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
