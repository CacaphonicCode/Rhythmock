# GF180MCU

A free 180 nm kit by GlobalFoundries and Google (Apache 2.0). It is here because
it is a real kit with **parametric cells**: its transistors are drawn by the
kit's own program from a few parameters (width, length, fingers, voltage), and
its simulation models belong to exactly those shapes.

* `parametric_cells/cells/`: the kit's KLayout Python cells. rhythmock runs them
  in a process of their own. The code was read before it was first run
  (2026-11-25): it only draws shapes with KLayout. The BJT and e-fuse cells load
  fixed GDS files from a path in the user's `~/.klayout` folder, so they do not
  work here.
* `device_models/`: the kit's ngspice models (typical corner).
* `design_rules/gf180mcu.drc`: the kit's own DRC deck for KLayout, run by
  rhythmock with the settings of option C (5 metal layers). The antenna and
  density decks and the LVS deck are kept for reference.
* `technology/gf180mcu.tf`: rhythmock's own; layers and rules taken from the
  deck (each rule names its source).

Where every file came from: `rhythmock/THIRD_PARTY.md`. Not here: a standard
cell library (the kit has them in other repositories), so synthesis, placement
and routing of logic do not work with this kit yet; designs are drawn from its
parametric cells.
