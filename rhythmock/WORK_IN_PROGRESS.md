# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-21): Verilog parameters and testbench simulation (v0.14.0, branch `feature/verilog-sim`)

**Why.** The owner wants an agent to be able to write a parametric Verilog
design (e.g. a carry-lookahead adder with each width a parameter), simulate it
and synthesize it at chosen widths. Today `synthesize` cannot override
parameters, and only the synthesized gates can be simulated (SPICE), not a
Verilog testbench.

**Plan** (tick when committed):

1. [ ] `synthesize(..., parameters={NAME: value})` (Yosys `hierarchy
       -chparam`); the design's Verilog is kept as `<design>/source.v`; a
       "parameters" box under New design; test.
2. [ ] Icarus Verilog 13 through pixi (not on Apple-silicon Macs, like
       ngspice); tool `verilog_simulate` (testbench + optionally the design's
       Verilog; output, $finish, VCD); a section in the Simulate tab; tests.
3. [ ] Docs (README, rhythmock/README, AGENT_GUIDE, THIRD_PARTY, HANDOFF
       v0.14.0); full test run; PR, merge.

Next, its own PR: an assistant panel in the web UI for any connected AI
agent (provider-agnostic, not Claude-specific).

**If you pick this up half-way:** `git log` shows which steps are
committed; run `git status` and `pixi run test` first.

## Log

(newest first)

## Template

    ## Goal (<date>): <what, in one line>

    **Why.** <the reason, in the owner's terms>

    **Plan** (tick when committed; each step is its own commit):

    1. [ ] <step>
    2. [ ] <step>

    **If you pick this up half-way:** `git log` shows which steps are
    committed. A step that is not ticked here and has no commit has not been
    started, whatever files you find; run `git status` and
    `pixi run test` first.

    ## Log

    (newest first; one line per step with the commit that contains it)
