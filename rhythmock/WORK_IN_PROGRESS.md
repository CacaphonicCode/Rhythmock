# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-12-02): read Antigravity CLI's output, and an entry for it

**Why.** Another user ran Antigravity 1.5.20 (Gemini CLI's replacement) with
their own entry, output "json-lines": the design run succeeded, but `agent
verify` failed ("0 of 19 rhythmock calls seen in its output") because the
generic reader does not understand Antigravity's stream (`step_update` events
with `text_delta` and `tool_info`). The owner: "just fix it however you have
to".

**Plan** (tick when committed; each step is its own commit):

1. [ ] `antigravity-stream-json` reader in agentlog.py (init, step_update:
   agent_response text pieces, tool steps with tool_info, result with usage),
   from its headless documentation and the lines in the error report; MCP tool
   names in the usual forms. Model lists that print a name and a description
   per line are read too (`agy models`). Tests.
2. [ ] Antigravity entry (example and the owner's assistants.toml), docs
   (TESTING_AGENTS), version 0.41.0, full tests, PR.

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
