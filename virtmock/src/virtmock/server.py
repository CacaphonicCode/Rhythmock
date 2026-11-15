"""MCP server exposing the virtmock session API as tools.

    virtmock-mcp --pdk pdks/freepdk45 --workspace workspace
    python -m virtmock.server --transport streamable-http --port 8765
"""
from __future__ import annotations

import argparse
import functools
import inspect
import sys
import time
from typing import Any

try:                                   # mcp >= 2
    from mcp.server.mcpserver import Image, MCPServer as _Server
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:                    # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server, Image
    from mcp.server.fastmcp.exceptions import ToolError

from .api import ApiError, Session, load_constraint_file
from .pdk import find_default_pdk
from .tools import build_tools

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
    simulate, simulate_logic                 SPICE check of schematic and of the extracted layout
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
    # mcp 1.x takes the network address in the constructor, mcp 2.x in run() (see main)
    try:
        mcp = _Server("virtmock", instructions=INSTRUCTIONS, host=host, port=port)
        mcp._virtmock_addr_in_run = False
    except TypeError:
        mcp = _Server("virtmock", instructions=INSTRUCTIONS)
        mcp._virtmock_addr_in_run = True
    S = session

    def register(fn):
        image = getattr(fn, "returns_image", False)

        names = list(inspect.signature(fn).parameters)

        @functools.wraps(fn)
        def wrapper(*a, **kw):
            args = {**dict(zip(names, a)), **kw}
            t0 = time.perf_counter()
            try:
                res = fn(*a, **kw)
            except ApiError as e:
                S.log_call("mcp", fn.__name__, args, False, str(e), (time.perf_counter() - t0) * 1000)
                raise ToolError(str(e)) from None
            except Exception as e:      # still tell the agent what went wrong
                S.log_call("mcp", fn.__name__, args, False, f"{type(e).__name__}: {e}", (time.perf_counter() - t0) * 1000)
                raise ToolError(f"internal error - {type(e).__name__}: {e}") from e
            S.log_call("mcp", fn.__name__, args, True, None, (time.perf_counter() - t0) * 1000)
            return Image(path=res) if image else res
        if image:                       # advertise the real return type to the SDK
            del wrapper.__wrapped__
            wrapper.__signature__ = inspect.signature(fn).replace(return_annotation=Image)
            wrapper.__annotations__ = {**fn.__annotations__, "return": Image}
        mcp.tool()(wrapper)

    for fn in build_tools(S, S.allow_auto, not S.freeze):
        register(fn)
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
    if a.transport != "stdio":
        path = "/sse" if a.transport == "sse" else "/mcp"
        print(f"virtmock: MCP server ({a.transport}) at http://{a.host}:{a.port}{path}", file=sys.stderr)
    if a.transport != "stdio" and server._virtmock_addr_in_run:
        # mcp 2.x: without these the server silently listens on its own default port (8000)
        server.run(transport=a.transport, host=a.host, port=a.port)
    else:
        server.run(transport=a.transport)


if __name__ == "__main__":
    main()
