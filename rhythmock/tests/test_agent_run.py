"""`rhythmock agent`: an unattended run on a fresh workspace with a report at the end,
and the report itself (design_report). A stand-in "agent" (a Python script, no AI)
drives rhythmock's real MCP server through the whole flow."""
import os
import shutil
import sys

import pytest

from rhythmock import autorun
from rhythmock import assistants as A
from rhythmock.api import Session

ADDER = """module add #(parameter A_WIDTH = 2, parameter B_WIDTH = 2, parameter S_WIDTH = 3)
  (input [A_WIDTH-1:0] a, input [B_WIDTH-1:0] b, output [S_WIDTH-1:0] s);
  assign s = a + b;
endmodule
"""
TB = """module tb; reg [1:0] a, b; wire [2:0] s; integer i, j;
  add dut(.a(a), .b(b), .s(s));
  initial begin for (i = 0; i < 4; i = i + 1) for (j = 0; j < 4; j = j + 1) begin
    a = i; b = j; #1; if (s !== i + j) $display("FAIL %0d+%0d", i, j); end $finish; end
endmodule
"""
VECTORS = [{"a[0]": i & 1, "a[1]": i >> 1, "b[0]": j & 1, "b[1]": j >> 1} for i in range(4) for j in range(4)]
EXPECTED = [{"s[0]": (i + j) & 1, "s[1]": ((i + j) >> 1) & 1, "s[2]": (i + j) >> 2} for i in range(4) for j in range(4)]

needs_sims = pytest.mark.skipif(not (shutil.which("iverilog") and shutil.which("ngspice")),
                                reason="needs Icarus Verilog and ngspice (both come with pixi)")


