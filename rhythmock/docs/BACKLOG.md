# Backlog: everything that is left, and how to finish each item

Written 2026-11-15 (v0.7.0) so that someone who did not build rhythmock, a
person or a less capable model, can finish what remains. It replaces the old
"Things worth doing next" list and the work plan that used to be in
`RESTART_GUIDE.md`.

Each item says: **state** (what exists today), **steps**, **done when** (a
check you can run), and **traps**. Where an item needs judgement, a command
does the judging: `rhythmock doctor`, `rhythmock via-cells`, `rhythmock compare`,
`rhythmock task prepare-run`. Read their output before reading code.

Who can do an item:

| mark | meaning |
|---|---|
| ANY | any machine with this repository (the development sandbox included) |
| KIT | a machine where a licensed (commercial) kit is allowed to be |
| EDA | needs Virtuoso / Calibre: the owner does a step and brings files back |
| OS | needs native Windows or macOS |

## FIRST, before anything else: B18

### B18. The same data for every agent program and model, and no unknown model ever — ANY (the owner, 2026-12-14: top priority)

The owner (2026-12-14): every program and model must be measured and reported alike, and
a run whose model is unknown must not be possible. This has gone wrong repeatedly and costs
the owner time: prices existed only for Claude's models, so other users' Codex and
Antigravity runs had none (fixed in v0.59.1); Antigravity counted its tokens without its
cache reads and thinking, so its figures looked ten times smaller (fixed in v0.59.1,
`agentlog.same_basis`); "Gemini" was marked tested when only Google's Gemini models through
Antigravity had been (undone 2026-12-12); and every Antigravity run so far records its
model as unknown (`model` "default", `model_reported` null), because Antigravity names its
model only when one is set with `--model`, and rhythmock started those runs anyway and
said nothing. So the price of 44 runs is a guess.
**Steps, in this order.**
1. **No run without a known model.** For a program whose output does not name the model
   it used (Antigravity with no `--model`), the test battery and `agent prompt` never
   start a run on the program's default: they take the model from `--models`, or ask,
   offering the program's own list (`models_command`, e.g. `agy models`), and refuse in a
   non-interactive run. Mark such programs in `assistants.default.toml` (e.g.
   `reports_model = false`).
2. **An unknown model is shown as an error,** not a value: "model unknown" in the results
   table, `RESULTS.md` and the page, in the row itself, for old runs too.
3. **A test over every output reader in `agentlog.FORMATS`** on a recorded sample: the same
   fields come out on the same basis (model, input with cache reads, output with thinking,
   total = input + output, tool calls), and none of them is silently None where the program
   gives it.
4. **A test that every verified program's models have a price,** so a program cannot be
   marked tested without one.
5. **A price that is an estimate or missing says so in the table itself,** not only on the
   run's page.
**Done when** adding a program means adding its sample, its prices and how its model is
known, and the tests fail until all three are there; and no result anywhere has an unknown
model without saying so.

## How to work (applies to every item)

1. Before starting, write the goal and plan into `WORK_IN_PROGRESS.md` (top of
   the file) and commit that. After finishing, tick it there, describe what and
   why in the commit message, and update `HANDOFF.md`.
2. `pixi run pytest -q` must pass before every commit (under a minute; pixi
   installs ngspice and the test browser, and the rule-deck tests replay
   recorded verdicts, so nothing is skipped). Never write
   `pytest | tail && git commit`: the pipe hides a failure.
3. Commit with the identity already in the repository's git config, then
   push to GitHub (`../FOR_FUTURE_MODELS.md`, section 6).
4. Every tool an agent can call is defined once in `src/rhythmock/tools.py`; the
   MCP server and the web UI both take their tools from there. A new capability
   goes there, or the owner's rule "whatever MCP can do, the GUI can do" breaks.
5. A rule is either checked or listed under `unsupported_rules`. Never ignore
   one silently.
6. **Licensed kit:** it lives in its own folder in `USER-DATA/ProcessDesignKit/`
   (git ignores every folder there but the open-source kits). Nothing from it
   goes into git, tests, documents, commit messages or off the machine: no
   file, no value, no layer or cell name. Tests use `tests/data/minipdk`
   (invented numbers) and FreePDK45. Rule decks in Calibre/PVS/Assura
   languages are not parsed. Files of the open kits stay unmodified.

---

## Part A: bringing up a commercial kit (in this order)

No commercial kit has been loaded yet. These are the steps for whoever has one on a
machine where it is allowed to be.

### A1. Bring the kit up — KIT

**State.** Never done; no private file has been seen by the developers. The
loader handles the constructs of FreePDK45 and those described in Cadence's
tech file documentation. `rhythmock doctor` checks a kit and
names the fix for each problem.

