# Bundled third-party files

## FreePDK45

Everything under `USER-DATA/ProcessDesignKit/freepdk45/` is redistributed unmodified (only sorted
into the kit's labeled folders; the READMEs and `pdk.toml` there are rhythmock's own).

| file | origin | licence |
|---|---|---|
| `technology/FreePDK45.tf`, `display.drf`, `layers.map` | FreePDK45 v1.4 (NCSU), as carried in https://github.com/VLSIDA/OpenRAM `technology/freepdk45/tf/` at commit 2f7b3866 | Apache 2.0 (`reference/licenses/APACHE-LICENSE-2.0.txt`, `reference/licenses/FreePDK45_README.txt`) |
| `cell_library/NangateOpenCellLibrary_typical.lib`, `.tech.lef`, `.macro.lef`, `.gds`, `.cdl` | Nangate Open Cell Library PDKv1.3_v2010_12, as carried in https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts `flow/platforms/nangate45/` at commit 73c804d4 | Apache 2.0 (`reference/licenses/NangateOpenCellLibrary_LICENSE.txt`, `reference/licenses/Nangate_README.md`) |

| `device_models/NMOS_VTL.inc`, `PMOS_VTL.inc` | FreePDK45 nominal transistor models (PTM based), from https://github.com/VLSIDA/OpenRAM `technology/freepdk45/models/tran_models/models_nom/` at commit 2f7b3866 | Apache 2.0 (`reference/licenses/models_APACHE-LICENSE-2.0.txt`) |

| `design_rules/FreePDK45.lydrc` | KLayout DRC deck for FreePDK45, from https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts `flow/platforms/nangate45/drc/` at commit 73c804d4; derived from https://github.com/klayoutmatthias/FreePDK45_for_KLayout | GPLv3 (stated in the file header). It is a separate data file that the `klayout` program interprets; rhythmock's code does not include or link it |

Not bundled on purpose: the FreePDK45 Calibre DRC/LVS decks. They are
covered by Mentor Graphics' SVRF Technology License Agreement, which limits
their use to Calibre and restricts disclosure. They can be found in the
FreePDK45 distribution (NCSU EDA wiki) and in
https://github.com/mflowgen/freepdk-45nm for reference under those terms.

Python dependencies (installed from PyPI, not bundled): klayout (GPL-3.0),
yowasp-yosys (ISC), mcp (MIT), pytest (MIT). Optional external programs: ngspice (BSD), Icarus Verilog (GPL), KLayout (GPL), Playwright (Apache 2.0) with Chrome or Chromium.