@needs_sims
def test_the_report_says_what_passed_and_what_is_out_of_date(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("add2", "add", verilog_source=ADDER, parameters={"S_WIDTH": 3})
    t = S.design_report()["text"]
    assert "Verilog sim (Icarus)  : not run" in t and "Layout                : empty" in t and "never saved" in t
    S.verilog_simulate("add2", testbench_source=TB)
    S.auto_place("add2"), S.add_power_straps("add2"), S.auto_route("add2")
    S.simulate_logic("add2", "both", VECTORS, expected=EXPECTED)
    S.design_save("add2", "done")
    r = S.design_report("add2")
    st = {i["stage"]: i for i in r["designs"][0]["items"]}
    assert r["all_done"] and "parameters S_WIDTH=3" in st["Verilog"]["text"]
    assert {st[k]["status"] for k in ("Verilog sim (Icarus)", "Schematic sim (SPICE)", "DRC", "LVS",
                                      "Layout sim (SPICE)", "Done")} == {"pass"}
    assert "before later changes" not in r["text"]                  # saving is not a change
    S.layout_move("add2", [S.lay("add2").instances()[0]["id"]], 0.0, 50.0)   # now it is out of date
    st = {i["stage"]: i for i in S.design_report("add2")["designs"][0]["items"]}
    assert "before later changes" in st["Layout sim (SPICE)"]["text"] and "unsaved" in st["Saved"]["text"]
    # a failing testbench is reported as a failure
    S.synthesize("bad", "add", verilog_source=ADDER.replace("a + b", "a - b"))
    S.verilog_simulate("bad", testbench_source=TB)
    st = {i["stage"]: i for i in S.design_report("bad")["designs"][0]["items"]}
    assert st["Verilog sim (Icarus)"]["status"] == "fail" and "FAIL" in st["Verilog sim (Icarus)"]["text"]


# The stand-in agent: reads the request (file path) like an AI would, then works through MCP.
STAND_IN = r'''
import os, re, sys, json
from rhythmock import client
url, prompt = os.environ["RHYTHMOCK_MCP_URL"], os.environ["RHYTHMOCK_PROMPT"]
path = re.search(r"Provided file: (\S+)", prompt).group(1)
def call(tool, **args):
    r = client.call_tool(url, tool, args)
    print(tool, "error: " + r["text"] if r["error"] else "ok", flush=True)
    return r
call("synthesize", design="add2", top="add", verilog_path=path)
call("verilog_simulate", design="add2", testbench_source=os.environ["TB"])
call("auto_place", design="add2"); call("add_power_straps", design="add2"); call("auto_route", design="add2")
call("simulate_logic", design="add2", source="both", vectors=json.loads(os.environ["VEC"]), expected=json.loads(os.environ["EXP"]))
call("design_save", design="add2", label="finished")
print("All done: add2 is placed, routed and checked.")
'''


@needs_sims
def test_an_unattended_run_from_prompt_to_report(tmp_path, monkeypatch):
    import json
    agent = tmp_path / "stand_in_agent.py"
    agent.write_text(STAND_IN)
    conf = tmp_path / "assistants.toml"
    conf.write_text(f'[[assistant]]\nname = "Stand-in"\ncommand = {json.dumps([sys.executable, str(agent)])}\n'
                    'model_args = ["--model", "{model}"]\n')
    ref = tmp_path / "Adder.v"
    ref.write_text(ADDER)
    monkeypatch.setenv("TB", TB)
    monkeypatch.setenv("VEC", json.dumps(VECTORS))
    monkeypatch.setenv("EXP", json.dumps(EXPECTED))
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")
    printed = []
    code = autorun.run("Implement the provided adder.", assistant="stand", files=[str(ref)], runs_dir=str(tmp_path / "runs"),
                       assistants_path=str(conf), ui_port=0, mcp_port=18765, timeout_s=300, out=printed.append)
    out = "\n".join(printed)
    folder = next((tmp_path / "runs").iterdir())
    assert code == 0, out + (folder / "server.log").read_text()
    assert "assistant : Stand-in" in out and "] synthesize  add2" in out and "] auto_route  add2" in out
    report = (folder / "report.txt").read_text()
    assert "Design add2" in out                                                    # printed, not only saved
    for line in ("Verilog sim (Icarus)  : passes", "Schematic sim (SPICE) : passes", "DRC                   : passes",
                 "LVS                   : passes", "Layout sim (SPICE)    : matches", "Done                  : yes"):
        assert line in report, report
    assert "All done: add2" in report and "All done: add2" in (folder / "agent.log").read_text()
    j = json.loads((folder / "report.json").read_text())
    assert j["report"]["all_done"] and j["calls"]["n"] >= 7 and j["files"][0].endswith("inputs/Adder.v")
    assert (folder / "workspace" / "add2" / "layout.json").exists()            # a fresh workspace in the run folder


def test_choosing_the_assistant_model_and_files(tmp_path):
    conf = tmp_path / "a.toml"
    conf.write_text('[[assistant]]\nname = "Claude Code"\ncommand = ["claude-x", "{prompt}"]\n'
                    '[[assistant]]\nname = "Other"\ncommand = ["other-x", "{prompt}"]\n')
    found = A.load(conf)
    assert autorun.pick_assistant(found, "claude", tmp_path)["name"] == "Claude Code"
    assert autorun.pick_assistant(found, "OTHER-X", tmp_path)["name"] == "Other"        # by program name too
    with pytest.raises(autorun.RunError, match="there are: Claude Code, Other"):
        autorun.pick_assistant(found, "nope", tmp_path)
    with pytest.raises(autorun.RunError, match="none of the assistants"):           # neither program exists
        autorun.pick_assistant(found, None, tmp_path)
    with pytest.raises(autorun.RunError, match="model_args"):
        autorun.run("x", assistant="other", model="big", assistants_path=str(conf), runs_dir=str(tmp_path / "r"))
    with pytest.raises(autorun.RunError, match="not found"):
        autorun.run("x", assistant="other", files=["/no/such.v"], assistants_path=str(conf), runs_dir=str(tmp_path / "r"))
    f = tmp_path / "M.v"
    f.write_text("module m; endmodule\n")
    req = autorun.build_request("make it", [f], "http://127.0.0.1:1/mcp")
    assert "Provided file: " + str(f) in req and "module m; endmodule" in req and "unattended" in req


def test_report_and_workspace_activity_in_the_browser(pdk, tmp_path, monkeypatch):
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser
    from rhythmock.ui import serve
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")
    S = Session(pdk, tmp_path / "ws", role="agent")
    S.synthesize("add2", "add", verilog_source=ADDER)
    S.log_call("mcp", "synthesize", {"design": "add2"}, True, None, 5.0)       # as the MCP server logs it
    S.log_call("mcp", "pdk_info", {}, True, None, 1.0)                         # a call about no design
    httpd = serve(Session(pdk, tmp_path / "ws"), port=0, block=False)
    try:
        with pw.sync_playwright() as p:
            browser = _browser(p)
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"http://127.0.0.1:{httpd.server_address[1]}")
            page.click("#tabs [data-tab=check]")
            page.click("#brep")
            page.wait_for_function("document.getElementById('repout').innerText.includes('Verilog sim (Icarus)')")
            assert "not done" in page.inner_text("#repout") and "add2" in page.inner_text("#repout")
            page.click("#tabs [data-tab=agent]")
            page.wait_for_function("document.getElementById('actl').innerText.includes('pdk_info')")
            assert "in this workspace" in page.inner_text("#actl")
            page.check("#actone")
            page.wait_for_function("!document.getElementById('actl').innerText.includes('pdk_info')")
            assert errors == [], errors
            browser.close()
    finally:
        httpd.shutdown()
