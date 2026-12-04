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
yowasp-yosys (ISC), mcp (MIT), matplotlib (Matplotlib License, BSD-style; the test battery's charts), pytest (MIT). Optional external programs: ngspice (BSD), Icarus Verilog (GPL), KLayout (GPL), Playwright (Apache 2.0) with Chrome or Chromium.

Optional second opinions on the parasitics, only in the pixi environment
`extract` (not installed by default, not bundled): kpex 0.12.0
(https://github.com/iic-jku/kpex, GPL-3.0-or-later), run as a separate program
by the comparison tests; rhythmock's code does not import it. Its formulas were
read to understand Magic's fringe model; rhythmock's implementation is its own,
with the numbers taken from open_pdks (Apache 2.0). FasterCap 6.4.0
(https://github.com/iic-jku/FasterCap with its LinAlgebra and Geometry
libraries, LGPL-2.1) is downloaded as source at a fixed commit and built by
`tools/fastercap/build.py` when the owner asks for it; kpex runs it as a
separate program. Its build tools come from conda-forge (the environment
`fastercap-build` of the top folder's `pixi.toml`).

Magic 8.3.709 (https://github.com/RTimothyEdwards/magic, its own permissive
licence: "LICENSE" in its source, copyright Regents of the University of
California) is likewise downloaded as source at a fixed commit and
built by `tools/magic/build.py` when the owner asks for it, with build tools
from conda-forge (the environment `magic-build`); the comparison tests run it
as a separate program. Its technology file for GF180MCU is made at build time
from five files of open_pdks (https://github.com/fossi-foundation/open-pdks,
`gf180mcu/magic/`, Apache 2.0) at commit 2fdf40d5, downloaded then and checked
against checksums; they are not in this repository. The lines of one kit
variant are picked out by rhythmock's own code, written from the description
in the header of open_pdks' `common/preproc.py`.

## GF180MCU

Under `USER-DATA/ProcessDesignKit/gf180mcu/`, these are unmodified copies from
https://github.com/google/globalfoundries-pdk-libs-gf180mcu_fd_pr at commit
9f992d5a9186d1f7820c58f039c484ad35b2edea (2023-05-31), Apache 2.0
(`reference/licenses/APACHE-LICENSE-2.0.txt`, copyright GlobalFoundries PDK Authors):

| file | origin in that repository |
|---|---|
| `parametric_cells/cells/` (Python and the BJT / e-fuse GDS files) | `cells/klayout/pymacros/cells/` |
| `device_models/sm141064.ngspice`, `design.ngspice`, `smbb000149.ngspice` | `models/ngspice/` |
| `design_rules/gf180mcu.drc`, `gf180mcu_antenna.drc`, `gf180mcu_density.drc` | `rules/klayout/drc/` |
| `design_rules/README.drc.md` | `rules/klayout/drc/README.md` |
| `design_rules/gf180mcu.lvs` | `rules/klayout/lvs/gf180mcu.lvs` (kept for reference; rhythmock does its own LVS) |

`technology/gf180mcu.tf`, `pdk.toml` and the READMEs there are rhythmock's own:
the technology file was written from the layer numbers and rule values of
`design_rules/gf180mcu.drc`.
