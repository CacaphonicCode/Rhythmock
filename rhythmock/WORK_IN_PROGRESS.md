# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-21): token counts and verbose (reasoning) logs for every agent run

**Why.** The owner wants to compare agents: how many tokens each run used
(whole designs and partial tasks alike, i.e. per `agent prompt`) in the
summary and result files, and a verbose log per run with the agent's
reasoning, step by step between its actions (like Claude Code shows it). For
every AI program, not only Claude Code, wherever the program reports it.

**Plan** (each step is its own commit):

1. [x] `agentlog.py`: an `output` format per assistants.toml entry
   (claude-stream-json, codex-json, gemini-stream-json, opencode-json,
   json-lines for any other JSON stream, text); turns each output line into
   events (thinking, text, tool call, tool result, result) and a readable
   rendering; token totals normalized (input incl. cache, cache read/write,
   output, reasoning, cost when reported) with the program's raw numbers kept.
   Tests with hand-written lines of each format.
2. [ ] Runner and `agent prompt`: readable lines in report.txt and the web UI's
   Assistant tab; `verbose-log.txt` / `verbose-log.jsonl` per run; tokens in
   summary.txt/.json and report.txt/.json; raw output kept. The example
   assistants.toml (and the owner's copy, which is identical) get the JSON
   flags and `output`. Test with the stand-in agent; one real Claude run.
3. [ ] Docs, v0.22.0.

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
