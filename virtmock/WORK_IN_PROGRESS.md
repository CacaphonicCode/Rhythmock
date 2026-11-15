# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. Finished work
moves to `HANDOFF.md` (state) and the git history (what and why).

Order of reading for a newcomer: `RESTART_GUIDE.md`, `HANDOFF.md`, this file.

## Status: nothing is half-finished (2026-11-15, v0.7.0 + documentation)

All goals recorded below are complete and committed. **What to do next is in `docs/BACKLOG.md`.**
Pick an item, write its goal and plan at the top of this file, commit that, then start. The rules
for working on this project are in `../FOR_FUTURE_MODELS.md` (restart kit's top folder).

## Finished goal (2026-11-15): documentation for the owner and for the models that follow

**Why.** The owner said plainly that they do not understand most of what has been asked of them or
reported to them, and that the models continuing this work will be less capable. They asked for
(1) an exhaustive list of every file they might have to fetch by hand from the Cadence machine if the
collection script fails, with extension, purpose and how to find it, and (2) instructions for future
models on developing and supervising the project. No code changes are planned.

**Plan** (documents live in the restart kit's top folder, where the real kit may be named; tick when committed):

1. [x] `FILES_TO_COLLECT.md`: every file or fact to obtain by hand, in plain language, with commands.
2. [x] `OWNER_GUIDE.md`: what the project is, a glossary of the terms used, what each open item means
       and what to do, how to start a new model on the project.
3. [x] `FOR_FUTURE_MODELS.md`: rules, reading order, session checklists, how to supervise, known ways to
       go wrong. `CLAUDE.md` / `AGENTS.md` (both levels) point to it.
4. [x] Remove statements in `START_HERE.md` that are no longer true; list the new documents there.
5. [x] Zip (`make_zip.sh`), verify from a clean extract, send.

## Finished goal (2026-11-15, v0.7.0): make every remaining task finishable by a less capable model

**Why.** The owner asked that all remaining tasks be brought to a state from which a weaker model
(they named Opus 5.5) can finish them. Most of what is left cannot be completed in the development
sandbox (it needs the owner's real kit, Virtuoso, Calibre, Windows, or many agent tokens). So the job is:
do the parts that need design judgement **now**, as tested tools, and leave only steps that are
"run this command, read this report, apply the fix it names".

**What "finishable" means here.** Each remaining task has an entry in `docs/BACKLOG.md` with: the
state today, the exact steps, the files to touch, a test that says when it is done, and the known traps.
Where a task needs judgement (how to compare against Calibre, how to tell what a kit is missing), a
command does the judging and prints the next action.

**Plan** (tick when committed; each step is its own commit):

1. [x] `docs/BACKLOG.md`: one list of everything that is left, replacing the outdated
       "Things worth doing next" in `HANDOFF.md` (several of its entries are already done).
2. [x] `virtmock doctor`: checks a kit (`pdk.toml`) and prints what is missing or unsupported and
       what to do about each point. Makes bringing up the real kit a checklist.
3. [x] `virtmock via-cells`: lists the custom vias that have no geometry and writes the SKILL script
       and the instructions to export them from Virtuoso (the owner's open item 4).
4. [x] `virtmock compare` (planned as compare-drc; it does LVS verdicts too): reads a Calibre ASCII DRC results file and compares it with virtmock's
       DRC of the same GDS, by location (the owner's open item 3: proof against the real tools).
5. [x] `virtmock task prepare-run`: sets up directory, wrapper and prompt for an agent run the way the
       three runs of 2026-11-15 were done, so the larger tasks can be run without re-inventing it.
6. [x] `bulk = "extract"` (well taps in transistor LVS) has never been exercised: test it on the
       full-custom inverter with taps, fix what breaks, or write down exactly what is missing.
7. [x] Update HANDOFF/RESTART_GUIDE/README, the wrapper kit's documents and REMINDERS; version 0.7.0;
       zip; verify from a clean extract; send.

Not planned as code now, only as specifications in the backlog: transistor generator (`add_mos`),
DEF import/export, router improvements, further rule kinds, the `--nda-ok` deck fix in
`kit_summary.py` (waits for the deck path and NDA clearance; the owner said not to touch that script
before then).

**If you pick this up half-way:** `git log` shows which steps are committed. A step that is not
ticked here and has no commit has not been started, whatever files you find; run `git status` and
`python -m pytest -q` first. Do not commit after a piped test command (`pytest | tail && git commit`
hides a failure).

## Finished goal (2026-11-15): first runs of a real AI agent against the MCP server

**Why.** Everything so far was tested with scripted clients. No language-model
agent had used the tools, so the tool descriptions, error messages and
`docs/AGENT_GUIDE.md` were untuned. The owner wants to know that the
**software works** when an agent drives it. This is not a test of the models:
when an agent stumbles, the question is always "what in our tool output or
documentation misled it, or what is broken?", and the fix goes into virtmock.

**Constraints from the owner.**
* Use standard models for the test agents (Sonnet, Haiku or Opus, effort at most "high"), not the top-tier model.
* Keep token spend low: small tasks first, a cap on tool calls per run, stop when enough has been learned.
* Document goals here before starting and in commits after finishing.

**Plan.**
1. [x] Command-line bridge to a running server: `virtmock call <tool> '<json args>' --url ...` and
       `virtmock tools --url ...` (an MCP client over HTTP). Needed because a sub-agent in the development
       sandbox cannot attach an MCP server natively; it also is a useful scripting tool.
2. [x] Run 1: task `t1_connect_two_cells`, server with `--no-auto --freeze-constraints`, Sonnet, medium effort.
3. [x] Read its report and `activity.jsonl`; fix what misled it (F1-F8 below); tests.
4. [x] Run 2: task `t5_freeform_inverter` (full custom), same conditions; fixes G0-G8 below.
5. [x] Run 3: Haiku on a new small obstacle task (t1b); fixes H1-H7 below.
6. [x] Outcome recorded in `HANDOFF.md`, docs updated, version 0.6.0, committed, zip sent.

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

## Run 2 result and its fix list (step 4; done)

Task `t5_freeform_inverter` (draw NMOS + PMOS from polygons, transistor-level LVS), Sonnet, medium effort,
workspace `/tmp/agent_ws5`. The agent reported **done=true after 9 logged calls**; LVS matches and the
extracted layout simulates as an inverter. Its layout and call log are kept in `examples/agent_runs/`.

**But looking at the picture showed that the pass was partly false:** two contacts are only partly covered
by metal1 (one on the PMOS source, one on the gate pad). Neither the tech-file check nor the open rule deck
reported it. That is a hole in the checker, not a mistake to blame on the agent. Fix list:

* [x] G0 DRC hole: `minEnclosure(metal1 contact) 0.0` was treated as "no check" and the open deck has no
      "contact inside metal1" rule. -> value 0 means "must be inside": shapes that straddle the outer edge are
      violations; and every cut must be covered by the conductors above and below it that the tech file gives
      enclosure rules for (new marker `cutNotCovered(...)`). Re-check the agent's layout: it must now fail.
* [x] G1 `pdk_rules` did not list the rule-deck rules, so the agent met METAL1.3 only as a violation.
      -> `deck_rules` (id and text) in `pdk_rules`, filtered by layer too.
* [x] G3 `pdk_via_defs` is long for a transistor task. -> optional `layer` filter. Rules that are shadowed by
      group precedence are marked in `pdk_rules`.
* [x] G4 Nothing said how a transistor is recognised (layers, W/L, bulk). -> `pdk_info` gets `devices`.
* [x] G5 Not stated that a via is only rectangles and that drawing them by hand is equivalent. -> usage notes.
* [x] G6 Deck violations had no layers / measured value / edges. -> give the edge pair and its distance.
* [x] G7 `layout_add_shapes` answer lists ids without saying what they are. -> echo type and layer.
* [x] G8 `nets_ok: null` in transistor-level status; `virtmock lvs` (CLI) used cell level for a
      transistor schematic. -> drop the null keys; CLI picks the level like `design_status`.

## Run 3 result and its fix list (step 5)

Task `t1b_connect_two_cells_obstacle`, Haiku, medium effort: **done=true after 14 logged calls**, verified
with `virtmock score`; the route goes over the keep-out on metal3. Records in `examples/agent_runs/`.
No fault in a check this time; what the agent could not tell from the answers:

* [x] H1 `design_status` gave LVS counts only ("open": 1) without saying which net. -> first few errors
      with net names in the status; schematic summary says that `n_nets` excludes the supply nets.
* [x] H2 `constraint_list`: "mode": "notify" is not explained. -> a `modes` legend in the answer.
* [x] H3 via pad hint did not say that a path's end must reach over the whole pad. -> reworded.
* [x] H5 tech file says enclosure 0, deck says 35 nm: which one counts? -> note: both are checked, design
      to the stricter one.
* [x] H7 `layout_modify` description only showed bbox/x/y. -> lists the fields per object type.
Not changed: absolute kit paths in `pdk_info` (useful to people, harmless).

## Log

(newest first; one line per step with the commit that contains it)

* 2026-11-15: documentation steps 1-4 done (session continued by Opus 5.5 after the model switch):
  outer folder FILES_TO_COLLECT.md, OWNER_GUIDE.md, FOR_FUTURE_MODELS.md, make_zip.sh (refuses
  uncommitted state, excludes pdks/private/, kit_export/, kit_manual/, via_export/ and checks the zip;
  tested with decoy private files); CLAUDE.md/AGENTS.md at both levels point to FOR_FUTURE_MODELS.md;
  START_HERE/REMINDERS stale statements fixed; RESTART_GUIDE start prompt; BACKLOG A3 cross-reference
  and the library-cell observation.
* 2026-11-15: step 5 done: zip built with make_zip.sh, verified from a clean extract, sent.
* 2026-11-15: documentation goal written down (see top). Nothing of it started.
* 2026-11-15: steps 1, 5, 6 done: `docs/BACKLOG.md` (replaces the old lists in HANDOFF and RESTART_GUIDE),
  `task prepare-run`, bulk = "extract" tested (works; placer does not insert tap cells: BACKLOG A6).
  Step 7 done: v0.7.0, wrapper documents (REMINDERS has the export script's deck fix written out), zip sent.
* 2026-11-15: steps 2-4 done: `doctor.py` (doctor, via-cells), `compare.py`, `tests/test_doctor_compare.py`.
  The Calibre results parser and the SKILL script are untested against the real tools (said so in the files).
* 2026-11-15: new goal written down (see top). Nothing of it started.
* 2026-11-15: step 6 done: HANDOFF.md ("Agent runs"), README, AGENT_GUIDE, RESTART_GUIDE updated, v0.6.0.
* 2026-11-15: run 3 (Haiku, obstacle task t1b) done=true; H1-H7 fixed; 89 tests pass. Next: step 6
  (HANDOFF/README/AGENT_GUIDE, version 0.6.0, zip).
* 2026-11-15: G0-G8 fixed, 88 tests pass. G6 only partly: deck violations now name their layers, but the
  open deck's markers carry no measured value, so `measured` stays empty for them.
  Next: step 5 (one cheap run with an obstacle, Haiku), then step 6 (docs, zip).
* 2026-11-15: run 2 done, fix list G0-G8 written (G0 is a real DRC hole). Fixing now.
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
