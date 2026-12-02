# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-12-02): a default agent list, and setting up agents from the page

**Why.** The owner: the agent template should simply be the default
configuration (today nothing works until it is copied by hand), and a new
agent should be set up from within the browser. Also: document the recent
changes where the user manual does not have them yet.

**Plan** (tick when committed; each step is its own commit):

1. [x] `USER-DATA/agents/assistants.example.toml` becomes
   `assistants.default.toml`, used whenever the owner has no
   `assistants.toml` of their own (which still wins when it exists).
2. [ ] Setting up agents: `assistants.add_entry()` / `save_list()` /
   `reset_list()`; on the page (AI agents tab): "Add an agent" (a form),
   "Edit the list" (the whole list, checked before it is saved), "Back to the
   default list"; on the command line `rhythmock assistants add | edit-path |
   reset`. Saving writes the owner's own list (starting from the default).
3. [ ] Docs (README user manual: agents, Antigravity, moving the folder;
   OWNER_GUIDE; USER-DATA/README; HANDOFF), version 0.43.0, full tests, PR.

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
