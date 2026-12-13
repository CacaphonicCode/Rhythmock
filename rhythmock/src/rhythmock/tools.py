"""The tool set: one definition shared by the MCP server and the web UI.

`build_tools(session)` returns plain functions (name, signature and
docstring are what an MCP client or the UI's tool console shows).  Anything
added here is available in both places.
"""
from __future__ import annotations

import inspect
from typing import Any, Callable

from .api import Session


def usage(fn: Callable) -> str:
    """'name(arg: type, arg: type = default)' of a tool, for error messages and listings."""
    parts = []
    for n, p in inspect.signature(fn).parameters.items():
        ann = p.annotation if isinstance(p.annotation, str) else getattr(p.annotation, "__name__", "")
        txt = f"{n}: {ann}" if ann and p.annotation is not p.empty else n
        parts.append(txt if p.default is p.empty else f"{txt} = {p.default!r}")
    return f"{fn.__name__}({', '.join(parts)})"


def check_arguments(fn: Callable, arguments: dict | None) -> str | None:
    """Problem with the argument *names* of a tool call, as a message that says how to fix
    it, or None. Without this a missing argument is reported in the validation library's
    own words and a misspelt optional argument is ignored without a word."""
    params = inspect.signature(fn).parameters
    given = set(arguments or {})
    missing = [n for n, p in params.items() if p.default is p.empty and n not in given]
    unknown = sorted(given - set(params))
    if not missing and not unknown:
        return None
    parts = []
    if missing:
        parts.append(f"missing required argument{'s' if len(missing) > 1 else ''} " + ", ".join(map(repr, missing)))
    if unknown:
        parts.append(f"unknown argument{'s' if len(unknown) > 1 else ''} " + ", ".join(map(repr, unknown)))
    msg = f"{'; '.join(parts)}. Usage: {usage(fn)}"
    if "design" in missing:
        msg += ". `design` is the name of the design to work on (list_designs shows the existing ones)"
    return msg


