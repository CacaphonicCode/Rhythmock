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
2. [ ] Run 1: task `t1_connect_two_cells`, server started with `--no-auto --freeze-constraints`,
       agent = Sonnet, medium effort, at most about 60 tool calls, told to use only the bridge.
3. [ ] Read its report and `activity.jsonl`; list every point where the software misled it or failed;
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

## Log

(newest first; one line per step with the commit that contains it)

* 2026-11-15: step 1 done. `src/virtmock/client.py` (`virtmock tools`, `virtmock call`), `tests/test_client_http.py`.
  Two faults in the software surfaced while trying the bridge by hand, both fixed in the same commit:
  (a) with mcp 2.x the server ignored `--host/--port` and listened on port 8000;
  (b) a misspelt design name was answered with an empty layout ("DRC clean") instead of an error
      (`Session.lay(design, create=False)` now raises "unknown design").
  Next: step 2 (run 1).
* 2026-11-15: goal written down; nothing started.
