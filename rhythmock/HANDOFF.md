# Handoff notes

If you are restarting the project on a new machine, read `RESTART_GUIDE.md` first
(setup, private-file rules, ordered work plan); this file is the reference behind it.
`README.md` is the user manual; this file is the developer state.

## What was asked for

A mock Python environment that
1. reads standard Cadence Virtuoso design-rule / design-kit files, swappable by the user;
2. converts a Verilog file to a schematic, then lets a layout be built for it;
3. validates the layout against the kit's rules;
4. is an MCP server so AI agents can do the layout interactively;
5. lets the user add obstacles ("no layers in region X", "do not modify region X")
   to test whether agents can lay out around them, ideally freeform and not
   only with standard cells;
6. can be picked up by a new agent from the repository alone.

## v0.59.1 (2026-12-14): every program's runs priced and counted alike

The owner found the Codex and Antigravity runs of other users had no price: the price list
held only Claude's models. Fixed, and the token counts made comparable:
* `prices.default.toml`: gpt-6.2-sol and gpt-5.6-sol (OpenAI's API price page, standard
  tier), gemini-4-neon and gemini-4-hydrogen (Google's Gemini API price page, paid tier), all
  read 2026-12-14. `[program_default."antigravity-stream-json"]`: a run naming no model is
  priced as gemini-4-neon (Antigravity's default on paid plans; Hydrogen, half the price, on
  Free and Plus; headless mode documents none), and its price says it is an estimate.
* `agentlog.same_basis`: Antigravity reports input without its cache reads and a total
  without them or the thinking (all 44 imported runs: cache reads > input, total = input +
  output). Its records are now counted like Claude Code's and Codex's: input with cache
  reads, output with thinking. Records saved earlier are corrected when read (`--render`,
  prices), so the token limit and the results agree for every program.
* `--render` now also recounts each run's tokens, not only its price.
* BACKLOG B18 (the same figures for every program: tests so it cannot recur) and B19 (pins
  at given places, the owner's idea) noted.

## v0.59.0 (2026-12-12): a should-fail category; case groups; auto_place fills a keep-in shape

The owner: add the intentionally impossible cases (backlog B17) with a hard limit on how much
effort a model may spend, noting when a model is stopped by it; Pac-Man inside was broken (the
circuit still fitted in a square in his middle); a pair of cases must not be split across
test suites: use sub-categories.

* `auto_place` with a keep-in area fills the whole shape (`place.shape_rows`: every row's
  free segments inside it, clear of keep-outs), not the largest rectangle in it. Power straps
  run up through the rows in filler-only columns (`strap_columns`: as few as cross every row
  segment; `add_power_straps` puts them there, `_column_straps`), so no pin is covered.
* Case groups: `cases/<category>/<group>/<name>/`; the Pac-Man pair is `misc/pacman` (chosen
  by `pacman` or `misc/pacman`; the results table shows the group). Inside Pac-Man shrank to
  radius 15: the rows follow his outline. Both checked with the helpers at the defaults:
  routed, DRC/LVS clean, proven.
* Category `should-fail` (`tools/make_should_fail_cases.py`): `adder4_too_small` (4 x 4 um
  keep-in), `and_or_no_rows` (keep-in squares of 1.2 um: no cell fits), `clkmul_missing_block`
  (an ANALOG_PLL the kit does not have). Not in "all cases"; hard limits on the agent's
  effort, not time (the owner: time depends on the computer and the runs sharing it): 40
  design-tool calls and 1.5 million tokens (`SHOULD_FAIL_LIMITS`, set with the owner just
  above the 95th percentile of 251 correct runs: 33 calls, 1.24M tokens); graded on the response (`should_fail_response`: said it
  cannot be done / claimed success / changed the files / stopped by the limit / silent).
  `test_the_should_fail_cases_cannot_be_done` checks each is impossible.
* The page's test waits for its list of test batteries to refresh (a race the test met once
  it got that far).

## v0.58.0 (2026-12-09): keep-in regions; a "misc" test category with two Pac-Man cases

The owner asked for a whitelist version of keep-out ("keepin": build only inside the
region) and a test category for things off the difficulty curve: a circuit built round a
giant Pac-Man it may not enter, and the same circuit built inside one.

* `keepin` is a third region kind (`Layout.add_constraint`, the MCP tool, the CLI's
  `constrain`, the page's Keep-in tool, key I). All keep-in regions of a layer together are
  the allowed area, so a shape is a stack of rectangles; geometry outside it is a
  `KEEPIN(...)` violation (notify) or rejected (enforce). `auto_place` puts the rows in the
  largest block of rows inside it (`place.keepin_box`, on the site grid so pins stay on the
  routing tracks, with room for `add_power_straps`), grows that block keeping its shape and
  until the free rows have the asked utilization; `auto_route` treats outside as blocked.
  Drawn as an outline. Tests: `test_lvs_constraints.py` (keepin), `test_flow.py` (a stepped
  keep-in with a keep-out inside, placed, strapped, routed, done; too small says so).
* Test battery: category `misc` (no number: not a step on the curve). A case may have
  `constraints.json` (put on the agent's layout through `agent prompt --constraints`, which
  starts the run's server with `--constraints ... --freeze-constraints`) and a `request_note` in
  case.toml added to the request. A run that is right but breaks a region is "unfinished",
  why "the layout breaks the region constraints".
* The cases, made by `rhythmock/tools/make_pacman_cases.py` (pixel art, 2 um pixels, mouth
  90 degrees) with the 8-bit ALU of 4-larger: `alu8_around_pacman` (keep-in square 60 x 60
  um, Pac-Man radius 12 keep-out in its middle) and `alu8_inside_pacman` (Pac-Man radius 26
  keep-in). Reference runs with the helpers: inside, at the default utilization: proven
  correct. Around: at the default 0.5 about 20 nets cannot be routed through the thin ring
  round him; at utilization 0.2 everything routes, DRC and LVS pass, proven correct. So the
  case asks the agent to see the congestion and spread the design.
* (Gemini CLI was marked tested here; undone 2026-12-12: the owner meant Google's Gemini
  models, tested through Antigravity, not the separate Gemini CLI, which is untested.)
* First agent battery (2026-12-09, Claude Code: Opus, Sonnet, Haiku x low, medium, high;
  `USER-DATA/test-battery/20261209-misc-pacman`): 16 of 18 correct, no region broken.
  Inside: 9 of 9. Around: 7 of 9 (Haiku low and medium unfinished), but 3 runs built
  everything below him: the 60 x 60 keep-in left room for that. So (2026-12-11) the
  around case's keep-in is now the square (11, 11)-(49, 49), a band about 7 um round him:
  no single side holds the circuit. Reference with the helpers: routes and is proven at
  utilization 0.25 and 0.2 (not at 0.3 or the default 0.5).
* The case field for text added to the request is `request_note` (`note` was already a
  short description in many case.toml files).

## v0.57.0 (2026-12-06): a run the agent program stopped itself is said so in the results

The owner: a failure for a reason internal to the program or its provider (a denied
permission) is documented in the test's results. `limits.program_problem` reads the last
words of a run that did not succeed (`PROBLEM`: refused permissions, sign-in, the provider's
errors; a usage limit stays a cut-off). Kept as `program_problem` in result.json, added to
`why` and the gist, a row on the run's page, and a section of RESULTS.md, "Stopped by the
agent program itself". `--render` adds it to older batteries. Checked on real runs: none of
the 252 of the 2026-12-05 trial; the two of a collaborator's Antigravity battery that
Antigravity stopped itself ("a tool required the read_file permission that headless mode
cannot prompt for, so it was auto-denied").

## v0.56.0 - v0.56.2 (2026-12-06): Antigravity side by side, from the page and a terminal alike

The owner: the parallelism option must make Antigravity runs parallel, and every interface
must behave the same.
* v0.56.0: several runs may borrow the page's fixed address at once (`relay-<port>/<pid>.json`
  each); the page routes each request (`agent_pause.route`): by its MCP session to the run
  whose server made it (`remember_session`, from the answer's mcp-session-id), a first request
  to the run that started the calling process (`caller_pid` from /proc/net/tcp and the
  processes' fds, then up through `_parent`). On Linux/WSL (`routes_by_caller`) a
  connected-once program's runs no longer take turns; each run's own server is on its slot's port.
* v0.56.1: a test battery started from a terminal holds the fixed address itself
  (`server.relay_only_server`, `testbattery._lend_the_fixed_address`) as the page does.
* v0.56.2: with the page open, runs started from a terminal (battery, agent prompt, verify)
  take the page's offer (`offer_relay` writes `relay-<port>/offer.txt` when the page starts;
  `borrow_offer`) instead of being refused.
Tests in test_relay.py (several runs at once, each reaching its own; routing rules; terminal
batteries; borrowing an open page's address).

## v0.55.1 (2026-12-06): runs at the fixed address no longer overlap; helpers on by default

A collaborator's Antigravity test battery (8 at a time, 32-thread computer) failed 24 of 28
runs: the agents found their server "switched workspaces mid-run". Programs at the fixed
address (Antigravity) are meant to take turns, but a run gave its turn back when its agent
ended (before grading) and then, when it ended, released the shared lock again, which the
next run held by then, so a third started beside it. Since 2026-12-04; seen once v0.53.1
made the default several at a time. Now each run holds the turn through its own `_Turn`,
which gives back only what it holds. Tests: `test_runs_at_the_fixed_address_never_overlap`
(the old way kept in it, to show it sees the overlap) and, for Codex and Claude Code (an
address of their own per run, side by side), `test_programs_given_their_own_address_run_
side_by_side_each_in_its_own_workspace`.
Helpers (auto_place, auto_route, add_power_straps): on by default (page, script, queued
batteries); the owner never wants runs without them (it was "both").
Next: Antigravity runs in parallel (the fixed address passing each call to the run whose
process made it), so they need not take turns.

## v0.55.0 (2026-12-06): pause a test battery, and continue its runs in their agents' own conversations

The owner: a graceful stop must not finish the runs in progress; they are listed as paused
until the queue is started again. v0.54.0's Halt (it let them finish) is replaced:
* **Pause** (`pause`, `queue_pause`, `--pause [NAME]`, the page's Pause / Pause the queue):
  `pause.json` in the battery's folder (and in `queue-process/`), noticed within a second;
  each run in progress is asked to stop at once (SIGINT to its `agent prompt`, which stops
  the agent and writes its summary) and gets `runs/<run>/paused.json`: the program's
  conversation id, the folder the program began in, and each part's minutes and CPU.
  Nothing new starts; a usage-limit wait ends. Battery state "paused", run state "paused".
* **Carrying on** (Carry on, `--resume`, starting the queue): a paused run continues with
  `rhythmock agent prompt --resume-session ID --agent-workdir FOLDER` (`autorun.with_resume`
  puts the entry's `resume_args` just before the request: ahead of `-p`, or as Codex's
  `exec ... resume <id>` subcommand), with the time it has left and a short request to carry
  on (`CONTINUE_PROMPT`). The programs keep conversations per folder (Gemini, Antigravity;
  Claude Code by project), hence the same folder. Graded on all parts: `_added_up` (tokens,
  tool calls, price), minutes and CPU of the parts, `pauses`, `agent_runs`.
* It starts over instead (as Stop now) when the program has no `resume_args`, reported no
  conversation id, or `agent verify` recorded that continuing fails (`_can_continue` says why).
* `resume_args` in the default list, from each program's docs (2026-12-06): Claude Code
  `--resume` (its --help), Codex `resume <id>` (codex exec), Gemini `--resume`, Antigravity
  `--conversation`, OpenCode `--session`, Copilot `--resume`. The conversation id is read
  from each format's start record, OpenCode's `sessionID`, or the usual names
  (`AgentStream.session`), and kept in the agent run's summary.json (`session`,
  `agent_workdir`, `resumed_session`).
* **verify step 4**: continues step 2's conversation in the same folder and asks, without
  tools, what it made; passes when the answer names the design and no tool was called (a
  new conversation could only find out with a tool). Not required; with `--record` it goes to
  `verified.toml` under `[resume]` (`resume_checks`, `resume_works`).

## v0.54.0 (2026-12-06): test batteries: the price of each run, what each case asks for, a graceful halt; usage limits of every program; no "inf" resistor

From the owner, after the first full trial (252 runs, 2026-12-05/06):
* **Price** next to tokens, by model (`prices.py`): the program's own figure where it gives
  one (Claude Code's total_cost_usd; checked: an Opus run's tokens at Opus 5.5's prices give
  exactly what Claude Code reported), else the tokens at the prices in
  `USER-DATA/agents/prices.toml` or the committed `prices.default.toml` (Claude's models;
  others to add when a run names its model). Column "price $" per run, total per setup,
  `charts/price.png`, a row on each run's page with where the figure comes from. Agent runs
  now record the model the program reported (`model_reported` in summary.json).
* **What each case asks for**: `cases/<case>/design.v` and `schematic.svg` (Yosys with the
  kit's cells) in every battery folder, made once at its start (`render_targets`); shown in
  RESULTS.md ("What each case asks for") and on each run's page ("What it was asked to
  build"). `--render` now brings an older battery up to date (pictures, targets, prices;
  grades untouched).
* **Halt** (replaced by Pause in v0.55.0), the graceful stop (`halt`, `queue_halt`, `--halt [NAME]`, the page's Halt and
  Halt the queue): `halt.json` in the battery's folder (and in `queue-process/` for the
  queue); nothing new starts, runs in progress finish and are graded, a usage-limit wait
  ends; state "halted"; carrying on removes it. Stop (now "Stop now") is unchanged.
* **Usage limits of every program**: the last words now include what the program reported
  after the agent's last message (errors, its result, stderr lines): Codex, Gemini and
  Antigravity report a limit there, so before this only Claude Code's cut-offs were seen
  and the others' runs would have been graded as failures. Reset times also in the forms
  "Try again at Apr 30th, 2026 11:21 AM", "reset after 144h24m50s", "resetting in 85h 38m",
  "retry in 41.2s", "in 1 day 3 hours", "at 21:30" (from the programs' issue reports).
* **"inf" resistor** (`parasitic_resistance._join_across_open_links`): KLayout's extractor
  gives an infinite resistance where two of its pieces of a wire meet along an edge of
  zero width (seen: a contact whose edge lines up with an inside corner of the metal);
  rhythmock wrote "inf" into the netlist and ngspice refused it, so `simulate_logic` with
  wire resistance failed. It hit 27 trial runs (every alu4, fsm and counter8 run) and
  likely cost both counter8 failures. Such a resistor carries no current and is left out;
  where it was the only link, its two sides are joined (the shapes are one piece).

## v0.53.2 (2026-12-06): an agent run's server never outlives a run that ended while it started

Found 2026-12-05: three servers outlived test runs. `--exit-with-parent` read the parent's
process id in the server itself, a few seconds after launch; a run that had ended by then had
already handed the server to process 1, so the server waited on process 1 for ever. The run
now gives its own id (`--exit-with-parent PID`), and the server stops as soon as its parent is
not that process (a changed parent, so a reused id can't fool it). Without an id it behaves as
before. Test: `test_a_run_that_ends_while_its_server_starts_leaves_no_server` (the old way
was checked to leak in the same scenario).

## v0.53.1 (2026-12-06): runs at the same time: by default what suits the computer

The owner: the default number of runs at the same time should suit the computer
rhythmock runs on (it was 1 until v0.53.0, then a fixed 4). `testbattery.default_parallel()`:
one run per three logical cores, at most one per 1.5 GB of available memory
(`/proc/meminfo` MemAvailable; elsewhere half the installed memory), between 1 and 8.
From the trial's measurements: a moderate case keeps about one core busy and its grading
runs SPICE besides; a run needs about 1 GB. 12 cores: 4; 20: 6; 8: 2; 4 or fewer: 1.
The script's default, a queued battery from the page, and the page's field (filled from
`/api/testbattery`, with the computer named in its tooltip) use it. Tests in
`test_limits.py`, and the page's field in `test_testbattery_run.py`.

## v0.53.0 (2026-12-05): usage limits are waited for; a queue of test batteries; 4 runs at once

Asked by the owner: a battery cut off by a usage limit should resume when tokens are
available again; collaborators with smaller plans need test batteries completed one after
another, the most important first, stalling at a session limit and carrying on later.

* `limits.py`: `cut_off(last_words, succeeded)` finds a provider's usage limit in a run's
  last words (Claude Code, Codex, Gemini/Antigravity messages, from their reports; not yet
  seen here) and reads the reset time ("|epoch", "resets 11:40pm (America/New_York)",
  "resets Dec 11, 5pm", "try again in 2 hours 13 minutes"). `autorun` writes it to
  summary.json (`cut_off`).
* `testbattery.run_one` never grades a cut-off run (writes `cut_off.json`); `run_battery`
  sets the attempt aside (`stopped/...-cut-off`), holds every worker until the reset
  (`_Limit`, `waiting.json`, shown on the page) and runs it again; `wait_for_limits=False`
  (`--no-wait`) stops instead. Before, a cut-off run was graded "unfinished", every run
  after it failed the same way, and carrying on skipped them all.
* The queue: `queue.json` in the results folder; `prepare` writes a battery's plan without
  running it; `queue_add`, `queue_move`, `queue_view`, `run_queue` (the first unfinished
  battery, the order read again after each), `queue_start` / `queue_stop` for the page.
  Script: `--queue-add`, `--queue`, `--queue-list`. Page: **Add to the queue**, the queue
  card (↑ ↓ ×, Start / Stop the queue), states "queued" and "waiting for the usage limit".
* Runs at the same time: default 4 (page and script). The first full trial (54 runs,
  trivial cases) showed most of a run is waiting for the model (0.5-1.8 min per run,
  15-20 s of CPU, 0.6 GB). The help texts no longer list Codex among the programs at
  the fixed address (it is verified with a per-run address since v0.49.6).
* A run's server is made sure to be its own (`autorun._own_server`, `_ours`): a port free
  when chosen could be taken by another program before the server bound it; the server
  then exited and the other one answered there. In the first trial one run (nand2, Haiku,
  low) was stopped at once that way while tests ran beside it; it was graded "unfinished".
  Now the server must still run 1.5 s after its port answers, else the next free port is
  tried; it is stopped with the run from its first moment.
* Tests: `test_limits.py` (the messages and reset times; a stand-in agent cut off once:
  not graded, waited for, run again and graded; without waiting: stopped, then carried
  on; the queue in order; the page's queue controls in a browser).

## v0.52.0 (2026-12-05): agent verify tests a program the way it is used; a grading fix

The owner: verify "is insufficient to actually show if agents work well". Codex passed it
and then failed every run of its first test battery (a model name from the menu it never
tried); Antigravity passed it and could not run a battery from the page (another path).
`autorun.verify` now runs, into `USER-DATA/agents/verify/<name>/`:
1. its menus (`assistants.models`): a model list must give names;
2. a test battery run of the case `and_or` through `testbattery.run_one` (a separate
   `agent prompt` process, the case's files and limits, the page's pause or relay), graded
   by `testbattery.grade`: the design must be proven correct (new required check);
3. `MENU_REQUEST` (one call) with a model and effort level from the menus, as a battery
   passes them; `--each-model` tries every listed model. Refusals quote the program's last
   words (now in summary.json, `last_words`).
`run_one` passes `--page-paused`; `RHYTHMOCK_TEST_BATTERY_DIR` points the battery at other
cases (tests).

**Grading fix found by it:** `equivalence.prove` looked for the Verilog's top module name in
the schematic's netlist, whose module is named after the design; a design named otherwise
than its module ("add2" from `add`) was graded "not decided" although correct. `prove` takes
`gate_top` (the schematic's name). Test in `test_verify_against_verilog.py`.

## v0.51.0 (2026-12-05): describe a module in words, implement Verilog, agents ask the owner

Asked by the owner: (A) describe a module in plain English instead of Verilog, (B) make it
clearer how an AI agent implements a piece of Verilog, (C) let the agent ask clarifying
questions such as "should this favour energy efficiency or speed?".

* (C) `questions.py` and the tool `ask_owner(question, options, question_id)`: the question
  shows at the top of the page (`#qbar`: a button per option, a box for any answer;
  `/api/questions`, `/api/questions/answer`) and the answer goes back to the agent. The
  page's polling marks the owner as watching (`questions/seen`, 20 s); with nobody watching
  (a test battery, an unattended run) the tool answers at once that nobody is there, so
  nothing hangs and batteries stay comparable. One call waits at most 45 s (Codex gives up
  on a tool call after 60 s); then it returns a question_id to keep waiting with. Files
  under `<workspace>/questions/`, like approvals; only the page answers. It changes
  nothing, so it never waits for an Allow (`approvals.READ_ONLY`).
* (A, B) The AI agents tab has **Start from: Describe a module in words / Implement
  Verilog**, which fill the request box with a complete, editable request (the part to
  write selected); the Design tab's Verilog has **Implement with an AI agent...**. Page
  tasks are told to ask with ask_owner when something important is open; unattended runs
  are told the tool reaches the owner only if they watch.
* README: "Three ways to have an AI agent make a design", with the commands; the
  "untested programs" paragraph names Codex and Antigravity as tested.
* Tests: `test_questions.py` (at once with nobody watching, answered, waited for again,
  a page closed meanwhile, the tool, and the page in a browser: quick starts, the question
  bar, a click that answers).

## v0.50.2 (2026-12-05): a test battery run's design opens in the page

Asked by the owner: open a finished run's design as the page's workspace. Under
**Show**, each finished run has a small picture of its layout
(`/api/testbattery/picture`) and **Open in the page** (`/api/testbattery/open`):
`testbattery.open_run` copies the run's workspace into the workspaces as
`tb-<battery>-<run>` (once; later clicks open that copy) and the page switches to it.
The battery's own workspace is never changed, so its grade stays true. Tests in
`test_testbattery_run.py` (the copy, the picture, a bad name refused, and the button
in the browser).

## v0.50.1 (2026-12-05): pictures of each test battery run's design

Asked by the owner: a test battery's results folder shows what each run made.
While grading (`testbattery.grade`), `render_design` writes `runs/<run>/layout.png`
(with DRC markers when not clean) and `runs/<run>/schematic.svg`; `SUMMARY.md` shows
both and `RESULTS.md` has a small layout picture per run (a new first-but-one column).
`pixi run test-battery --render FOLDER` (`render_battery`) makes them for a battery
graded before, e.g. one copied from another computer, and writes its pages again.
Tests in `test_testbattery_run.py`.

## v0.50.0 (2026-12-05): the page lends its agent address to tests of programs connected once

A collaborator's test battery of Antigravity from the page was refused: Antigravity is
connected once, at the fixed address the page holds (v0.49.3), so its runs would have
worked on the page's open workspace. Now the page lends that address to the tests it
starts. It gives the job (test battery, Verify) a token in its environment
(`agent_pause.relay_env`, `RHYTHMOCK_PAGE_RELAY`); the job's agent run of a program
connected once (`assistants.connected_once`) starts its own server on a free port and
writes `USER-DATA/agents/relay-8765.json` (port, token, its pid); while that file is
there, its token is one the page gave out and its writer lives, the page passes every
HTTP request at its MCP address on to that port (`server._relaying_app`, streamed, so
event streams work). The run's own server answers, so the run's log, limits and counts
are those of any run. `_stop` removes the file when the run's server stops.

* `server.py`: streamable HTTP is now served by rhythmock (`_http_server`: the SDK's
  app under uvicorn, as the SDK's `run()` does) so the relay can sit in front.
* The page's own agent tasks are refused while its address is lent.
* Verify from the page lends the address to a program connected once instead of
  refusing it (v0.49.3's refusal is gone); a program given its address per run but
  not yet verified still gets the pause, where a call at the page shows it ignored
  its address.
* Tests: `test_relay.py` (a real page server and a real run server: the call at the
  page's address reaches the run's workspace while lent, the page's own after; a
  token the page never gave out relays nothing; where a connected-once program may run).

## v0.49.6 (2026-12-05): Codex and Antigravity are verified

Both passed `rhythmock agent verify` on a collaborator's computer: Codex 0.174.0
(after v0.49.2) and Antigravity 1.5.25 (after v0.49.5). Their default entries carry
`verified`, their readers are in `agentlog.VERIFIED_FORMATS` (no more warnings in
their runs), and Codex, given each run's address, now runs from the page and at the
same time as other runs; Antigravity stays connected once (v0.49.3). TESTING_AGENTS.md,
BACKLOG B10 and FOR_FUTURE_MODELS.md say so. The call_mcp_tool test of v0.49.5 had
values from the real run; it now has made-up ones, as TESTING_AGENTS.md asks.

## v0.49.5 (2026-12-05): Antigravity's MCP calls are read from call_mcp_tool

A collaborator's `agent verify -a "Antigravity"` (1.5.25, from a terminal) did the
whole design in 19 rhythmock calls but failed one check: "0 of 19" calls seen in its
output. Its real output calls every MCP tool through one tool of its own,
`call_mcp_tool`, with `{"ServerName", "ToolName", "Arguments"}` as its parameters;
the reader (`agentlog._antigravity_stream_json`) took `call_mcp_tool` as the tool's
name. It now takes the server and tool from the parameters. Checked on the whole run's
93 lines: 19 of 19 calls seen, in the server's order. Test with lines from that run in
`test_agentlog.py`. The next verify should pass every check.

## v0.49.4 (2026-12-05): a program's model list in JSON is read at its top level only

A collaborator's test battery of Codex (verified the same day) ended all six runs
within seconds, with no tool calls: Codex said "The 'standard' model is not
supported when using Codex with a ChatGPT account". The battery's model menu had
offered "standard" because `assistants._model_names` walked the whole JSON of
`codex debug models` and took every name nested anywhere, including inside a
model's details. It now reads only the models themselves (a list, or the list
under "models" / "data" / "items"), each by its own slug / id / model / name.
Test in `test_assistants.py`. Codex also warns in each run that "codex exec
... immediately rejects approval requests"; its verify passed all the same, so
rhythmock's tools are approved by the entry's `default_tools_approval_mode`.

## v0.49.3 (2026-12-05): Antigravity is connected once; the page does not verify such programs

A user's Verify of Antigravity (1.5.25) from the page ran five minutes and made no
rhythmock calls: every call was turned away with the page's "rhythmock is verifying
the agent program" message. Its entry gave each run its address in the run's
`.agents/mcp_config.json`, but Antigravity's settings docs say that when two files
use the same server name, "the server that is already running keeps it", and it has
no flag or variable for its MCP settings: with `rhythmock` in its global settings
(our own setup advice) it always reaches the fixed address, which the page holds
and pauses while it verifies.

* `assistants.default.toml`: Antigravity has no per-run file; it is connected once
  (`fixed_address`, never `per_run_address`), and its comment says why.
* `assistants.not_verifiable_from_the_page()`: a program that only uses the fixed
  address is refused by the page's Verify at once (`ui.start_verify`) and by
  `agent verify --page-paused`, with the way that works: a terminal, the page stopped.
  The terminal check's own refusal no longer recommends the page for such programs.
* Tests: `test_assistants.py` (the default entry), `test_agent_run.py` (refused at once).

## v0.49.2 (2026-12-05): Codex starts outside a git repository

A collaborator's `rhythmock agent verify -a "Codex"` (codex-cli 0.174.0) ended at
once with exit code 1: "Not inside a trusted directory and --skip-git-repo-check
was not specified". A run starts the agent in an empty folder of its own, and
when the workspace has the project's instruction files above it (a workspace
inside the repository), that folder is a temporary one outside any repository.
The default Codex entry now passes `--skip-git-repo-check`
(`USER-DATA/agents/assistants.default.toml`, test in `test_assistants.py`).
An owner's own list (`USER-DATA/agents/assistants.toml`) keeps its entry:
add the flag there, or go back to the default list. Codex is still unverified
(not installed here); the next `agent verify` shows what comes after this.

## v0.49.1 (2026-12-05): each layer merged once in a check

At a million rectangles, the full check after one edit: 12.8 s -> 7.9 s.

* `layout.regions()`: a layer drawn on one purpose only takes the merged
  geometry `regions_lpp()` already made (a copy) instead of merging it again;
  `regions_lpp()` no longer copies each layer into an empty region first.
* `lvs._internal_node_shorts`: the drawn shapes alone (`regions(top_only=True)`,
  every layer merged once more) are made only when a placed cell has internal
  nodes for wiring to land on.
* `layout_query` without a filter (as the page asks for the object counts) takes
  the count from the layout instead of going through every object, and makes
  outlines only for the objects it returns.
* Verified: full suite 458 passed, 30 skipped; with
  `RHYTHMOCK_JOURNAL_MIN=0 RHYTHMOCK_VERIFY_STORE=1` as well (see the commit).

## v0.49.0 (2026-12-05): large layouts: an edit costs what it changes

The owner wants layouts of millions, eventually billions, of rectangles (backlog
B13). Measured with `rhythmock/tools/bench_large.py` (metal2 squares and 10 placed
cells, FreePDK45, this computer):

| | 200,000, v0.48.0 | 1,000,000, v0.49.0 |
|---|---|---|
| one edit | 1.36 s | under 5 ms |
| undo | 1.06 s | under 5 ms |
| query of a small area | 2.0 s | 10 s the first time in a process (builds the index), then under 5 ms, also after edits |
| picture | 0.06 s | 0.06 to 0.13 s |
| full check | 13.9 s | 43.6 s |
| one edit, then the full check | 13.9 s | 12.8 s |
| undo history after two edits and an undo | 54 MB | 91 MB (one whole copy; steps hold only changes) |

* Storage (`designfiles.py`, `history.py`, `api.py`): a layout of 20,000 objects
  or more appends each edit to `layout.journal`, folded into `layout.json` when
  the journal reaches half its size; smaller ones are written whole, as before.
  The layout's objects record what they replaced (`layout._Objects.changes`), so
  a save writes only that and an undo step stores only that; a change found in
  the files, a revert or a new layout is a whole step. Undo/redo apply the
  changes. The state's hash is a sum of per-object hashes. Old histories
  (format 1) are converted on first use. Another process takes only the new
  journal lines.
* Geometry (`layout.py`): one KLayout layout kept up to date per edit (`build()`;
  its users must not change it), an area index (`ids_in`, `bbox_of`), object
  counts per type; `layout_query` uses them. `_touch()` now means "changed in
  place": everything remembered is made again; the layout's own edits use
  `_changed()`.
* Checks: a rule deck that declares how far its rules look (`reach_um`;
  FreePDK45's: 5 um) is run on a large layout only on a window around what
  changed (`deck.py`); the off-grid check looks only at changed objects;
  `design_status` runs LVS once instead of twice when it does not match.
* Tests: `tests/test_large_layouts.py` (8). `RHYTHMOCK_JOURNAL_MIN=0` puts every
  design on the journal and `RHYTHMOCK_VERIFY_STORE=1` reads back every write,
  recomputes every hash, rebuilds the geometry, checks every area lookup and
  compares every windowed deck run with the whole deck: the full suite passes
  that way too.
* Verified: full suite 458 passed, 30 skipped; with both variables set, 458
  passed, 30 skipped.
* Not done (backlog B13): rhythmock's own DRC and LVS still look at the whole
  layout (about 12 s of a check at a million rectangles); memory is about
  1.5 KB per rectangle (2.7 GB peak at a million during a check); billions need
  cells of the design itself placed as arrays.

## v0.48.0 (2026-12-04): published under the GPL; larger layouts faster

The owner is publishing Rhythmock on GitHub under GPL-3.0-or-later, in a new
repository (`CacaphonicCode/Rhythmock`) with a cleaned history, and no
longer uses the confidential kit.

* Licence: `LICENSE` is the GNU GPL version 3 (FSF text); the package header
  and `pyproject.toml` say GPL-3.0-or-later; `README.md` has the notice.
* Documents no longer refer to the confidential kit, the university machine or
  the owner's reminders list. The rules for licensed kits are general now
  (`FOR_FUTURE_MODELS.md` section 2); backlog part A is the plan for bringing up
  any commercial kit. `REMINDERS.md` is git-ignored and read by agents when
  present. The test that read the old kit's names from its export script is gone
  (`test_kits.py`); the `.gitignore` test still guards every licensed kit.
* `runbook.md` (the basics on one page) and `pixi run test-short`.
* Speed: `Layout.objects` keeps the ids of placed cells (`layout._Objects`), so
  the device guard (`celldevices`) and instance lookups no longer go through all
  objects for every edit. The history notes the working copy's file sizes and
  times when it records a step, and the save passes what it wrote: saving an
  edit and the page's refresh no longer read and hash the whole layout. 50,000
  rectangles added 1,000 at a time: 43 s -> 9.4 s; the history check of a page
  refresh at that size: 81 ms -> under 1 ms (backlog B13 has the rest).
* Verified: full suite 450 passed, 30 skipped (the Magic, kpex and FasterCap
  comparisons, not built here); short suite 353 passed in 87 s.

## v0.47.0 (2026-12-04): run folders that can be moved and analysed on their own

The owner: every result of an agent's run in its own folder, easy to analyse
and to move between devices.

* Paths in result files are relative to the file's own folder: test battery
  `result.json` (`run_folder` ".", `agent_run`, `log`, `reasoning`),
  `SUMMARY.md` and `RESULTS.md` (now Markdown links), agent runs'
  `summary.json` / `report.json` (`folder` ".", `workspace_path`, `inputs`;
  `"paths"` says so). The agent's own tool-call arguments stay as sent (a
  record). Absolute paths printed to a terminal or the page stay absolute.
* `Workspace.keep_with_run(folder, since, inputs)`: at the end of every run
  (autorun.prompt; the page's runs in `Runner`), the run folder gets its
  lines of activity.jsonl, `designs/<design>/` for the designs it touched
  (copied as they ended) and `inputs/`; `summary.json` `kept_here`.
* Test: a finished test battery moved to another folder keeps every link.

## v0.46.0 (2026-12-04): verify an agent program from the page

The owner: can an agent be verified via the UI?

* **Verify...** on the AI agents tab runs `rhythmock agent verify -a NAME
  --record` in the background (`ui.start_verify`; GET/POST
  `/api/assistants/verify`, POST `/verify/stop`; log in
  `USER-DATA/agents/verify/`), shows its progress, checks and result, and
  reloads the list (the "untested" label goes).
* `agent_pause.py`: while it runs and the page's own process serves the fixed
  address (`agent_pause.serving_port`, set by server.main), the MCP wrapper
  refuses every agent tool call with the reason, logs it and counts it (a call
  there means the program ignored its run's own address). The page's own Run
  and Test wait meanwhile. `agent verify --page-paused` (hidden) skips the
  "stop the page first" refusal.
* A pass is kept in `USER-DATA/agents/verified.toml` (`A.record_verification`,
  read by `load()` for entries without their own `verified`), not written into
  the agent lists: it survives "Back to the default list" and updates of the
  default list. `_record_verified` is gone.

Tests: test_agent_pause.py; `test_an_agent_program_is_verified_from_the_page`
(real browser, with the pause); the verify test checks the new record.

## v0.45.0 (2026-12-04): test battery runs at the same time, CPU time per run, each run's own address

The owner: a setting for how many runs at the same time; the CPU time of each
run with the CPU model; and can the other programs not get their own address
per run?

* `run_battery(..., parallel=N)` (`--parallel`, the page's "runs at the same
  time"): a thread pool. Programs at the fixed address take turns (one lock);
  others get `--mcp-port 9100 + 20 * slot`; grading under one lock. A stop sets
  an event: running runs get time to stop (SIGINT again after 30 s, killed
  after 120 s), none is graded, nothing new starts.
* CPU time: `_wait_and_count()` reaps the run with `os.wait4`, whose account
  includes every process the run waited for (agent program, rhythmock's server,
  Yosys, ngspice, KLayout); `cpu_seconds` and user/system in result.json.
  `computer()` (CPU model from /proc/cpuinfo or sysctl, cores, system) in
  battery.json settings and every result; columns in both tables; cpu.png.
* Each run's own address: entries may have `files` (written into the agent's
  working folder before each run) and `env`, with `{mcp_url}`.
  `assistants.per_run_address()`. `fixed_address()` stays true for a program
  connected once until it is `verified`. `agent verify` refuses while 8765 is in
  use for such a program and uses 8766, so a program ignoring the run's address
  fails. Default list: Codex `-c mcp_servers.rhythmock.url=...` and
  `default_tools_approval_mode="approve"`; Gemini `.gemini/settings.json`;
  Antigravity `.agents/mcp_config.json`; OpenCode `opencode.json` and
  `--standalone` (its background service would not read the run's folder);
  Copilot `.mcp.json` and GITHUB_COPILOT_PROMPT_MODE_WORKSPACE_MCP. From their
  documentation (2026-12-04); OpenCode's file checked to be read. None
  verified by a real run yet.

## v0.44.1 (2026-12-04): an agent run's server never outlives the run

Found when the owner's `pixi run ui` could not start: port 8765 was held by
the server of a test run that had been stopped while starting up (it runs in
a process group of its own, so only the run's own end stopped it). Now:
`autorun.prompt` registers `_stop(server)` with atexit; `rhythmock agent
prompt|verify` turn a SIGTERM into a Ctrl+C (the page's second Stop); and the
server, started with `--exit-with-parent`, ends itself within a second when
the run that started it is gone (also when killed outright). Tests:
`test_a_run_s_server_does_not_outlive_the_run_that_started_it`, and the
stop test checks that nothing of the stopped runs is left running.

## v0.44.0 (2026-12-04): the test battery for several agent programs, and from the page

The owner: run the whole test battery for specific models via specific agent
programs, with a script or from the page; and "battery" alone is a confusing
name.

* **Renamed** to the test battery: `pixi run test-battery`, cases in
  `rhythmock/test-battery/`, `docs/TEST_BATTERY.md`, results in
  `USER-DATA/test-battery/` (the owner's pilot moved there), code in
  `testbattery.py` and `tools/run_test_battery.py`, tests
  `test_testbattery_*.py`. The results folder's own `battery.json` kept its name.
* **Several programs in one test battery**: `--use "PROGRAM: MODELS @ EFFORTS"`
  (repeatable; `parse_use`, `plan`). `combinations(..., assistant=)` puts the
  program in the run's name; without one the old names stay. battery.json keeps
  the whole plan (`saved_plan()` reads it, and old ones by their run names).
  `check_programs()` names programs that cannot run before anything starts.
  Both results tables have an agent column.
* **The page**: AI agents tab, "Test battery". Endpoints `/api/testbattery`
  (cases, test batteries), `/runs` (progress), POST `/plan`, `/start`,
  `/resume`, `/stop`; in test_parity as page-and-command-line only. `start()`
  runs the same script in the background (`start_new_session`, output in
  `test-battery.log`, pid in `process.json`); Stop sends SIGINT to its process
  group (a second Stop SIGTERM). The page's agent list is passed on, also when
  carrying on.
* **Stopping**: `run_one` waits up to 90 s for a stopped agent run to write its
  report; `run_battery` writes RESULTS.md in a `finally`; the script says how to
  carry on (exit 130). A run stopped half-way is moved to `stopped/` and run
  afresh when carried on.
* **Charts** (the owner's "bonus points"): `testbattery_charts.write_charts()`
  (matplotlib, a new dependency in pyproject; THIRD_PARTY.md) draws
  `charts/outcomes.png`, `cases.png`, `minutes.png`, `tokens.png` whenever
  `write_results` runs (a failure only leaves a note in RESULTS.md). Status
  colours with words or numbers on every mark. `where_text()` lists where
  everything is; printed at the end and after a stop, shown on the page with the
  charts (`/api/testbattery/chart`, PNGs in charts/ only).
* **Guard** (`assistants.fixed_address()`, in `autorun.prompt`): a program
  connected once at the fixed address (its `setup` names `{mcp_url}`, its
  command does not) is refused a run while that address is in use, normally
  by the page: it would have worked on the page's open workspace. So Codex,
  Antigravity, OpenCode and Copilot test batteries run from a terminal with the
  page stopped. Giving them the address per run (e.g. Codex `-c
  mcp_servers.rhythmock.url=...`) would lift this; not done (unchecked
  against the programs).

Tests: test_testbattery_run.py (several programs, the plan, resume of old and
new, programs that cannot run, background start/progress, stop and carry on,
the page in a real browser), test_agent_run.py (the guard), test_parity.py.

## v0.43.0 (2026-12-02): a default agent list, and agents set up from the page

The owner: the agent template should simply be the default configuration
(nothing worked until it was copied by hand), and a new agent should be set
up from within the browser.

* `USER-DATA/agents/assistants.example.toml` is now `assistants.default.toml`
  (committed, replaced on updates). `userdata.assistants_file()`: the
  owner's own `assistants.toml` if it exists (a pre-v0.20.0 one in the
  current folder too), else the default list. `assistants_own()`,
  `assistants_default()`. The owner's own file on the development machine had
  the same entries as the default (comments aside).
* `assistants.py`: `entry_toml(fields)` (name, command as typed, output,
  model_option, models, effort_option, efforts, check, setup, install),
  `add_entry()`, `save_list()` (checks a whole list with `load()` first; the
  one before is kept as `assistants.toml.bak`), `reset_list()` (the own list
  becomes `.bak`). Saving always writes the owner's own list, starting from
  the default one.
* Page (AI agents tab): **Add an agent...** (a form), **Edit the list...**
  (the whole list in a box), **Back to the default list**; a line says which
  list is in use. Endpoints `/api/assistants/list` (GET: the text; POST:
  save), `/api/assistants/add`, `/api/assistants/reset`. The page looks the
  list up on every request (`apath()`), so a change counts at once.
* Command line: `rhythmock assistants add --name ... --command "..."
  [--output ... --model-option=--model --models a,b --effort-option=--effort
  --efforts low,high --setup ... --install ...] | reset | path` (and `check`,
  the default).
* Tests: in `tests/test_assistants.py` (with a browser test of the form, the
  editor and the reset).

## v0.42.0 (2026-12-02): moving the project folder needs no maintenance

The owner moved the project to another folder: the pixi environments refused
to run ("Environments are non-relocatable"), and the FasterCap and Magic builds
pointed at the old folder (12 tests failed). Their requirement: no maintenance
when the project is moved; it should stay fixed.

* `.pixi/config.toml` (committed; the rest of `.pixi/` is still ignored):
  `detached-environments = true`. Environments live in
  `~/.cache/rattler/cache/envs/rhythmock-<number from the path>/`; after a move
  pixi makes new ones by itself on the next `pixi run` (`.pixi/envs` is then a
  link to them). Copies for old locations stay there until deleted by hand.
* `builds.py`: before FasterCap or Magic is used it is started; if it no
  longer starts it is rebuilt once with its pixi task, automatically, with a
  message and a log in `.pixi/<task>.log` (`RHYTHMOCK_NO_AUTO_BUILD=1` turns
  this off). `build_from_source.start_afresh_if_moved()`: a build folder set
  up in another place is started afresh (CMake refused the moved one);
  `built-in.txt` records where a build was made.
* Magic gets `CAD_ROOT` = its own `inst/lib` at run time, so a moved build
  finds its files without a rebuild.
* A workspace's remembered assistants.toml is stored relative to USER-DATA.
* Tried: here, FasterCap rebuilt itself (its old build environment was gone)
  and its tests pass; a copy of the whole project in another folder ran 39
  tests (FasterCap, Magic, DRC) with no manual step: pixi made its
  environment by itself, and FasterCap and Magic ran without a rebuild.
* Tests: `tests/test_builds.py`.

## v0.41.0 (2026-12-02): Antigravity CLI's output is read; an entry for it

Another user ran Antigravity 1.5.20 (the program that replaced Gemini CLI)
with an entry of their own and the generic `json-lines` reader. The run itself
worked (a whole design, every stage passing, tokens counted), but `agent
verify` failed: "0 of 19 rhythmock calls" seen in its output, and the agent's
last words were raw JSON. Antigravity's stream nests everything in
`step_update` events (`text_delta` pieces, `tool_info`), which the generic
reader does not look into. The owner: fix it.

* `agentlog.py`: reader `antigravity-stream-json` (text joined per step and told
  when the step is DONE; a tool step gives a call and its result or error; the
  `result` record's usage, or the steps' usage added up when a run is
  stopped). `_mcp_tool_name()` accepts the usual forms of an MCP tool's name.
  Follows the headless documentation and the real lines of that report;
  unverified until a run with it passes `agent verify`.
* `assistants.py`: model lists with a description per line (`agy models`).
* An Antigravity entry in the example and the owner's assistants.toml: `agy -p
  ... --output-format stream-json`, `--model`, `--effort`; connection and
  permissions explained in its comment (its option that approves every action
  is deliberately not used).
* For the other user: replace their entry with this one (or set `output =
  "antigravity-stream-json"` with `--output-format stream-json` in its
  command), run `rhythmock agent verify -a Antigravity --record`, and if it
  fails, the run's `verbose-log.jsonl` shows the raw lines to adjust the
  reader with.
* Also found on 2026-12-02: the project had been moved to
  `~/Documents/ClaudeTooling/mock-environment-files/`, which broke the pixi
  environments and the FasterCap and Magic builds: fixed for good in v0.42.0.

## v0.40.0 (2026-11-30): models and effort levels for the other agent programs

The owner asked for a solution for other AI providers, from their
documentation. What each program's documentation says, with sources, is in
`docs/TESTING_AGENTS.md` ("Models and effort levels, per program").

* assistants.toml entries may give `efforts` (the menu's levels) and
  `effort_in_model` (OpenCode: `"#{effort}"` is added to the model's name).
  `autorun.with_model_and_effort()` applies both for the page, `agent prompt`
  and the test battery. `assistants.efforts()`; `/api/assistant/models` carries the
  levels too; the page has an effort menu beside the model menu (disabled for a
  program without one). A web run's summary keeps its effort and command.
* Entries (example and the owner's file): Claude Code efforts; Codex
  `models_command = codex debug models` (one name per line or JSON, both
  read), `-c model_reasoning_effort="..."`; Gemini aliases auto, pro, flash,
  flash-lite, no effort (its docs say Gemini CLI was replaced by Antigravity
  CLI on 2026-06-18; no entry for that yet); Copilot `auto`, `--effort`;
  OpenCode `#level`.
* Checked here: OpenCode with a free model: `#high` gives "Variant
  unavailable for opencode/big-pickle: high", without a level it answers. Codex,
  Gemini CLI and Copilot CLI are not installed: unconfirmed.
* Tests: in `tests/test_assistants.py`.

## v0.39.0 (2026-11-30): the agent's model is chosen from a menu

The owner asked for a dropdown in place of the model text box, for Claude and
other programs where possible.

* assistants.toml entries may list `models = [...]` and/or name a
  `models_command` that prints them one per line (OpenCode: `opencode models`;
  asked at most every 10 minutes). `assistants.models(entry)`; the page asks
  `/api/assistant/models?name=`; `rhythmock agent models [-a NAME]` prints the
  same.
* The page's model box is a menu: (its default), the listed models, "other..."
  with a box for any name. Disabled for an entry without model_args.
* Claude Code: fable, opus, sonnet, haiku, each checked with a one-word run on
  2026-11-30 (opus, sonnet, haiku answered; fable is a valid name but the
  account's Fable limit was reached then). Codex, Gemini and Copilot are not
  installed here: no list; "other..." still works. The owner's own
  assistants.toml got the same `models` and `models_command` lines.
* Tests: in `tests/test_assistants.py`.

## v0.38.0 (2026-11-30): the Verilog test battery, a layout-vs-Verilog proof, and a runner for agents

The owner asked for (A) Verilog modules from trivial to a decent ALU, with
testbenches, in categories that can be run alone; (B) a reliable, ideally
definitive check that a layout does what a Verilog file says, its settings in
the page, the command line and the MCP tools; (C) a way to run an agent on the
cases with chosen models, effort levels and limits, with a log and summary per
run and a table over all. Everything is explained for the owner in
`rhythmock/docs/TEST_BATTERY.md`.

* **A.** `rhythmock/test-battery/cases/<category>/<name>/` (design.v, tb.v,
  case.toml): 28 cases, 1-trivial to 4-larger (inverter to an 8-bit ALU and a
  6-bit multiplier, 1 to 168 cells). Each testbench passes on its design and
  catches a deliberately broken copy; each design synthesizes
  (`tests/test_testbattery_cases.py`). `rhythmock.testbattery.cases(select)`.
* **B.** `verify_against_verilog` (API, MCP tool, Check tab, `rhythmock tool`):
  Yosys proves the schematic equal to the Verilog (`miter` + `sat`; with memory
  by induction from one reset cycle, `sat -tempinduct`), LVS ties the layout to
  the schematic, and the layout in SPICE on vectors whose expected values come
  from the Verilog (Icarus) is a second opinion. `equivalence.py` only writes
  Yosys's script and reads its verdict (the owner: no proof code of our own).
  26 of 28 cases are proven in under a second each; accum8 and counter8 end
  "bounded" (no difference within 20 cycles; 60 tried): the induction does not
  close although their flip-flops match one to one. Not chased further. Needs a
  schematic of library cells (so FreePDK45, not GF180MCU yet), one clock and a
  synchronous reset. The design summary shows the last verdict.
* **C1.** `agent prompt -e LEVEL --max-tokens N --max-calls N --no-helpers`
  (`effort_args` in assistants.toml; Claude Code: `--effort`; the owner's own
  assistants.toml got that line). summary.json records the effort, limits,
  whether a limit stopped the run, the token count, and the exact command.
* **C2.** `pixi run test-battery` (`tools/run_test_battery.py`, logic in `testbattery.py`): each
  combination is a subprocess `agent prompt` in its own workspace under
  `USER-DATA/test-battery/<time>-<name>/runs/<key>/`, graded by `grade()` against the
  case's original design.v; `SUMMARY.md` per run, `RESULTS.md` + `results.json`
  over all, with column definitions and the helpers on/off explanation.
  `--resume`, `--dry-run`. One run at a time.
* **Pilot (real agent, 2026-11-30):** Claude Code, sonnet, effort low, nand2 and
  dff_rst, helpers on and off: 4 of 4 correct. With helpers about 0.5 min and
  220-230k tokens each; dff_rst without helpers 1.3 min, 557k tokens, 25 tool
  calls. Results in the owner's `USER-DATA/test-battery/20261130-1558-pilot/`.
  Claude Code's own records confirm the model but do not name the effort level;
  hence the exact command is now kept with each run.
* `test_parity.py`: the note on agents starting agents no longer calls it a
  rule; the owner said it may be wanted for large designs.

Tests: three new files (`test_testbattery_cases.py`, `test_testbattery_run.py`,
`test_verify_against_verilog.py`), and more in `test_agent_run.py` and
`test_ui_browser.py`; the total is in README.md.

## v0.37.0 (2026-11-30): earlier versions of a design's Verilog can be put back

The owner: if the Verilog is edited, there must be a way back to how it was
when the design was made.

* `synthesize` keeps every text it is given in `<design>/verilog_versions/`
  (`001.v`, ... and `index.json`: who, when, top, parameters, checksum). The
  same text with the same top and parameters as the latest version is not
  stored again. Versions are never undone or removed; going back to an old
  text is a new version.
* Verilog kept before this version (`source.v` alone, like the owner's
  counter4) is listed as version 1 with a note, and written into the
  versions folder at the next synthesis. Reading never writes.
* `verilog_get(design, version=N)` returns version N; without it the answer
  lists the versions and says which one is kept now (`version`).
* The page: "earlier versions" under the Verilog box (shown from two
  versions on), **Put this version in the box**, then Apply.
* Tests: 4 more in `tests/test_design_verilog.py`, and the browser test of
  the box goes through the versions.

Tests: 374 in the normal environment, 24 in the `extract` environment.

## v0.36.0 (2026-11-30): the open design's Verilog on the Design tab, editable

The owner opened counter4, saw the empty "New design" box and took it for the
design's missing Verilog: the page showed a design's Verilog nowhere. Asked
whether it should be shown read-only, they asked why anyone would want that.

* **Design tab, first section: "Verilog of this design"** (`#dvcard`, the
  `dv...` functions in `ui.py`). The text, the top module and the parameters
  come with the state (`state.verilog`). **Apply** calls `synthesize` after a
  question that says what happens to the layout (it starts over unless "keep
  the layout" is ticked) and that Undo brings schematic and layout back.
* **Typing is never overwritten:** the boxes are refilled from the workspace
  only while they hold no edits. If the kept text changes underneath (an
  agent, another window), the note says so; Discard shows the kept text.
* **`verilog_get(design)`** (API and MCP tool, so agents have the same):
  `kept`, `source`, `top`, `parameters`, `schematic_built_from_it`.
  `synthesize` now writes `verilog_sha256` into the schematic's `source`; it
  travels with the schematic through undo, so the page can say when the kept
  text is no longer what the schematic was built from. The Verilog file
  itself (`source.v`) is not part of the undo history: an Undo takes the
  schematic back and leaves the text, with that note.
* Designs synthesized before this version have no checksum:
  `schematic_built_from_it` is null and the page says only "Kept with the
  design". Designs from before 2026-11-21 have no `source.v` at all.
* **The owner's own counter4** (default workspace, made 2026-11-20) had none;
  it was given `rhythmock/examples/counter4.v`, after checking that the
  example synthesizes to the same schematic. That is in `USER-DATA/`, not in
  git.
* Tests: `tests/test_design_verilog.py` (7) and
  `test_the_open_designs_verilog_is_shown_and_can_be_changed` in
  `tests/test_ui_browser.py`.

Tests: 370 in the normal environment, 24 in the `extract` environment.

## v0.35.0 (2026-11-30): the Layers list shows which layers the design uses

The owner asked for an indicator in the layer-visibility list: how many
rectangles each layer has, ideally also how many of them are on screen, so
that the layers that matter for a design stand out from the empty ones.

* **On the page:** each row of the Layers list ends in "in view / chip"
  (`.luse`; `showUse()` in `ui.py`); a layer with nothing is greyed with a
  dash (`label.unused`). Large numbers are shortened (1.2k), the row's
  tooltip has them in full. The panel is 28 px wider.
* **Where the numbers come from:** `Layout.shape_counts(bbox)` counts the
  shapes as drawn per layer name (rectangles, polygons, paths; placed cells
  opened up, vias included, all purposes together; labels not counted),
  with KLayout doing the counting. The whole-design count is cached with the
  layout. `/img` sends `X-Layers: {layer: [in view, whole]}` for exactly the
  area the picture shows (`Session.layer_use`), so no extra request is made
  and the numbers cannot disagree with the picture.
* **Agents** get the same from `layout_query`: `shapes_per_layer`, and
  `shapes_per_layer_in_bbox` when a region is given (the owner's rule that
  the page and the MCP tools offer the same).
* "In view" is by a shape's bounding box reaching into the view; a layer
  that has only labels on it counts as unused.
* Tests: `tests/test_layer_use.py` (6), and
  `test_the_layer_list_says_which_layers_the_design_uses` in
  `tests/test_ui_browser.py`.

**Also decided on 2026-11-30:** no changes to the capacitance model or the
solvers for now (`docs/BACKLOG.md`, B12, on hold). The owner does not want
the project buried in technical detail away from its main problem; proposing
that work again when it becomes relevant is fine.

Tests: 362 in the normal environment, 24 in the `extract` environment.

## v0.34.0 (2026-11-27): Magic itself runs here; it agrees with rhythmock and has the same gaps

The owner asked what "not reliable enough" meant for FasterCap and whether
another open extractor is more reliable, and said plainly that Magic may be
downloaded (earlier refusals came from the automatic permission check, not
from them). Magic is the long-established open extractor and the one whose
model rhythmock follows; until now "agrees with Magic" rested on kpex's
reimplementation of it.

* **`pixi run build-magic`** builds Magic 8.3.709 from source into
  `.pixi/magic` (pixi environment `magic-build`, about 1 GB; Linux; not from
  a folder with a space in its path, same stop as FasterCap's). The packaged
  Magic (8.3.465 on the conda channel litex-hub, 2024) is too old: the kit's
  current technology file asks for 8.3.693. The technology file
  (`.pixi/magic/tech/gf180mcuC.tech`) is made from open_pdks' sources at the
  commit pdk.toml's values came from (2fdf40d5), checked by checksums; one
  variant is picked out by `select_variant()` in `tools/magic/build.py`, our
  own small version of open_pdks' preprocessor (no downloaded script runs).
  Variants C and D (0.9 and 1.1 um top metal) have the same capacitance rules.
* **`rhythmock.magic`**: `program()`, `technology(name)`, and
  `capacitances(gds, cell, technology_file)`, which has Magic read a GDS
  file, extract it flat and returns its capacitors. The commands are those
  kpex gives Magic. Nothing in rhythmock's own extraction runs Magic.
* **Result 1: rhythmock applies Magic's model as Magic does.** On the seven
  layouts every net's whole capacitance is within 3.8 % of Magic's
  (`test_capacitance_agrees_with_magic`, 4 % allowed), and what a wire adds
  is the same to three digits (table). Two small differences, both where
  rhythmock and kpex agree with each other and Magic gives less: 0.01 to
  0.02 fF between nets at the transistors (input to output 0.086 against
  0.104 fF), and 7 % in the Metal2-alongside arrangement. Not looked into
  further: both are far smaller than the model's own gap there.
* **Result 2: Magic has the same two gaps against the field solver**, so
  they are the model's, not rhythmock's: wires alongside on neighbouring
  layers 0.45 fF against 1.45 fF (a strict expected failure for Magic too),
  side by side at 1 um 1.68 against 1.86 fF.
* **So no open extractor found is more reliable than what rhythmock has.**
  The rule-based ones (Magic, kpex's 2.5D engine, and by its design OpenRCX
  in OpenROAD, which is for routed digital blocks) share the model; the field
  solvers (FasterCap, FastCap, Caplet on top of FastCap) share the mesh
  question of `docs/LIMITATIONS.md`. No published comparison of any of them
  with Calibre or StarRC was found (web search, 2026-11-27). The next step
  is unchanged: correct the rule model for the two arrangements (B12).

| change | what | rhythmock | Magic | kpex 2.5D | FasterCap |
|---|---|---|---|---|---|
| 100 um input wire | input, all | 8.91 | 8.91 | 8.91 | 8.57 |
| output wire beside the input, 0.3 um | between them | 5.14 | 5.14 | 5.14 | 5.05 |
| the same, 1.0 um | between them | 1.67 | 1.68 | 1.68 | 1.86 |
| a floating strip between those | between them | +0.35 | +0.36 | +0.35 | +0.38 |
| Metal2 along (0.8 um beside) and across the input | between them | 0.48 | 0.45 | 0.48 | 1.45 |

**How to run:** `pixi run build-magic` once; then the seven Magic comparisons
are part of `pixi run test`, and `pixi run -e extract test-extract` also
compares Magic with the field solver. The steps the two builds share are in
`tools/build_from_source.py`.

Tests: 355 in the normal environment (7 of them run Magic and 6 FasterCap,
each skipped where its program is not built; 8 check the Magic build's parts
and both builds' stop), 24 in the `extract` environment (2 of them the
expected failure, once for rhythmock and once for Magic).

## v0.33.0 (2026-11-26): FasterCap inside the project; tried as the extractor, kept as the referee

The owner asked for FasterCap to be part of the project through pixi, a hard
stop when its build is tried from a folder with a space in the path, and, if
it truly is the more reliable way to get capacitance, to be used by
rhythmock's own extraction.

* **Inside the project.** `pixi run build-fastercap` builds it into
  `.pixi/fastercap` with the pixi environment `fastercap-build` of the main
  `pixi.toml` (its own environment: the normal one carries no compiler; the
  program runs with that environment's libraries, so it stays).
  `rhythmock.fastercap.program()` finds it; `rhythmock.fastercap.solve()`
  runs it on conductors given as panels. The owner's project folder was
  renamed (`mock-environment-files`) so that the compiler works there.
* **A path with a space** stops the build before anything is downloaded, with
  a boxed message that says to rename the folder
  (`tests/test_fastercap_build.py`). Everything else in rhythmock works in
  such a folder.
* **Is it the more reliable one? For wiring, as a referee: yes. As the
  extractor: not as it stands**, so the rule model stays the only extractor.
  The evidence is in `docs/LIMITATIONS.md` (the field-solver entry) and
  `tests/test_fastercap.py` (a cube and a plate, whose answers are known);
  what an extractor built on it would need is in `docs/BACKLOG.md`, B12.
  In short: its result depends on a mesh setting that its automatic mode
  does not get right on real layouts (12 to 30 % off in trials), at the
  transistors it depends on conventions no solver can decide, and it is
  thousands of times slower.
* **What the trial confirmed about the rule model:** on a plain wire the
  rule model is as good as the solver (the solver's 4 % below it in the
  table further down is mostly the solver's own shortfall at kpex's setting). The
  two real gaps stand, now seen by two separate 3D models: wires alongside
  on neighbouring layers (three times too low) and side by side at 1 um
  (about 12 % too low). Correcting the rule model there is the next step
  (B12).

Tests: 340 in the normal environment (6 of them run FasterCap and are skipped
where it is not built; 3 check the stop), 12 in the `extract` environment.

## v0.32.0 (2026-11-26): the parasitics checked against two other programs

The owner asked for a second opinion on the parasitics without Magic: first
kpex, then FasterCap if it could be made to work. Both now run, each in an
optional setup that leaves the normal install alone.

**How to run** (Linux; the KLayout application must be installed):

    pixi run -e extract test-extract        # kpex: 7 layouts, half a minute
    pixi run build-fastercap                # once: builds FasterCap (about 1.5 GB of tools)
    pixi run -e extract test-extract        # now with FasterCap too: 3 minutes

* **kpex** (GPL-3.0, PyPI, pinned 0.12.0) is in the pixi environment
  `extract`. Its 2.5D engine follows Magic's model with open_pdks' numbers,
  as rhythmock does: agreement shows the shapes are handled the same way, not
  that the numbers are right. It runs KLayout's application for its LVS step
  (conda-forge's KLayout has no Ruby, so the installed one is used; kpex asks
  for 0.30.14 and warns about 0.30.13, which matters for resistance only).
* **FasterCap** (LGPL-2.1, a 3D field solver) has no package.
  `tools/fastercap/build.py` builds version 6.4.0 from source at fixed
  commits into `.pixi/fastercap`, with the build tools of the pixi
  environment `fastercap-build` (its own environment, so the normal one
  carries no compiler). conda's compiler does not work from a folder with a
  space in its path: the build then stops with a message that says to rename
  the folder (the owner's project folder was renamed for this on 2026-11-26).
  `rhythmock.fastercap.program()` finds the program. FasterCap's own 142
  tests pass on that build. kpex drives it.
* A field solver sees the transistors' own capacitance too (the gate beside
  the drain: the inverter's input to output is 0.60 fF there, 0.10 fF in the
  wiring-only extraction), which the transistor models already have. So the
  tests compare what a change to the wiring adds.

**What the first comparison with kpex found, all fixed:**
* A wire's fringe to the substrate was counted in full with a neighbour close
  by (+12-20 %). Now Magic's fringe model: `parasitic_capacitance.py`.
* Wires on two layers beside each other, and drain/source metal beside the
  gate poly, had almost no coupling. Same fix; `fringe_up` values in pdk.toml.
* Floating metal held no capacitance (-40 % for two wires with a floating
  strip between). Found in `parasitic_wiring.py`; its node is removed
  exactly in `parasitics.py`.
* Contacts on p+ diffusion: 5.2 ohm (was 6.3 for both types).

**Results** (fF; what the change adds):

| change | what | rhythmock | kpex 2.5D | FasterCap |
|---|---|---|---|---|
| 100 um input wire | input, all | 8.91 | 8.91 | 8.57 |
| 300 um output wire | output, all | 27.00 | 27.00 | 25.75 |
| output wire beside the input, 0.3 um | between them | 5.14 | 5.14 | 5.05 |
| the same, 1.0 um | between them | 1.67 | 1.68 | 1.86 |
| a floating strip between those | between them | +0.35 | +0.35 | +0.38 |
| Metal2 along (0.8 um beside) and across the input | between them | 0.48 | 0.48 | 1.45 |

The last row is a limit of the rule-based model, shared with kpex's 2.5D
engine and so with Magic (`docs/LIMITATIONS.md`, `docs/BACKLOG.md` B12); the
same at 1 % and 5 % solver tolerance. It is a strict expected failure in the
tests.

**Also checked:** rhythmock's netlists are the same with KLayout 0.30.13 and
0.30.14 (kpex's warning about lost terminal shapes does not touch these
layouts). kpex's wire resistors equal rhythmock's to six digits: both use
KLayout's extractor, so that is no independent check. kpex has 5.9 ohm per
poly contact; open_pdks, rhythmock's source, says 8.

**Tests changed on purpose** (reasons in the commits): the crossing test (its
Metal2 ran beside the input, which now couples), the shield test (floating
metal now couples the wires through it, more than without it), the neighbour
test (a wire of the output instead of a floating strip).

## v0.31.0 (2026-11-25): validated against the kit's own tools; code cleaned up

The owner asked for another pass: validate and test as much as possible, then
clean the code up for modularity, clarity and readability.

**Validation, each now a test:**
* The GF180MCU kit's own LVS deck agrees with rhythmock on the inverter
  (transistor types, W, L, and the junction areas and perimeters given to the
  model) and fails where rhythmock fails (gate wire missing).
* The hand-written GF180MCU technology file agrees with the kit's DRC deck,
  case by case at, under and over each limit: width, spacing and area of
  Metal1-3, via size/spacing/enclosure, contact size/spacing, 90 random cases
  (`test_crosscheck_gf180.py`).
* 40 sizes of the kit's transistors (3.3/5/6 V, fingers, taps, guard rings)
  measure as their parameters say. Some of the kit's own cells break its deck
  (drawn by the kit's program alone too), listed in the kit's README.
* Resistance shows in timing: a 200 um poly feed (5.2 kohm) adds 64 ps,
  against about 75 ps by hand.
* A comparison with other extractors followed in v0.32.0 (kpex and FasterCap,
  not Magic).

**Bugs found and fixed:** DRC counted faults inside unmodified cells for the
deck but not for the tech-file rules in a layout of nothing but cells (the
first fix set aside everything in layouts with no cells; the new cross-check
caught that); a wire's capacitance went to one network node instead of being
shared over its ends; netlist node numbers changed from run to run; the agent
runner crashed (NameError) when no AI program was listed.

**Clean-up** (behaviour unchanged, each checked against saved results):
* parasitics split by purpose into `parasitic_values.py`, `parasitic_wiring.py`,
  `parasitic_resistance.py`, `parasitic_capacitance.py` and `parasitics.py`
  (36 saved netlists: the same circuits);
* `doctor.check` one function per area (identical answers for three kits);
* `cli.main`: `_parser()` and a function per larger command (identical --help);
* `lvs.run_lvs` and `lvs_devices.extract_devices` in named steps (identical
  LVS answers on 9 layouts); one `unionfind.py` instead of two copies;
* `devicelimits.scan_models` as a small reader class (identical results on
  five kits); `celldevices.guard` split by its two jobs; four steps lifted out
  of the agent runner.
* Left as they are on purpose: the router, placer, DRC rule interpreter, file
  parsers and the web server's handler are long because they are algorithms or
  parsers; they are covered by tests, and splitting them would risk much for
  little. The tool list in `tools.py` is long but one declaration per tool.
* qucsator (the Qucs engine, not the Qucs-S program) was looked at and not
  added: see v0.30.0.

## v0.30.0 (2026-11-25): all relevant parasitics, each switchable

The owner asked for every relevant parasitic in simulations of the layout,
each one switchable. Until now there was one capacitor to ground per net.

* `parasitics.py`: wire resistance (a resistor network per net from KLayout's
  `klayout.pex` extractor, between each gate, the contacts on each
  source/drain diffusion and the port label), contact and via resistance,
  capacitance to the substrate where no lower wiring shields it, coupling
  between nets (overlap: area and edge; side by side: value / (spacing +
  offset), shielded by any shape between), junctions (AS/AD/PS/PD to the
  model). Switched off, coupling goes to ground. Capacitances attach to the
  nearest node of the resistor network.
* Switch `parasitics` = true / false / list of `wire_r, via_r, ground_c,
  coupling_c, junction_c` in `simulate`, `simulate_logic`, `spice_netlist`
  (API, MCP tools), `rhythmock sim --parasitics`, five boxes in the web page.
  Answers carry a `parasitics` summary; `pdk_info` and doctor say which kinds
  the kit has values for and where they came from.
* Values: `pdk.toml [parasitics]`, then the technology file's
  `techLayerProperties` (now read; FreePDK45 has 142 entries, in aF judging by
  their size), then the LEF (a cut layer's RESISTANCE is now read). GF180MCU
  has a complete set in its pdk.toml, from open_pdks' extraction table for
  Magic (Apache 2.0; capacitances from the foundry document PDS_035_03); its
  sheet resistances agree with the kit's own model file. FreePDK45's files
  have no side-by-side coupling and no poly capacitance to the substrate:
  reported, not invented.
* Checked against hand calculations (`tests/test_parasitics.py`): 50 um of
  Metal1 = 50/0.34 x 0.09 ohm; 8 ohm per poly contact; two diffusion contacts
  in parallel; area + edge to ground; Metal2 crossing Metal1 and poly;
  side by side at 0.3 and 1.0 um; a shield covering 40 of 50 um; coupling
  switched off = the same capacitance to ground; an inverter with a 300 um
  output wire is more than twice as slow. Not compared with another
  extractor. Writing the tests caught three faults in the first draft: each
  side-by-side pair counted half, a shield cancelled a whole pair instead of
  the length behind it, and (in the tests themselves) a label placed so that
  the added wire was a dead end.
* **qucsator not added (the owner left the choice open, 2026-11-25; the
  question was about the engine, not the Qucs-S program).** qucsator and its
  maintained successor qucsator-rf (GPL-2.0, github.com/ra3xdh/qucsator_rf)
  are their own, non-SPICE simulators for RF work: S-parameters, harmonic
  balance, noise, transmission lines and microstrip. Their only MOSFET models
  are the classic Shichman-Hodges one (`src/components/devices/mosfet.cpp`,
  Meyer capacitances) and EKV 2.6 in Verilog-A; there is no BSIM or PSP.
  The kits' transistors are BSIM4 (FreePDK45 and GF180MCU: level 54, GF180MCU
  version 4.5) and PSP 103.6 (IHP SG13G2). qucsator could therefore only
  simulate them with a textbook model in place of the kit's measured one,
  the very thing parametric cells and kit models exist to avoid. It is not
  packaged on conda-forge or Ubuntu either. If RF analyses are ever wanted,
  ngspice has S-parameter analysis and Xyce has harmonic balance, both with
  the kits' own models (GF180MCU ships ngspice and Xyce models).

## v0.29.0 (2026-11-25): a real kit with parametric cells (GF180MCU), in the repository

The owner allowed running a real kit's cell program (after its code was read:
it only draws shapes with KLayout) and putting open-source kits in the
repository (`.gitignore` names each one; `test_kits.py` checks the licence).

* `USER-DATA/ProcessDesignKit/gf180mcu/`: the kit's cells, models and KLayout
  DRC deck, unmodified (`THIRD_PARTY.md`); `technology/gf180mcu.tf` written
  from the deck's layer numbers and rule values (each rule names its source);
  `pdk.toml` runs the deck with its option C settings (5 metal layers).
* An inverter of the kit's own nmos and pmos passes the kit's full DRC deck,
  transistor-level LVS and simulation with the kit's models
  (`tests/test_gf180mcu.py`, deck verdicts recorded).
* **Found with the real kit, all fixed:**
  * cell-level LVS never compared parametric cells (they are schematic
    devices, not library cells) yet reported their terminal metal as
    "internal" and the poly wired to a bare gate as a change. It now says
    `devices_not_compared` and leaves parametric cells to transistor level.
    The old test that should have caught it asserted `... or True`.
  * transistor LVS listed "device class mismatch" for transistor types the
    design does not use;
  * a yes/no cell parameter declared with default 0 (KLayout accepts it) was
    refused;
  * ngspice cuts a `.lib` path at its first space, quoted or not: the
    owner's folder has spaces. The deck now reaches such a kit through a
    link with no spaces;
  * doctor waited up to 2 minutes per slow cell (five of the kit's cells take
    longer than 20 s with their defaults); it now gives each 20 s and names
    the slow ones; it also names decks that pdk.toml runs;
  * pictures showed another kit's diffusion, poly and implants as gray
    outlines: colours now follow the layer's role.
* `[pcells] env`: environment variables for a kit's program.
* The kit's DRC deck finds rules the technology file cannot hold (end-of-line
  metal over contacts): a test keeps that.
* Not done: the kit's resistor, diode, capacitor cells as schematic devices;
  its standard cell libraries (other repositories), so no synthesis or
  routing of logic with this kit yet.

## v0.28.0 (2026-11-25): parametric cells

* `pcells.py` / `pcell_worker.py`: a kit's KLayout Python cells, run in a
  process of their own; every variant is checked (allowed, not silently
  corrected, inside the model's ranges, transistors measured in its shapes).
  Placed as `inst` objects with `pcell: {cell, params, shape}`; only the
  parameters can change; `layout_flatten` is the owner's. Schematic
  `add_pcell` / `set_params`; LVS on parameters and shapes; import and export;
  `[pcells] only`. Web UI panel and parameter editor.
* Transistor types (`[[lvs.devices.mos]]`), models wrapped in subcircuits,
  `size_unit`, fingers.
* **Found by trying:** KLayout reports a PCell's *uncorrected* parameters, so
  its correction is run explicitly; 0.6000000000000001 read from a file made a
  cell draw an extra contact row (parameters are rounded).
* **Found with a kit's models:** a kit that declares a subcircuit's
  parameters in its body had W and L dropped from the netlist without a word
  (every size simulated alike). Fixed; leaving W or L out is an error now.
* Simulation checked on two freely available kits, scratch copies, models
  only: (1) 24 sizes, 96 bias points against the kit's published HSPICE
  reference: ratio 1.0000 at all of them (with its random mismatch off; with it
  on, the kit's default, 90 of 96 within 1 %); (2) a kit with discrete sizes:
  equal to ngspice run directly at 7 sizes (ratio 1.00000), and against
  published **silicon** measurements of one transistor type: 16 sizes, 37
  devices, 148 points, median simulated/measured 1.08, 116 within 20 %. Eight
  further files (one test site) measure about 2 to 3.7 times a single device of their
  size; the reason is unknown; with them: 180 points, 118 within 20 %. The
  difference from silicon is the kit's model and chip-to-chip spread.
* Full suite: see the pull request. **Not verified:** any real kit's
  parametric-cell program (BACKLOG B11); the SKILL export in Virtuoso.

## v0.27.0 (2026-11-25): devices in placed cells are protected; impossible device sizes refused

* The owner asked whether cells with measured behaviour can be changed. They
  could: `active` drawn over a library cell widened its transistor with DRC
  clean, cell LVS matching, "done"; poly joining two cells was invisible to
  cell LVS too. `celldevices.py` compares each placed cell's device regions
  with and without the drawn shapes; both LVS levels report
  `cell_device_changed`; `Layout._guard_devices` refuses such edits (add,
  modify, move, place; not imports, which list them, with
  `cells_replaced_that_differed`). `layout_modify` refuses unknown fields.
* `devicelimits.py`: sizes and models of schematic devices (edit, netlist and
  JSON import; LVS for older saved designs), limits from pdk.toml
  `[devices.*]`, model-file ranges, or the kit's minWidth rules;
  `outside_model_range` in simulations; `pdk_info.devices.limits`.
* Verified: tests written first; the original reproduction through the CLI,
  MCP and the browser. Full suite: 234 passed. Not verified: other kits.

## v0.26.0 (2026-11-23): moving the view, sideways scrolling, layers in chip order

* Right-drag pans (context menu off over the picture); a mostly sideways
  scroll pans instead of zooming (the wheel handler read only deltaY, so a
  sideways swipe zoomed in); the header wraps, html/body clip sideways
  overflow (at ~1100 px the page was 86 px too wide).
* `Pdk.layer_order()` (bottom to top, markers last; `[layers] order`
  override), used by the layer list (top first), the layer menu and
  `pdk_info.layer_stack`.
* Verified: browser tests for panning, sideways scroll, zoom, no page
  overflow at 1000 px, the list's order; unit tests for the order. Full
  suite: 194 passed.

## v0.25.0 (2026-11-23): snapshots and AI runs in the web UI (B9)

* A task from the AI agents tab writes `runs/<time>-web-<words>/` (prompt,
  summary with tokens, full log, verbose log, JSON) like `agent prompt`;
  Test runs leave none. A run is a folder with a `prompt.txt`.
* The workspace panel lists the runs (`Workspace.run_rows()`, also `report
  --all`) with Summary / Full log / Reasoning, and snapshots (take, restore,
  new workspace from one). A restore restarts the process in the same
  workspace; refused where switching is; "anyway" needed when an agent called
  under a minute ago. The page tells restarts apart by `server_started`.
* Verified: tests for all of it (API, browser, a real restart); screenshot
  checked. Full suite: 192 passed.

## v0.24.0 (2026-11-23): web UI: workspaces, kits, AI agents and layers made plain

The owner, using the web UI: not obvious how to give an agent a task or which
agents exist, how to switch or create a workspace, how to create or switch a
kit; layers should be checkboxes on the left.
* Layers: a checkbox list at the far left (natural order, All / None, fold),
  hidden layers kept in the browser; the typed field and the legend are gone.
* Workspaces and kits: the header's folder button opens a panel (open, new or
  copy with a kit, the kit of an empty workspace, kits with Check, new kit).
  Switching restarts the process in place (`restart.py`); refused for stdio
  servers, `--fixed-workspace` (`agent prompt` runs) and during an Assistant
  run. A real server process is restarted in a test.
* AI agents tab (was "Assistant"; "Agent" is now "Activity"): three steps,
  every agent with state / tested / version / Use / what to do, a model
  field, and the other ways (terminal `agent prompt`, connecting a program to
  the MCP address). The header's agent badge opens it.
* Also on 2026-11-23: the `ui` task and the server say "web UI ready" (the
  owner met a one-off minute-long pixi start with nothing on screen).

## v0.23.0 (2026-11-21): warnings for untested agent programs, `agent verify`

The owner wants a WARNING whenever an agent program that is still untested is
used, and a note for future models on how to test the others on the
computers where they are installed.
* `assistants.trust()`: WARNING for an entry without `verified` and for an
  output reader not in `agentlog.VERIFIED_FORMATS`; a Note when the installed
  version's number is not in `verified`. Shown at `agent init`, at the start
  of a run, at the top of summary.txt / report.txt / verbose-log.txt,
  `"untested"` / `"notes"` in summary.json and report.json, `!` in `report
  --all`, `rhythmock assistants`, and the web UI ("(untested)" in the list, a
  card under it and beside a run).
* `agent verify -a NAME [--record]`: a small whole design in a new workspace,
  then six checks (exit, rhythmock calls, done, format read, tool calls seen,
  tokens) and an informational one (reasoning); `--record` writes `verified`
  into the entry. `docs/TESTING_AGENTS.md` is the procedure; BACKLOG B10
  lists the untested programs.
* The Claude Code entry carries `verified = "2.1.330 (Claude Code), 2026-11-21"`.
* Verified: tests for the warnings, an untested run, verify passing and
  recording, verify failing on a format mismatch; browser test sees the
  warnings. Full suite: 180 passed.

## v0.22.0 (2026-11-21): token counts and verbose reasoning logs

The owner wants to compare agents: tokens per run (whole designs and partial
tasks) in the summary and result files, and a verbose log with the agent's
reasoning between its actions, for every AI program.
* `agentlog.py`: `output` per assistants.toml entry; `AgentStream` turns
  lines into events (start, thinking, text, tool_call, tool_result, result,
  note) and normalized tokens. Formats: claude-stream-json (checked in real
  runs of Claude Code 2.1.330), codex-json, gemini-stream-json,
  opencode-json (from their documentation and third-party parsers, not run
  here: their field names may differ by version, and the readers are lenient),
  json-lines (best effort), text.
* `Runner` renders readable lines for the web UI and report.txt; `agent
  prompt` writes `verbose-log.txt/.jsonl` live, tokens in every summary and
  report file, last words = the agent's last text; `report --all|--verbose`.
* Claude Code headless leaves reasoning text out unless
  `--thinking-display summarized` (summaries, as on its screen); the example
  entry has it. The agent now starts in `runs/<run>/agent-workdir/` (a real
  run showed it reading rhythmock's logs in the run folder).
* Verified: 177 tests passed (full suite); two real Haiku runs (AND gate:
  18 turns, 339,411 tokens, $0.0114; OR gate: 535,271 tokens, readable
  reasoning summaries). Seen in those runs: the agent's Claude Code also
  offers the owner's claude.ai connectors (it mentioned docs tools); harmless
  here, but runs are not fully isolated from the account's connectors.

## v0.21.0 (2026-11-21): a kit is its folders

The owner: the labeled folders should be how a kit is stored, not a drop-off
point that needs `pdk scan`. Now:
* `kitlayout.py` finds a kit's files in `technology/`, `design_rules/`,
  `cell_library/`, `device_models/` on every load (`Pdk` calls
  `effective_config`); explicit `[files]` / `[spice] models|model_libs` /
  `[[drc.decks]]` still win and settle open choices; `pdk.toml` is optional
  for a kit in this layout. `pdk scan` is gone; doctor lists the files found.
* The free kit is stored that way too (git mv; licences in
  `reference/licenses/`); its `pdk.toml` has no file paths.
* Verified: 169 tests passed (full suite); exporter test 43 passed; a new kit
  made with `pdk new` and filled by copying files loads, works in a workspace
  and reports open choices.

## v0.20.0 (2026-11-21): USER-DATA/, no other-kit data, pdk new, rhythmock tool

The owner asked for four things: all user data in one `USER-DATA/` folder; no
data about any kit except FreePDK45 in the core files (exceptions:
`VM-PDK-Exporter.py` and its test, `VM-PDK-Exporter.md`, `FILES_TO_COLLECT.md`);
labeled folders for a new kit; a command line that can do a whole design.

* `userdata.py`; `USER-DATA/{workspaces,ProcessDesignKit,agents,kit_records}`.
  The old `./workspace` became the named workspace `default`; `kit_data/` moved
  to `USER-DATA/kit_records/` and is no longer tracked (still in older
  commits). Old places stay git-ignored.
* Core docs say "the real kit" and point to the exception files;
  `test_kits.py::test_no_core_file_names_the_real_kit` reads the names from
  the exporter and fails if any other tracked text file contains them.
* `kits.new` / `kits.scan` (`pdk new`, `pdk scan`; scan was removed in v0.21.0).
* `clitool.py` (`rhythmock tool`); `tests/test_cli_tools.py` does an AND gate
  from Verilog to a done summary with it.
* Verified: 169 tests passed (full suite); exporter test 43 passed; `pdk new`
  and `scan` tried with the free kit's files copied into a new kit (doctor then
  named exactly the settings that cannot be guessed).

## v0.19.0 (2026-11-21): ProcessDesignKit/, one kit per workspace

The owner wants a `ProcessDesignKit/` folder in the project where every
subfolder is one complete kit, only the free kit committed and every other
folder ignored, and to pick the kit for each piece of work.

* `ProcessDesignKit/freepdk45/` (moved from `rhythmock/pdks/freepdk45` with
  `git mv`). Top `.gitignore`: `/ProcessDesignKit/*` except `freepdk45/` and
  `README.md`; `rhythmock/.gitignore` keeps the old `pdks/` and a misplaced
  `rhythmock/ProcessDesignKit/` ignored. This replaces `rhythmock/pdks/private/`
  as the place for the confidential kit; `test_kits.py` checks the rules with
  `git check-ignore`.
* `kits.py`: `list_kits`, `resolve` (name or path), `label` (what
  workspace.json records), `for_workspace` (used by cli, server, autorun),
  `use`, `describe`. `find_default_pdk` is `resolve(default_name())`.
* CLI: `pdk list | show | use KIT`, `workspace new NAME --pdk KIT`; the kit is
  shown by `workspace show` / `list`. The web UI shows the kit's name as before;
  choosing a kit there belongs with backlog B9 (workspaces in the web UI).
* Verified: 162 tests passed (full suite); kit commands tried by hand against
  throwaway kit and workspace folders (a kit linked into the folder, a kit
  without pdk.toml, a mismatching `--pdk`, switching before and after a design).

## v0.18.1 (2026-11-21): workspaces inside the project folder

The owner asked for workspaces in a subdirectory; v0.18.0 put them in a new
`~/rhythmock-workspaces/` instead, and the Assistant tab still used
`~/rhythmock-runs/assistant`. Nothing is created outside the project folder by
default now:
* `workspaces.root()` is `Rhythmock/workspaces/` (git-ignored, found from the
  package's own location since pixi installs it in place; `RHYTHMOCK_WORKSPACES`
  still moves it).
* `workspaces.agent_folder()` (shared by `agent prompt` and the Assistant tab)
  starts an agent in a temporary folder when CLAUDE.md, AGENTS.md etc. are
  above the workspace, which is always true inside the repository; otherwise in
  the workspace's own folder. The Assistant tab's own folder is `runs/web/`.
* Older `~/rhythmock-runs/` folders on a machine are left alone; delete them by
  hand if not wanted.

## v0.18.0 (2026-11-21): named workspaces, snapshots, scriptable agent runs

The owner wants to set up many agents on many tasks (whole designs or one
stage) with plain shell scripts, undo or branch off an agent's work, and find
everything a task produced inside that task's own workspace folder. They
also asked for "report" to be called "summary", and for "report" to mean the
full log.

* `workspaces.py`: named workspaces (in `~/rhythmock-workspaces/` until v0.18.1)
  (`RHYTHMOCK_WORKSPACES`), chosen with `-w NAME`, `workspace load NAME` or
  `RHYTHMOCK_WORKSPACE`; `inputs/`, `runs/`, `snapshots/`; snapshot
  new/list/restore/diverge/delete (restore snapshots the current state first;
  refused under an attached MCP server). `--workspace PATH` is unchanged,
  because the docs use `--workspace ws` for plain folders.
* `autorun.py`: `agent init` (health check, remembered in workspace.json),
  `agent show`, `agent prompt` (snapshot first, every input file named in the
  request, `runs/<run>/report.txt` = full log written live, `summary.txt`,
  `.json` of both). Without a workspace, `agent prompt` makes one: this
  replaces v0.17.0's `rhythmock agent "PROMPT"` and `~/rhythmock-runs/<run>/`.
* `design_report` -> `design_summary` (MCP tool, Session, `rhythmock summary`,
  the Check tab's Summary button); `rhythmock report` prints a run's full log.
* Found by the scripted test: a server stopped with SIGTERM leaves
  `agent_server.json` behind (atexit does not run), so a script's next
  `snapshot restore` was refused; `agent prompt` now removes it.
* SPICE runs keep circuit, waveform data and ngspice log in
  `<design>/sim/spice/`; the activity log keeps 2000 characters of arguments.
* `examples/agent_batch.sh`: three kinds of task in one script (syntax-checked
  only; it spends AI allowance, so it was not run).
* Real run: `workspace new`, `agent init claude -m haiku`, `agent prompt`
  "2-input AND gate, every stage": 0.7 min, 15 calls, every stage passes,
  exit 0; Verilog, testbench and both SPICE runs ended up in the workspace.
* Not done: a web UI for workspaces and snapshots (BACKLOG B9); the agent
  program's own transcript in the full log (Claude Code keeps it in
  `~/.claude/projects/`).

## v0.17.0 (2026-11-21): unattended agent runs and the design report

The owner wants to start rhythmock with an AI and a request in one command,
let it work to the end without permission questions, watch it if they like,
and get a summary of where the design stands at the end.

* `design_report` (Session, MCP tool, Check tab's Report button,
  `rhythmock report`): per design, Verilog / Verilog sim (Icarus) /
  Schematic / Schematic sim (SPICE) / Layout / DRC / LVS / Layout sim
  (SPICE) / Saved / Done, each pass, fail, info or not run. DRC and LVS run
  now; simulations come from `<design>/checks.json`, written by synthesize,
  verilog_simulate, simulate_logic and simulate with a fingerprint of
  schematic.json + layout.json (saving does not change it), so older results
  say "before later changes". `failed` lists the failing stages.
* `autorun.py` / `rhythmock agent`: see rhythmock/README ("Unattended
  runs"). Exit code 0 only if the agent exited 0, every design is done and no
  stage failed; 1 otherwise; 2 setup errors; 130 Ctrl+C.
* Agents now run outside the repository (`~/rhythmock-runs/...`), also from
  the Assistant tab: inside it, Claude Code would read the repository's
  CLAUDE.md (developer notes) as instructions.
* `model_args` in assistants.toml entries (`-m`).
* Web UI: the activity list covers the whole workspace (checkbox: only the
  open design), with the error text.
* Tests: `tests/test_agent_run.py`: a stand-in agent (Python, no AI) drives
  the real MCP server through the flow; report states; browser.
* Real runs (2026-11-21, Claude Code 2.1.330, `-m haiku`, "parametric adder,
  2+2->3"): both finished in 1-2 min with every stage passing and exit code 0.
  The first, without `--setting-sources`, followed the owner's personal
  ~/.claude/CLAUDE.md (suggested git init, wrote a memory note into
  ~/.claude/projects); so the Claude Code entry now has
  `--setting-sources project,local` (personal settings and CLAUDE.md left out,
  login kept; checked). The second run, with it, used only rhythmock's tools.
  Claude Code still keeps each run's transcript in ~/.claude/projects (useful
  for studying the agent; `--no-session-persistence` would turn it off).

## v0.16.0 (2026-11-21): assistant health check, run feedback, owner approval

The owner asked for common providers filled in, a check that they are on the
system, whether agents can ask permission in the app, and whether a refused
permission shows as an error.

* Measured first, Claude Code 2.1.330 against a throwaway server: in
  `--permission-mode manual` without `--allowedTools`, `claude -p` refused
  `layout_add_shapes`, **exited 0**, rhythmock received no call, and only the
  model's wording mentioned it. With `--allowedTools mcp__rhythmock` it
  worked; `--mcp-config` with inline JSON connects it without setup.
* `assistants.example.toml`: Claude Code (tested), Codex, Gemini CLI,
  OpenCode, Copilot CLI (untested; installed here: Claude Code and OpenCode),
  all switched on; new optional fields `check`, `setup`, `install`.
* `assistants.health()` / `health_all()`: installed, starts (`--version`),
  connected (`check` exits 0 and mentions rhythmock, or the command contains
  `{mcp_url}`). Web: Check button, `/api/assistants/check`; terminal:
  `rhythmock assistants`. Test button: a run with `test=True` asks for one
  `list_designs` call and passes only if it reaches the activity log.
* Every run reports the MCP calls logged since it started (read from the end
  of `activity.jsonl` as it was at the start; includes other agents working
  at the same time) and warns on none, on a non-zero exit, and on refusals.
* `approvals.py`: when "ask" is on, MCP calls to tools outside `READ_ONLY`
  wait (asynchronously, in `server._guard_arguments`; the sync wrapper is
  the fallback) for Allow/Deny from the page; files under
  `<workspace>/approvals/`, so it works across processes. Endpoints
  `/api/approvals`, `/api/approvals/answer`, `/api/approvals/settings`;
  no MCP tool on purpose (test_parity says why).
* Not done: in-app answers to the agent programs' *own* permission questions
  (shell, files). Claude Code has a hook for it (`--permission-prompt-tool`),
  and the Agent Client Protocol (ACP) does it for several programs; see
  BACKLOG. Delegation between different assistant programs through rhythmock
  is also not done; sub-agents built into an agent program already share its
  rhythmock connection.
* Tests: `tests/test_approvals.py` (also over a real HTTP MCP server),
  additions to `tests/test_assistants.py`.

## v0.15.0 (2026-11-21): an Assistant tab for any AI agent

The owner wants to ask an AI for help from the web UI while working by hand,
and it must not be tied to one provider.

* `assistants.py`: `assistants.toml` (default: where rhythmock runs;
  `--assistants PATH`; gitignored; template `../assistants.example.toml`)
  lists programs by name and command line. `{prompt}` is replaced by the
  request as ONE argument (no shell); without it the request goes to stdin.
  Context (design, selected object, MCP URL) is prefixed unless switched off.
  One run per web server; output live; stop / `timeout_s` kill the process
  group.
* Web UI: Assistant tab; endpoints `/api/assistants`, `/api/assistant/run`,
  `/api/assistant/ask`, `/api/assistant/stop`. The deliberate parity
  exception (test_parity says why): agents get no "start an agent" tool.
* **Same-site check for the whole web server** (`ui._trusted`): Host must be
  this machine (or the `--host` address) and a browser's Origin /
  Sec-Fetch-Site the page itself. Before this, any web site open in the
  owner's browser could have changed designs through `/api/call`.
* The example commands for Codex, Gemini CLI and OpenCode follow their
  documented non-interactive modes and have not been run with rhythmock;
  neither has Claude Code's.
* Tests: `tests/test_assistants.py` (stand-in assistant; also in a browser).
* Checked: `pixi run test` 142 passed.

## v0.14.0 (2026-11-21): Verilog parameters and testbench simulation

The owner wants an agent to write a parametric Verilog design (their example:
a 4+4-to-5-bit carry-lookahead adder, each width a parameter), simulate it and
synthesize it at chosen widths.

* `synthesize(..., parameters={...})` overrides top-module parameters (Yosys
  `hierarchy -chparam`; names checked, values integer / sized literal /
  plain string). The Verilog is kept as `<design>/source.v`. UI: a
  "parameters" box under New design.
* `verilog_simulate` (`verilog_sim.py`): Icarus Verilog 13 from conda-forge
  through pixi (Linux, Windows, Intel macOS). Testbench plus the design's
  Verilog, run in `<design>/sim/`; output, `$finish`, FAIL / ERROR /
  MISMATCH lines, waveform files; compile errors and timeouts reported. UI:
  "Verilog testbench" in the Simulate tab.
* Trap: iverilog runs its helpers through the shell unquoted and failed
  under a path with spaces; `verilog_sim._base_args` passes `-B` with a
  space-free link (Linux / macOS; Windows untested).
* Not done: gate-level Verilog simulation of the synthesized netlist (needs
  Verilog models of the library cells).
* Checked: `pixi run test` 137 passed.

## v0.13.0 (2026-11-20): one command for people and agents

The owner asked why the web UI and the MCP server were separate commands when
they are meant to run together. The separation came only from the stdio
transport, where the agent's program starts the server.

* `pixi run ui` now runs `rhythmock mcp --transport streamable-http --port
  8765`: one program serving the web UI (8800) and the MCP server
  (http://127.0.0.1:8765/mcp). Claude Code connects once with
  `claude mcp add --transport http rhythmock http://127.0.0.1:8765/mcp`.
  `pixi run mcp` (stdio) remains for agent programs that must start the
  server themselves; it also serves the UI. `rhythmock ui` (UI only) is
  unchanged for the command line.
* An HTTP server runs whether or not an agent is connected, so
  `agent_server()` adds `seconds_since_agent_call` (from the end of
  `activity.jsonl`); the header says "ready for agents" or "agent active"
  (last call under two minutes ago); stdio keeps "agent attached".
* Test: `test_client_http.py`, "one program serves the web UI and agents".
* Checked: `pixi run test` 134 passed; `pixi run ui` answered on both ports.

## v0.12.0 (2026-11-20): a facelift for the web UI

The owner found the page "pretty obtuse" and asked for a new coat of paint.

* **Pictures keep their colours** at every zoom (`render.layer_style`): no
  layer uses a dot pattern any more (KLayout blends those differently at
  each scale, so the picture turned from orange to green when the window
  changed size). Wells are pale solid fills that let the rest show through,
  implants outlines, active / poly / contacts solid, metals hatched. The page
  shows the same styles as a legend (`ui._legend`).
* **Tool strip** over the picture: Select, Rectangle, Via, Label, Keep-out,
  Locked, Region (keys V R A T K L G, Esc), drawing directly with the mouse.
* **Zoom and pan:** wheel around the pointer, middle button or Space + drag;
  the current picture is stretched at once (CSS transform on `#canvas`,
  `preview()`), the sharp picture follows from the server.
* **Tabs** instead of one long column: Design, Layout, Check, Simulate,
  History, Agent, All tools. All element ids and tool calls are unchanged
  (test_parity unchanged); browser tests open the tab they use.
* Tests: `test_ui_editing_browser.py` draws with each tool, zooms and pans;
  `test_render_axes.py` checks that no layer uses a dot pattern.
* Checked: `pixi run test` 133 passed.

## v0.11.0 (2026-11-20): undo/redo, clickable shapes, explicit saving

The owner edited the example counter in the web UI without knowing every edit
was being written, and could neither see nor reverse it. They asked for
undo/redo (UI and MCP), clicking on and working with drawn shapes, and a clear
saved-versus-unsaved model, leaving its design to us.

* **History** (`history.py`): every change through `Session._save` is
  recorded as a step in `<design>/history/` (both JSON files, who made it,
  which tool; `MAX_STEPS` = 100; content-hashed, so a no-op adds nothing).
  On disk, so the UI, the MCP server and the CLI share it and it survives
  restarts; a lock file serialises writers. A change made to the files
  without rhythmock is recorded as such before the next edit, and undo
  refuses to overwrite it silently. Permissions as for constraints: the
  owner undoes anything, an agent only its own steps. Replaces the
  in-memory `Layout._undo` / `layout_undo`, whose history was lost when
  another process wrote the file.
* **Saving**: the JSON files stay the live working copy (the UI and an
  agent share them); `design_save` records a numbered, labelled version,
  `design_revert` brings one back as an undoable step, `design_save_as`
  copies under a new name. "Unsaved changes" = differs from the last saved
  version. `rhythmock flow` and `task setup` save version 1.
* **Tools** (45 now): `undo`, `redo`, `design_history`, `design_save`,
  `design_revert`, `design_save_as`, `layout_move` (any objects, one step,
  all or none at locked regions); `layout_undo` is gone.
* **Web UI**: header with Undo/Redo (tooltips name the step and author),
  the save state, Save / Save as / Revert; a "History and saved versions"
  panel; click to select (again: next object underneath), outline and
  editable fields, drag to move, corner handles to resize rectangles,
  arrows / Delete / Esc, Ctrl+Z / Ctrl+Y / Ctrl+S. Test:
  `tests/test_ui_editing_browser.py`; `test_parity.py` requires the new
  tools as page controls.
* **Tests no longer write into the repository**: deck recordings are only
  written with `RHYTHMOCK_DECK_MODE=record`; `off` skips decks, used by the
  web-UI tests (they test the page, not the deck).
* Known: the layout picture's colours change with zoom (KLayout's fill
  patterns blend differently at each scale); fixed in v0.12.0.
* Checked: `pixi run test` 131 passed.

## v0.10.0 (2026-11-20): pixi manages every dependency

The owner asked for one way to install everything outside the Python
environment, simple to maintain, with the same versions on every machine.

* **pixi** (https://pixi.sh, one program per user, no root) replaces
  `launcher.py` and `RhythmockVirtEnv/`. `pixi.toml` lists Python 3.12, the
  Python packages (rhythmock[dev,browser] from PyPI) and ngspice 41 (from
  conda-forge; none exists for Apple-silicon Macs). `pixi.lock` pins every
  version for Linux, Windows and both Macs. Tasks: `pixi run test`, `ui`,
  `mcp`, `browser`; `pixi run rhythmock` alone prints the user guide.
* **The KLayout application is optional.** It only runs the open kit's rule
  deck as a second opinion. Its verdicts for the deck tests are recorded in
  `tests/data/deck_recordings/` and replayed (`deck.py`, "recorded
  results"), so no test needs it. Why not install it through pixi too:
  conda-forge builds it without Ruby (`-noruby`), and pip's package has no
  Ruby either, so neither can run the deck. Nix has a build with Ruby, but
  needs root, a daemon, its own language, and has no native Windows.
* Checked on Linux: `pixi run test` 119 passed (with a broken `klayout`
  on PATH the deck tests still pass, from the recordings); an MCP handshake
  through `pixi run mcp` keeps stdout clean.
* **The MCP server serves the web UI by default** (`--ui-port`, default
  8800, `0` = none; `server._start_ui`), so whenever an agent's program
  starts the server the owner can watch at http://127.0.0.1:8800 without a
  second command. A taken port (e.g. a `rhythmock ui` opened earlier) is
  skipped with a note on stderr; `list_designs` reports the server's actual
  `ui_port`. Test: `test_mcp.py`, "serves the web UI unless its port is
  taken". The owner asked why the UI and the MCP server were separate
  commands when they are meant to run together.
* Documents and messages: every guide gives `pixi run ...` commands first
  and the by-hand setup second (`RESTART_GUIDE.md` 3.1 to 3.4); the
  ngspice-missing messages (`spice.py`, `doctor.py`) point to pixi first;
  the guides note the new-terminal step after installing pixi and its
  telemetry opt-out (`PIXI_NO_TELEMETRY=1`). Not tested: pixi on Windows
  or macOS.

## v0.9.0 (2026-11-20): the web UI does everything, next to a running agent

The owner asked for the UI and the MCP server not to be mutually exclusive,
for everything to be possible from the UI, and for neither side to be able
to do anything the other can't. Now:

* **Whole flow in the UI**, from an empty workspace: new design (Verilog
  typed or from a file, netlist, GDS/OASIS, empty), schematic, layout, DRC,
  LVS (cell or transistor level), SPICE netlist, logic check, transient run
  with a waveform plot. Every control calls an MCP tool.
* **Parity is enforced** by `tests/test_parity.py`: same 39 tools (45 since v0.11.0) on both
  sides; every page control calls an existing tool; every UI URL has a named
  MCP equivalent. Differences are permissions only: an agent cannot remove
  the owner's region constraints (`"by": "owner"`; constraints in older files
  count as the owner's), and `--no-auto` / `--freeze-constraints` hide tools
  from agents.
* **Side by side:** the MCP server keeps `workspace/agent_server.json` fresh
  while it runs; the UI header shows "agent attached" and the workspace
  path; `list_designs` reports the same.
* **Pictures show where they are:** x = 0 / y = 0 axes, a round grid and
  coordinates in microns, in the UI and in agents' `render`.
* **KLayout application check:** `deck.klayout_app()` runs a one-line script
  through it once; a crashing one (Ubuntu 22.04's `apt install klayout`,
  0.26.2) gets a one-sentence explanation instead of a crash dump, the deck
  tests skip with that reason, and `rhythmock doctor` warns. Tested working:
  0.30.13 from klayout.de.
* Test isolation fix: each test gets its own copy of the synthesized
  counter (a shared one was renamed by another test).

Verified on Linux with ngspice 36, Playwright's Chromium and KLayout 0.26.2
(so the deck tests were skipped, not run): 112 passed, 7 skipped, 0 failed.
The browser tests build a mux2 from typed Verilog to a transistor-level LVS
match and a transient run, in a real browser.

## v0.8.0 (2026-11-20): renamed from virtmock to rhythmock

Up to v0.7.0 the folder, Python package, commands, MCP server name,
environment variables, SKILL procedures and saved-file format tags were
called `virtmock`. Now: folder `rhythmock/`, commands `rhythmock` and
`rhythmock-mcp`, MCP tools `mcp__rhythmock__*`, variables `RHYTHMOCK_PDK`,
`RHYTHMOCK_URL` and `RHYTHMOCK_BROWSER`. Layouts saved by v0.7.0
(`"format": "virtmock-layout-1"`) still load, because the tag is not checked.
MCP client configurations and scripts that call `virtmock` must be updated.

Also new in v0.8.0: the launcher in the top folder, `launcher.py` (run as
`./launcher.py` or `python launcher.py`). It builds its own environment in
`RhythmockVirtEnv/`, checks it on every start, and deletes and rebuilds it
when it is broken, moved or out of date (`RESTART_GUIDE.md` 3.0). Tested on
Linux (first build, fast path 0.8 s, broken environment repaired, foreign
folder refused, MCP handshake, test suite); not yet run on Windows.

## State (v0.7.0): all of the above works

Verified by `pytest` (96 tests, Python 3.10 and 3.13, with ngspice, klayout and Chrome present) and by running the flow on the examples:

| design | cells | transistors | result of `rhythmock flow` |
|---|---|---|---|
| `mux2` | 1 | 12 | DRC clean, LVS match |
| `adder4` | 20 | 144 | DRC clean, LVS match |
| `counter4` | 16 | 188 | DRC clean, LVS match (also with `examples/constraints_example.json`) |
| `alu8` | 113 | 924 | DRC clean, LVS match at utilisation 0.5 (about 30 s); at 0.7 the helper router leaves 8 nets open |

Transistor-level LVS matches on all of them. The MCP server was exercised
with the official Python client over stdio with SDK 2.3.0 and 1.30.0.

Added in v0.7.0 (making the remaining work finishable by someone else):

* **`docs/BACKLOG.md`**: every remaining task with its state, steps, a check
  that says when it is done, and the known traps. Start there.
* `rhythmock doctor` (`doctor.py`): checks a kit and names the fix for each
  finding. `rhythmock via-cells`: script and steps to export custom vias from
  Virtuoso. `rhythmock compare` (`compare.py`): compares rhythmock DRC/LVS with
  Calibre's results for a reference layout, by location.
  `rhythmock task prepare-run`: sets up an agent run the way the recorded runs
  were made.
* Transistor LVS with `bulk = "extract"` exercised for the first time (works;
  a missing tap is reported as `bulk_not_tied` with the tap to draw).
* Not verified, and said so in the files: the Calibre results parser has only
  read files written by the tests; the SKILL script of `via-cells` has not run
  in Virtuoso.

Added in v0.6.0 (first runs of real AI agents; details in the next section):

* `rhythmock tools` / `rhythmock call` (`client.py`): command-line client of a
  running server over HTTP, for agents and scripts that cannot attach an MCP
  server natively.
* DRC: every cut must be covered by the layers it connects (`cutNotCovered`),
  and an enclosure value of 0 means "inside". Found by an agent's layout.
* Tool answers are compact JSON text; argument errors say how to call the tool;
  `pdk_rules` lists the deck rules; `pdk_info` explains device recognition;
  vias report their pads; a sixth task (`t1b`, obstacle between two pins).

## Agent runs (2026-11-15)

Purpose: check that the **software** works when a language model drives it,
not to rate the models. Each agent got only `TASK.md` and a wrapper around
`rhythmock tools` / `rhythmock call` (so: the server's usage notes, the tool
descriptions and the tool answers; no source code, no docs). Server flags
`--no-auto --freeze-constraints`. Results were verified with `rhythmock score`
and, for the inverter, by simulation and by looking at the picture.

| run | task | model, effort | outcome | logged calls |
|---|---|---|---|---|
| 1 | `t1_connect_two_cells` | Sonnet, medium | done | 11 |
| 2 | `t5_freeform_inverter` (full custom) | Sonnet, medium | reported done, LVS and simulation right, **but two contacts were half outside metal1 and DRC had not noticed** | 9 |
| 3 | `t1b_connect_two_cells_obstacle` | Haiku, medium | done, route over the keep-out on metal3 | 14 |

Records: `examples/agent_runs/` (call logs, layouts, pictures). What each run
changed in the software is listed as F1-F8, G0-G8 and H1-H7 in commits
`605e215`, `b50bd0b` and `dd2ccb0` (`git show <id>`) and pinned by `tests/test_agent_feedback.py` and
`tests/test_client_http.py`. The important ones:

* **G0, a hole in the checker.** `minEnclosure(metal1 contact) 0.0` was read as
  "no check", and the open deck has no "contact inside metal1" rule. Fixed
  (see above). Lesson: an agent's "done" is only as good as the checks; look at
  the picture of anything an agent declares finished.
* A misspelt design name used to be answered with an empty, "DRC clean" layout.
* With MCP SDK 2.x the server ignored `--port` (listened on 8000).
* Answers were pretty-printed with one number per line and got cut off in the
  agent's context; a missing argument produced validation-library text.

Not yet tried: the larger tasks (t2-t4: place and route 4 to 16 cells by
hand), which need many more calls; a native MCP client (Claude Code with
`claude mcp add`) instead of the bridge; models other than Claude.

To repeat a run: `rhythmock task prepare-run <task> --dir <dir>`, then follow the `RUN.md` it writes.

Added in v0.5.0 (refinement pass):

* **Tasks** (`tasks/*.json`, `tasks.py`, `rhythmock task`): five graded
  starting points with the prompt for the agent; each has a solution in
  `tests/test_tasks.py`. The level-5 task is a full-custom inverter with no
  library cells; its reference solution (in the test) is clean against the
  tech file and the deck and matches at transistor level.
* **Activity log and score** (`Session.log_call`, `activity`, `score`): every
  MCP and UI tool call goes to `<workspace>/activity.jsonl`; `score` joins the
  outcome with the effort. The UI lists calls live.
* `design_status` / `done` use transistor-level LVS when the schematic has
  primitive devices (`Session.lvs_summary`); before, such designs could never be done.
* **Wiring capacitance** in the layout netlist for simulation
  (`spice.layout_devices`, `Pdk.wire_caps`): lumped C per net from LEF
  `CPERSQDIST` / `EDGECAPACITANCE` or `pdk.toml [parasitics]`.
* UI: place via / label / instance from the selection. Cell-level LVS is about
  five times faster on the 113-cell example.
* Checks done once by hand, not in the test-suite: ten more flow runs (five new
  designs at two densities) all clean and matching; the extracted layout of a
  4x4 multiplier simulated over all 256 input pairs gives a x b every time.
* A randomised three-way comparison (rule by hand, rhythmock, deck) over 120
  cases is in `tests/test_crosscheck_deck.py`.

Added in v0.4.0 (answering "can you verify it, and can you fix vias and LVS"):

* **Rule decks** (`deck.py`, `pdk.toml [[drc.decks]]`): KLayout decks run
  through the `klayout` program and merged into `run_drc`. The FreePDK45 deck
  from OpenROAD is bundled. It exposed that the helper router's pin vias had
  no metal1 enclosure, a rule the tech file does not contain.
* **Router**: pin vias now get the enclosure of the via definition, from the
  pin shape itself or from an added pad if that breaks nothing
  (`route._access_candidates.landing`). All four examples are clean against
  the tech file and the deck.
* **Cross-check tests** (`tests/test_crosscheck_deck.py`): same shapes to the
  tech-file rules and to the deck. Results and caveats are tabulated in
  `docs/LIMITATIONS.md`. Three kinds have no counterpart in any open file
  found: `viaSpacing` with `numCuts`, `minStubInfluenceSpacing`, two-layer
  `minSameNetSpacing`.
* **Web UI driven in a real browser** (`tests/test_ui_browser.py`, Playwright
  with the installed Chrome): mouse selection, drawing, constraints, object
  list, zoom, the tool console, undo, live update from an agent's edit.
* **Fixed-geometry vias**: `customViaDefs` are placeable once their shapes are
  supplied (`Pdk.custom_via_shapes` lists the sources); LEF `VIA` blocks are
  parsed and placeable.
* **Devices beyond MOS** in schematic, import, simulation netlists and
  transistor-level LVS: resistors, diodes, capacitors, recognised through
  region expressions in `[[lvs.devices.*]]`. The LVS reference netlist is now
  built directly as a KLayout netlist (`lvs_devices.reference_netlist`).
* Open kits looked at for reference rules: FreePDK45 (bundled). ASAP7 ships
  only a binary `tech.db`. FreePDK15 has an ASCII tech file but sits behind
  NCSU's licence form; the user could download it.

Added in v0.3.0 (second session, working from the user's restart kit):

* DRC for constraint kinds rhythmock lacked:
  `minExtensionDistance`, `minOppExtension`, two-layer `minSameNetSpacing`,
  `minStubInfluenceSpacing` tables, `viaSpacing` with `numCuts`/`distance`,
  `antennaModels` (`antenna.py`). Rules on `("layer" "purpose")` pairs are
  checked on that pair (`Rule.purposes`, `Layout.region_of`). Constraint-group
  operators: precedence (first identical constraint wins, the rest are
  `shadowed_rules`), `'and`; `'or` is unsupported. Parser: flag parameters,
  `techParam()`, `customViaDefs`. **All of it is tested on synthetic shapes
  only** (`tests/data/minipdk/mini.tf`); none has been compared with the real kit.
* SPICE simulation with ngspice (`spice.py`; tools `spice_netlist`,
  `simulate`, `simulate_logic`; `rhythmock sim`), from the schematic or from the
  netlist extracted from the layout. Configured by `pdk.toml [spice]`.
  FreePDK45 nominal models are bundled. No parasitic extraction.
* `tools.py` defines every tool once. `server.py` registers them with the MCP
  SDK and `ui.py` offers all of them in an "All tools" console, so the GUI can
  do whatever the MCP server can (the user's rule; `tests/test_import_ui.py`
  checks the two sets are equal). The console page was checked for script
  syntax and through its HTTP endpoints, not clicked through in a browser.
* CDL reader: `.SUBCIRCUIT`, `*.PININFO` (pin directions), `*.SCALE`,
  `$` annotations, diode/bipolar node counts. Schematic import still accepts
  only `X` and `M` elements.
* Transistor LVS compares MOS only and reports other schematic elements
  (`schematic_elements_not_compared`). `[lvs.devices]` roles accept a list
  of layers.

Added in v0.2.0 on the user's request:

* Python 3.10 support (`tomli` fallback for `tomllib`).
* `schematic_import`: SPICE/CDL, gate-level Verilog or JSON netlist as the
  schematic instead of synthesizing (`netlist_import.py`).
* Web UI (`ui.py`, `rhythmock ui`, and served by `rhythmock-mcp` on 8800 by default): live view of a
  design plus manual edits. The page was checked with a headless-Chrome
  screenshot and its HTTP endpoints are tested; mouse interaction (dragging a
  selection) has not been tried in a real browser session.
* Sessions re-read `schematic.json` / `layout.json` when another process has
  written them (`Session._stale`), and write them atomically. This is what
  lets the MCP server, the UI and the CLI share one workspace. There is no
  locking for the design files: two writers within the same instant can lose
  one edit. The undo history (`history.py`) is shared and locked.
* `docs/FILES_NEEDED.md`: what to collect from a real Cadence installation.
* Virtuoso exchange (`interop.py`): GDSII/OASIS import (`layout_import`) and
  export with instance names in property 1, instance-name matching against the
  schematic by connectivity, and a SKILL export that rebuilds the layout
  natively. GDS/OASIS round trips are tested; **the SKILL script has never
  been run in Virtuoso**, and no file written by a real Virtuoso has been
  imported yet. OpenAccess itself is not read or written.

Not done / not verified:

* No comparison against real Cadence or Calibre results (no licence here).
* Three short runs of real agents were made (section "Agent runs"); the larger tasks
  (t2-t4) have not been tried with an agent.
* Only the FreePDK45 tech file and the hand-written `tests/data/minipdk/mini.tf`
  have been parsed. A commercial `.tf` will contain constraint kinds that end
  up in `unsupported_rules`; that list is the to-do list for a new kit.

## Decisions and why

* **PDK**: FreePDK45 + Nangate, because it is the open kit that ships a
  genuine Virtuoso `.tf`; Cadence's own GPDKs need a Cadence account.
  All kit knowledge lives in `pdks/<kit>/pdk.toml`.
* **DRC source = the `.tf` constraint groups**, not a sign-off deck. The
  FreePDK45 Calibre deck is under the SVRF licence (Calibre use only), and
  SVRF / PVS / Assura are proprietary languages. See `docs/LIMITATIONS.md`.
* **Geometry engine = KLayout's Python module** (`klayout.db`): robust region
  booleans, DRC primitives, net and device extraction, netlist compare, GDS.
* **Verilog to schematic is automated with Yosys** (deterministic, correct by
  construction). The pip package `yowasp-yosys` avoids a native install.
* **Layout is an object list in JSON** (`Layout.objects`), compiled to a
  KLayout layout on demand and cached per revision. Agents get stable ids,
  undo, and plain-JSON persistence in `workspace/<design>/layout.json`.
* **Library-cell violations**: the `.tf` flags the inside of Nangate cells
  (`minSpacing(poly,contact)` mainly). Each master is checked alone once;
  identical markers in the design are reported as `library_internal` and do
  not count. Markers altered by neighbouring geometry do count.
* **Obstacles** are `Layout.constraints` (keep-out / locked, per layer list or
  all), checked at edit time and again in DRC; locked regions keep a geometry
  snapshot so out-of-band changes are caught too.
* **Helpers are baselines, hideable with `--no-auto`**, so the same server
  serves both "agent repairs an automatic layout" and "agent does it all".

## Module map (`src/rhythmock/`)

| module | role |
|---|---|
| `techfile.py` | s-expression parser for Virtuoso `.tf`; extracts layers, functions, via defs, routing grids, all constraint entries (`Rule`), stream layers, mfg grid; layer-map reader |
| `lef.py`, `cdl.py` | small LEF (macros, pins, sites, layers) and CDL/SPICE subcircuit readers |
| `pdk.py` | `Pdk`: loads `pdk.toml`, owns tech + library data, layer map, cell layouts |
| `schematic.py` | `Schematic`: instances, ports, primitive devices; SPICE / Verilog / SVG export |
| `synth.py` | Yosys script generation and JSON netlist import |
| `layout.py` | `Layout`: objects, editing (add, modify, move, delete) with constraint guards, KLayout build, per-layer regions, pin geometry, JSON and GDS |
| `history.py` | undo/redo steps and saved versions of a design, on disk in `<design>/history/`, shared by every process |
| `drc.py` | rule interpretation (`_check_rule`), library-internal separation, off-grid, report |
| `lvs.py` | cell-level LVS on the metal/via stack |
| `deck.py` | runs KLayout rule decks and turns their reports into violations |
| `tasks.py` | graded tasks: setup of a starting point and its prompt |
| `antenna.py` | antenna ratio check from `antennaModels` |
| `spice.py` | netlists for simulation, stimuli, ngspice runner, logic sampling |
| `parasitics.py` | the parasitics switch and the netlist elements: puts each capacitance on a resistor-network node |
| `parasitic_values.py` | where the parasitics' numbers come from (pdk.toml, tech file, LEF) |
| `parasitic_wiring.py` | the extracted layout by net and layer, for the parasitics |
| `parasitic_resistance.py` | one net's resistor network (KLayout's `klayout.pex`) |
| `parasitic_capacitance.py` | how much capacitance lies where (to the substrate, between nets) |
| `unionfind.py` | union-find, used by cell-level LVS and the resistor networks |
| `tools.py` | the tool list shared by `server.py` and `ui.py` |
| `pcells.py`, `pcell_worker.py` | parametric cells: the kit's program in its own process, checks on every variant |
| `celldevices.py` | devices inside placed cells stay as the kit made them (LVS error, refused edits) |
| `devicelimits.py` | which sizes and models a device can have (settings, model files, rules) |
| `lvs_devices.py` | MOS extraction and netlist comparison (transistor-level LVS) |
| `place.py` | row placer with fillers, supply straps |
| `route.py` | grid router: pin access, Dijkstra per net, retry with reordering |
| `render.py` | PNG rendering through `klayout.lay` |
| `netlist_import.py` | SPICE/CDL, structural Verilog and JSON schematic import |
| `interop.py` | GDSII/OASIS import and export, SKILL export, instance-name matching |
| `ui.py` | local web UI (stdlib HTTP server + one HTML page) |
| `api.py` | `Session`: every user-facing operation, returns plain dicts, persists to the workspace |
| `server.py` | registers the functions of `tools.py` with the MCP SDK; answers as compact JSON text; checks argument names before the SDK does (`_guard_arguments`) and logs every call |
| `doctor.py` | `rhythmock doctor` (kit check with a fix per finding) and `rhythmock via-cells` (export kit for custom vias) |
| `compare.py` | `rhythmock compare`: Calibre ASCII DRC results and LVS report against rhythmock's own run, matched by location |
| `client.py` | `rhythmock tools` / `rhythmock call`: MCP client over HTTP for shells and for agents without native MCP |
| `jsonfmt.py` | `compact()`: JSON with short lists and objects on one line |
| `cli.py` | `rhythmock` command |

To add a tool: add a method to `Session` in `api.py` and a wrapper in `tools.py`;
it then appears in the MCP server and in the web UI.
To support a new constraint kind: add a branch in `drc._check_rule`, add its
name to `SUPPORTED`, add a case to `tests/test_drc.py` using `mini.tf`.

## Things worth doing next

**See `docs/BACKLOG.md`.** It lists everything that is left (bringing up a commercial kit, agent
runs on the larger tasks, transistor generator, DEF, router, Virtuoso and
Windows checks) with steps and acceptance checks.

## Development conventions

* The rules for working on the project are in `../FOR_FUTURE_MODELS.md`
  (git, commits, tests, licensed kits); the points below are the
  code-level ones.
* `pytest` must stay green; add a test with every rule type or tool.
* Kit files are never edited in place and nothing kit-specific goes in code.
