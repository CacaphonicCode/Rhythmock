"""The owner's rule: the MCP server must not be able to do anything the web UI
can't, and vice versa. Both offer the same operations (the tools); only
permissions differ (an agent cannot remove the owner's constraints, and the
--no-auto / --freeze-constraints experiment switches hide tools from agents).

If one of these tests fails, a change added an operation to one side only:
add it to the other side (or, for a new web endpoint, name its MCP
equivalent in UI_ENDPOINTS) instead of loosening the test."""
import asyncio
import re
from pathlib import Path

from rhythmock import ui
from rhythmock.api import Session
from rhythmock.server import build_server
from rhythmock.ui import tool_table

# every URL the web UI serves, and the MCP tool that gives an agent the same
UI_ENDPOINTS = {
    "/": None,                        # the page itself
    "/favicon.ico": None,
    "/api/tools": None,               # = the MCP protocol's own tools/list
    "/api/rev": None,                 # change polling for the page; an agent gets results directly
    "/api/designs": "list_designs",
    "/api/activity": "activity",
    "/api/state": "design_status",    # with run_drc, run_lvs, constraint_list, design_history and verilog_get
    "/schematic.svg": "schematic_export",
    "/img": "render",
    # The Assistant tab starts an AI agent program listed in assistants.toml. That is not a
    # design operation (the assistant then works through the MCP tools like any agent), and
    # agents have no "start another agent" tool so far. Not a rule of the owner's: they
    # said (2026-11-30) that for complicated designs agents starting agents may be wanted;
    # nothing done so far is large enough to need it.
    "/api/assistants": None,
    "/api/assistant/run": None,
    "/api/assistant/ask": None,
    "/api/assistant/stop": None,
    "/api/assistant/models": None,
    "/api/assistants/list": None,     # the owner's agent list: read / save (= editing the file)
    "/api/assistants/add": None,      # = `rhythmock assistants add`
    "/api/assistants/reset": None,    # = `rhythmock assistants reset`    # the models an agent program offers (= `rhythmock agent models`)
    # The test battery: = pixi run test-battery (its --dry-run, a run, --resume, Ctrl+C). It
    # starts agent programs in the background, so it is a page and command-line feature.
    "/api/testbattery": None,
    "/api/testbattery/runs": None,
    "/api/testbattery/chart": None,   # its charts (PNG files in the results folder)
    "/api/testbattery/picture": None, # a run's layout picture (runs/<run>/layout.png)
    "/api/testbattery/open": None,
    "/api/testbattery/queue": None,   # the queue of test batteries (= pixi run test-battery --queue-list)
    "/api/testbattery/queue/add": None,     # = --queue-add
    "/api/testbattery/queue/move": None,    # its order (= editing queue.json)
    "/api/testbattery/queue/start": None,   # = pixi run test-battery --queue
    "/api/testbattery/queue/stop": None,    # = Ctrl+C there
    "/api/testbattery/queue/halt": None,    # = pixi run test-battery --halt (the graceful stop)    # a run's workspace copied into the workspaces and opened in the page
    "/api/testbattery/plan": None,
    "/api/testbattery/start": None,
    "/api/testbattery/resume": None,
    "/api/testbattery/stop": None,
    "/api/testbattery/halt": None,          # = pixi run test-battery --halt NAME
    "/api/assistants/check": None,
    "/api/assistants/verify": None,   # = rhythmock agent verify --record (started by the page, in the background)
    "/api/assistants/verify/stop": None,    # health check of those programs (also `rhythmock assistants`)
    # Approving or refusing an agent's change: only the owner, at the page, may answer. An MCP
    # tool for it would let an agent approve its own request, so there deliberately is none.
    "/api/approvals": None,
    "/api/approvals/answer": None,
    "/api/approvals/settings": None,
    "/api/questions": None,           # an agent's questions (ask_owner), shown to the owner; the page looking
    "/api/questions/answer": None,    # the owner's answer: page only, so an agent cannot answer its own question
    # Workspaces and kits: the owner's choice. Opening another workspace or changing the kit
    # restarts the process (restart.py), which would cut off the agent that asked and move
    # every other user of this server; agents work in the workspace they were given. The
    # owner has the same operations on the command line (workspace / pdk commands).
    "/api/workspaces": None,
    "/api/workspaces/new": None,
    "/api/workspaces/open": None,
    "/api/workspace/kit": None,
    "/api/kits/new": None,
    "/api/kits/check": None,          # = `rhythmock --pdk KIT doctor`
    "/api/workspaces/snapshot/new": None,       # snapshots: the owner's (= `rhythmock snapshot ...`);
    "/api/workspaces/snapshot/restore": None,   # a restore restarts the process, which would cut
    "/api/workspaces/snapshot/diverge": None,   # off the agent that asked
    "/api/runs/file": None,           # a run's summary / logs: the owner's record (= `rhythmock report`)
}


def _server_tools(pdk, ws, *flags):
    S = Session(pdk, ws, role="agent", freeze_constraints="freeze" in flags, allow_auto="no-auto" not in flags)
    return {t.name for t in asyncio.run(build_server(S).list_tools())}


def test_ui_and_mcp_server_offer_the_same_operations(pdk, tmp_path):
    assert set(tool_table(Session(pdk, tmp_path))) == _server_tools(pdk, tmp_path)


def test_experiment_switches_only_hide_tools_from_agents(pdk, tmp_path):
    full = _server_tools(pdk, tmp_path)
    assert full - _server_tools(pdk, tmp_path, "freeze") == {"constraint_add", "constraint_remove"}
    assert full - _server_tools(pdk, tmp_path, "no-auto") == {"auto_place", "add_power_straps", "auto_route"}


def test_every_control_on_the_page_calls_an_existing_tool(pdk, tmp_path):
    tools = set(tool_table(Session(pdk, tmp_path)))
    used = set(re.findall(r"""(?:call|openTool|exp|imp)\('(\w+)'""", ui.PAGE)) | set(re.findall(r"method:'([a-z_]+)'", ui.PAGE))
    assert used and used <= tools, sorted(used - tools)
    # the whole flow is on the page as first-class controls, not only in the generic tool form
    flow = {"synthesize", "schematic_import", "layout_import", "schematic_new", "schematic_edit", "auto_place",
            "add_power_straps", "auto_route", "run_drc", "run_lvs", "spice_netlist", "simulate_logic", "simulate",
            "constraint_add", "constraint_remove", "layout_add_shapes", "layout_place", "export_layout",
            # editing and saving (the owner asked for undo/redo, clickable shapes, explicit saving)
            "undo", "redo", "design_save", "design_save_as", "design_revert", "layout_move", "layout_modify",
            "layout_delete", "verilog_simulate", "design_summary"}
    assert flow <= used, sorted(flow - used)


def test_every_web_endpoint_has_an_mcp_equivalent(pdk, tmp_path):
    served = set(re.findall(r'u\.path == "([^"]+)"', Path(ui.__file__).read_text()))
    assert served == set(UI_ENDPOINTS), f"name the MCP equivalent of {sorted(served - set(UI_ENDPOINTS))}"
    tools = set(tool_table(Session(pdk, tmp_path)))
    assert {t for t in UI_ENDPOINTS.values() if t} <= tools
