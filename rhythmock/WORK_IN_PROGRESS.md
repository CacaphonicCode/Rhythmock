# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-30): choose the agent's model from a list, not by typing it

**Why.** The owner: a dropdown for the model instead of a text box, for Claude
and for the other agent programs where their models can be known.

**Plan** (tick when committed; each step is its own commit):

1. [x] assistants.toml entries may give `models` (a fixed list) and/or
   `models_command` (a command whose output lists them, one per line, e.g.
   `opencode models`); `assistants.models(entry)` returns the choices.
   `rhythmock agent models -a NAME` prints them; the page asks
   `/api/assistant/models`. Claude Code: fable, opus, sonnet, haiku (checked
   with a tiny run each); OpenCode: its own list.
2. [x] The page: the model box becomes a dropdown: (its default), the listed
   models, "other..." with a box for any other name.
3. [ ] Docs, version 0.39.0, full tests, PR.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and `pixi run test`
first.

**Also still true:** parasitics work (B12) on hold; no deep or highly
technical changes for now (the owner, 2026-11-30).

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
