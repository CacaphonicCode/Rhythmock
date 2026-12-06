"""MCP server exposing the rhythmock session API as tools.

    rhythmock-mcp --pdk freepdk45 --workspace workspace
    python -m rhythmock.server --transport streamable-http --port 8765
"""
from __future__ import annotations

import argparse
import atexit
import contextvars
import functools
import inspect
import os
import sys
import threading
import time
from typing import Any

try:                                   # mcp >= 2
    from mcp.server.mcpserver import Image, MCPServer as _Server
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:                    # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server, Image
    from mcp.server.fastmcp.exceptions import ToolError

from .api import ApiError, Session, load_constraint_file
from .approvals import Approvals
from .pdk import find_default_pdk
from .jsonfmt import compact
from .tools import build_tools, check_arguments, usage

INSTRUCTIONS = """\
rhythmock is a mock Cadence-Virtuoso-like environment. It turns Verilog into a
schematic of library cells and gives you a layout canvas that is checked
against the design rules of the loaded PDK's Virtuoso technology file.

Units are microns. Typical flow:
 1. pdk_info / pdk_rules / pdk_via_defs      learn layers, rules, grids
 2. synthesize                               Verilog -> schematic (Yosys)
    or schematic_import                      existing SPICE/CDL or gate-level Verilog netlist
 3. schematic_get                            instances and nets to implement
 4. layout_place (or auto_place)             put every schematic instance down
    pdk_pcells                               kits with parametric cells: devices placed by
                                             parameter (schematic_edit add_pcell, layout_place),
                                             never drawn; only their parameters can change
 5. layout_instance_pins / layout_net        find pin geometry
 6. layout_add_shapes                        draw rects / paths / vias / labels
 7. run_drc, run_lvs, design_status          iterate until clean and matching
    simulate, simulate_logic                 SPICE check of schematic and of the extracted layout
 8. export_gds, render; design_summary        final summary, one line per stage

Calling conventions:
 * Every tool that works on a design takes `design`, the design name
   (list_designs shows the existing ones). Answers are JSON text; errors say
   what to change.
 * pdk_rules(layer="metal1") returns only the rules of one layer; the full
   list is long. Coordinates must be multiples of the manufacturing grid.

Rules of the canvas:
 * A design is finished when design_status reports done=true (DRC clean,
   no constraint violations, LVS match).
 * Every schematic port needs a `label` object (text = port name) placed on a
   shape of its net, on the layer of that shape; the supply nets need labels
   too. For a cell pin use the pin's layer and its `anchor` point from
   layout_instance_pins.
 * Full custom: with no library cells you draw devices from rectangles on the
   mask layers; pdk_info `devices` says how a transistor is recognised. A via
   or contact is just rectangles too (cut layer plus the layers it connects);
   every cut must be completely covered by those layers.
 * A via brings its own metal pads, which can be narrower than the minimum
   width of the layer; pdk_via_defs and the answer of layout_add_shapes say
   so (`hint`) and how to avoid the DRC violation.
 * The tech-file rules and a rule deck (if the PDK has one) both check the
   layout, so one defect is often listed twice in run_drc.
 * constraint_list shows user keep-out / locked regions. Keep-out: no geometry
   on the listed layers inside the region. Locked: geometry on the listed
   layers inside the region must not be changed.
 * Library cells may be placed in any orientation; standard-cell rows normally
   alternate R0 and MX so that supply rails abut.
 * The owner may choose to approve changes: then a call that changes something
   waits until they answer in the web UI. If they refuse, the call says so and
   nothing was changed; do not repeat it, explain or try another way.
"""


# Set by the code below around each call so that a call the SDK rejects before it reaches
# our wrapper (wrong argument types) is still written to the activity log.
_ENTERED: contextvars.ContextVar = contextvars.ContextVar("rhythmock_entered", default=None)
# set once the owner approved this call (see approvals.py), so it is not asked twice
_APPROVED: contextvars.ContextVar = contextvars.ContextVar("rhythmock_approved", default=False)


