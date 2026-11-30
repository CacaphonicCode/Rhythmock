# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-30): a battery of Verilog test cases, a definitive layout-vs-Verilog check, and a runner for agents

**Why.** The owner wants to measure how well AI agents turn Verilog into a
correct layout: (A) a set of Verilog modules with testbenches, from trivial
to a decent ALU, sorted into a few complexity categories so that a category
can be run alone; (B) a reliable, ideally definitive, check that a layout's
logic matches a Verilog file, its settings in the page, the command line and
the MCP tools alike; (C) a way to run an agent on every case (or a chosen
part) with chosen models and effort levels and limits, giving for each run a
log with the agent's reasoning and a short summary, and a table over all
runs. The owner's answers to the open points (2026-11-30): try a formal proof
for B and fall back to simulation only if it cannot be done; the agent may
see the testbench but grading always uses the originals; the automatic
helpers on/off is a setting, both are run, and the results page explains
the difference; categories are plain labels; no deep or highly technical
changes beyond B's proof.

**Plan** (tick when committed; each step is its own commit):

1. [x] A: `rhythmock/battery/cases/<category>/<name>/` with `design.v`,
   `tb.v` (self-checking: prints PASS or FAIL) and `case.toml` (top, clock,
   reset, what to ask). Categories: 1-trivial, 2-simple, 3-moderate,
   4-larger. Tests: every testbench passes on its design, every design
   synthesizes on FreePDK45.
2. [ ] B: the tool `verify_against_verilog`: a proof with Yosys that the
   design's schematic does what the Verilog does (combinational: for every
   input; with memory: from reset, by induction, else up to a stated number
   of cycles), LVS for the layout, and a SPICE run of the layout on test
   vectors from the Verilog as a second opinion. In the Check tab, as a
   tool for agents, and on the command line.
3. [ ] C1: `agent prompt` gets an effort level (`effort_args` in
   assistants.toml), limits on tokens and design-tool calls, and a switch
   that withholds the automatic place-and-route helpers.
4. [ ] C2: `pixi run battery`: runs chosen cases x models x effort levels x
   helpers on/off; per run a summary next to its full log, and one results
   page with a table and an explanation; can resume.
5. [ ] A short pilot with a real agent on two trivial cases.
6. [ ] Docs, version 0.38.0, full tests, PR.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and `pixi run test`
first.

**Also still true:** parasitics work (B12) on hold.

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
