"""The tool set: one definition shared by the MCP server and the web UI.

`build_tools(session)` returns plain functions (name, signature and
docstring are what an MCP client or the UI's tool console shows).  Anything
added here is available in both places.
"""
from __future__ import annotations

from typing import Any, Callable

from .api import Session


def build_tools(S: Session, allow_auto: bool = True, allow_constraints: bool = True) -> list[Callable]:
    tools: list[Callable] = []

    def tool(fn):
        tools.append(fn)
        return fn

    # ---- PDK ---------------------------------------------------------
    @tool
    def pdk_info() -> dict:
        """Overview of the loaded PDK: drawable layers, layer functions, routing
        directions and grids, via definitions, standard-cell site, config."""
        return S.pdk_info()

    @tool
    def pdk_rules(layer: str | None = None) -> dict:
        """Design rules taken from the Virtuoso tech file constraint groups
        (optionally only those mentioning `layer`), plus how each is checked."""
        return S.pdk_rules(layer)

    @tool
    def pdk_via_defs() -> dict:
        """Via definitions of the tech file: standard vias (cut size, spacing,
        enclosures; parameterised by rows/cols) and custom vias (fixed geometry;
        `placeable` tells whether the PDK supplies their shapes)."""
        return S.pdk_via_defs()

    @tool
    def pdk_list_cells(pattern: str = "*") -> dict:
        """Library cells matching a glob pattern, with size and signal pins."""
        return S.pdk_list_cells(pattern)

    @tool
    def pdk_cell_info(cell: str) -> dict:
        """Full description of a library cell: pin geometry (relative to the
        cell origin), obstructions and transistor-level netlist."""
        return S.pdk_cell_info(cell)

    # ---- designs / schematic -----------------------------------------
    @tool
    def list_designs() -> dict:
        """Designs present in the workspace."""
        return S.list_designs()

    @tool
    def synthesize(design: str, top: str, verilog_path: str | None = None,
                   verilog_source: str | None = None, reset_layout: bool = True) -> dict:
        """Synthesize Verilog (file path or inline source) with Yosys onto the
        PDK cell library and store the result as the schematic of `design`.
        `top` is the top module name. Region constraints are kept."""
        return S.synthesize(design, top, verilog_path, verilog_source, reset_layout)

    @tool
    def schematic_import(design: str, path: str, fmt: str = "auto", top: str | None = None,
                         reset_layout: bool = True) -> dict:
        """Use an existing netlist file as the schematic instead of synthesizing:
        fmt = spice | cdl (X instances of library cells, M transistors, user
        subcircuits are flattened; `top` = subcircuit name, default the one
        nobody instantiates) | verilog (gate-level netlist of library cells,
        taken as-is; `top` = module name) | json (virtmock schematic) | auto."""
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
                       net: str | None = None, port: str | None = None, direction: str | None = None) -> dict:
        """Edit the schematic by hand. op = add_instance (instance, master,
        connections{pin: net}) | remove_instance | connect (instance, pin, net)
        | add_port (port, direction, net) | remove_port
        | add_device (instance=name, master=model, connections={"d","g","s","b": nets,
          "w","l": microns}) for a primitive MOS transistor, or connections=
          {"kind": "R"|"C"|"D", "nodes": [a, b], "value": ohms | farads | um2}
          for a resistor, capacitor or diode (anode, cathode) | remove_device."""
        return S.schematic_edit(design, op, instance, master, connections, pin, net, port, direction)

    # ---- layout editing ------------------------------------------------
    @tool
    def layout_place(design: str, instance: str, x: float, y: float, orient: str = "R0",
                     master: str | None = None) -> dict:
        """Place or move an instance; (x, y) is where the cell origin lands.
        orient = R0 | R90 | R180 | R270 | MX | MY | MXR90 | MYR90. Schematic
        instances use the schematic's cell; give `master` for physical-only
        cells such as fillers."""
        return S.layout_place(design, instance, x, y, orient, master)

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
        Returns ids, bounding boxes and any keep-out warnings."""
        return S.layout_add_shapes(design, shapes)

    @tool
    def layout_delete(design: str, ids: list[str]) -> dict:
        """Delete objects by id."""
        return S.layout_delete(design, ids)

    @tool
    def layout_modify(design: str, id: str, changes: dict) -> dict:
        """Change fields of one object, e.g. {"bbox":[...]} or {"x":1.0,"y":2.0}."""
        return S.layout_modify(design, id, changes)

    @tool
    def layout_undo(design: str) -> dict:
        """Undo the last layout edit (up to 50 steps)."""
        return S.layout_undo(design)

    @tool
    def layout_clear(design: str, scope: str = "routing") -> dict:
        """Remove drawn shapes/vias/labels (scope='routing') or everything (scope='all')."""
        return S.layout_clear(design, scope)

    @tool
    def layout_query(design: str, bbox: list[float] | None = None, layer: str | None = None,
                     type: str | None = None, net: str | None = None, limit: int = 200) -> dict:
        """List layout objects filtered by region [x1,y1,x2,y2], layer, type
        (inst|rect|path|polygon|via|label) and/or net annotation."""
        return S.layout_query(design, bbox, layer, type, net, limit)

    @tool
    def layout_instance_pins(design: str, instance: str) -> dict:
        """Absolute pin geometry of a placed instance, with the net each pin must connect to."""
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
        """Check the layout against the tech-file rules, the manufacturing grid
        and the region constraints. Optionally restrict the report to a region."""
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
            inside the region) | locked (geometry on `layers` inside the region
            is frozen as it is now). Region as bbox=[x1,y1,x2,y2] or
            x_range/y_range. mode = notify (edits succeed with a warning and DRC
            reports a violation) | enforce (edits are rejected)."""
            return S.constraint_add(design, kind, bbox, layers, mode, note, x_range, y_range)

        @tool
        def constraint_remove(design: str, id: str) -> dict:
            """Remove a region constraint."""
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
    def spice_netlist(design: str, source: str = "schematic", parasitics: bool = True) -> dict:
        """Write the transistor-level SPICE subcircuit used for simulation.
        source = schematic (library cells expanded to transistors) | layout
        (devices and connections extracted from the drawn geometry, plus the
        wiring capacitance of each net unless parasitics=false)."""
        return S.spice_netlist(design, source, parasitics)

    @tool
    def simulate(design: str, inputs: dict[str, Any], tstop_ns: float, source: str = "schematic",
                 outputs: list[str] | None = None, tstep_ns: float | None = None,
                 measures: dict[str, str] | None = None, load_ff: float = 1.0, max_points: int = 100,
                 parasitics: bool = True) -> dict:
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
        waveforms, measure results and average supply power. With source=layout
        each net carries the capacitance of its wiring (area and edge terms per
        layer; no wire resistance, no coupling); parasitics=false leaves it out."""
        return S.simulate(design, inputs, tstop_ns, source, outputs, tstep_ns, measures, load_ff, max_points,
                          parasitics)

    @tool
    def simulate_logic(design: str, source: str = "both", vectors: list[dict[str, int]] | None = None,
                       clock: str | None = None, period_ns: float = 2.0, outputs: list[str] | None = None,
                       expected: list[dict[str, int]] | None = None) -> dict:
        """Functional check by SPICE simulation. Applies one input vector per
        step ({port: 0|1}; unlisted inputs keep their value) and reads the
        outputs as 0/1/x at the end of each step. Without `vectors`, all input
        combinations are applied (combinational designs). With `clock`, that
        port is pulsed once per step after the inputs settle, so each step is
        one clock cycle. source = schematic | layout | both; "both" also lists
        the steps where layout and schematic disagree. `expected` (one
        {port: 0|1} per step) is compared too."""
        return S.simulate_logic(design, source, vectors, clock, period_ns, outputs, expected)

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
    return tools