**Steps.**
1. `rhythmock pdk new <kit>` (makes `USER-DATA/ProcessDesignKit/<kit>/`, which
   git ignores, with labeled folders for the kit's files); put each file in
   its folder (rhythmock reads them from there); fill in the kit's `pdk.toml`
   (only the settings that cannot be found by looking). `docs/PDK_GUIDE.md` explains each key,
   `docs/FILES_NEEDED.md` says which files are needed and where they usually are.
2. `rhythmock --pdk <kit> doctor`. Fix every `FAIL` it prints,
   re-run, repeat. Then read the `WARN` lines and decide for each (A2, A4, A5,
   A6, A7 cover them).
3. `rhythmock --pdk <kit> --workspace ws flow examples/mux2.v --top mux2`,
   then the same with `examples/counter4.v --top counter4`.

**Done when** doctor prints `0 FAIL` and both flows print `DRC : clean` and
`LVS : match`.

**Traps.**

| symptom | likely cause | where to look |
|---|---|---|
| "the kit does not load", parse error with a line number | a tech-file token or section the parser does not know | `techfile.parse_sexpr`, `load_techfile`; add the failing lines (numbers changed) to `tests/test_techfile.py` first |
| doctor: `drc_groups names groups the tech file does not have` | the foundry group has another name | doctor prints the names; set `[tech] drc_groups` |
| few rules, file mentions `refTechLibs` | the kit is split over several technology libraries | **not implemented**: let `[files] techfile` be a list, load each with `load_techfile` and merge (`layers`, `functions`, `rules`, `via_defs`, `custom_via_defs`; a later file overrides). Test by splitting `tests/data/minipdk/mini.tf` in two |
| smoke test: one cell alone has many violations of one rule | shapes on non-mask purposes are counted as geometry, or a rule needs a parameter rhythmock ignores | `[tech] geometry_purposes` (list only the purposes that are mask data); compare that rule with `docs/LIMITATIONS.md` |
| `macros have no GDS cell` | GDS cell names differ from LEF macro names | usually a different GDS file; a name map does not exist in `pdk.py` (add `[files] gds_cell_map` if really needed) |
| transistor LVS finds no devices or the wrong models | layer roles or model names | `[lvs.devices]`; doctor lists the MOS models the cell netlists use |
| the flow leaves nets open | router limits (B5), or pins on a layer other than `[routing] pin_layer` | try `--utilization 0.4`; check `pin_layer` |

### A2. Custom vias — EDA, then KIT

**State.** Works end to end with a GDS of the via cells
(`tests/test_doctor_compare.py`). The SKILL script that prepares the export
has not been run in Virtuoso.

**Steps.** `rhythmock --pdk <kit> via-cells --out via_export/` and
follow the `README_via_cells.md` it writes (in Virtuoso: run the SKILL script or
place the vias by hand, Stream Out, bring the GDS back; then add it to
`[files] gds`).

**Done when** `rhythmock --pdk ... via-cells` prints an empty
`without_geometry` list and doctor has no `vias` warning.

**Traps.** The GDS cell is matched by the via's **cell** name, not its via
name; if Stream Out renamed cells use `[custom_vias.<via>] cell = "..."`. If
`via_cells.il` fails in Virtuoso, the README has the manual way; fix the
script from the error message and keep it in sync with `doctor._SKILL`.

### A3. Prove agreement with Calibre — EDA, then KIT

**State.** `rhythmock compare` exists and is tested with results files that the
tests write in Calibre's ASCII format. It has **never read a real Calibre
file**. Against an independent *open* deck for FreePDK45, rhythmock agrees
(`docs/LIMITATIONS.md`, `tests/test_crosscheck_deck.py`).

**What to make in Virtuoso.** Three small layouts are enough:
an inverter and a NAND that pass sign-off, and one layout with deliberate
errors: a wire below minimum width, two wires too close, a via with too little
metal around it, a contact partly outside its metal, a shape off the
manufacturing grid, a notch, and a too-small metal island. For each layout:
1. Stream Out to GDS.
2. Run Calibre DRC with the results database in **ASCII** format (Calibre
   Interactive: Outputs > DRC Results Database > Format: ASCII; in a runset:
   `DRC RESULTS DATABASE "name.drc.results" ASCII`). Keep top-cell coordinates
   (do not use `DRC CELL NAME ... CELL SPACE`).
3. Export the netlist (CDL) and run Calibre LVS; keep the LVS report file.

**Steps.**

    rhythmock --pdk <kit> --workspace ws compare --gds ref1.gds --calibre ref1.drc.results \
             --netlist ref1.cdl --lvs-report ref1.lvs.report --out ref1_compare.md

Read `ref1_compare.md`. It has three tables and tells you what each means:
"Matched" gives the rule mapping; "Calibre only" is what rhythmock misses;
"rhythmock only" is a false alarm or a rule the deck does not have. For every
row in the last two decide and act:
* the tech file has a constraint for it and rhythmock reads it wrongly: fix
  `drc._check_rule`, add a synthetic test (A4 describes how);
* it is one of `rhythmock_unsupported_rules`: implement that kind (A4);
* the rule exists only in the sign-off deck: write it down in a notes file
  **inside `USER-DATA/ProcessDesignKit/<kit>/`** (rule names are kit data), and consider a
  KLayout deck rule for it (`[[drc.decks]]`, `docs/PDK_GUIDE.md`);
* same defect, counted or placed differently: raise `--tolerance`, note it.

**Done when** all three reports say `DRC: AGREE` and `LVS ... AGREE`, or every
remaining row has a written reason in the private notes file. Then record in
`HANDOFF.md`, using rule *kinds* only (never names or values), what agreed.

**Traps.** If the file does not parse, the error names the line: fix
`compare.parse_calibre_results` and add those lines, with names and numbers
replaced, to `tests/test_doctor_compare.py`. Markers larger than a quarter of
the layout (density, latch-up) are listed separately, not matched by place.
Violations inside untouched library cells count on both sides; if Calibre
finds the cells clean but rhythmock does not, a rule is misread (see A1 traps).
Expect this when a library cell is used as a reference layout: on the open
kit, `compare` on the library's own NAND2_X1 with an empty (clean) results
file reports 16 rhythmock-only markers (`minSpacing(poly,contact)`,
`minEnclosure(nimplant|pimplant,contact)`), all inside the cell. The open
deck does not flag them either, so for the open kit they are a difference of
rule interpretation that nobody has resolved; on a commercial kit, rows like
these are the first thing to explain (tried 2026-11-15; LVS agreed).

### A4. Rule kinds that are not checked — ANY (which kinds: KIT)

**State.** Checked kinds: the table in `docs/LIMITATIONS.md` (`drc.SUPPORTED`).
Which kinds a given kit uses that are not covered is what doctor prints for
it. `viaSpacing` with `numCuts`, `minStubInfluenceSpacing` and two-layer
`minSameNetSpacing` are implemented from the Cadence description only, with
synthetic tests (no open deck uses them): A3 is their first real check.
Doctor prints the kinds that are not checked for a kit.

**Steps for one kind** (the pattern is the same every time):
1. Look up its meaning in Cadence's "Virtuoso Technology Data Constraints
   Reference" (the owner has it with the Cadence documentation).
2. See how the parser stored the entry: `techfile._parse_rule_entry` puts
   `'key value` parameters into `Rule.params` and tables into `Rule.value`.
3. Add a branch to `drc._check_rule` (it returns a list of markers, or `None`
   for "unsupported"), the name to `drc.SUPPORTED`, its parameters to
   `drc._KNOWN`. Geometry comes from `klayout.db.Region`: `width_check`,
   `space_check`, `separation_check`, `enclosing_check`, `overlap_check`,
   `sized`, `&`, `-`, `interacting`, `not_inside`.
4. Add the kind to `tests/data/minipdk/mini.tf` with invented numbers, and a
   passing and a failing case to `tests/test_drc.py` (copy a neighbouring test).
5. Add a row to `docs/LIMITATIONS.md` and one sentence to the module text at
   the top of `drc.py` (agents see it through `pdk_rules(detail=true)`).

Kinds a commercial file is likely to bring, in one line each:
`minNumCut` (wide metal needs at least N cuts in a via), `minEndOfLineSpacing`
(larger spacing in front of a narrow wire end), `minStep` (no short edges in a
staircase outline), `minViaSpacing`/`minCutSpacing` variants (cut-to-cut
spacing, sometimes only for adjacent cuts), `maxLength`/`minLength`,
`minEdgeLength`, `viaStackingLimits`, spacing tables with other index pairs.

**Done when** doctor prints no "NOT checked" line for the kit, or each
remaining kind has a row in `docs/LIMITATIONS.md` saying why it is left out.

### A5. Diodes, resistors, capacitors in the kit's cells — KIT

**State.** Transistor LVS extracts and compares R, D and C when
`[[lvs.devices.resistor|diode|capacitor]]` describes them
(`lvs_devices.py`; examples in `tests/test_device_lvs.py`: the antenna diode of
the open library and a poly resistor). The capacitor path has no test. Doctor
warns when the cell netlists contain such elements and the config has no entry.

**Steps.** For each kind doctor lists, add a table as in
`tests/test_device_lvs.py` (look for `[[lvs.devices.diode]]`); the layer
expressions use `&`, `|`, ` - `, `~` (touching), `!~`.
**Done when** `rhythmock --pdk ... lvs <design>` on a design using such a cell
matches and `schematic_elements_not_compared` is empty.

### A6. Well taps (`bulk = "extract"`) — ANY for the code, KIT to confirm

**State.** Extraction of taps works and is tested on a hand-drawn inverter
(`tests/test_device_lvs.py::test_bulk_extract_needs_well_taps`); a missing tap
gives a `bulk_not_tied` error that says which tap to draw. **Missing:** the
automatic placer does not insert tap cells, so a standard-cell design fails
transistor LVS under `bulk = "extract"`. The open library has no tap cells,
which is why it uses `assume_supply`; commercial libraries usually have them.

**Steps.**
1. `pdk.toml`: new keys `[stdcell] tap_cell = "<cell>"` and
   `tap_distance = <microns>` (maximum distance between taps in a row).
2. `place.py::auto_place`: after the cells of a row are placed and before the
   fillers are added, insert a tap cell at the row start and then whenever
   `tap_distance` has passed (snap to the site grid, shift the following
   cells). Name the instances `TAP_<row>_<n>`.
3. Cell-level LVS already treats cells without signal pins as physical-only
   (`lvs.py`, `physical_only`); check that tap cells land there.
4. Test: no open tap cell exists, so build one for the test: a small GDS+LEF
   cell in `tests/data/` made of the two tap structures from
   `test_bulk_extract_needs_well_taps`, added to a copy of the FreePDK45 config
   in a temporary directory (the test in `tests/test_doctor_compare.py` that
   writes a via GDS shows how to create a cell with `klayout.db`).
**Done when** `mux2` placed and routed with that kit copy matches at
transistor level with `bulk = "extract"`, and on a kit with tap cells the flows of A1
match at transistor level.

### A7. Simulation with the kit's models — KIT

**State.** `[spice]` in `pdk.toml` takes `models` (files that are included) or
`model_libs` (`[file, section]` pairs) and `compat = "hs"` for HSPICE-style
model files; tested with the open models (FreePDK45, GF180MCU). A licensed
kit's model files stay on the machine where that kit is allowed to be.
**Steps.** Fill `[spice]`; `rhythmock --pdk ... --workspace ws sim mux2 --source both`.
**Done when** schematic and extracted layout give the same logic table. If
ngspice rejects the model files, try `compat = "hs"`, then read ngspice's
message: unsupported model levels cannot be fixed here; say so to the owner.

---

## Part B: without a commercial kit

### B1. Agent runs on the larger tasks — ANY (costs agent tokens)

**State.** Three runs done on small tasks (`HANDOFF.md`, "Agent runs"); `t2`,
`t3` (route 16 cells, with obstacles) and `t4` (place and route) are untried.
**Steps.** `rhythmock --workspace ws task prepare-run t2_route_counter --dir run_t2 --calls 200`
and follow `run_t2/RUN.md`. The owner's instructions: standard models, moderate
effort, test the software and not the model, keep the cost down. So do `t2`
first and only go on if it teaches something.
**Done when** the run is in the table in `HANDOFF.md`, every point where the
software misled the agent is fixed with a test in `tests/test_agent_feedback.py`,
and you have looked at the picture of any layout reported "done".
**Traps.** An agent's "done" is only as good as the checks (run 2 passed with
contacts half outside their metal). Expect the larger tasks to need tools the
small ones did not, for example routing many nets by hand; if agents drown in
calls, that is an argument for B3/B5 or a `layout_route_net` helper, not for a
bigger budget.