def build_tools(S: Session, allow_auto: bool = True, allow_constraints: bool = True) -> list[Callable]:
    tools: list[Callable] = []

    def tool(fn):
        tools.append(fn)
        return fn

    # ---- PDK ---------------------------------------------------------
    @tool
    def pdk_info() -> dict:
        """Overview of the loaded PDK: drawable layers, layer functions, routing
        directions and grids, via definitions, standard-cell site, config, and
        `devices`: how hand-drawn transistors (and other devices) are recognised
        by transistor-level LVS - which layers make a device, how W and L are
        measured, how the bulk is treated."""
        return S.pdk_info()

    @tool
    def pdk_rules(layer: str | None = None, detail: bool = False) -> dict:
        """Everything DRC checks. `rules`: the Virtuoso tech file constraints, one per
        line as {"id": "minSpacing(metal1)", "value": 0.065}. `deck_rules`: the rules of
        the PDK's rule deck (id and text), checked in addition - a layout must pass both.
        Give `layer` (e.g. "metal2") to get only the rules that mention it; the full list
        is long. detail=true adds each rule's constraint group and section and a text on
        how every rule kind is checked."""
        return S.pdk_rules(layer, detail)

    @tool
    def pdk_via_defs(layer: str | None = None) -> dict:
        """Vias that can be placed with layout_add_shapes type="via".
        `via_defs`: standard vias of the tech file (cut size and spacing, default metal
        enclosures enc1/enc2 = [x, y], rows/cols selectable); `pads` is the size of the
        metal pads of a 1x1 via and `hint` says when a default pad is narrower than the
        layer's minimum width. `fixed_via_defs`: fixed-geometry vias with their shapes
        relative to the via origin. `not_placeable`: vias the tech file names but whose
        geometry is not part of the PDK files. Give `layer` (e.g. "contact" or "metal1")
        to list only the vias that touch it. A via is only a shorthand for rectangles on
        its layers; drawing those yourself is equivalent."""
        return S.pdk_via_defs(layer)

    @tool
    def pdk_list_cells(pattern: str = "*") -> dict:
        """Library cells matching a glob pattern, with size and signal pins."""
        return S.pdk_list_cells(pattern)

    @tool
    def pdk_cell_info(cell: str) -> dict:
        """Full description of a library cell: pin geometry (relative to the
        cell origin), obstructions and transistor-level netlist."""
        return S.pdk_cell_info(cell)

    @tool
    def pdk_pcells(cell: str | None = None) -> dict:
        """The kit's parametric cells: devices that its own program draws from parameters.
        They are placed, never drawn: only their parameters can be chosen. With `cell`:
        its parameters (type, default, allowed values), the device it is, and the sizes
        its simulation model was made for."""
        return S.pdk_pcells(cell)

    # ---- designs / schematic -----------------------------------------
    @tool
    def list_designs() -> dict:
        """Designs present in the workspace, and whether an MCP server (an
        agent) is attached to it, with its settings."""
        return S.list_designs()

    @tool
    def synthesize(design: str, top: str, verilog_path: str | None = None,
                   verilog_source: str | None = None, reset_layout: bool = True,
                   parameters: dict | None = None) -> dict:
        """Synthesize Verilog (file path or inline source) with Yosys onto the
        PDK cell library and store the result as the schematic of `design`.
        `top` is the top module name. `parameters` overrides parameters of the
        top module, e.g. {"A_WIDTH": 8, "MODE": "fast"}. The Verilog is kept with
        the design (verilog_simulate can run it with a testbench). Region
        constraints are kept."""
        return S.synthesize(design, top, verilog_path, verilog_source, reset_layout, parameters)

    @tool
    def verilog_get(design: str, version: int | None = None) -> dict:
        """The Verilog kept with a design: `source` (the text `synthesize` was last given),
        its `top` module and `parameters`, and `schematic_built_from_it` (false after an
        undo past that synthesis or when the schematic was imported since; null when not
        recorded). `kept` is false for a design that has none. `versions` lists every text
        synthesize was given for the design, oldest first (1 = the original); `version`
        returns that one instead. To change a design's Verilog, or to go back to an earlier
        version, call `synthesize` with the text as `verilog_source`."""
        return S.verilog_get(design, version)

    @tool
    def schematic_import(design: str, path: str, fmt: str = "auto", top: str | None = None,
                         reset_layout: bool = True) -> dict:
        """Use an existing netlist file as the schematic instead of synthesizing:
        fmt = spice | cdl (X instances of library cells, M transistors, user
        subcircuits are flattened; `top` = subcircuit name, default the one
        nobody instantiates) | verilog (gate-level netlist of library cells,
        taken as-is; `top` = module name) | json (rhythmock schematic) | auto."""
        return S.schematic_import(design, path, fmt, top, reset_layout)

    @tool
    def schematic_get(design: str, part: str = "summary") -> dict:
        """Read the schematic. part = summary | instances | nets | all."""
        return S.schematic_get(design, part)

    @tool
    def schematic_export(design: str, fmt: str = "spice", path: str | None = None) -> dict:
        """Write the schematic as spice (cell level), spice_transistor
        (flattened to MOSFETs), verilog, svg (drawing) or json."""
        return S.schematic_export(design, fmt, path)

    @tool
    def schematic_new(design: str) -> dict:
        """Create an empty schematic to be filled with schematic_edit."""
        return S.schematic_new(design)

    @tool
    def schematic_edit(design: str, op: str, instance: str | None = None, master: str | None = None,
                       connections: dict[str, Any] | None = None, pin: str | None = None,
                       net: str | None = None, port: str | None = None, direction: str | None = None,
                       params: dict | None = None) -> dict:
        """Edit the schematic by hand. op = add_instance (instance, master,
        connections{pin: net}) | remove_instance | connect (instance, pin, net)
        | add_port (port, direction, net) | remove_port
        | add_device (instance=name, master=model, connections={"d","g","s","b": nets,
          "w","l": microns}) for a primitive MOS transistor (sizes the kit's model does
          not cover are refused; pdk_info devices.limits has the ranges), or connections=
          {"kind": "R"|"C"|"D", "nodes": [a, b], "value": ohms | farads | um2}
          for a resistor, capacitor or diode (anode, cathode) | remove_device
        | add_pcell (instance=name, master=parametric cell, params={...}, connections={"d","g",
          "s","b": nets}): a transistor that is one of the kit's parametric cells (pdk_pcells)
        | set_params (instance, params={...}): change a parametric cell's parameters."""
        return S.schematic_edit(design, op, instance, master, connections, pin, net, port, direction, params)

    # ---- layout editing ------------------------------------------------
    @tool
    def layout_place(design: str, instance: str, x: float, y: float, orient: str = "R0",
                     master: str | None = None, params: dict | None = None) -> dict:
        """Place or move an instance; (x, y) is where the cell origin lands.
        orient = R0 | R90 | R180 | R270 | MX | MY | MXR90 | MYR90. Schematic
        instances use the schematic's cell; give `master` for physical-only
        cells such as fillers. A parametric cell of the schematic (add_pcell) is
        placed with the schematic's parameters; one that is not in the schematic
        needs `master` (its name) and `params`. layout_instance_pins then says
        where its terminals are."""
        return S.layout_place(design, instance, x, y, orient, master, params)

    @tool
    def layout_add_shapes(design: str, shapes: list[dict]) -> dict:
        """Add drawn objects (all or nothing). Each item is one of:
          {"type":"rect","layer":L,"bbox":[x1,y1,x2,y2],"net":N?}
          {"type":"path","layer":L,"points":[[x,y],...],"width":W,"net":N?}   square ends, extended W/2
          {"type":"polygon","layer":L,"points":[[x,y],...],"net":N?}
          {"type":"via","viadef":V,"x":X,"y":Y,"rows":1,"cols":1,"enc1":[ex,ey]?,"enc2":[ex,ey]?,"net":N?}
          {"type":"via","viadef":CUSTOM_VIA,"x":X,"y":Y,"orient":"R0"}     fixed-geometry via (see pdk_via_defs)
          {"type":"label","layer":L,"x":X,"y":Y,"text":PORT_NAME}
          {"type":"inst","name":I,"master":CELL,"x":X,"y":Y,"orient":"R0"}
        `net` is an optional annotation; connectivity is always extracted from geometry.
        A label names the net of the shape under it: use the layer of that shape (for a
        cell pin: the pin's layer, and a point on the pin such as its `anchor` from
        layout_instance_pins). Coordinates must be multiples of the manufacturing grid.
        Returns ids and bounding boxes, for vias the metal `pads`, keep-out warnings and
        `hints` (e.g. a via pad narrower than the minimum width of its layer, which is a
        DRC violation wherever the pad is not covered by a wider wire)."""
        return S.layout_add_shapes(design, shapes)

    @tool
    def layout_delete(design: str, ids: list[str]) -> dict:
        """Delete objects by id."""
        return S.layout_delete(design, ids)

    @tool
    def layout_modify(design: str, id: str, changes: dict) -> dict:
        """Change fields of one drawn object (ids come from layout_add_shapes / layout_query).
        `changes` holds the same fields the object was created with: rect {"bbox":[...]},
        path {"points":[[x,y],...]} or {"width":W}, polygon {"points":[...]}, via / label /
        instance {"x":X,"y":Y} (via also rows, cols, enc1, enc2; instance also orient; a
        parametric cell also {"params": {...}}: its shapes are made anew, and nothing else
        about them can be changed),
        any object {"layer":L} or {"net":N}. The result is checked like a new object; run
        run_drc afterwards."""
        return S.layout_modify(design, id, changes)

    @tool
    def layout_move(design: str, ids: list[str], dx: float, dy: float) -> dict:
        """Move objects (any type: shapes, vias, labels, instances) by dx, dy microns, as
        one step; all or none. Objects in a locked region cannot move, and nothing moves
        if one object would land in a locked or enforced keep-out region."""
        return S.layout_move(design, ids, dx, dy)

    @tool
    def layout_flatten(design: str, ids: list[str]) -> dict:
        """Owner only: replace placed cells by their shapes, which can then be edited. A
        flattened parametric cell is no longer the kit's device: its simulation model was
        not measured on what it becomes, and the schematic then treats it as a drawn device.
        Agents cannot do this."""
        return S.layout_flatten(design, ids)

    @tool
    def undo(design: str, steps: int = 1) -> dict:
        """Undo the last change to a design (layout, schematic or region constraints),
        `steps` times. The history is shared with the web UI and kept on disk. An agent can
        undo only its own changes: if the last change was made by the owner, this fails and
        says so. The result names what was undone and what could be undone next."""
        return S.undo(design, steps)

    @tool
    def redo(design: str, steps: int = 1) -> dict:
        """Redo what undo took back, `steps` times. Any new change ends what can be redone."""
        return S.redo(design, steps)

    @tool
    def design_history(design: str, limit: int = 10) -> dict:
        """Undo/redo steps (who made each change, with which tool, when) and saved versions.
        `unsaved_changes` says whether the design differs from its last saved version."""
        return S.design_history(design, limit)

    @tool
    def design_save(design: str, label: str = "") -> dict:
        """Save the design as a new numbered version, with an optional label. Edits are
        written to the design's files at once (that is how the web UI and agents share a
        design), but only saved versions are kept as points to return to."""
        return S.design_save(design, label)

    @tool
    def design_revert(design: str, version: int | None = None) -> dict:
        """Bring back a saved version (default: the last one), discarding the changes made
        since. The revert is itself a step, so undo takes it back."""
        return S.design_revert(design, version)

    @tool
    def design_save_as(design: str, new_design: str, label: str = "") -> dict:
        """Copy the design, as it is now, to a new design name and save it there as version 1.
        The original is not changed. Fails if the new name is taken."""
        return S.design_save_as(design, new_design, label)

    @tool
    def layout_clear(design: str, scope: str = "routing") -> dict:
        """Remove drawn shapes/vias/labels (scope='routing') or everything (scope='all')."""
        return S.layout_clear(design, scope)

    @tool
    def layout_query(design: str, bbox: list[float] | None = None, layer: str | None = None,
                     type: str | None = None, net: str | None = None, limit: int = 200) -> dict:
        """List layout objects filtered by region [x1,y1,x2,y2], layer, type
        (inst|rect|path|polygon|via|label) and/or net annotation. Also says which layers
        the design uses: `shapes_per_layer` (shapes drawn per layer, those inside placed
        cells and vias included, labels not counted; unused layers are left out) and,
        with a region, `shapes_per_layer_in_bbox`."""
        return S.layout_query(design, bbox, layer, type, net, limit)

    @tool
    def layout_instance_pins(design: str, instance: str) -> dict:
        """Absolute pin geometry of a placed instance, with the net each pin must connect to.
        Per pin shape: `layer`, `anchor` (a point that lies on the shape - good for a label
        or a via), `bbox` (bounding box only) and `points` (the outline). A pin that is
        not a rectangle also has `rects`: rectangles that together cover exactly the pin."""
        return S.layout_instance_pins(design, instance)

    @tool
    def layout_net(design: str, net: str) -> dict:
        """Terminals of one net (absolute pin shapes), shapes tagged with it and
        whether the layout currently connects it (opens / shorts)."""
        return S.layout_net(design, net)

    # ---- helpers --------------------------------------------------------
    if allow_auto:
        @tool
        def auto_place(design: str, utilization: float = 0.5, aspect: float = 1.0, origin_x: float = 0.0,
                       origin_y: float = 0.0, n_rows: int | None = None) -> dict:
            """Baseline helper: place all schematic instances in abutted rows
            (R0/MX alternating) with filler cells. Avoids constraint regions."""
            return S.auto_place(design, utilization, aspect, origin_x, origin_y, n_rows)

        @tool
        def add_power_straps(design: str, strap_width: float = 0.3, strap_gap: float = 0.3) -> dict:
            """Baseline helper: connect the supply rails of all rows with vertical
            straps on both sides of the core and add the supply labels."""
            return S.add_power_straps(design, strap_width, strap_gap)

        @tool
        def auto_route(design: str, nets: list[str] | None = None, rip_up: bool = False) -> dict:
            """Baseline helper: grid-route signal nets (all, or the given ones).
            Treats existing geometry and constraint regions as obstacles and
            reports the nets it could not finish."""
            return S.auto_route(design, nets, rip_up)

    # ---- verification ----------------------------------------------------
    @tool
    def run_drc(design: str, bbox: list[float] | None = None, limit: int = 100,
                include_library: bool = False) -> dict:
        """Check the layout against the tech-file rules, the PDK's rule decks (if any),
        the manufacturing grid and the region constraints. Optionally restrict the report
        to a region. Tech-file rules and a rule deck are independent checks, so one
        defect often appears twice (`n_by_source` gives the split); violations carry the
        rule, required and measured value and a bbox."""
        return S.run_drc(design, bbox, limit, include_library)

    @tool
    def run_lvs(design: str, level: str = "cell") -> dict:
        """Layout versus schematic. level='cell': pin-level connectivity of the
        placed library cells (opens, shorts, missing/extra instances, missing
        port labels) - this is what design_status uses. level='transistor':
        MOS devices are extracted from poly/active geometry (library cells and
        hand-drawn shapes) and compared with the transistor-level schematic."""
        return S.run_lvs(design, level)

    @tool
    def design_status(design: str) -> dict:
        """One-call progress report: unplaced instances, DRC and LVS summaries, done flag.
        LVS is at cell level for schematics of library cells and at transistor
        level when the schematic contains primitive devices."""
        return S.design_status(design)

    @tool
    def design_summary(design: str | None = None) -> dict:
        """Where a design stands, one line per stage, for a final summary: Verilog
        and its Icarus simulation, synthesis parameters, schematic and layout SPICE
        simulations (simulate_logic; give `expected` values so they can pass),
        placement, DRC, LVS, saving, done. Without `design`: every design in the
        workspace. Simulations are reported from their last run (marked if the
        design changed since); DRC and LVS are run now. `text` is the readable form."""
        return S.design_summary(design)

    # ---- constraints -------------------------------------------------------
    @tool
    def constraint_list(design: str) -> dict:
        """Region constraints of the layout and their current violations."""
        return S.constraint_list(design)

    if allow_constraints:
        @tool
        def constraint_add(design: str, kind: str, bbox: list[float] | None = None,
                           layers: list[str] | str = "all", mode: str = "notify", note: str = "",
                           x_range: list[float] | None = None, y_range: list[float] | None = None) -> dict:
            """Add a region constraint. kind = keepout (no geometry on `layers`
            inside the region) | keepin (geometry on `layers` must stay inside
            the region; several keep-in regions together make one allowed area)
            | locked (geometry on `layers` inside the region is frozen as it is now). Region as bbox=[x1,y1,x2,y2] or
            x_range/y_range. mode = notify (edits succeed with a warning and DRC
            reports a violation) | enforce (edits are rejected)."""
            return S.constraint_add(design, kind, bbox, layers, mode, note, x_range, y_range)

        @tool
        def constraint_remove(design: str, id: str) -> dict:
            """Remove a region constraint that you added (by = agent). Constraints
            set by the owner (by = owner) cannot be removed."""
            return S.constraint_remove(design, id)

    # ---- output --------------------------------------------------------------
    @tool
    def export_gds(design: str, path: str | None = None) -> dict:
        """Write the layout as GDSII (stream numbers from the PDK layer map)."""
        return S.export_gds(design, path)

    @tool
    def export_layout(design: str, fmt: str = "gds", path: str | None = None) -> dict:
        """Write the layout as gds or oasis (stream files, importable in Virtuoso
        with Stream In) or skill (a SKILL script that rebuilds it as a native
        Virtuoso cellview with instances of the PDK cells)."""
        return S.export_layout(design, fmt, path)

    @tool
    def layout_import(design: str, path: str, top: str | None = None, merge: bool = False) -> dict:
        """Load a GDSII/OASIS file (for example a Virtuoso Stream Out) as the
        layout of `design`. Cells named like PDK library cells become
        instances, other hierarchy is flattened, text becomes labels. If the
        design has a schematic, instance names are matched to it by connectivity.
        merge=false replaces the current layout."""
        return S.layout_import(design, path, top, merge)

    @tool
    def spice_netlist(design: str, source: str = "schematic", parasitics: bool | list[str] = True) -> dict:
        """Write the transistor-level SPICE subcircuit used for simulation.
        source = schematic (library cells expanded to transistors) | layout
        (devices and connections extracted from the drawn geometry, plus the
        wiring's parasitics: see `simulate`)."""
        return S.spice_netlist(design, source, parasitics)

    @tool
    def simulate(design: str, inputs: dict[str, Any], tstop_ns: float, source: str = "schematic",
                 outputs: list[str] | None = None, tstep_ns: float | None = None,
                 measures: dict[str, str] | None = None, load_ff: float = 1.0, max_points: int = 100,
                 parasitics: bool | list[str] = True) -> dict:
        """Transient SPICE simulation (ngspice) of the schematic or of the netlist
        extracted from the layout. `inputs` maps each input port to a stimulus:
          0 or 1                                       constant logic level
          {"volts": 0.4}                               constant voltage
          {"clock": {"period_ns": 2, "delay_ns": 0}}    square wave (also "pulse" with v1, v2, width_ns)
          {"bits": "0110", "period_ns": 1}              bit pattern
          {"pwl": [[t_ns, volts], ...]}                 piecewise linear
        `outputs` = ports to record (default: all non-driven ports). `measures`
        maps a name to an ngspice `meas tran` expression using port names, e.g.
        {"tphl": "trig v(a) val=0.55 rise=1 targ v(y) val=0.55 fall=1"}.
        Returns per signal min/max/final voltage and threshold crossings, sampled
        waveforms, measure results, average supply power and `outside_model_range`:
        devices whose size the kit's model was not made for (do not trust them). With source=layout
        the wiring's parasitics are in the netlist: parasitics = true (all), false
        (none) or a list of: wire_r (wire resistance), via_r (contact and via
        resistance), ground_c (capacitance to the substrate), coupling_c
        (capacitance between nets; left out, it goes to ground), junction_c
        (source/drain junctions). `parasitics` in the answer counts them;
        pdk_info says which the kit has values for."""
        return S.simulate(design, inputs, tstop_ns, source, outputs, tstep_ns, measures, load_ff, max_points,
                          parasitics)

    @tool
    def verilog_simulate(design: str | None = None, testbench_source: str | None = None,
                         testbench_path: str | None = None, include_design: bool = True,
                         extra_paths: list[str] | None = None, top: str | None = None,
                         parameters: dict | None = None, timeout_s: float = 60.0) -> dict:
        """Run Verilog as written, with Icarus Verilog (SystemVerilog 2012): a
        testbench (inline `testbench_source` or a file) together with the Verilog of
        `design` (kept when it was synthesized; include_design=false to leave it
        out) and any `extra_paths`. `top` is the root module (default: every module
        nothing instantiates); `parameters` override the root's. The testbench should
        print with $display and end with $finish. Returns the printed output, whether
        $finish was reached, lines containing FAIL, ERROR or MISMATCH, and waveform
        files ($dumpfile) in the design's sim/ folder. This simulates the Verilog
        itself; simulate / simulate_logic run the synthesized gates with SPICE."""
        return S.verilog_simulate(design, testbench_source, testbench_path, include_design, extra_paths, top,
                                  parameters, timeout_s)

    @tool
    def simulate_logic(design: str, source: str = "both", vectors: list[dict[str, int]] | None = None,
                       clock: str | None = None, period_ns: float = 2.0, outputs: list[str] | None = None,
                       expected: list[dict[str, int]] | None = None,
                       parasitics: bool | list[str] = True) -> dict:
        """Functional check by SPICE simulation. Applies one input vector per
        step ({port: 0|1}; unlisted inputs keep their value) and reads the
        outputs as 0/1/x at the end of each step. Without `vectors`, all input
        combinations are applied (combinational designs). With `clock`, that
        port is pulsed once per step after the inputs settle, so each step is
        one clock cycle. source = schematic | layout | both; "both" also lists
        the steps where layout and schematic disagree. `expected` (one
        {port: 0|1} per step) is compared too. `parasitics`: as in `simulate`."""
        return S.simulate_logic(design, source, vectors, clock, period_ns, outputs, expected, parasitics)

    @tool
    def verify_against_verilog(design: str, verilog_path: str | None = None, verilog_version: int | None = None,
                               top: str | None = None, clock: str | None = None, reset: str | None = None,
                               reset_active: int = 1, max_cycles: int = 20, spice_vectors: int = 24, seed: int = 1,
                               timeout_s: float = 300) -> dict:
        """Does the layout do what a Verilog file says? Three checks, one `verdict`:
        (1) a proof with Yosys that the schematic does what the Verilog does: without
        memory for every input combination; with memory from one reset cycle on, for
        every input sequence (if the induction does not close within `max_cycles`, it is
        checked for that many cycles only, and the verdict says so); (2) LVS: the layout
        is the schematic; (3) a second opinion: the layout simulated in SPICE on
        `spice_vectors` test steps (every combination when that few suffice; 0 = skip),
        compared with what the Verilog gives (Icarus Verilog). The reference is
        `verilog_path`, else version `verilog_version` of the design's kept Verilog,
        else its latest. `clock` and `reset` default to inputs named clk/clock and
        rst/reset (active 1) or rst_n/reset_n (active 0). `matches`: true (proven), false,
        or null (bounded or not decided). Needs a schematic of library cells."""
        return S.verify_against_verilog(design, verilog_path, verilog_version, top, clock, reset, reset_active,
                                        max_cycles, spice_vectors, seed, timeout_s)

    @tool
    def activity(design: str | None = None, limit: int = 30) -> dict:
        """Log of tool calls made in this workspace (through the MCP server and
        the web UI): totals per tool, errors, and the most recent calls."""
        return S.activity(design, limit)

    @tool
    def score(design: str, source: str = "mcp") -> dict:
        """Outcome and effort for one design: done flag, DRC / constraint / LVS
        numbers, and from the activity log the number of calls, edits, checks,
        helper uses, errors and time. source = mcp (agents) | ui | any."""
        return S.score(design, source)

    @tool
    def render(design: str, bbox: list[float] | None = None, layers: list[str] | None = None,
               width: int = 1200, show_drc: bool = False) -> str:
        """PNG picture of the layout (optionally a region / selected layers).
        Keep-out regions are red, locked regions orange, DRC markers magenta."""
        return S.render(design, bbox, layers, width, show_drc)

    render.returns_image = True
    # ---- asking the owner ---------------------------------------------
    @tool
    def ask_owner(question: str = "", options: list[str] | None = None, question_id: str | None = None) -> dict:
        """Ask the owner a question when the request leaves something important open
        that you should not guess (e.g. "favour speed, area or power?", a bit width,
        reset behaviour). Give `options` (2-6 short choices) where you can; the owner
        may also answer in their own words. It shows at the top of the owner's web
        page and returns {"answered": true, "answer": ...}. Ask few questions, and
        only ones that change the design. If nobody is watching the page (an
        unattended run), it returns at once with nobody_watching: then choose
        sensibly yourself and say what you chose. If the owner has not answered
        within about 45 s it returns a question_id: call again with only
        question_id to keep waiting, or carry on with a sensible choice."""
        from .questions import Questions
        return Questions(S.ws).ask(question, options, question_id)

    return tools
