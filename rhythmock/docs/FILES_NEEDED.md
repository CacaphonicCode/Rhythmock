# Files needed for an accurate test environment

This lists the specific files rhythmock needs from a real Cadence setup, in
order of how much each one improves accuracy, with commands to locate them.
Paths and file names differ between kits, so the commands search by pattern;
treat the example names as typical, not guaranteed.

Read the last section on licensing before copying anything off the machine
the kit is installed on.

This is the generic, kit-independent list. For the owner's own kit there is
a step-by-step version in plain language, with the actual paths, the
Virtuoso/Calibre clicks for the reference results and a check for every
file: `FILES_TO_COLLECT.md` in the repository's top folder.

## Summary

| # | what | typical name | used for | needed? |
|---|---|---|---|---|
| 1 | Virtuoso technology file, ASCII | `<techlib>.tf`, or dumped from `<techlib>/tech.db` | layers, vias, grids, every DRC rule | required |
| 2 | Stream layer map | `*.layermap`, `*.map` | GDS layer numbers | required unless the `.tf` has `streamLayers` |
| 3 | Reference layouts with the real tool's DRC/LVS reports | `*.gds` + report files | proving the checks agree with Cadence | needed for "accurate"; nothing else substitutes |
| 4 | Standard-cell library: LEF | `*.lef` (macro) and `*tech*.lef` / `*.tlef` | cell sizes, pins, row site | for cell-based layout |
| 5 | Standard-cell library: Liberty | `*.lib` (one corner is enough) | Verilog synthesis | for Verilog input |
| 6 | Standard-cell library: GDS | `*.gds`, `*.gds2` | real cell geometry in DRC | for cell-based layout |
| 7 | Standard-cell library: CDL | `*.cdl`, `*.sp` | transistor-level schematic and LVS | recommended |
| 8 | Names and sizes of the sign-off decks | Assura / PVS / Calibre rule files | knowing what the `.tf` leaves out | list only, see below |
| 9 | Versions | Virtuoso version, PDK name and version | interpreting the above | one line each |
| 10 | Display resource file | `display.drf` | layer colours (not read yet) | optional |

Not needed: device models (`*.scs`, `*.lib` for Spectre), PCell code, QRC /
extraction tech files, the binary `tech.db` itself, simulation setups.

## Where things usually are

Start from the directory you launch Virtuoso in:

```sh
which virtuoso && virtuoso -W          # install location and version string
cat cds.lib                            # library name -> path; follow INCLUDE lines
grep -hiE '^\s*(DEFINE|INCLUDE|SOFTINCLUDE)' cds.lib
```

The `DEFINE <lib> <path>` lines give the PDK technology library and the
standard-cell library. Their parent directory is the PDK root. If you do not
know which library is the technology library, in the Virtuoso CIW:

```
techGetTechLibName(ddGetObj("myDesignLib"))     ; tech library attached to a design library
```

Set a variable for the searches below (several roots are fine):

```sh
PDK="/path/to/pdk /path/to/stdcell_lib"
```

## 1. Technology file (required)

The live copy is the binary `tech.db` inside the technology library:

```sh
find $PDK -maxdepth 5 -name tech.db
```

Many kits also ship the ASCII source:

```sh
find $PDK -iname '*.tf' -size +10k
```

If there is no ASCII copy, or you want to be sure it matches what Virtuoso
uses, dump it. In the CIW: Tools, Technology File Manager, Dump; select the
technology library, tick all classes, give an output file. Or in SKILL:

```
tf = techGetTechFile(ddGetObj("TECHLIB"))
tcDumpTechFile(tf "/tmp/TECHLIB.tf")           ; see the function's help if the arguments differ in your version
```

Checks:

```sh
grep -cE '^\s*(constraintGroups|physicalRules|layerDefinitions|viaDefs)\(' TECHLIB.tf   # expect 3 or more
grep -nE 'refTechLibs|techLibs' TECHLIB.tf     # the kit is split over several tech libraries
```

If the second command prints library names, the rules are spread over those
libraries: dump each of them as well. rhythmock currently reads one file, so
tell me and I will add merging.

## 2. Stream layer map

A text file with lines of `layerName purposeName gdsLayer gdsDatatype`.

```sh
find $PDK \( -iname '*.layermap' -o -iname '*layer*map*' -o -iname '*stream*map*' -o -iname '*.map' \) -size -500k
grep -lE '^\s*\w+\s+(drawing|pin|net)\s+[0-9]+\s+[0-9]+' $(find $PDK -iname '*.map' -o -iname '*.layermap')
```

It is the same file given as "Layer Map" in File, Export, Stream.

## 3. Reference layouts with real results

