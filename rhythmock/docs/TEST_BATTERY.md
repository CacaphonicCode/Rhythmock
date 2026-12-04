# The test battery: how well do AI agents turn Verilog into a correct layout?

Three parts, asked for by the owner on 2026-11-30:

* **A. The cases**: 28 Verilog modules in `rhythmock/test-battery/cases/`, each with a
  self-checking testbench, sorted into four plain categories (list:
  `rhythmock/test-battery/README.md`).
* **B. The check**: `verify_against_verilog`, which decides whether a layout does
  what a Verilog file says. It is in the page (Check tab), for agents (MCP tool)
  and on the command line (`rhythmock tool verify_against_verilog design=...`).
* **C. The runner**: `pixi run test-battery` runs an agent on chosen cases with chosen
  models, effort levels and with or without the automatic helpers, grades every
  run with B, and writes a results page.

## How to run it

    pixi run test-battery --cases 1 --models sonnet --effort low --dry-run    # lists the runs; starts nothing
    pixi run test-battery --cases 1 2 --models sonnet,opus --effort low,high  # helpers on and off: both, by default
    pixi run test-battery --resume USER-DATA/test-battery/<folder>                 # finish a test battery that was stopped

Options: `--cases` (categories such as `2-simple`, `2` or `simple`; names; patterns
such as `*adder*`; default all), `--models`, `--effort`, `--helpers on|off|both`,
`-a` (which agent program in `USER-DATA/agents/assistants.toml`), `--minutes`
(per run, default 30), `--max-tokens`, `--max-calls`, `--spice-vectors` (default
24), `--name`. Every combination is one run; the runs go one after the other.

**Cost.** Every run is a full agent run on your allowance. Measured so far: a small
design with the helpers takes about a minute and a few hundred thousand tokens
(`docs/TESTING_AGENTS.md`); without the helpers it takes far longer. Start with
`--dry-run`, then a category or two.

**Where the results are**: `USER-DATA/test-battery/<time>-<name>/` (not in git):

* `RESULTS.md`: one table row per run, totals per setup (model, effort, helpers),
  and what every column means. `results.json`: the same as data.
* `runs/<run>/SUMMARY.md`: that run in a few lines, the check's full answer, and
  where to read more: `report.txt` (every step and tool call, in order) and
  `verbose-log.txt` (the agent's reasoning step by step) of its agent run, the
  request it was given, and its workspace (open it in the page).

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
(minutes; tokens as the program reports them, input with cache reads plus output;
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
  measure complexity exactly.
* **The agent sees the testbench** and may use it; it must not change it or the
  design, and grading ignores its copies.
* **Helpers on and off are both run by default.** With the helpers (automatic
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
  limits, and a test battery can be stopped and resumed (`--resume`).
* **No agent-starts-agent here**: no case is large enough to need delegation.
  The owner said that for larger designs it may be wanted; nothing prevents it
  later.