def _guard_arguments(mcp: Any, fn, S: Session, approvals: Approvals | None = None) -> bool:
    """Check argument names before the SDK validates the call, and log rejected calls.

    The SDK reports a missing argument in the words of its validation library and
    ignores unknown argument names; both mislead an agent (found in the first agent
    run, see WORK_IN_PROGRESS.md / HANDOFF.md). The check is put in front of the
    registered tool's `run`. It reaches into the SDK's tool manager, which is not a
    public interface: if a future SDK is built differently this returns False and the
    server works as before, only with the SDK's own messages.
    """
    name = fn.__name__
    try:
        tool = mcp._tool_manager.get_tool(name)
        orig = tool.run
    except Exception:
        return False

    async def run(arguments, *a, **kw):
        arguments = arguments or {}
        msg = check_arguments(fn, arguments)
        if msg:
            S.log_call("mcp", name, dict(arguments), False, msg, 0.0)
            raise ToolError(f"Error executing tool {name}: {msg}")
        approved = None
        if approvals is not None and approvals.needs(name) and approvals.asking():
            # waits here, without blocking the server, until the owner answers in the web UI
            ans = await approvals.wait_async(approvals.request(name, dict(arguments)))
            if not ans.get("allow"):
                why = approvals.refusal(name, ans)
                S.log_call("mcp", name, dict(arguments), False, why, 0.0)
                raise ToolError(why)
            approved = _APPROVED.set(True)
        entered = [False]
        token = _ENTERED.set(entered)
        try:
            return await orig(arguments, *a, **kw)
        except Exception as e:
            if not entered[0]:          # rejected by the SDK's type validation: never reached the wrapper
                first = " ".join(str(e).split())[:300]
                S.log_call("mcp", name, dict(arguments), False, first, 0.0)
                raise ToolError(f"{' '.join(str(e).split(chr(10))[:3])}. Usage: {usage(fn)}") from None
            raise
        finally:
            _ENTERED.reset(token)
            if approved is not None:
                _APPROVED.reset(approved)

    try:
        object.__setattr__(tool, "run", run)
    except Exception:
        return False
    return True


def build_server(session: Session, host: str = "127.0.0.1", port: int = 8765) -> Any:
    # mcp 1.x takes the network address in the constructor, mcp 2.x in run() (see main)
    try:
        mcp = _Server("rhythmock", instructions=INSTRUCTIONS, host=host, port=port)
        mcp._rhythmock_addr_in_run = False
    except TypeError:
        mcp = _Server("rhythmock", instructions=INSTRUCTIONS)
        mcp._rhythmock_addr_in_run = True
    S = session
    approvals = Approvals(S.ws)

    def register(fn):
        image = getattr(fn, "returns_image", False)
        name = fn.__name__
        names = list(inspect.signature(fn).parameters)

        @functools.wraps(fn)
        def wrapper(*a, **kw):
            entered = _ENTERED.get(None)
            if entered is not None:
                entered[0] = True
            args = {**dict(zip(names, a)), **kw}
            from . import agent_pause
            why = agent_pause.refusing()
            if why:                         # the page is verifying an agent program (agent_pause.py)
                agent_pause.note(name)
                S.log_call("mcp", name, args, False, why, 0.0)
                raise ToolError(why)
            if not _APPROVED.get() and approvals.needs(name) and approvals.asking():
                # only when the check in front (_guard_arguments) could not be installed
                ans = approvals.wait(approvals.request(name, args))
                if not ans.get("allow"):
                    why = approvals.refusal(name, ans)
                    S.log_call("mcp", name, args, False, why, 0.0)
                    raise ToolError(why)
            t0 = time.perf_counter()
            try:
                res = fn(*a, **kw)
            except ApiError as e:
                S.log_call("mcp", name, args, False, str(e), (time.perf_counter() - t0) * 1000)
                raise ToolError(str(e)) from None
            except Exception as e:      # still tell the agent what went wrong
                S.log_call("mcp", name, args, False, f"{type(e).__name__}: {e}", (time.perf_counter() - t0) * 1000)
                raise ToolError(f"internal error - {type(e).__name__}: {e}") from e
            S.log_call("mcp", name, args, True, None, (time.perf_counter() - t0) * 1000)
            # Answers go out as compact JSON text (see jsonfmt): the SDK's own rendering
            # of a dict puts every number on its own line, which costs an agent a lot.
            return Image(path=res) if image else compact(res)
        # advertise the real return type to the SDK
        del wrapper.__wrapped__
        ret = Image if image else str
        wrapper.__signature__ = inspect.signature(fn).replace(return_annotation=ret)
        wrapper.__annotations__ = {**fn.__annotations__, "return": ret}
        try:                            # text only; no second copy of the answer as "structured content"
            mcp.tool(structured_output=False)(wrapper)
        except TypeError:               # older SDK without that option
            mcp.tool()(wrapper)
        _guard_arguments(mcp, fn, S, approvals)

    for fn in build_tools(S, S.allow_auto, not S.freeze):
        register(fn)
    return mcp


