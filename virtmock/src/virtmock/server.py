"""MCP server exposing the virtmock session API as tools.

    virtmock-mcp --pdk pdks/freepdk45 --workspace workspace
    python -m virtmock.server --transport streamable-http --port 8765
"""
from __future__ import annotations

import argparse
import functools
import sys
from typing import Any

try:                                   # mcp >= 2
    from mcp.server.mcpserver import Image, MCPServer as _Server
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:                    # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server, Image
    from mcp.server.fastmcp.exceptions import ToolError

from .api import ApiError, Session, load_constraint_file
from .pdk import find_default_pdk

INSTRUCTIONS = """\
virtmock is a mock Cadence-Virtuoso-like environment. It turns Verilog into a
schematic of library cells and gives you a layout canvas that is checked
against the design rules of the loaded PDK's Virtuoso technology file.

Units are microns. Typical flow:
 1. pdk_info / pdk_rules / pdk_via_defs      learn layers, rules, grids
 2. synthesize                               Verilog -> schematic (Yosys)
    or schematic_import                      existing SPICE/CDL or gate-level Verilog netlist
 3. schematic_get                            instances and nets to implement
 4. layout_place (or auto_place)             put every schematic instance down
 5. layout_instance_pins / layout_net        find pin geometry
 6. layout_add_shapes                        draw rects / paths / vias / labels
 7. run_drc, run_lvs, design_status          iterate until clean and matching
 8. export_gds, render

Rules of the canvas:
 * A design is finished when design_status reports done=true (DRC clean,
   no constraint violations, LVS match).
 * Every schematic port needs a `label` object (text = port name) placed on a
   shape of its net; the supply nets need labels too.
 * constraint_list shows user keep-out / locked regions. Keep-out: no geometry
   on the listed layers inside the region. Locked: geometry on the listed
   layers inside the region must not be changed.
 * Library cells may be placed in any orientation; standard-cell rows normally
   alternate R0 and MX so that supply rails abut.
"""


def build_server(session: Session, host: str = "127.0.0.1", port: int = 8765) -> Any:
    try:
        mcp = _Server("virtmock", instructions=INSTRUCTIONS, host=host, port=port)
    except TypeError:
        mcp = _Server("virtmock", instructions=INSTRUCTIONS)
    S = session

    def tool(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            try:
                return fn(*a, **kw)
            except ApiError as e:
                raise ToolError(str(e)) from None
            except Exception as e:      # still tell the agent what went wrong
                raise ToolError(f"internal error - {type(e).__name__}: {e}") from e
        return mcp.tool()(wrapper)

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
        """Standard via definitions of the tech file (cut size, spacing, enclosures)."""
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
          "w","l": microns}) for a primitive MOS transistor | remove_device."""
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
    if S.allow_auto:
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
        """One-call progress report: unplaced instances, DRC and LVS summaries, done flag."""
        return S.design_status(design)

    # ---- constraints -------------------------------------------------------
    @tool
    def constraint_list(design: str) -> dict:
        """Region constraints of the layout and their current violations."""
        return S.constraint_list(design)

    if not S.freeze:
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
    def render(design: str, bbox: list[float] | None = None, layers: list[str] | None = None,
               width: int = 1200, show_drc: bool = False) -> Image:
        """PNG picture of the layout (optionally a region / selected layers).
        Keep-out regions are red, locked regions orange, DRC markers magenta."""
        return Image(path=S.render(design, bbox, layers, width, show_drc))

    return mcp


def main(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description="virtmock MCP server")
    ap.add_argument("--pdk", help="PDK directory or pdk.toml (default: $VIRTMOCK_PDK or bundled FreePDK45)")
    ap.add_argument("--workspace", default="workspace", help="directory for designs (default ./workspace)")
    ap.add_argument("--transport", default="stdio", choices=["stdio", "sse", "streamable-http"])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--constraints", help="JSON file with region constraints applied to every new layout")
    ap.add_argument("--freeze-constraints", action="store_true",
                    help="agents cannot add or remove region constraints")
    ap.add_argument("--ui-port", type=int, help="also serve the web UI on this port (http://127.0.0.1:PORT)")
    ap.add_argument("--no-auto", action="store_true",
                    help="hide the auto_place / add_power_straps / auto_route helper tools")
    a = ap.parse_args(argv)
    preset = load_constraint_file(a.constraints) if a.constraints else None
    session = Session(a.pdk or find_default_pdk(), a.workspace, preset, a.freeze_constraints, not a.no_auto)
    print(f"virtmock: PDK '{session.pdk.name}', workspace {session.ws}", file=sys.stderr)
    if a.ui_port:
        from .ui import serve
        # the UI gets its own session; both sides re-read the workspace files when they change
        serve(Session(session.pdk, a.workspace), "127.0.0.1", a.ui_port, block=False)
        print(f"virtmock: web UI at http://127.0.0.1:{a.ui_port}", file=sys.stderr)
    server = build_server(session, a.host, a.port)
    try:
        server.run(transport=a.transport)
    except TypeError:
        server.run(a.transport)


if __name__ == "__main__":
    main()
