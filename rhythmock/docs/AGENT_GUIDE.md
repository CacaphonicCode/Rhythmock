# Guide for an agent using the rhythmock MCP tools

Goal: turn a Verilog module into a layout for which `design_status` reports
`"done": true` (DRC clean, no region-constraint violations, LVS match).

All coordinates are microns. Shapes are checked on the manufacturing grid
(`pdk_info` reports it; 0.0025 for the bundled kit), so keep coordinates on it.

## Steps

1. `pdk_info`, then `pdk_rules` (optionally per layer) and `pdk_via_defs`.
2. `synthesize(design, top, verilog_path=... | verilog_source=...)` (with
   `parameters={"WIDTH": 8}` to override the top module's parameters), or
   `schematic_import(design, path)` when you are given a netlist (SPICE/CDL,
   gate-level Verilog) instead of RTL. `verilog_get(design)` returns the
   Verilog an existing design was made from, with the list of its earlier
   versions (`verilog_get(design, version=1)` is the original); to change it
   or go back, `synthesize` again with the text.
3. `schematic_get(design, "instances")` and `schematic_get(design, "nets")`.
4. `constraint_list(design)`: obstacles you must respect. Those with
   `"by": "owner"` were set by a person or the task and cannot be removed;
   a person may add more while you work.
5. Place every instance: `layout_place(design, instance, x, y, orient)`.
   Standard cells sit in rows of the site height (`pdk_info.sites`), rows
   alternate `R0` and `MX` so the supply rails of neighbours abut; an `MX`
   cell is placed with its origin at the top of its row. Keep x on multiples
   of the site width.
6. For each net, `layout_net(design, net)` returns the terminals with
   absolute pin shapes (each has an `anchor` point that is on the shape).
7. Draw with `layout_add_shapes`. Typical pattern: a via from the pin layer
   up, wires on higher metals, vias between them.
   * Use the `enc1` / `enc2` fields of a via to make its metal pads at least
     as wide as that metal's `minWidth`.
   * Do not let routing touch metal inside a cell that is not the pin you
     want; LVS reports `short_to_cell_internal_node`.
8. Supply: connect all VDD rails together and all VSS rails together.
9. Every schematic port, and each supply net, needs one
   `{"type":"label","layer":L,"x":X,"y":Y,"text":PORT}` on a shape of its net.
10. `run_drc` (use `bbox` to look at one area), `run_lvs`, `design_status`;
    `design_summary` for the final summary (it reports your Verilog and SPICE
    simulations too, so give `simulate_logic` the `expected` values).
    `render` returns a PNG; `show_drc=true` marks violations. Blue lines are
    the x = 0 and y = 0 axes; the numbers along the edges are microns.

`verilog_simulate(design, testbench_source=...)` runs your Verilog as written
with Icarus Verilog: the testbench is compiled together with the design's
Verilog; print results with `$display` (FAIL / ERROR / MISMATCH in capitals
are picked out) and end with `$finish`.

`verify_against_verilog(design)` decides whether your layout does what the
Verilog says: a proof that the schematic equals the Verilog (Yosys), LVS, and a
SPICE run of the layout against the Verilog's values. It names the inputs that
show a difference. Give `verilog_path` to check against another file; designs
with memory need a synchronous reset input (rst / reset are found by name).

`simulate_logic(design)` checks function with SPICE: it applies input vectors
to the schematic and to the netlist extracted from your layout and lists the
steps where they differ (`clock="clk"` for one clock cycle per vector).
`simulate` gives waveforms for stimuli you describe; with `source="layout"`
your wires load the nets with their capacitance.

If the schematic contains primitive devices (`schematic_get` shows
`n_primitive_devices` above zero) there may be no library cell to place: draw
the devices yourself (well, implant, active, poly, contacts, metal). A MOS
transistor is poly crossing active; its width is the active dimension along
the gate, its length the poly width. `design_status` then judges LVS at
transistor level, including W and L.

If the owner has switched on approval in the web UI, a call that changes
something waits until they press Allow or Deny; reading and checking never
wait. A refused call returns an error saying the owner did not approve it, and
nothing was changed: do not send it again unchanged.

`undo` takes back your last change (`redo` restores it; you can only undo
your own changes, not the owner's); `layout_move` shifts objects as one step;
`layout_query` lists objects by region,
layer, type or net tag, and says how many shapes the design has on each
layer (`shapes_per_layer`; a layer not listed there is unused). The `net` field on shapes is only a note for you:
connectivity always comes from the geometry.

If the helper tools `auto_place`, `add_power_straps`, `auto_route` are
present you may use them and then repair what they report as failed.

## Things earlier agents tripped over

* Every design tool takes `design`. An unknown argument name is an error.
* `pdk_rules(layer="metal2")` is short; the unfiltered list is long. It shows
  the tech-file rules and the rule-deck rules; a layout has to pass both.
* A via's own metal pad can be narrower than the minimum width of its layer.
  `pdk_via_defs` and the answer of `layout_add_shapes` carry a `hint` with the
  enclosure to use, or cover the whole pad with wire. A path reaches only
  `width/2` beyond its last point.
* A pin's `bbox` is a bounding box. For L- or U-shaped pins use `rects` or
  `anchor` to find a spot that is really on the pin.
* Labels go on the layer of the shape they name (pin layer + `anchor`).
* Every contact or via cut must lie completely inside the layers it connects.
* Full custom: `pdk_info` -> `devices` says how a transistor is recognised.
* One defect is usually listed twice in `run_drc` (tech file and deck).

## Reading the reports

* Rules named `<deck>:<rule>` (for example `FreePDK45:METAL1.4`) come from a
  rule deck and carry a `description` instead of `required` / `measured`.
* `pdk_via_defs` lists standard vias (parameterised) and fixed-geometry vias;
  place either with `{"type":"via","viadef":NAME,"x":..,"y":..}`.
* DRC `violations[]`: `rule` (for example `minSpacing(metal2)`), `required`,
  `measured`, `bbox`. `library_internal` counts violations that already exist
  inside untouched library cells; they are not yours to fix.
* DRC `constraint_violations[]`: geometry inside a keep-out region or a
  changed locked region.
* LVS `errors[]`: `open` (with the groups of terminals that are connected to
  each other), `short` (net names), `missing_port_label`, `missing_instances`,
  `extra_instances`, `master_mismatch`, `short_to_cell_internal_node`.