def _relaying_app(app):
    """The MCP app, passing every HTTP request on to a run's own server while the page lends
    its address to runs of a program connected once (agent_pause): with several at once,
    each request goes to its own run (agent_pause.route)."""
    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            from . import agent_pause
            if agent_pause.relay_targets():
                session = dict(scope.get("headers") or []).get(b"mcp-session-id")
                to = agent_pause.route(scope.get("client"), session.decode("latin-1") if session else None)
                if to:
                    return await _relay(scope, receive, send, to)
                await send({"type": "http.response.start", "status": 503,
                            "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": (
                    "rhythmock: this address is lent to several test runs at once, and this request could not "
                    "be told to belong to one of them (its program was not started by one of the runs)").encode()})
                return
        await app(scope, receive, send)
    return wrapped


_HOP = {"host", "content-length", "connection", "transfer-encoding", "keep-alive"}


async def _relay(scope, receive, send, to: int):
    """One HTTP request passed on to http://127.0.0.1:TO, its answer streamed back as it
    comes (MCP answers may be event streams)."""
    import anyio
    import urllib.error
    import urllib.request
    body = b""
    while True:
        m = await receive()
        if m["type"] == "http.disconnect":
            return
        body += m.get("body", b"")
        if not m.get("more_body"):
            break
    path = (scope.get("raw_path") or scope["path"].encode()).decode("latin-1")
    qs = (scope.get("query_string") or b"").decode("latin-1")
    headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]
               if k.decode("latin-1").lower() not in _HOP}
    headers["Host"] = f"127.0.0.1:{to}"
    req = urllib.request.Request(f"http://127.0.0.1:{to}{path}" + (f"?{qs}" if qs else ""),
                                 data=body or None, method=scope["method"], headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # never through a proxy

    def ask():
        try:
            return opener.open(req, timeout=3600)
        except urllib.error.HTTPError as e:            # an error answer is still an answer
            return e
    try:
        resp = await anyio.to_thread.run_sync(ask)
    except OSError as e:
        await send({"type": "http.response.start", "status": 502, "headers": [(b"content-type", b"text/plain")]})
        await send({"type": "http.response.body",
                    "body": f"rhythmock: this address is lent to a test run at port {to}, which did not answer: {e}".encode()})
        return
    status = getattr(resp, "status", None) or resp.code
    session = resp.headers.get("mcp-session-id")
    if session:                                       # later requests of this session: the same run
        from . import agent_pause
        agent_pause.remember_session(session, to)
    out = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in resp.headers.items()
           if k.lower() not in _HOP]
    await send({"type": "http.response.start", "status": status, "headers": out})
    read = getattr(resp, "read1", None) or resp.read
    try:
        while True:
            chunk = await anyio.to_thread.run_sync(read, 65536)
            if not chunk:
                break
            await send({"type": "http.response.body", "body": chunk, "more_body": True})
    except OSError:
        pass
    finally:
        resp.close()
    await send({"type": "http.response.body", "body": b""})