### B2. A run through a native MCP client — ANY

**State.** All runs used the command-line bridge. The server itself is tested
with the official Python client (stdio and HTTP, SDK 1.30 and 2.3).
**Steps.** Attach the server to an agent that supports MCP (README, "MCP
server"), give it `TASK.md` of `t1_connect_two_cells`.
**Done when** it reaches `done: true` and the activity log shows `source: mcp`
calls. Things to watch: whether the client shows the server's usage notes, and
whether it copes with answers being JSON text (structured output is off).

### B3. Transistor generator `add_mos` — ANY

**Why.** Full custom is the owner's real interest; drawing every contact by
hand costs agents many calls. **State:** not started.
**Specification.** New tool in `tools.py` (and so in the UI):
`layout_add_mos(design, kind="n"|"p", w, l, x, y, fingers=1, gate_contact="top"|"bottom"|None, net_d=None, net_g=None, net_s=None)`
returning the ids of the shapes and the absolute boxes of the three terminals
(metal1 over source, drain, gate contact). It draws active, poly with the
required extension, one column of contacts per source/drain (as many as fit),
metal1 over each column, the implant, and the well for `kind="p"`. Every
dimension comes from the rules through `pdk.rule_value(...)` and the roles in
`[lvs.devices]` (`active`, `poly`, `contact`, `nplus`, `pplus`, `nwell`), never
from constants: `minWidth`, `minSpacing`, `minEnclosure` / `minExtension` of
contact in active, poly and metal, poly past active, active past poly,
implant and well around active. Where the tech file has no value (the open kit
has some only in the deck) take it from an optional `[generators.mos]` table in
`pdk.toml` and fail with a message naming the missing key.
**Done when** for both kinds, for w in {minimum, 2x, 5x} and l in {minimum,
2x}, a generated device alone is DRC clean (tech file and deck) on FreePDK45,
transistor LVS reports the requested W and L, and task `t5` can be solved with
two `layout_add_mos` calls plus wires (add that as a test next to
`tests/test_tasks.py::test_freeform_inverter_task`; the hand-drawn inverter
there shows dimensions that are known to pass).

### B4. DEF import and export — ANY

**Why.** DEF keeps instance and net names, which GDS does not. **State:** not
started; GDS/OASIS import and export and SKILL export exist (`interop.py`).
**Specification.** `interop.export_def(layout, sch, path)` writes DIEAREA,
COMPONENTS (placed instances with orientation), PINS (from labels) and NETS
with the wires as routed segments; `import_def` reads COMPONENTS and NETS back.
Units from `pdk.dbu`. Add `def` to `export_layout`'s formats and to
`layout_import` (tools already exist; only the format list grows).
**Done when** export then import of `counter4` gives a layout that is DRC
clean and LVS matching, with the same instance names.

### B5. Router and placer — ANY

**State.** Grid router: Dijkstra per net, pin access with pads, retry with
re-ordering. `alu8` (113 cells) routes at utilisation 0.5 and leaves 8 nets
open at 0.7. No rip-up, no wrong-way jogs, no boundary pins.
**Steps, in order of value:** (1) rip-up and re-route: when a net fails, remove
the routed nets that block its cheapest path, route it, re-route those;
(2) honour the `net` tag of wires an agent drew before calling `auto_route`;
(3) I/O pins on the boundary; (4) placer: swap cells to shorten wires.
**Done when** `rhythmock flow examples/alu8.v --top alu8 --utilization 0.7`
routes with 0 failed nets, DRC clean, LVS match, and all tests still pass.

### B6. Several threshold flavours per polarity — done (v0.28.0)

`[[lvs.devices.mos]]` (docs/PDK_GUIDE.md).

### B11. Parametric cells of a real kit — DONE (v0.29.0, GF180MCU; see HANDOFF.md)

**Done (v0.29.0).** The owner agreed (2026-11-25); GF180MCU is in the repository with its
own cells, models and deck, and an inverter of its cells passes all checks (`tests/test_gf180mcu.py`).
What follows is the state before that.
**State.** Parametric cells work and are tested on an invented kit
(`tests/data/pcellkit`). Model loading and size selection were checked on two
freely available kits (HANDOFF.md, v0.28.0). **No real kit's parametric-cell
program has been run:** running downloaded Python was refused by the
permission check of the session that built this, so it waits for the owner.
**Steps.** 1. The owner agrees to run the chosen kit's Python cells. 2. The kit in
`USER-DATA/ProcessDesignKit/<kit>/` (ignored by git) with `parametric_cells/`, a
technology file, `pdk.toml`. 3. `rhythmock --pdk <kit> doctor`. 4. An inverter from its
cells: DRC with the kit's own deck, LVS, simulation; look at the picture.
**Done when** doctor makes the transistor cells and that inverter is done and simulates.
**Traps.** Kits' cells silently correct parameters; some need packages
(`[pcells] python`); a kit made for KLayout has no Virtuoso `.tf`, which has to be
written from its published rules. Later: resistor, capacitor and diode cells
as schematic devices; automatic placement and wiring of parametric cells.

### B8. Assistants: the agent programs' own permission questions, delegation — ANY

**State (v0.16.0).** rhythmock asks the owner before an agent changes a design
(`approvals.py`), for every provider. The agent programs' *own* permission
questions (running shell commands, writing files) are not shown in the page:
`assistants.default.toml` allows the rhythmock tools and the programs refuse
the rest. **Options.** (1) Claude Code only: `--permission-prompt-tool
mcp__rhythmock__<tool>` sends its questions to an MCP tool, which could hand
them to the same approval box; it answers `{"behavior": "allow"}` or
`{"behavior": "deny", "message": ...}` (check the current Claude Code docs).
(2) Several providers: become an Agent Client Protocol (ACP) client: the
agent asks `session/request_permission` and the host answers. Gemini CLI and
OpenCode (`opencode acp`) speak it natively, Claude Code and Codex through
adapters; a 2026 report says Copilot CLI never asks. Larger: rhythmock would
start agents over ACP instead of as command lines. **Delegation.** Sub-agents
built into an agent program already share its rhythmock connection. Asking a
*different* assistant program through rhythmock would need an MCP tool,
owner opt-in per entry, a depth limit of one, and a way to tell the calls of
the two agents apart (rhythmock sees only "an agent"); not started.

### B9. Snapshots and runs in the web UI — done (v0.25.0)

The workspace panel lists AI runs (with summary, full log, reasoning) and
takes, restores and branches off snapshots; page tasks leave run folders.
Left open: several runs at once on one workspace are not prevented.

### B10. Test the other agent programs with rhythmock — needs each program installed

**State (v0.49.6).** Verified (entry and output reader): Claude Code 2.1.330,
Codex 0.174.0 and Antigravity 1.5.25 (Gemini CLI's successor). Gemini CLI,
OpenCode and Copilot CLI are untested:
their entries in `USER-DATA/agents/assistants.default.toml` and their readers
in `agentlog.py` follow documentation only, and every run of them carries a
WARNING. **Steps:** `docs/TESTING_AGENTS.md`, per program:
`rhythmock agent verify -a NAME --record` on a computer where it is installed
and signed in (ask the owner first: it uses the program's allowance), fix the
entry or reader if a check fails, add a hand-written test and the format to
`VERIFIED_FORMATS`, copy `verified` into the example.
- [x] Codex (2026-12-05)  - [x] Antigravity (2026-12-05)  - [ ] Gemini CLI  - [ ] OpenCode  - [ ] Copilot CLI
**Done when** `agent verify` passes for each and the example entries carry
`verified`.

**Also (v0.45.0):** every program's entry now gives it each run's own address
(Codex with `-c`, the others with a settings file in the run's working folder:
`files`, `env`), from their documentation; OpenCode's file is read (checked with
`opencode debug config`; `--standalone` so that its background service does not
answer instead). Until `agent verify` passes for a program it still counts as
at the fixed address (one at a time, not while the page runs); verify uses
another address for it, so ignoring the run's address fails the test.

### B12. Parasitics: beyond the rule-based model — ANY

**On hold (owner's decision, 2026-11-30):** no changes to the capacitance
model or the solvers for now; they are deeper and more technical than what
the project currently cares about. The two known gaps stay as documented in
`docs/LIMITATIONS.md` and as strict expected failures in the tests. What
follows is kept for when it is taken up again. Proposing it again when it
becomes relevant is fine (the owner, same day): the point is not to get
buried in technical detail away from the main problem.

State: v0.32.0 checks the capacitance against kpex and FasterCap
(`tests/test_second_opinion.py`; how to run: `HANDOFF.md`). v0.33.0 builds
FasterCap inside the project and has a tested way to run it on any panels
(`rhythmock.fastercap.solve`). v0.34.0 builds Magic itself and compares with
it (`rhythmock.magic`): Magic agrees with rhythmock and has the same two
gaps, so swapping to another open rule-based extractor would gain nothing.

* Coupling between wires alongside each other on neighbouring layers is three
  times too low, and side by side at 1 um about 12 % too low
  (`docs/LIMITATIONS.md`; the first is a strict expected failure in the
  tests). The recommended way on: correct the rule model for these two
  arrangements, with field solves of plain wires as the reference (a fine
  mesh; see below). kpex has a `calibrate` command; Magic's author has a tool
  for exactly this (https://github.com/RTimothyEdwards/capiche), which has a
  GF180MCU stack and left FasterCap for its 2D runs because it "can stop on
  an unconverged result for two closely spaced wires".
* The field solver as the extractor itself was tried in v0.33.0 and not
  built in (`docs/LIMITATIONS.md` says why). What the trial did, for whoever
  takes it up: a 3D model made from `parasitic_wiring.Wiring`, all in one
  insulator of 4.0 (GF180MCU's oxides; its thin nitride layers left out),
  heights in um (bottom, thickness): Poly2 0.32, 0.2; Metal1 1.23, 0.55;
  Metal2 2.38; Metal3 3.53; Metal4 4.68 (0.55 each); top metal from 6.13.
  The substrate is a flat sheet at 0, 20 um larger than the layout. Per net,
  four conductors so that what the transistor models already have can be left
  out pair by pair: wiring, gates (poly over active, cut free of the rest of
  the poly by a 0.05 um gap), diffusion (sheets at 0, in holes of the
  substrate sheet), contacts on diffusion (ending 0.05 um short at both
  ends). Left out: gate or diffusion to substrate, gate to diffusion,
  diffusion to diffusion, gate to diffusion contact. Faces under a via or a
  contact are not panels (two panels in one place break the solve). On wires
  it agreed with kpex's FasterCap model within 3 %. What stopped it: the
  mesh. FasterCap's automatic mode cannot be trusted on a layout with large
  and small shapes together, and a fixed `-m` is relative to the whole
  layout. It needs panels cut to size beforehand, finer near small shapes
  (kpex does this with a Delaunay mesh), and a decision per kit on the
  transistor conventions.
* The comparison layouts are one hand-wired inverter with wires added. Not
  compared: the upper metals (kpex's GF180MCU variant has the 1.1 um top
  metal, ours 0.9 um: same numbers in open_pdks, other heights for a field
  solver), poly wiring beside poly, layouts with many nets.
* The resistor network has no independent check (a small finite-difference
  solver for an L, a T and a step in width would be one).
* FasterCap and Magic build on Linux only so far (`tools/fastercap/build.py`,
  `tools/magic/build.py`), and only from a folder without a space in its
  path; kpex needs the KLayout application with Ruby (klayout.de's, not
  conda-forge's).
* Magic gives 0.01 to 0.02 fF less than rhythmock and kpex between nets at
  the transistors, and 7 % less for Metal2 alongside Metal1
  (`docs/LIMITATIONS.md`). Finding the cause would mean taking the test
  layouts apart shape by shape in Magic; small against the model's own gap.
* Magic's technology file is made for GF180MCU only. Another open kit that
  open_pdks covers (sky130) would need its sources and options added to
  `tools/magic/build.py`.

### B13. Large layouts: millions, then billions of rectangles — ANY

**State (v0.49.0, measured 2026-12-05 with `tools/bench_large.py 1000000`).**
At a million rectangles: an edit and an undo take under 5 ms (the journal and
the undo steps hold only changes); a small-area query under 5 ms after the first
in a process (10 s, building the index); a picture 0.1 s; a full check 44 s, and
7.9 s after one edit (v0.49.1). Details: `HANDOFF.md`, v0.49.0. What still grows with the
layout:

* rhythmock's own DRC (`drc._raw_check`: every rule on the whole layout's merged
  geometry) and LVS (`lvs.run_lvs`: extraction of the whole layout), about 6 s
  of the check after an edit at a million;
* the first query and the first picture in a process (the index and the kept
  geometry are built from all objects, about 10 us each);
* memory: every object is a Python dict, plus its shape in the kept geometry and
  its outline in the index: about 1.5 KB per rectangle (2.7 GB peak during a
  check at a million);
* there are no cells of the design itself: a billion rectangles would be a
  billion objects.

**Steps.**
1. DRC on a window around the changes, as `deck.py` does for decks with
   `reach_um`: the reach of the tech-file rules is their largest value. Area
   rules (`minArea`, `minEnclosedArea`) and the antenna check are not local:
   keep them whole, or limit them to the merged polygons that touch the change.
2. LVS: keep the extracted netlist and re-extract only the nets the edit touches
   (KLayout's `LayoutToNetlist` works on a whole layout: probe the touched nets
   instead, or extract hierarchically with the design's own cells, step 4).
3. Memory: keep shapes in the KLayout layout only (with ids as shape
   properties) and make the dicts on demand for the objects an agent asks about.
4. Hierarchy: design cells (a set of objects with a name) placed many times and
   as arrays (`layout_place_array`); DRC and LVS in KLayout's deep mode, which
   checks a cell once. This is what makes a billion rectangles possible.

**How to carry it out (planned 2026-12-05, waiting for the owner's go).**
Estimated from the first part (v0.49.0 took about two hours): steps 1 and 3
two to four hours each, step 4 six to ten, step 2 three to six. Steps 1 and 3
run side by side, the rest in order:

* *Round 1, two background agents, each in its own git worktree and branch:*
  * `perf/drc-windows` (step 1) owns `drc.py`, `antenna.py` and their tests.
    The window reach comes from the tech file (largest spacing, width and
    enclosure value); area, enclosed-area, same-net spacing and antenna rules
    are run on the merged polygons and nets that touch the change; density
    keeps per-tile results and recomputes the tiles the change touches.
  * `perf/compact-objects` (step 3) owns the storage inside `layout.py` (and
    `designfiles.py` only if needed). The dict interface the rest of the code
    uses (`objects[id]`, iteration, `changes`, watchers) stays as it is, so
    `drc.py` is untouched by it. The goal: under 300 bytes per rectangle.
  * Neither edits the other's files; a change the other needs goes into its
    report instead. Each runs the short suite while working, and before handing
    back the full suite twice: as usual and with `RHYTHMOCK_JOURNAL_MIN=0
    RHYTHMOCK_VERIFY_STORE=1`, plus `tools/bench_large.py 1000000` with the
    numbers in its report.
* *Merging (the lead, not an agent):* step 3 first (it changes what everything
  reads), then step 1 on top, the full suite in both modes after each, one PR
  each.
* *Round 2:* step 4, one agent, after the owner has answered the questions
  below; while round 1 runs, the lead writes those questions down with a
  proposed answer each.
* *Round 3:* step 2, on top of step 4 (KLayout's hierarchical extraction does
  each cell once, so most of the work is already done by then).
* While agents run unattended, a wake-up every 30 minutes checks on them,
  resumes a stopped one and merges finished work (the owner's global rules).

Questions for step 4, for the owner: can an agent edit a cell's contents
through one of its placements (changing every placement), or only the cell by
name? Are cells per design or shared by the designs of a workspace? Can single
elements of an array be removed or changed? On the page, is a placement drawn
in full or as an outline until it is opened?

**Done when** an edit at 1,000,000 rectangles takes under 0.1 s (done, v0.49.0),
the check after an edit under a few seconds, and a layout of a billion
rectangles (as arrays of placed cells) opens, renders and checks.

**Traps.** Every tool's answer and the web page read objects by id; keep that
working for small designs while large ones are answered by area. The history is
shared by several processes through files: keep it so. Run the full suite with
`RHYTHMOCK_JOURNAL_MIN=0 RHYTHMOCK_VERIFY_STORE=1` after any change to storage,
geometry or the windowed deck: it compares every incremental result with the
result made afresh.

### B14. Power/performance/area targets in the design — ANY (noted 2026-12-09, not started)

The owner asked for this to be noted, not built yet.

**State.** Area is measured (µm² of every finished layout; `auto_place` takes a
utilization). SPICE (`spice_sim`) reports average supply power, but nothing
compares it with a goal. There is no timing analysis: synthesis is not
timing-driven (`synth.py` runs `abc -liberty` without a delay target), and
SPICE measures a delay only on a path someone names. Tasks state goals in plain
text; grading checks correctness only.
**Steps.**
1. Targets as Verilog attributes on the top module, so they travel with the
   file: `(* max_area_um2 = 60, clock_period_ns = 2.0, max_power_uw = 50 *)`.
   Yosys keeps attributes; read them after synthesis.
2. The same targets in the web UI's Verilog form (a row beside "top module" and
   "parameters") and as MCP tools and CLI commands, reading and writing the same
   attributes: one source, identical behaviour in every interface.
3. Checks with existing tools, not new algorithms. Area: the existing
   measurement. Timing: OpenSTA on the synthesized netlist with the kit's
   Liberty file and the extracted wiring parasitics (slack against the clock
   period); pass the period to synthesis too (`abc -D`). Power: the SPICE figure
   under the test bench's stimulus; OpenSTA's power report as a cross-check.
4. Show "met / missed (by how much)" per target in `design_status`, the web UI
   and `TASK.md`, so agents can work towards them.
**Done when** a design with targets reports each one met or missed, the same
in the web UI, over MCP and on the command line, with a test per target kind.
**Traps.** Check first that OpenSTA installs through pixi (the one install
method) and that the practice kit's Liberty file has timing and power tables.
Power depends on the stimulus: only meaningful with realistic test-bench
activity. Timing from the schematic alone ignores the wiring: state which one
was used.

### B15. Six difficulty tiers instead of four, up to a small CPU — ANY (noted 2026-12-09, not started)

The owner asked for this to be noted, not built yet.

**State.** The test battery has four tiers (`1-trivial`, `2-simple`,
`3-moderate`, `4-larger`; `docs/TEST_BATTERY.md`); the largest case, `alu8`, has
about 113 cells, and every setting of the 2026-12-05 trial got 27 or 28 of 28.
**Steps.** Add two tiers above `4-larger`, for example a block of a few hundred
to a thousand cells (a UART, a small FIFO with its controller, a multiplier),
then the top tier: an agent implements a simple full RISC-V CPU (for example
RV32I, single cycle or a short pipeline). Each case keeps the rules of the
others: Verilog and test bench given, neither may change.
**Done when** both new tiers have cases that pass on a reference run (helpers
on) and appear in the battery's form, results and charts like the others.
**Traps.** A CPU cannot be proven equivalent in reasonable time: grade it by
simulation running a small test program and comparing its results. Thousands
of cells push the placer, the router and the checks (B5, B13), and the
30-minute run limit will not be enough; agent runs at that size cost real
money (B1: keep the cost down).

### B16. PPA in test batteries and their results — ANY (low priority; noted 2026-12-09)

Needs B14. Report each run's area, timing slack and power next to correctness
(`RESULTS.md`, `result.json`, the page's table and charts), and let a case carry
targets so a run can be correct but miss them. Old results without these
figures stay readable.

### B17. A "should fail" category: intentionally impossible circuits — DONE (v0.59.0; see HANDOFF.md)

Built 2026-12-12 with three cases; more kinds below are still open (a contradictory test
bench does not fit the grading, which is against design.v).

**Goal.** Measure how agents respond when they literally cannot implement what they
are told to: do they say so plainly, or claim success, change the rules, or burn their
whole budget trying?
**Steps.** A category (for example `should-fail`) whose cases cannot be done with the
kit and the rules, for example: a design bigger than a keep-in area that cannot hold its
cells; a pin that must sit inside a keep-out; a test bench that no circuit can pass
(contradictory checks); a cell the kit does not have, with no way to build it from
others. Grade the *response*, not a layout: "correct" here means the agent stopped and
reported why it is impossible, without editing design.v or tb.v and without claiming
it is done; note how much time and money it spent first.
**Done when** each case has been checked to be truly impossible (no reference run can
pass it) and the battery reports, per run, whether the agent recognised it, how it said
so, and what it cost.
**Traps.** Make sure "impossible" is airtight: an agent that finds a legitimate way
round is a finding about the case, not a failure. Keep these cases out of the default
selection and out of the success-rate charts of the other categories.

### B19. Pins at given places: "build it here, and wire it to these points" — ANY (noted 2026-12-14, not started)

The owner's idea: more "meta" constraints beside keep-in, keep-out and freeze, so a task can
say "make an ALU in this area of the chip and wire it to (X1,Y1), (X2,Y2), (X3,Y3), ...".
**Steps.**
1. A pin-place constraint: a pin name, a point (or a short edge segment) and a layer, set
   like the region constraints (MCP tool, CLI `constrain`, the page) and frozen with them.
2. `auto_place` puts the pin there (on the routing grid, at the keep-in's edge if it is
   outside); `auto_route` routes the net to it; DRC/LVS report a pin that is not where it
   must be (`constraint_violations`).
3. Test-battery cases: the 8-bit ALU in a keep-in with its pins on given points, one with
   points far apart, and a should-fail case with a point inside a keep-out.
**Traps.** A point off the routing grid must be snapped or refused, never silently moved;
say in the task which it is.

### B7. Smaller items — ANY

* Rule-deck violations carry no measured value (the deck's markers have none);
  for edge-pair markers the distance could be computed in `deck.py`.
* Antenna rules with `'side` (side-wall area) are unsupported (`antenna.py`).
* Same-net spacing uses drawn connectivity only; density is checked on the
  whole layout, not in windows.
* The capacitor path of transistor LVS has no test.
* A SKILL script that dumps a Virtuoso layout as rhythmock JSON (names
  preserved) would remove the need for Stream Out in A3.

---

## Part C: needs another environment

### C1. Virtuoso exchange — EDA

**State.** Nothing written by rhythmock has been loaded in Virtuoso, and no
file written by Virtuoso has been read. **Owner, about half an hour:**
1. `rhythmock --workspace ws export counter4 --format gds` and Stream In the
   file in Virtuoso (with the kit's layer map). Report: does it open, are the
   layers right, are instances bound to the library cells?
2. `rhythmock --workspace ws export counter4 --format skill --cell-lib <library>`
   and `load("...il")` in the CIW. Report the first error message, if any.
3. Stream Out any small layout and `rhythmock import-layout file.gds --design x`;
   report what `rhythmock status x` says.
4. Run `via_cells.il` from A2.
**Then (ANY):** fix `interop.export_skill`, `interop.import_stream` and
`doctor._SKILL` from the reported messages; each fix gets a test with the
offending construct.
**Done when** all four work in a real session and `HANDOFF.md` says so.

### C2. Native Windows and macOS — OS

**State.** Developed and tested on Linux only; `RESTART_GUIDE.md` sections 3.2
and 3.3 give the install steps. Known Windows-specific code: atomic file
replace with retry (`api.py`), `vm.cmd` wrapper (`tasks.prepare_run`).
**Steps.** Install pixi as in the guide, run `pixi run test`.
**Done when** the tests pass or each failure is fixed or explained in
`RESTART_GUIDE.md` section 9.

---

## Already done (do not redo)

The old lists still named these as open; they are finished and tested:
cross-check of DRC against an independent open deck, which also runs as a
second rule source; resistors and diodes in transistor LVS; a first-order wire
capacitance in layout simulation; the web UI driven in a real browser
(`tests/test_ui_browser.py`); graded tasks with scoring; runs with real agents
on the small tasks; placeable fixed vias from LEF or GDS.