This is what turns "reads the same rules" into "gives the same answers".
For two or three small layouts (an inverter, a NAND, a few routed cells):

* the layout as GDS (File, Export, Stream, with the layer map from item 2);
* the DRC report of the tool you normally use on it (Assura `*.err` summary,
  PVS `*.rpt` / ASCII results, or Calibre `*.rep` / `*.results`);
* ideally one clean layout and one with deliberate violations: a wire that
  is too narrow, two shapes too close, a via with too little enclosure, a
  shape off grid;
* for LVS: the schematic as CDL (File, Export, CDL) and the LVS report.

With these, each violation the real tool reports can be compared against
rhythmock's report for the same GDS.

## 4 to 7. Standard-cell library

Only needed if agents should place library cells in this technology
(freeform, transistor-level layout needs items 1 and 2 only).

```sh
find $PDK \( -iname '*.lef' -o -iname '*.tlef' \)                       # macro LEF and technology LEF
find $PDK -iname '*.lib' -size +200k | xargs grep -lE '^\s*library\s*\(' # Liberty (skips cds.lib and friends)
find $PDK \( -iname '*.gds' -o -iname '*.gds2' -o -iname '*.gdsii' -o -iname '*.oas' \)
find $PDK \( -iname '*.cdl' -o -iname '*.sp' -o -iname '*.spi' -o -iname '*.cir' \) | xargs grep -liE '^\s*\.subckt'
```

Typical layout of a cell library directory: `lef/`, `timing/` or `lib/`,
`gds/`, `cdl/` or `netlist/`, `verilog/`, and an OpenAccess library (`oa/`).
Pick one Liberty corner (typical). The LEF, GDS and CDL must describe the
same cells.

If the cells exist only as OpenAccess layout views, stream the library out
once from Virtuoso (File, Export, Stream, whole library) or with the
`strmout` command line tool (`strmout -help` for its options).

## 8. Sign-off decks: list them, do not send them yet

rhythmock does not read Assura, PVS or Calibre rule files (see
`LIMITATIONS.md`). Knowing which exist and how large they are tells us how
much the technology file alone leaves unchecked:

```sh
find $PDK \( -ipath '*assura*' -o -ipath '*pvs*' -o -ipath '*calibre*' -o -ipath '*drc*' -o -ipath '*lvs*' \) \
     -type f \( -iname '*.rul' -o -iname '*.drc' -o -iname '*.lvs' -o -iname '*.svrf' -o -iname '*.cal' \
                -o -iname 'techRuleSets' -o -iname '*tech.lib' \) -exec wc -l {} +
```

## 9. Versions

```sh
virtuoso -W
ls $PDK                                   # the directory name usually carries the PDK version
find $PDK -maxdepth 2 \( -iname 'README*' -o -iname '*release*note*' -o -iname '*version*' \)
```

## Putting it together

Put the kit in a folder of its own in `USER-DATA/ProcessDesignKit/` (git
ignores every folder there except `freepdk45/`), copy
`USER-DATA/ProcessDesignKit/freepdk45/pdk.toml` into it, edit the paths, then (the kit's
folder name works in place of its path, e.g. `--pdk mykit`):

```sh
rhythmock --pdk /path/to/mykit info                       # parses? lists constraint groups
rhythmock --pdk /path/to/mykit --workspace ws flow examples/counter4.v --top counter4
python - <<'EOF'
import json; d = json.load(open("ws/counter4/drc_report.json"))
print(d["rules_checked"], "rules checked;", len(d["unsupported_rules"]), "unsupported:", d["unsupported_rules"])
EOF
```

Things to set in `pdk.toml` for a new kit are listed in `PDK_GUIDE.md`.

## Licensing: what may leave the machine

* Foundry PDKs are under NDA. Do not upload their files to a chat or any
  cloud service unless your agreement allows it. rhythmock runs offline, so
  the kit can stay where it is installed.
* Cadence generic kits (GPDK045, GPDK090, GPDK180, `gsclib`) are not
  confidential foundry data, but they come with Cadence licence terms; check
  them before redistributing.
* Decks in Calibre SVRF, PVS or Assura syntax carry their vendor's licence.

If the files cannot be shared, this still helps and contains no rule values
or layer names; it only shows which kinds of constraint the file uses:

```sh
python - <<'EOF'
from collections import Counter
from rhythmock.pdk import Pdk
p = Pdk("/path/to/mykit")
for (section, name, nlayers), n in sorted(Counter((r.section, r.name, len(r.layers)) for r in p.tech.rules).items()):
    print(f"{n:5d}  {section:24s} {name}  ({nlayers} layer)")
print("groups:", p.tech.groups)
EOF
```

Each constraint kind in that list that rhythmock does not implement is a
gap I can then close without seeing the kit.