def _serve_http(server, host: str, port: int):
    """Serve the MCP app over streamable HTTP ourselves (what the SDK's run() does), with
    the relay in front."""
    import anyio
    anyio.run(_http_server(server, host, port).serve)


def _http_server(server, host: str, port: int):
    import uvicorn
    try:
        app = server.streamable_http_app(host=host)     # mcp 2.x: the host for its DNS-rebinding check
    except TypeError:
        app = server.streamable_http_app()              # mcp 1.x: host and port are in its settings
    level = str(getattr(getattr(server, "settings", None), "log_level", "INFO")).lower()
    return uvicorn.Server(uvicorn.Config(_relaying_app(app), host=host, port=port, log_level=level))


def relay_only_server(host: str, port: int):
    """The fixed address held by a test battery started from a terminal, as the page holds it:
    every request goes on to the run whose program made it (agent_pause.route); with no run
    borrowing it, a short answer saying so."""
    import uvicorn

    async def nobody(scope, receive, send):
        if scope["type"] != "http":
            return
        await send({"type": "http.response.start", "status": 503, "headers": [(b"content-type", b"text/plain")]})
        await send({"type": "http.response.body",
                    "body": b"rhythmock: this address is held by a test battery for its runs; none is using it now"})
    return uvicorn.Server(uvicorn.Config(_relaying_app(nobody), host=host, port=port, log_level="warning",
                                         lifespan="off"))


def _start_ui(port: int, workspace: str, pdk: str | None, assistants: str | None = None,
              restart=None, restart_refusal: str | None = None) -> int | None:
    """Serve the web UI from this process, so that whenever an agent's program starts the
    server, the person can watch it at http://127.0.0.1:PORT without starting anything.
    The UI is the owner's: it gets its own owner session; both sides re-read the workspace
    files when the other changes them. Returns the port, or None when no UI was started."""
    if not port:
        return None
    from .ui import serve
    try:
        serve(Session(pdk or find_default_pdk(), workspace), "127.0.0.1", port, block=False,
              assistants_path=assistants, restart=restart, restart_refusal=restart_refusal)
    except OSError:
        print(f"rhythmock: port {port} is in use, probably by a web UI opened earlier; not starting another. "
              f"A UI on the same workspace shows this agent's work too.", file=sys.stderr)
        return None
    print(f"rhythmock: web UI ready: open http://127.0.0.1:{port} in your browser", file=sys.stderr)
    return port


