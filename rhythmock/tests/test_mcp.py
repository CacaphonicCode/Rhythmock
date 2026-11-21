"""Talks to the server over stdio with a real MCP client."""
import asyncio
import json
import sys

import pytest

mcp = pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

VERILOG = "module mux2(input a, input b, input s, output y); assign y = s ? b : a; endmodule"


async def _run(ws: str, extra: list[str], ui: list[str] = ["--ui-port", "0"]):
    # no web UI unless a test asks: port 8800 may be in use by a UI the owner has open
    params = StdioServerParameters(command=sys.executable,
                                   args=["-m", "rhythmock.server", "--workspace", ws, *ui, *extra])
    out = {}
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            out["tools"] = sorted(t.name for t in (await s.list_tools()).tools)
            out["presence"] = json.loads((await s.call_tool("list_designs", {})).content[0].text)["agent_server"]

            async def call(name, **args):
                res = await s.call_tool(name, args)
                err = getattr(res, "isError", None)
                err = getattr(res, "is_error", False) if err is None else err
                c = res.content[0]
                return err, (c.text if c.type == "text" else c.type)

            if "auto_place" in out["tools"]:
                out["synth"] = await call("synthesize", design="m", top="mux2", verilog_source=VERILOG)
                await call("auto_place", design="m")
                await call("add_power_straps", design="m")
                await call("auto_route", design="m")
                out["status"] = await call("design_status", design="m")
                out["bad"] = await call("layout_add_shapes", design="m",
                                        shapes=[{"type": "rect", "layer": "nosuch", "bbox": [0, 0, 1, 1]}])
                out["render"] = await call("render", design="m")
                out["score"] = await call("score", design="m")
                out["activity"] = await call("activity", design="m")
                # C1 was made by the owner before the server started; the agent may not remove it
                out["rm_owner"] = await call("constraint_remove", design="m", id="C1")
                await call("constraint_add", design="m", kind="keepout", bbox=[60, 60, 61, 61])
                out["rm_own"] = await call("constraint_remove", design="m", id="C2")
    return out


def test_mcp_roundtrip(tmp_path, pdk):
    from rhythmock.api import Session
    Session(pdk, tmp_path).constraint_add("m", "keepout", [50, 50, 51, 51])     # as the web UI would
    out = asyncio.run(_run(str(tmp_path), []))
    assert out["rm_owner"][0] is True and "belongs to the owner" in out["rm_owner"][1]
    assert out["rm_own"] == (False, '{"removed": "C2"}')
    # while it ran, the server announced itself in the workspace (the web UI shows this) ...
    assert out["presence"]["attached"] and out["presence"]["transport"] == "stdio"
    assert out["presence"]["freeze_constraints"] is False
    # ... and withdrew the announcement when it stopped
    assert Session(pdk, tmp_path).list_designs()["agent_server"] == {"attached": False}
    assert {"pdk_info", "synthesize", "layout_add_shapes", "run_drc", "run_lvs", "constraint_add",
            "auto_route", "render", "simulate", "simulate_logic", "spice_netlist"} <= set(out["tools"])
    assert out["synth"][0] is False and json.loads(out["synth"][1])["cell_counts"] == {"MUX2_X1": 1}
    assert json.loads(out["status"][1])["done"] is True
    assert out["bad"][0] is True and "unknown layer" in out["bad"][1]
    assert out["render"] == (False, "image")
    # every call above was logged; the score reads the result and the effort from that log
    score = json.loads(out["score"][1])
    assert score["done"] and score["lvs_match"] and score["drc_violations"] == 0
    assert score["calls"]["helpers"] == 3 and score["calls"]["errors"] == 1 and score["calls"]["edits"] == 1
    act = json.loads(out["activity"][1])
    assert act["calls_by_tool"]["auto_place"] == 1 and act["n_errors"] == 1
    assert [r["tool"] for r in act["recent"]][:3] == ["synthesize", "auto_place", "add_power_straps"]
    failed = [r for r in act["recent"] if not r["ok"]]
    assert failed[0]["tool"] == "layout_add_shapes" and "unknown layer" in failed[0]["error"]


def test_mcp_restricted_mode(tmp_path):
    out = asyncio.run(_run(str(tmp_path), ["--no-auto", "--freeze-constraints"]))
    hidden = {"auto_place", "auto_route", "add_power_straps", "constraint_add", "constraint_remove"}
    assert not hidden & set(out["tools"]) and "constraint_list" in out["tools"]


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _presence_and_page(ws: str, port: int):
    import urllib.request
    params = StdioServerParameters(command=sys.executable,
                                   args=["-m", "rhythmock.server", "--workspace", ws, "--ui-port", str(port)])
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            presence = json.loads((await s.call_tool("list_designs", {})).content[0].text)["agent_server"]
            page = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10).read().decode()
            return presence, page


def test_the_mcp_server_serves_the_web_ui_unless_its_port_is_taken(tmp_path):
    """Whenever an agent's program starts the server, the owner can watch at the UI's address
    without starting anything. A UI opened earlier on that port is left alone."""
    import socket
    port = _free_port()
    presence, page = asyncio.run(_presence_and_page(str(tmp_path), port))
    assert presence["ui_port"] == port and "<title>rhythmock</title>" in page

    with socket.socket() as taken:                       # as if `rhythmock ui` already ran there
        taken.bind(("127.0.0.1", 0)); taken.listen()
        busy = taken.getsockname()[1]
        out = asyncio.run(_run(str(tmp_path), [], ui=["--ui-port", str(busy)]))
    assert out["presence"]["attached"] and out["presence"]["ui_port"] is None
    assert "synthesize" in out["tools"]                 # the server itself works as usual
