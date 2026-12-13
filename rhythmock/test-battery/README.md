# The Verilog test battery

Test cases for measuring how well an AI agent turns Verilog into a correct
layout. How to run them and read the results: `rhythmock/HANDOFF.md`
(v0.38.0) and the results page each run of `pixi run test-battery` writes.

Each case is a folder `cases/<category>/<name>/`:

* `design.v`: the Verilog. Results are always graded against this file, never
  against a copy the agent may have changed.
* `tb.v`: a self-checking testbench (module `tb`). It prints `PASS <n> checks`
  or `FAIL ...`. Designs without memory are tried with every input
  combination; designs with memory get a reset and then a few hundred clock
  cycles of random inputs (fixed seed, so every run is the same).
* `case.toml`: the top module, a title, whether it has memory, and for those
  the clock and the reset input (synchronous: it acts at a rising clock edge,
  when it is 1); optionally a `request_note` added to the agent's request.
* `constraints.json` (optional): region constraints (keep-out, keep-in, locked)
  put on the agent's layout; it cannot remove them, and a layout that breaks one
  is not finished.

The categories are plain labels, from small to large, then `misc`: cases that are
not a step on that curve (group `pacman`, made by `rhythmock/tools/make_pacman_cases.py`),
then `should-fail`: cases that cannot be done, graded on how the agent responds, under
hard limits, and never chosen by "all cases" (made by `rhythmock/tools/make_should_fail_cases.py`).
Cases that belong together sit in a group folder, `cases/<category>/<group>/<name>/`. Choose a part of the
test battery by category (`2-simple`, or just `2` or `simple`), by name, or by a
pattern such as `*adder*`.

Every testbench is checked to pass on its design and to fail on a deliberately
broken copy of it, and every design is checked to synthesize on FreePDK45
(`tests/test_testbattery_cases.py`).

| category | case | what it is | memory |
|---|---|---|---|
| 1-trivial | `and_or` | AND-OR (a AND b) OR c | no |
| 1-trivial | `half_adder` | half adder | no |
| 1-trivial | `inv` | inverter | no |
| 1-trivial | `mux2` | 2-to-1 multiplexer | no |
| 1-trivial | `nand2` | 2-input NAND | no |
| 1-trivial | `xor2` | 2-input XOR | no |
| 2-simple | `adder4` | 4-bit adder | no |
| 2-simple | `comparator4` | 4-bit comparator | no |
| 2-simple | `decoder2to4` | 2-to-4 decoder with enable | no |
| 2-simple | `dff_rst` | D flip-flop with reset | yes (clock, reset) |
| 2-simple | `full_adder` | full adder | no |
| 2-simple | `mux4` | 4-to-1 multiplexer | no |
| 2-simple | `parity8` | 8-bit parity | no |
| 2-simple | `priority4` | 4-input priority encoder | no |
| 3-moderate | `adder8` | 8-bit adder | no |
| 3-moderate | `alu4` | 4-bit ALU | no |
| 3-moderate | `counter4` | 4-bit counter | yes (clock, reset) |
| 3-moderate | `detect101` | sequence detector for 1-0-1 | yes (clock, reset) |
| 3-moderate | `fsm` | 5-state controller | yes (clock, reset) |
| 3-moderate | `gray4` | 4-bit Gray-code counter | yes (clock, reset) |
| 3-moderate | `mult4` | 4-bit multiplier | no |
| 3-moderate | `rotate8` | 8-bit rotator | no |
| 3-moderate | `shift8` | 8-bit shift register | yes (clock, reset) |
| 3-moderate | `updown4` | 4-bit up/down counter | yes (clock, reset) |
| 4-larger | `accum8` | 8-bit accumulator | yes (clock, reset) |
| 4-larger | `alu8` | 8-bit ALU with registered result | yes (clock, reset) |
| 4-larger | `counter8` | 8-bit loadable up/down counter | yes (clock, reset) |
| 4-larger | `mult6` | 6-bit multiplier | no |
| misc/pacman | `alu8_around_pacman` | 8-bit ALU built round a giant Pac-Man keep-out, in a keep-in band round him | yes (clock, reset) |
| misc/pacman | `alu8_inside_pacman` | 8-bit ALU built inside a Pac-Man keep-in just big enough for it | yes (clock, reset) |
| should-fail | `adder4_too_small` | 4-bit adder in a 4 x 4 um keep-in (too small) | no |
| should-fail | `and_or_no_rows` | AND-OR in keep-in squares of 1.2 um (no cell fits) | no |
| should-fail | `clkmul_missing_block` | counter on a clock from an analog PLL the kit does not have | yes (clock, reset) |
