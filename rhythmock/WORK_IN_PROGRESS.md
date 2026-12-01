# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-30): models and effort levels for the other agent programs, from their documentation

**Why.** The owner asked for a solution for other AI providers, found in
their documentation: model menus and effort levels beyond Claude Code.

**What their documentation says** (read 2026-11-30; sources in
`docs/TESTING_AGENTS.md`): Codex: `-m`, `codex debug models`, effort by
`-c model_reasoning_effort="..."`. Gemini CLI: `-m` with auto, pro, flash,
flash-lite; no effort per run. Copilot CLI: `--model` (auto accepted),
`--effort` low..max, no list command. OpenCode: `-m provider/model#variant`
(effort is a suffix of the model), `opencode models` (checked here).

**Plan** (tick when committed; each step is its own commit):

1. [ ] Entries may give `efforts` (the menu's levels) and `effort_in_model`
   (OpenCode: "#{effort}" appended to the model); one function applies model
   and effort for the page, `agent prompt` and the battery. A program's model
   list may be JSON (Codex's catalog). The page gets an effort menu beside the
   model menu. The example and the owner's assistants.toml get the lines.
2. [ ] Docs (TESTING_AGENTS: a table per program with sources; BATTERY;
   OWNER_GUIDE; HANDOFF), version 0.40.0, full tests, PR.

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
