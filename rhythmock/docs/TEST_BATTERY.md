# The test battery: how well do AI agents turn Verilog into a correct layout?

Three parts, asked for by the owner on 2026-11-30:

* **A. The cases**: 28 Verilog modules in `rhythmock/test-battery/cases/`, each with a
  self-checking testbench, sorted into four plain categories (list:
  `rhythmock/test-battery/README.md`), plus `misc` (2026-12-09): cases that are not a step
  on that curve, such as the 8-bit ALU built round a giant Pac-Man keep-out, or inside a
  Pac-Man keep-in. A case's `constraints.json` puts region constraints on the agent's
  layout (frozen: it cannot remove them) and its `request_note` is added to the request.
* **B. The check**: `verify_against_verilog`, which decides whether a layout does
  what a Verilog file says. It is in the page (Check tab), for agents (MCP tool)
  and on the command line (`rhythmock tool verify_against_verilog design=...`).
* **C. The runner**: `pixi run test-battery` (or the page: AI agents tab, "Test
  battery") runs agent programs on chosen cases with chosen models, effort levels
  and with or without the automatic helpers, grades every run with B, and writes
  a results page. Several agent programs can be in one test battery, each with
  its own models and effort levels (2026-12-04).

(Called "the battery" until 2026-12-04; renamed because the bare word was confusing.)

## How to run it

### From the page

AI agents tab, **Test battery**, **New test battery...**:

1. Tick the groups of cases (hover over one to see its cases), or type case names.
   Nothing ticked and no names: all 28.
2. One row per agent program: choose it, then tick the models and the effort
   levels to try in its two menus. The menus list what the program offers (the
   same list as the task's model menu), "(its own)" for its default, and
   "other:" for a name that is not listed. Every model and level ticked makes
   runs of its own; nothing ticked means the program's own choice. A menu is
   greyed out, with the reason, when the program has no such choice.
   **+ another agent program** adds a row; the cross leaves one out.
3. The automatic layout tools (`auto_place`, `auto_route`, `add_power_straps`,
   called "helpers" in run names and results): offered (the default), not offered, or both;
   the limits per run; a name for the folder.
4. **List the runs** shows every run and anything that would stop one (a program
   not installed, for example). **Start...** asks first (it uses the AI
   allowance), then runs the test battery in the background: it keeps going if you
   close the page, and shows up again when you open it.

The list below shows every test battery: running, stopped or finished, and how
many runs are done. **Show** gives each run's result as it finishes, the complete
`tail -f` command to follow it in a terminal, and the results page once written.
Each finished run shows a small picture of its layout and **Open in the page**: it
copies the run's workspace into your workspaces (named `tb-<battery>-<run>`) and
opens it, to look at the finished design or carry on with it; the test battery's
own copy stays as it was graded. Opening it again later opens the same copy.
**Pause** is the graceful stop: the runs in progress stop now and are listed as
**paused**, nothing new starts. Each paused run keeps its workspace, the time and
tokens it used, and its agent's conversation (the id the program reported, and the
folder it began in). **Carry on** (or starting the queue again) continues each paused
run in that same conversation, with the time it has left, and grades it on all of
its parts (minutes, CPU time, tokens, tool calls and price added up; "pauses" on its
page). A program that cannot continue a conversation (no `resume_args` in its
entry, no conversation id in its output, or `agent verify` found that continuing
fails) starts that run over instead, and the log says why.
**Stop now** stops the agents working now (cleanly: their reports are written, but
those runs are done again from the start) and starts nothing more. The queue has the
same two: **Pause the queue** (its battery in progress pauses, no other starts) and
**Stop the queue now**.

### From a terminal

    pixi run test-battery --cases 1 --models sonnet --effort low --dry-run    # lists the runs; starts nothing
    pixi run test-battery --cases 1 2 --models sonnet,opus --effort low,high  # helpers on (the default)
    pixi run test-battery --cases 1 --use "Claude Code: sonnet, opus @ low, high" --use "Codex: gpt-5.5 @ medium"
    pixi run test-battery --resume USER-DATA/test-battery/<folder>            # finish a test battery that was stopped
    pixi run test-battery --pause <folder name>                               # pause: running runs stop and are kept as paused
    pixi run test-battery --pause                                             # the same for the queue
    pixi run test-battery --render USER-DATA/test-battery/<folder>            # bring an older battery's pages up to date
    pixi run test-battery --cases 1 --use "Claude Code: opus" --queue-add     # into the queue instead of running now
    pixi run test-battery --queue                                             # run the queue: one battery after another
    pixi run test-battery --queue-list                                        # what is queued, in order

Options: `--cases` (categories such as `2-simple`, `2` or `simple`; names; patterns
such as `*adder*`; default all); for one agent program `-a` (its name in the agent
list), `--models`, `--effort`; for several, `--use "PROGRAM: MODELS @ EFFORTS"`
once per program (`"Codex @ high"`, or just `"Antigravity"` for its own model and
effort; `default` in a list means the program's own); `--helpers on|off|both` (default on),
`--minutes` (per run, default 30), `--max-tokens`, `--max-calls`,
`--spice-vectors` (default 24), `--name`, `--parallel` (runs at the same time),
`--no-wait` (at a usage limit, stop instead of waiting), `--queue-add`. Every
combination is one run. Ctrl+C stops it the same way as Stop now on the page;
`--pause` (from another terminal, or for one started from the page or the queue)
pauses it. `--render` brings an older battery's pages up to date: the
pictures of its designs, the schematic of what each case asks for, and each run's
price; the grades are not touched.

**Runs at the same time** (`--parallel N`, or "runs at the same time" on the
page; by default what suits the computer: one run per three logical cores, at
most one per 1.5 GB of available memory, between 1 and 8 — 4 on a 12-core
computer, 6 on 20 threads, 2 on 8, 1 on 4 or fewer; `testbattery.default_parallel`). Each run has its own workspace and its own rhythmock server.
Most of a run is waiting for the AI model: in the first full trial (54 runs of
the trivial cases, Claude Code, 2026-12-05) a run took 0.5-1.8 minutes, of which
rhythmock's own work (its server, synthesis, checks, the grading) was 15-20 s of
CPU and about 0.6 GB of memory. So several at once finish that many times sooner,
and use no more tokens in all (but a 5-hour window sooner). The moderate cases
keep about one core busy each (250-680 s of CPU in 4-12 minutes) and their grading
runs SPICE besides, hence a run per three cores. With many more at once, the larger cases compete for the CPU and
their "minutes" stretch (CPU time does not). Programs that reach rhythmock only at
the fixed address (Antigravity, and programs not yet verified) run one at a time.
The grading after each run is one at a time. A stop stops every running run;
none of them is graded half-way, and carrying on runs them again.

**Usage limits.** When the agent program stops because its plan's limit is
reached (a 5-hour session, a week, a quota: `limits.py` reads its last words: the
agent's last message and what the program reported after it, which is where
Codex, Gemini and Antigravity put their errors),
that run is not graded: it is set aside in `stopped/` (`...-cut-off`), nothing
new starts, and the test battery waits until the limit resets (the time the
program gives, and a minute and a half more; half an hour when it gives none),
then runs it again and carries on. The reset time is read in the forms the programs
use ("resets 11:40pm (America/New_York)", "Try again at Apr 30th, 2026 11:21 AM",
"reset after 144h24m50s", "retry in 41.2s"). The page shows "waiting for the usage
limit" and until when. Pausing or stopping it meanwhile is safe: carrying on later
runs what is not graded. `--no-wait` stops at the limit instead. Only Claude Code's
limit message has been seen in a run here; the others' come from their issue reports.

**The queue: the most important first.** **Add to the queue** on the page (or
`--queue-add`) plans a test battery without starting it and puts it at the end of
the queue; ↑ ↓ change the order, × takes one out (its folder stays). **Start the
queue** (or `pixi run test-battery --queue`) runs them one after another, each with
its own settings, reading the order again after each. A usage limit holds the
queue until it resets; if the allowance runs out for good, the batteries at the
top were run first. Stopping the queue keeps what is not finished queued.

**Each run's own address.** Every run gives its agent program that run's own
rhythmock address: Claude Code and Codex in their command, Gemini CLI,
Antigravity, OpenCode and Copilot in a settings file written into the run's
working folder (the entry's `files`). A program counts as using it only once
`rhythmock agent verify` has passed for it, because if it ignored the run's
address it would reach the fixed one (`http://127.0.0.1:8765/mcp`, which the page
holds while `pixi run ui` runs) and work on the page's open workspace. Until
then such a program runs one at a time and not while the page runs (rhythmock
refuses and says why). So, once per program: on the page, AI agents tab,
choose it and press **Verify...**; or in a terminal, with the page stopped:

    pixi run rhythmock agent verify -a "Codex" --record

(`docs/TESTING_AGENTS.md`). For this test verify deliberately uses another
address, so a program that ignores the run's address fails it instead of passing
by luck. Claude Code is verified: it runs from the page and at the same time as
other runs already.

**CPU time.** Every run's processor time on this computer is counted (the agent
program, rhythmock's server and the tools it ran) and shown with the computer's
CPU model and core count: in `SUMMARY.md`, both tables of `RESULTS.md`,
`charts/cpu.png` and on the page. The AI model's own computing happens at the
provider and cannot be counted here. With several runs at the same time,
minutes stretch (they share the computer) but CPU time does not, so compare CPU
time across such runs.

**Cost.** Every run is a full agent run on your allowance. Measured so far: a small
design with the helpers takes about a minute and a few hundred thousand tokens
(`docs/TESTING_AGENTS.md`); without the helpers it takes far longer. Start with
`--dry-run`, then a category or two.

**Where the results are**: `USER-DATA/test-battery/<time>-<name>/` (not in git):

* `charts/`: simple pictures, linked at the top of `RESULTS.md` and shown on the
  page (**Show**): `outcomes.png` (per setup: how many runs were correct, wrong or
  unfinished), `cases.png` (every case against every setup), `minutes.png`,
  `cpu.png`, `tokens.png` and `price.png` (the median run per setup). Drawn with matplotlib whenever the
  results page is written, also after a stop.
* At the end (and after a stop) the runner prints where everything is: the
  results folder, `RESULTS.md`, each chart, `runs/` and `stopped/`; the page shows
  the same under **Show**.
* `RESULTS.md`: one table row per run, with a small picture of its layout, totals per
  setup (agent program, model, effort, helpers), and what every column means.
  `results.json`: the same as data.
* `runs/<run>/layout.png` and `runs/<run>/schematic.svg`: the design as the run left
  it (DRC markers drawn on the layout when it is not clean), made while grading.
* `cases/<case>/`: what each case asks for: a copy of its `design.v` and
  `schematic.svg`, the schematic Yosys makes of it with the kit's cells (made once
  when the test battery starts). `RESULTS.md` shows them under "What each case asks
  for", and each run's `SUMMARY.md` under "What it was asked to build". An agent's
  schematic may differ from it and still be correct: the check compares behaviour.
* `runs/<run>/SUMMARY.md`: that run in a few lines, its two pictures, the check's full answer, and
  where to read more: `report.txt` (every step and tool call, in order) and
  `verbose-log.txt` (the agent's reasoning step by step) of its agent run, the
  request it was given, and its workspace (open it in the page).
* Every agent run's own folder (`runs/<run>/workspace/runs/<its run>/`) also
  holds its design-tool calls (`activity.jsonl`), its designs as they ended
  (`designs/`) and the files it was given (`inputs/`).
* **Moving it**: paths written in `RESULTS.md`, `SUMMARY.md`, `result.json` and
  the agent runs' `summary.json` are relative to the file's own folder, so a
  test battery's folder, or one run's, can be copied to another computer and
  read there with every link working. (The agent's own tool-call arguments in
  the records are kept as it sent them.)
* `test-battery.log`: what the runner printed (for one started from the page).
* `stopped/`: a run that was stopped half-way, kept as it was; carrying on
  starts that run afresh, so it is graded fairly.

**The price** of a run is what its tokens would cost at the provider's API prices,
in US dollars: the program's own figure where it gives one (Claude Code, OpenCode),
else its tokens (fresh input, cache reads, cache writes, output) at the prices in
`USER-DATA/agents/prices.toml`, or the default `prices.default.toml` that comes
with rhythmock (Claude's, Codex's and Google's models used so far; copy it to
`prices.toml` to add others). A run that names no model is priced at the program's
default model where the list gives one (`program_default`; Antigravity), marked as an
estimate. On a subscription plan you pay the plan, not this: it shows how runs compare.
A model with no price there gets none, and its page says why. Tokens are counted alike
for every program: input with its cache reads, output with its thinking.

**Stopped by the agent program itself.** When a run ends for a reason inside the agent
program or its provider (a permission it refused itself because headless mode cannot ask,
not signed in, the provider's own error), its results say so in the program's own words:
on the run's page, in its line, and in a section of `RESULTS.md` listing every such run.
Its grade then says little about the model: fix the program's setup and run it again.

## How a run is graded

Rhythmock grades after the run, whatever the agent says:

* **correct**: the layout is proven to do what the case's original `design.v`
  says (below), and DRC is clean.
* **correct for N cycles**: the same, except that for a design with memory the
  proof covers only N clock cycles after reset (see "The check").
* **wrong**: a finished layout (DRC and LVS pass) that does something else, or a
  proof that shows a difference.
* **unfinished**: no layout, DRC or LVS fails, or the question cannot be decided.

The agent is given copies of `design.v` and `tb.v` and is told not to change them;
grading always uses the originals in `rhythmock/test-battery/cases/`, so a changed
copy cannot help it. It may run `verify_against_verilog` itself.

What is measured, and how: the definitions are at the end of every `RESULTS.md`
(minutes, start to end: with several runs at the same time they share the computer
and stretch, which CPU time does not; tokens as the program reports them, input with
cache reads plus output; the price at the provider's API prices;
design-tool calls; `run_drc`, `run_lvs` and `design_status` calls; cells; layout
area; n-well area; the limit that stopped a run, if any).

## The check (B)

Three parts, one verdict:

1. **The schematic against the Verilog: a proof by Yosys** (the synthesis program
   the project already uses). Yosys joins the two into one model and its SAT
   solver looks for any input that makes an output differ (`miter`, `sat`). For a
   design without memory this covers every input combination at once. For a
   design with memory both start with the reset held for one clock cycle, and the
   proof then covers every input sequence, by induction (`sat -tempinduct`). No
   proof logic is rhythmock's own: it writes the Yosys commands and reads the
   verdict and, when they differ, the inputs that show it.
2. **The layout against the schematic: LVS**, as everywhere in rhythmock.
3. **A second opinion: the layout simulated in SPICE** (ngspice) on test steps,
   compared with what the Verilog gives on the same steps (Icarus Verilog): every
   input combination when that few suffice, else random steps from a fixed seed.

Its settings, the same in the page, the tool and the command line: the Verilog
(a file, or a version of the design's own), the top module, the clock, the reset
and which value resets, the most clock cycles for the proof, the number of SPICE
steps (0 skips it) and the seed.

**Limits of the check**, stated in its answer when they apply:

* The proof needs a schematic of library cells (the kit's Liberty file gives their
  logic). Transistors drawn by hand cannot be read back as logic: then only LVS
  and SPICE are left, and the verdict is "not decided" unless one of them finds a
  difference. So the test battery runs on FreePDK45, which has standard cells; GF180MCU
  has none yet.
* One clock, and a synchronous reset that sets every flip-flop. Without a reset a
  design with memory is not proven (both copies could start in different states).
* For two cases the induction does not close: `accum8` and `counter8` (8-bit
  counters) end "no difference within 20 cycles after reset" (60 tried too).
  Their memory matches bit for bit, so the cause is in how the induction runs, not
  in the designs; it was not looked into further, by the owner's wish to stay out
  of deep technical work. The other 26 are proven, each in under a second.
* The SPICE run is a sample, not a proof; it takes about a minute for 24 steps on
  a mid-sized layout.

## Decisions made, and why

* **Categories are plain labels** (1-trivial, 2-simple, 3-moderate, 4-larger),
  chosen by eye, so that a part of the test battery can be run alone. No attempt to
  measure complexity exactly. `misc` has no number on purpose: its cases test other
  things (obstacles, shapes) and do not belong on the size curve.
* **The agent sees the testbench** and may use it; it must not change it or the
  design, and grading ignores its copies.
* **Helpers are on by default** (the owner, 2026-12-06: runs without them are not
  wanted; the option stays). With the helpers (automatic
  placement, power straps, routing) a run mostly measures whether the agent
  drives the flow sensibly; without them, whether it can do the layout work
  itself. The second is far harder; compare like with like.
* **Effort levels** depend on the agent program, as its documentation says
  (table in `docs/TESTING_AGENTS.md`): Claude Code and Copilot CLI have
  `--effort`, Codex a setting given with `-c`, OpenCode a level added to the
  model's name (`provider/model#high`; which levels exist depends on the model),
  Gemini CLI none per run (asking for one stops with a message). Only Claude
  Code's has been used in a real run here.
* **Limits**: time (always), tokens and tool calls (optional). A token limit acts
  as finely as the program reports tokens (Claude Code: per message), so a run can
  pass it a little before it is stopped.
* **The reasoning** in a run's log is what the agent program writes out: its
  messages, and for Claude Code its reasoning as summaries (`--thinking-display
  summarized`). A model's full internal reasoning is not available.
* **Runs go one at a time**: no clashes over the computer or the program's rate
  limits, and a test battery can be stopped and resumed (`--resume`, or Carry on).
* **Several programs in one test battery** (2026-12-04): the program is part of each
  run's name (`<category>__<case>__<program>__<model>__<effort>__<helpers>`) and of both
  results tables. Programs that cannot run are named before anything starts, instead
  of failing run after run. Test batteries from before keep their run names and
  still resume.
* **From the page, the same script**: the page starts `tools/run_test_battery.py` in
  the background with the same options, so the two cannot drift apart. It is not an
  MCP tool: an agent can start one with that command if it is ever wanted.
* **No agent-starts-agent here**: no case is large enough to need delegation.
  The owner said that for larger designs it may be wanted; nothing prevents it
  later.
