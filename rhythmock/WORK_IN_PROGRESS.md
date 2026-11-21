# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-21): an assistant panel for any AI agent (v0.15.0, branch `feature/assistant-panel`)

**Why.** The owner wants to ask an AI for help from the web UI while working
by hand, and it must not be tied to one provider.

**Design.** `assistants.toml` (next to where rhythmock runs; gitignored;
`assistants.example.toml` is committed) lists agent programs by name and
command line, with `{prompt}` where the request goes. The Assistant tab
starts the chosen command with the request and context (design, selection,
MCP URL), shows its output live, can stop it. The program edits through the
MCP tools like any agent (undoable, attributed to "agent"). The command comes
only from the file; the request is one argument, no shell. The web server
refuses requests whose Host / Origin is not this page (other websites could
otherwise drive it from the owner's browser). Deliberate parity exception:
the MCP side gets no "start an assistant" tool (not a design operation).

**Plan** (tick when committed):

1. [ ] `assistants.py` (config, prompt, runs: start / output / stop) and the
       Host/Origin check for the web server; tests.
2. [ ] Assistant tab; endpoints; browser test with a stand-in assistant.
3. [ ] Docs (README, rhythmock/README, OWNER_GUIDE, example file, HANDOFF
       v0.15.0); full test run; PR, merge.

**If you pick this up half-way:** `git log` shows which steps are
committed; run `git status` and `pixi run test` first.

## Log

(newest first)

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
