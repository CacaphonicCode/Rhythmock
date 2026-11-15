# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. Finished work
moves to `HANDOFF.md` (state) and the git history (what and why).

Order of reading for a newcomer: `RESTART_GUIDE.md`, `HANDOFF.md`, this file.

## Current goal (started 2026-11-15): first runs of a real AI agent against the MCP server

**Why.** Everything so far was tested with scripted clients. No language-model
agent has used the tools, so the tool descriptions, error messages and
`docs/AGENT_GUIDE.md` are untuned. The owner wants to know that the
**software works** when an agent drives it. This is not a test of the models:
when an agent stumbles, the question is always "what in our tool output or
documentation misled it, or what is broken?", and the fix goes into virtmock.

**Constraints from the owner.**
* Use standard models for the test agents (Sonnet, Haiku or Opus, effort at most "high"), not the top-tier model.
* Keep token spend low: small tasks first, a cap on tool calls per run, stop when enough has been learned.
* Document goals here before starting and in commits after finishing.

**Plan.**
1. [x] Command-line bridge to a running server: `virtmock call <tool> '<json args>' --url ...` and
       `virtmock tools --url ...` (an MCP client over HTTP). Needed because a sub-agent in this
       sandbox cannot attach an MCP server natively; it also is a useful scripting tool. Test it.
2. [x] Run 1: task `t1_connect_two_cells`, server started with `--no-auto --freeze-constraints`,
       agent = Sonnet, medium effort, at most about 60 tool calls, told to use only the bridge.
3. [x] Read its report and `activity.jsonl`; list every point where the software misled it or failed;
       fix those (tool docs, error texts, AGENT_GUIDE, bugs); add tests where a bug was found.
4. [ ] Run 2: task `t5_freeform_inverter` (full custom), same conditions; same analysis and fixes.
5. [ ] Optional, only if cheap and useful: re-run task 1 with Haiku to see whether the fixes help a weaker model.
6. [ ] Record the outcome (scores, calls, what was changed) in `HANDOFF.md`, update docs, commit, send the zip.

**How to reproduce a run by hand.**

    virtmock --workspace /tmp/agent_ws task setup t1_connect_two_cells
    virtmock-mcp --workspace /tmp/agent_ws --no-auto --freeze-constraints --transport streamable-http --port 8765 &
    virtmock tools --url http://127.0.0.1:8765/mcp
    virtmock call design_status '{"design": "t1_connect_two_cells"}' --url http://127.0.0.1:8765/mcp
    virtmock --workspace /tmp/agent_ws score t1_connect_two_cells

## Run 1 result and the fix list it produced (step 3, done)

Run 1 (Sonnet, medium effort, task 1, tools only): **done=true** with 11 logged tool calls in about
one minute. Verified independently with `virtmock score`. So the basic loop works for an agent.
The agent's complaints, and what is being changed for each (tick when committed):

* [x] F1 A missing argument gives raw pydantic text ("design Field required ... errors.pydantic.dev") and is
      not written to the activity log, so `score` under-counts errors. Unknown argument names are silently
      ignored. -> server checks names itself before the SDK does: clear message with the call signature, logged.
* [x] F2 Tool answers are pretty-printed with one number per line (pdk_rules = 24 kB, cut off in the agent's
      view). -> server returns compact JSON text (short lists/objects on one line); `pdk_rules` returns only
      id/value/parameters unless `detail=true`, and the long "semantics" text only with `detail=true`.
* [x] F3 `pdk_via_defs` lists 14 unplaceable vias first, usable ones 1000 lines later. -> usable first,
      unplaceable ones as a list of names with one reason.
* [x] F4 A standard via's default metal pad can be narrower than the layer's minWidth (FreePDK45 M2_M1: 0.065
      vs 0.07), which is faithful to the kit but nothing said so; DRC then showed 14 slivers. -> via defs and
      the result of adding a via report the pad sizes and a hint when a pad is below minWidth.
* [x] F5 DRC counts one defect twice (tech-file rule + rule deck) without saying so. -> `n_by_source` and a note.
* [x] F6 Pin shapes: `bbox` of an L-shaped pin looks like a solid rectangle. -> add `rects` (the polygon cut
      into rectangles) for non-rectangular pin shapes.
* [x] F7 Nothing says which layer a label goes on or that every tool takes `design`. -> server usage notes
      and the `layout_add_shapes` description.
* [x] F8 (bridge only) `virtmock tools` listed names without parameters. -> show the signature.

## Run 2 (step 4, in progress)

Task `t5_freeform_inverter` (draw NMOS + PMOS from polygons, transistor-level LVS), Sonnet, medium effort,
cap of about 80 calls, workspace `/tmp/agent_ws5`, agent directory `/home/claude/agent_run/t5`.
Reference solution for comparison: `tests/test_tasks.py`. Small fix made while preparing it:
`design_status` now has an `lvs` entry ("nothing to compare yet: the layout is empty") instead of no entry.
Findings will be listed here as G1, G2, ... before they are fixed.

## Log

(newest first; one line per step with the commit that contains it)

* 2026-11-15: step 3 done: F1-F8 fixed and pinned by `tests/test_agent_feedback.py` and
  `tests/test_client_http.py` (84 tests pass). Next: step 4 (run 2, full-custom inverter).
* 2026-11-15: step 2 done (run 1, see the section above). Fix list F1-F8 written; starting on it.
* 2026-11-15: step 1 done. `src/virtmock/client.py` (`virtmock tools`, `virtmock call`), `tests/test_client_http.py`.
  Two faults in the software surfaced while trying the bridge by hand, both fixed in the same commit:
  (a) with mcp 2.x the server ignored `--host/--port` and listened on port 8000;
  (b) a misspelt design name was answered with an empty layout ("DRC clean") instead of an error
      (`Session.lay(design, create=False)` now raises "unknown design").
  Next: step 2 (run 1).
* 2026-11-15: goal written down; nothing started.
