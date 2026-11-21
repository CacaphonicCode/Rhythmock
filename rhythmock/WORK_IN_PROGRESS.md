# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Status: nothing is half-finished (2026-11-20, v0.11.0)

The last goal (undo/redo, clickable shapes, explicit saving; branch
`feature/editing`) is done; what it changed is in `HANDOFF.md` ("v0.11.0")
and its commits.

**Next, asked by the owner (lowest priority):** a facelift for the web UI, as
its own pull request. Known items for it: the layout picture's colours change
with zoom; the header is full at 1500 px; the right-hand column is one long
list.

Otherwise, what to do next is in `docs/BACKLOG.md`. Pick an item, write its
goal and plan at the top of this file (copy the template below), commit that,
then start. The rules for working on this project are in
`../FOR_FUTURE_MODELS.md`.

## Template

    ## Goal (<date>): <what, in one line>

    **Why.** <the reason, in the owner's terms>

    **Plan** (tick when committed; each step is its own commit):

    1. [ ] <step>
    2. [ ] <step>

    **If you pick this up half-way:** `git log` shows which steps are
    committed. A step that is not ticked here and has no commit has not been
    started, whatever files you find; run `git status` and
    `pixi run test` first.

    ## Log

    (newest first; one line per step with the commit that contains it)