def main(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description="rhythmock MCP server")
    ap.add_argument("--pdk", help="kit: a folder name in ProcessDesignKit/, or a kit directory or pdk.toml (default: the workspace's kit, else $RHYTHMOCK_PDK, else freepdk45)")
    ap.add_argument("-w", "--name", dest="ws_name", help="a named workspace (see `rhythmock workspace list`); "
                                                          "default: $RHYTHMOCK_WORKSPACE, else --workspace")
    ap.add_argument("--workspace", help="a workspace folder by path (default: the named workspace \"default\" in USER-DATA/workspaces/)")
    ap.add_argument("--transport", default="stdio", choices=["stdio", "sse", "streamable-http"])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--constraints", help="JSON file with region constraints applied to every new layout")
    ap.add_argument("--freeze-constraints", action="store_true",
                    help="agents cannot add or remove region constraints")
    ap.add_argument("--assistants", help="assistants.toml for the web UI's Assistant tab (default: USER-DATA/agents/assistants.toml)")
    ap.add_argument("--ui-port", type=int, default=8800,
                    help="the web UI for watching and editing, served by this same process at "
                         "http://127.0.0.1:PORT (default 8800; 0 = none). If the port is taken, e.g. by a "
                         "UI opened earlier with `rhythmock ui`, the server runs without its own UI")
    ap.add_argument("--fixed-workspace", action="store_true",
                    help="the web UI may not switch to another workspace or kit (used by `agent prompt` runs)")
    ap.add_argument("--exit-with-parent", nargs="?", type=int, const=0, default=None, metavar="PID",
                    help="stop when the program that started this one is gone (an agent run's own server, so that "
                         "it never outlives its run and keeps its port). Give that program's process id: then a "
                         "run that ended while this server was still starting is noticed too")
    ap.add_argument("--no-auto", action="store_true",
                    help="hide the auto_place / add_power_straps / auto_route helper tools")
    a = ap.parse_args(argv)
    from .workspaces import WorkspaceError, choose
    try:
        a.workspace = choose(a.ws_name, a.workspace)
    except WorkspaceError as e:
        ap.error(str(e))
    from .kits import KitError, for_workspace
    try:
        a.pdk = str(for_workspace(a.pdk, a.workspace))      # the workspace's own kit
    except KitError as e:
        ap.error(str(e))
    # the web UI switches workspace or kit by restarting this process (restart.py), except
    # where that would cut off an agent program (stdio) or a run with a fixed workspace
    refusal = ("this rhythmock was started by an AI agent program (over its input and output); a restart would "
               "cut that program off. Choose the workspace in that program's settings, or start rhythmock with "
               "`pixi run ui` to switch here" if a.transport == "stdio" else
               "this is the server of an unattended agent run (agent prompt); its workspace is fixed for the run"
               if a.fixed_workspace else None)
    from .restart import restart_in
    ui_port = _start_ui(a.ui_port, a.workspace, a.pdk, a.assistants, None if refusal else restart_in, refusal)
    preset = load_constraint_file(a.constraints) if a.constraints else None
    session = Session(a.pdk or find_default_pdk(), a.workspace, preset, a.freeze_constraints, not a.no_auto,
                      role="agent")
    print(f"rhythmock: PDK '{session.pdk.name}', workspace {session.ws}", file=sys.stderr)
    # tell the web UI (and anyone else on this workspace) that an agent server is attached
    info = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "transport": a.transport,
            "address": None if a.transport == "stdio" else f"http://{a.host}:{a.port}",
            "freeze_constraints": a.freeze_constraints, "helpers_hidden": a.no_auto, "ui_port": ui_port}
    session.announce_agent_server(info)
    atexit.register(session.withdraw_agent_server)

    def heartbeat():
        while True:
            time.sleep(5)
            try:
                session.announce_agent_server(info)
            except OSError:
                pass
    threading.Thread(target=heartbeat, daemon=True).start()
    if a.exit_with_parent is not None:
        # The parent's id as the run gave it, not as read here: a run that ended while this server
        # was starting has already handed it to another parent (process 1), so reading it now
        # would wait for that one, for ever. A changed parent also can't be fooled by a reused id.
        parent = a.exit_with_parent or os.getppid()

        def watch_parent():                     # the run that started this server ended without stopping it
            while os.getppid() == parent:       # (killed, or interrupted at an awkward moment): end too
                time.sleep(1)
            print("rhythmock: the agent run that started this server is gone; stopping", file=sys.stderr)
            try:
                session.withdraw_agent_server()
            finally:
                os._exit(0)
        threading.Thread(target=watch_parent, daemon=True).start()
    server = build_server(session, a.host, a.port)
    if a.transport != "stdio":
        from . import agent_pause
        agent_pause.serving_port = a.port   # the page in this process may pause it while it verifies a program
        if a.exit_with_parent is None:      # the page (not a run's own server): lend it to terminal runs too
            agent_pause.offer_relay()
        path = "/sse" if a.transport == "sse" else "/mcp"
        print(f"rhythmock: MCP server ({a.transport}) at http://{a.host}:{a.port}{path}", file=sys.stderr)
    if a.transport == "streamable-http":
        _serve_http(server, a.host, a.port)
    elif a.transport != "stdio" and server._rhythmock_addr_in_run:
        # mcp 2.x: without these the server silently listens on its own default port (8000)
        server.run(transport=a.transport, host=a.host, port=a.port)
    else:
        server.run(transport=a.transport)


if __name__ == "__main__":
    main()
