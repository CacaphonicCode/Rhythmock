# Rhythmock

A test bench for one question: **can AI models do chip layout?**

The software in `rhythmock/` is a mock of Cadence Virtuoso. It is a Python
environment with an MCP server that AI agents use to lay out circuits. It:

* reads a Cadence kit (technology file, layer map, LEF, Liberty, CDL);
* turns Verilog into a schematic, then lets an agent build the layout;
* checks the layout with **DRC and LVS** (the rule and connectivity checks
  the real tools run);
* supports obstacles ("keep out of region X") to test whether agents cope;
* offers everything an agent can do in a web UI as well, so a person can watch
  and edit.

> **Models: read `FOR_FUTURE_MODELS.md` first** (rules, reading order,
> checklists). Then `REMINDERS.md`: the owner's open items, which you mention
> at the start of every session and after each task.
>
> **The owner is not a chip designer.** `OWNER_GUIDE.md` explains the project
> and every term in plain words; `FILES_TO_COLLECT.md` tells them, step by
> step, which files to fetch from the university machine and how.

## Where things stand

It works today on the open FreePDK45 + Nangate kit (rhythmock v0.8.0, 99
tests): Verilog in, placed and routed layout out, DRC against the technology
file and an open rule deck, LVS at cell and transistor level, SPICE
simulation, GDS/OASIS/SKILL exchange, the MCP server and the web UI. Real AI
agents (Claude Sonnet and Haiku) have finished three small layout tasks with
it. Details and how each part was verified: `rhythmock/HANDOFF.md`.

**The goal now is to match a real kit:** an <confidential kit> kit used on the owner's
university Cadence machine, covered by a confidentiality agreement (NDA).
Every needed kit file has been located there, and its structure (no values)
is summarised in `kit_data/`. What is open:

* the owner's four items in `REMINDERS.md` (rule-deck path, NDA clearance and
  export, reference results from Calibre, custom via cells);
* everything else, with steps and a check for when it is done:
  `rhythmock/docs/BACKLOG.md`.

## Files

| path | what |
|---|---|
| `README.md` | this file |
| `rhythmock.sh`, `rhythmock.bat`, `launcher.py` | the launcher: runs rhythmock, building or repairing its environment `RhythmockVirtEnv/` first when needed |
| `FOR_FUTURE_MODELS.md` | **instructions for models**: rules, reading order, checklists, supervision, pitfalls |
| `OWNER_GUIDE.md` | for the owner: what the project is, glossary, what each open item means, how to start a new model |
| `FILES_TO_COLLECT.md` | for the owner: every file and fact to fetch from the university machine by hand, with commands and checks |
| `REMINDERS.md` | the owner's open items, and the `--nda-ok` deck fix to make before the export |
| `rhythmock/` | the mock environment. Start with `rhythmock/docs/BACKLOG.md` (what is left), `HANDOFF.md` (state, module map), `RESTART_GUIDE.md` (installation) |
| `kit_summary.py` | runs on the university machine. Summarises the real kit without revealing NDA data, or (`--nda-ok`) exports it after clearance |
| `test_kit_summary.sh` | regression test for `kit_summary.py` (`bash test_kit_summary.sh`, expect 43 passed) |
| `KIT_SUMMARY.md` | guide to `kit_summary.py`, and everything known about the real kit |
| `kit_data/kit_summary_v10.txt` | latest summary of the real kit, produced on the university machine by v10 |
| `kit_data/<confidential kit>_pdk.toml.template` | the real kit's configuration, ready to copy into `rhythmock/pdks/private/<confidential kit>/` after clearance; lines marked TODO need values from the real files |

Files travel to and from the university machine with the file-transfer helper, which lives
in its own repository (cloned next to this one).

## Quick start

Nothing to install or activate by hand. The launcher builds its own Python
environment (`RhythmockVirtEnv/`) on first use, about 3 minutes with internet,
and deletes and rebuilds it whenever it is broken, moved or out of date. It
needs Python 3.10 or newer.

    ./rhythmock.sh flow rhythmock/examples/counter4.v --top counter4   # Linux, macOS, WSL: the whole chain on the open kit
    rhythmock flow rhythmock\examples\counter4.v --top counter4        # Windows Command Prompt (runs rhythmock.bat)
    ./rhythmock.sh --test                                              # the test suite
    ./rhythmock.sh --rebuild                                           # rebuild the environment from scratch

Everything after the script name goes to the `rhythmock` command; with no
arguments the launcher prints its help. Setting up by hand instead, and the
optional programs a few tests use (`ngspice`, the KLayout application, Chrome;
without them those tests are skipped): `rhythmock/RESTART_GUIDE.md`.

## Licence

All Rights Reserved; see `LICENSE`. The bundled open kit files keep their own
licences (`rhythmock/THIRD_PARTY.md`).
