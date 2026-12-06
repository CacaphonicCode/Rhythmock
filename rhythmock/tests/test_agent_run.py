"""`rhythmock agent init | show | prompt`: unattended runs in a workspace, with the full
log and a summary at the end, and the summary itself (design_summary). A stand-in "agent" (a Python script, no AI)
drives rhythmock's real MCP server through the whole flow."""
import os
import shutil
import platform
import sys
from pathlib import Path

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
def test_the_summary_says_what_passed_and_what_is_out_of_date(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("add2", "add", verilog_source=ADDER, parameters={"S_WIDTH": 3})
    t = S.design_summary()["text"]
    assert "Verilog sim (Icarus)  : not run" in t and "Layout                : empty" in t and "never saved" in t
    S.verilog_simulate("add2", testbench_source=TB)
    S.auto_place("add2"), S.add_power_straps("add2"), S.auto_route("add2")
    S.simulate_logic("add2", "both", VECTORS, expected=EXPECTED)
    S.design_save("add2", "done")
    r = S.design_summary("add2")
    st = {i["stage"]: i for i in r["designs"][0]["items"]}
    assert r["all_done"] and "parameters S_WIDTH=3" in st["Verilog"]["text"]
    assert {st[k]["status"] for k in ("Verilog sim (Icarus)", "Schematic sim (SPICE)", "DRC", "LVS",
                                      "Layout sim (SPICE)", "Done")} == {"pass"}
    assert "before later changes" not in r["text"]                  # saving is not a change
    S.layout_move("add2", [S.lay("add2").instances()[0]["id"]], 0.0, 50.0)   # now it is out of date
    st = {i["stage"]: i for i in S.design_summary("add2")["designs"][0]["items"]}
    assert "before later changes" in st["Layout sim (SPICE)"]["text"] and "unsaved" in st["Saved"]["text"]
    # a failing testbench is reported as a failure
    S.synthesize("bad", "add", verilog_source=ADDER.replace("a + b", "a - b"))
    S.verilog_simulate("bad", testbench_source=TB)
    st = {i["stage"]: i for i in S.design_summary("bad")["designs"][0]["items"]}
    assert st["Verilog sim (Icarus)"]["status"] == "fail" and "FAIL" in st["Verilog sim (Icarus)"]["text"]


# The stand-in agent: reads the request (file path) like an AI would, then works through MCP.
STAND_IN = r'''
import os, re, sys, json
from rhythmock import client
url, prompt = os.environ["RHYTHMOCK_MCP_URL"], os.environ["RHYTHMOCK_PROMPT"]
# its conversations, kept per folder it was started in (as Claude Code, Gemini and Antigravity keep them)
memory, args = os.path.join(os.getcwd(), ".conversations"), sys.argv[1:]
if "--resume" in args:                               # continuing a conversation: it remembers, or it cannot
    sid = args[args.index("--resume") + 1]
    kept = os.path.join(memory, sid)
    said = f"I made {open(kept).read()}." if os.path.exists(kept) else "I do not know: this is a new conversation."
    if os.environ.get("STAND_IN_JSON") == "1":
        for d in ({"type": "system", "subtype": "init", "model": "stand-in-model", "session_id": sid},
                  {"type": "assistant", "message": {"id": "r", "content": [{"type": "text", "text": said}]}},
                  {"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": said,
                   "usage": {"input_tokens": 10, "output_tokens": 5}}):
            print(json.dumps(d), flush=True)
    else:
        print(said)
    sys.exit(0)
m = re.search(r"Provided file: (\S+)", prompt)
if m:
    path = m.group(1)
else:                                                # no file given (agent verify): write the adder itself
    path = os.path.join(os.getcwd(), "adder.v")
    open(path, "w").write(os.environ["ADDER_SRC"])
JSON = os.environ.get("STAND_IN_JSON") == "1"      # write what Claude Code writes with --output-format stream-json
def emit(d):
    print(json.dumps(d), flush=True)
n = [0]
if JSON:
    emit({"type": "system", "subtype": "init", "model": "stand-in-model", "session_id": "s"})
def call(tool, **args):
    n[0] += 1
    if JSON:
        emit({"type": "assistant", "message": {"id": f"m{n[0]}", "content": [
            {"type": "thinking", "thinking": f"Step {n[0]}: now {tool}."},
            {"type": "tool_use", "id": f"t{n[0]}", "name": f"mcp__rhythmock__{tool}", "input": args}],
            "usage": {"input_tokens": 100, "cache_read_input_tokens": 900, "output_tokens": 20}}})
    r = client.call_tool(url, tool, args)
    if JSON:
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{n[0]}",
                                                       "content": r["text"], "is_error": r["error"]}]}})
    else:
        print(tool, "error: " + r["text"] if r["error"] else "ok", flush=True)
    return r
call("synthesize", design="add2", top="add", verilog_path=path)
call("verilog_simulate", design="add2", testbench_source=os.environ["TB"])
call("auto_place", design="add2"); call("add_power_straps", design="add2"); call("auto_route", design="add2")
call("simulate_logic", design="add2", source="both", vectors=json.loads(os.environ["VEC"]), expected=json.loads(os.environ["EXP"]))
call("design_save", design="add2", label="finished")
os.makedirs(memory, exist_ok=True)
open(os.path.join(memory, "s"), "w").write("add")    # what this conversation made (its top module)
if JSON:
    emit({"type": "assistant", "message": {"id": "last", "content": [
        {"type": "text", "text": "All done: add2 is placed, routed and checked."}]}})
    emit({"type": "result", "subtype": "success", "is_error": False, "num_turns": n[0] + 1, "total_cost_usd": 0.5,
          "result": "All done.", "usage": {"input_tokens": 1000, "cache_read_input_tokens": 9000,
                                           "cache_creation_input_tokens": 500, "output_tokens": 250}})
else:
    print("All done: add2 is placed, routed and checked.")
'''


def _stand_in(tmp_path, monkeypatch, output=None, verified="Python {v} (the stand-in)"):
    import json
    agent = tmp_path / "stand_in_agent.py"
    agent.write_text(STAND_IN)
    conf = tmp_path / "assistants.toml"
    conf.write_text(f'[[assistant]]\nname = "Stand-in"\ncommand = {json.dumps([sys.executable, str(agent)])}\n'
                    'model_args = ["--model", "{model}"]\neffort_args = ["--effort", "{effort}"]\n'
                    + (f'output = "{output}"\n' if output else "")
                    + (f'verified = "{verified.format(v=platform.python_version())}"\n' if verified else ""))
    monkeypatch.setenv("ADDER_SRC", ADDER)
    if output == "claude-stream-json":
        monkeypatch.setenv("STAND_IN_JSON", "1")
    monkeypatch.setenv("TB", TB)
    monkeypatch.setenv("VEC", json.dumps(VECTORS))
    monkeypatch.setenv("EXP", json.dumps(EXPECTED))
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")
    return conf


@needs_sims
def test_a_scripted_agent_run_in_a_named_workspace(tmp_path, monkeypatch, capsys):
    """The owner's script: new workspace, a Verilog file, declare the agent, prompt it,
    read the summary and the full log, undo the run with the snapshot taken first."""
    import json
    from rhythmock import cli
    from rhythmock import workspaces as W
    conf = _stand_in(tmp_path, monkeypatch)
    ref = tmp_path / "Adder.v"
    ref.write_text(ADDER)
    ports = ["--ui-port", "0", "--mcp-port", "18765"]
    assert cli.main(["workspace", "new", "AddRun"]) == 0
    assert cli.main(["-w", "AddRun", "inputs", "add", str(ref)]) == 0
    assert cli.main(["-w", "AddRun", "agent", "init", "stand", "--assistants", str(conf)]) == 0
    assert cli.main(["-w", "AddRun", "agent", "show"]) == 0                     # remembered, and ready
    capsys.readouterr()
    code = cli.main(["-w", "AddRun", "agent", "prompt", "Implement the provided adder.", *ports])
    out = capsys.readouterr().out
    ws = W.Workspace(W.root() / "AddRun")
    run = ws.runs()[0]
    assert code == 0, out + (run / "server.log").read_text()
    assert "assistant : Stand-in" in out and "] synthesize  add2" in out and "Design add2" in out
    assert "snapshot  :" not in out                                  # nothing to snapshot in an empty workspace
    summary = (run / "summary.txt").read_text()
    for line in ("Verilog sim (Icarus)  : passes", "Schematic sim (SPICE) : passes", "DRC                   : passes",
                 "LVS                   : passes", "Layout sim (SPICE)    : matches", "Done                  : yes"):
        assert line in summary, summary
    report = (run / "report.txt").read_text()                         # the full log
    assert "----- the request sent to the agent -----" in report and "Implement the provided adder." in report
    assert "Provided file: " + str(ws.inputs_dir / "Adder.v") in report and "module add" in report
    assert "call   synthesize  add2" in report and '"verilog_path"' in report    # calls, with their arguments
    assert "agent  All done: add2" in report and "----- summary -----" in report and "Done                  : yes" in report
    assert "tokens: unknown" in summary                               # a plain-text program reports none
    assert "Output format: text" in (run / "verbose-log.txt").read_text()
    j = json.loads((run / "report.json").read_text())
    assert j["success"] and any(e["kind"] == "call" and e["call"]["tool"] == "auto_route" for e in j["events"])
    assert json.loads((run / "summary.json").read_text())["summary"]["all_done"]
    assert (ws.path / "add2" / "layout.json").exists() and (ws.path / "add2" / "sim" / "spice").is_dir()
    assert any(f.name.endswith(".data.txt") for f in (ws.path / "add2" / "sim" / "spice").iterdir())
    # `report` prints the full log of the latest run; --summary only the summary
    assert cli.main(["-w", "AddRun", "report"]) == 0 and "the request sent" in capsys.readouterr().out
    assert cli.main(["-w", "AddRun", "report", "--summary"]) == 0
    assert capsys.readouterr().out.startswith("Run ")
    # a second prompt snapshots first, so the run can be undone
    code = cli.main(["-w", "AddRun", "agent", "prompt", "Do it again.", *ports])
    out = capsys.readouterr().out
    assert code == 0 and 'snapshot  : "before ' in out
    snap = ws.snapshots()[-1]["name"]
    assert snap.startswith("before ") and len(ws.runs()) == 2
    assert cli.main(["-w", "AddRun", "snapshot", "restore", snap]) == 0


@needs_sims
def test_a_prompt_without_a_workspace_makes_one(tmp_path, monkeypatch, capsys):
    from rhythmock import workspaces as W
    conf = _stand_in(tmp_path, monkeypatch)
    ref = tmp_path / "Adder.v"
    ref.write_text(ADDER)
    printed = []
    code = autorun.prompt("Implement the provided adder.", assistant="stand", files=[str(ref)],
                          assistants_path=str(conf), ui_port=0, mcp_port=18765, timeout_s=300, out=printed.append)
    out = "\n".join(printed)
    [w] = W.list_all()
    assert code == 0, out
    assert w["name"].endswith("-implement-the-provided-adder") and w["agent"]["assistant"] == "Stand-in"
    assert "[new]" in out and f"rhythmock -w {w['name']} ui" in out
    assert (W.root() / w["name"] / "inputs" / "Adder.v").exists()


def test_choosing_the_assistant_model_and_files(tmp_path):
    from rhythmock import workspaces as W
    conf = tmp_path / "a.toml"
    conf.write_text('[[assistant]]\nname = "Claude Code"\ncommand = ["claude-x", "{prompt}"]\n'
                    '[[assistant]]\nname = "Other"\ncommand = ["other-x", "{prompt}"]\n')
    found = A.load(conf)
    assert autorun.pick_assistant(found, "claude", tmp_path)["name"] == "Claude Code"
    assert autorun.pick_assistant(found, "OTHER-X", tmp_path)["name"] == "Other"        # by program name too
    with pytest.raises(autorun.RunError, match="there are: Claude Code, Other"):
        autorun.pick_assistant(found, "Opus5.5", tmp_path)
    with pytest.raises(autorun.RunError, match="none of the assistants"):           # neither program exists
        autorun.pick_assistant(found, None, tmp_path)
    ws = W.create("Pick")
    with pytest.raises(autorun.RunError, match="not ready: .*not installed"):        # init checks the program
        autorun.init(ws, "claude", assistants_path=str(conf))
    assert "agent" not in ws.meta()
    with pytest.raises(autorun.RunError, match="model_args"):
        autorun.prompt("x", workspace=ws.path, assistant="other", model="big", assistants_path=str(conf))
    with pytest.raises(autorun.RunError, match="not found"):
        autorun.prompt("x", workspace=ws.path, assistant="other", files=["/no/such.v"], assistants_path=str(conf))
    f = tmp_path / "M.v"
    f.write_text("module m; endmodule\n")
    req = autorun.build_request("make it", [f], "http://127.0.0.1:1/mcp", ["old"])
    assert "Provided file: " + str(f) in req and "module m; endmodule" in req and "unattended" in req
    assert "already has these designs: old" in req and "only a part of the work" in req
    # agents never run inside a folder with instruction files (this repository's ./workspace)
    assert W.has_instructions_above(Path(__file__).resolve().parent)
    assert not W.has_instructions_above(ws.path)


def test_summary_and_workspace_activity_in_the_browser(pdk, tmp_path, monkeypatch):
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
            page.click("#bsum")
            page.wait_for_function("document.getElementById('sumout').innerText.includes('Verilog sim (Icarus)')")
            assert "not done" in page.inner_text("#sumout") and "add2" in page.inner_text("#sumout")
            page.click("#tabs [data-tab=agent]")
            page.wait_for_function("document.getElementById('actl').innerText.includes('pdk_info')")
            assert "in this workspace" in page.inner_text("#actl")
            page.check("#actone")
            page.wait_for_function("!document.getElementById('actl').innerText.includes('pdk_info')")
            assert errors == [], errors
            browser.close()
    finally:
        httpd.shutdown()


@needs_sims
def test_tokens_and_the_verbose_log_of_a_program_that_reports_them(tmp_path, monkeypatch, capsys):
    """An agent program writing Claude Code's stream-json: its reasoning and every step go
    to verbose-log.txt/.jsonl, its token use to the summary and the run table."""
    import json
    from rhythmock import cli
    from rhythmock import workspaces as W
    conf = _stand_in(tmp_path, monkeypatch, output="claude-stream-json")
    ref = tmp_path / "Adder.v"
    ref.write_text(ADDER)
    assert cli.main(["workspace", "new", "Tok"]) == 0
    assert cli.main(["-w", "Tok", "inputs", "add", str(ref)]) == 0
    assert cli.main(["-w", "Tok", "agent", "init", "stand", "--assistants", str(conf)]) == 0
    capsys.readouterr()
    code = cli.main(["-w", "Tok", "agent", "prompt", "Implement the provided adder.",
                     "--ui-port", "0", "--mcp-port", "18766"])
    out = capsys.readouterr().out
    run = W.Workspace(W.root() / "Tok").runs()[0]
    assert code == 0, out + (run / "server.log").read_text()
    assert "reasoning : tail -f" in out and "verbose-log.txt" in out
    v = (run / "verbose-log.txt").read_text()
    assert "Output format: claude-stream-json" in v and "● started (model stand-in-model, session s)" in v
    assert "✻ Thinking: Step 1: now synthesize." in v
    assert "⏺ rhythmock.synthesize(design=add2, top=add, verilog_path=" in v and "  ⎿ " in v
    assert "● All done: add2 is placed" in v and "■ finished, 8 turns: All done." in v
    assert "tokens: 10,750 total, 10,500 in (9,000 read from cache), 250 out, $0.5000 as reported" in v
    ev = [json.loads(l) for l in (run / "verbose-log.jsonl").read_text().splitlines()]
    assert {"start", "thinking", "tool_call", "tool_result", "text", "result"} <= {e["kind"] for e in ev}
    assert all("raw" in e and "ts" in e for e in ev)
    summary = (run / "summary.txt").read_text()
    assert "tokens: 10,750 total" in summary
    last = summary.split("The agent's last words:")[1]
    assert "All done: add2 is placed" in last and "⎿" not in last and "⏺" not in last   # what it said only
    s = json.loads((run / "summary.json").read_text())
    assert s["tokens"]["reported"] and s["tokens"]["input"] == 10500 and s["tokens"]["output"] == 250
    assert s["output_format"] == "claude-stream-json"
    report = (run / "report.txt").read_text()
    assert "agent  ⏺ rhythmock.synthesize(" in report and '{"type": "assistant"' not in report   # readable
    assert json.loads((run / "report.json").read_text())["tokens"]["total"] == 10750
    # the run table, for comparing agents and runs
    assert cli.main(["-w", "Tok", "report", "--all"]) == 0
    table = capsys.readouterr().out
    assert "Stand-in" in table and "10,750" in table and table.rstrip().endswith("yes")
    assert cli.main(["-w", "Tok", "report", "--all", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["tokens"] == 10750
    assert cli.main(["-w", "Tok", "report", "--verbose"]) == 0
    assert "✻ Thinking" in capsys.readouterr().out


def test_untested_programs_get_a_warning():
    a = {"name": "NewBot", "command": ["newbot"], "output": "opencode-json", "verified": None}
    w = A.trust(a)
    assert len(w) == 2 and w[0].startswith('WARNING: "NewBot" has not been tested with rhythmock')
    assert "rhythmock agent verify -a \"NewBot\"" in w[0] and "TESTING_AGENTS.md" in w[0]
    assert 'reader for the output format "opencode-json"' in w[1]
    assert A.trust({**a, "output": "text"}) == [w[0]]                       # plain text needs no reader
    ok = {"name": "Claude Code", "command": ["claude"], "output": "claude-stream-json",
          "verified": "2.1.330 (Claude Code), 2026-11-21"}
    assert A.trust(ok) == [] and A.trust(ok, "2.1.330 (Claude Code)") == []
    note = A.trust(ok, "2.2.0 (Claude Code)")
    assert len(note) == 1 and note[0].startswith("Note:") and "installed: 2.2.0" in note[0]


@needs_sims
def test_a_run_of_an_untested_program_says_so_everywhere(tmp_path, monkeypatch, capsys):
    import json
    from rhythmock import cli
    from rhythmock import workspaces as W
    conf = _stand_in(tmp_path, monkeypatch, verified=None)
    assert cli.main(["workspace", "new", "Unt"]) == 0
    capsys.readouterr()
    assert cli.main(["-w", "Unt", "agent", "init", "stand", "--assistants", str(conf)]) == 0
    assert "WARNING" in capsys.readouterr().out
    code = cli.main(["-w", "Unt", "agent", "prompt", "Implement an adder.", "--ui-port", "0", "--mcp-port", "18767"])
    out = capsys.readouterr().out
    run = W.Workspace(W.root() / "Unt").runs()[0]
    assert code == 0, out
    assert '  WARNING: "Stand-in" has not been tested with rhythmock' in out           # at the start
    assert (run / "summary.txt").read_text().startswith('WARNING: "Stand-in" has not been tested')
    assert "WARNING" in (run / "report.txt").read_text() and "WARNING" in (run / "verbose-log.txt").read_text()
    s = json.loads((run / "summary.json").read_text())
    assert s["untested"] and s["verified"] is None
    assert json.loads((run / "report.json").read_text())["untested"]
    assert cli.main(["-w", "Unt", "report", "--all"]) == 0
    table = capsys.readouterr().out
    assert "! Stand-in" in table and "! = an agent program not tested with rhythmock" in table


@needs_sims
def _verify_case(tmp_path, monkeypatch):
    """verify's test battery case, as one the stand-in agent can do: the 2-bit adder (also for
    an agent verify the page starts in a process of its own)."""
    case = tmp_path / "tb" / "cases" / "1-trivial" / autorun.VERIFY_CASE
    case.mkdir(parents=True)
    (case / "design.v").write_text("module add(input [1:0] a, input [1:0] b, output [2:0] s);\n"
                                   "  assign s = a + b;\nendmodule\n")
    (case / "tb.v").write_text(TB)
    (case / "case.toml").write_text('top = "add"\ntitle = "2-bit adder"\nkind = "combinational"\n')
    monkeypatch.setenv("RHYTHMOCK_TEST_BATTERY_DIR", str(tmp_path / "tb"))


@needs_sims
def test_agent_verify_tests_a_program_and_records_it(tmp_path, monkeypatch, capsys):
    """verify runs the program as a test battery does: one case through the battery's own
    code, graded; then a model and an effort level from rhythmock's menus."""
    from rhythmock import cli
    conf = _stand_in(tmp_path, monkeypatch, output="claude-stream-json", verified=None)
    conf.write_text(conf.read_text() + 'models = ["m1", "m2"]\nefforts = ["low", "medium"]\n'
                    'resume_args = ["--resume", "{session}"]\n')
    _verify_case(tmp_path, monkeypatch)
    code = cli.main(["agent", "verify", "-a", "stand", "--assistants", str(conf), "--record",
                     "--ui-port", "0", "--mcp-port", "18768", "--each-model"])
    out = capsys.readouterr().out
    assert code == 0, out
    for check in ("[pass] the program ran and exited normally", "[pass] it reached rhythmock",
                  "[pass] it finished the design", "[pass] the design is graded correct",
                  '[pass] its output was read in the format "claude-stream-json"',
                  "[pass] its rhythmock tool calls appear in its output", "[pass] it reported its token use",
                  "[pass] its reasoning appears", "[pass] its model list was read (2 model(s))",
                  "[pass] it accepts model m1, effort medium as chosen from rhythmock's menus",
                  "[pass] it accepts model m2, effort medium",
                  "[pass] it continues its own conversation: asked without tools what it had made, it knew"):
        assert check in out, out
    assert A.resume_checks()["Stand-in"].startswith("works")                # a paused test-battery run continues
    assert "VERIFIED." in out and "tool calls seen in its output: 7 of 7" in out
    assert "look at the finished design: pixi run rhythmock --workspace" in out
    # recorded beside the agent lists, not in them: it survives going back to the default list
    assert "verified = " not in conf.read_text() and "Stand-in" in A.recorded_verifications()
    assert "Recorded in " in out and str(A.verified_file()) in out
    assert A.trust(A.load(conf)[0]) == []                                     # no warning any more
    # a program whose output does not match its declared format fails the check
    monkeypatch.setenv("STAND_IN_JSON", "0")
    conf.write_text(conf.read_text().replace('models = ["m1", "m2"]\n', ""))
    code = cli.main(["agent", "verify", "-a", "stand", "--assistants", str(conf),
                     "--ui-port", "0", "--mcp-port", "18769"])
    out = capsys.readouterr().out
    assert code == 1 and '[FAIL] its output was read in the format "claude-stream-json"' in out
    assert "NOT VERIFIED" in out and "TESTING_AGENTS.md" in out
    # resuming that fails is found and recorded (not required: a paused run then starts over)
    assert "[no  ] its output names its conversation, so a paused run can continue it" in out


def test_no_assistants_is_explained_not_a_crash(tmp_path):
    """It once raised NameError (the message named a variable the function did not have)."""
    empty = tmp_path / "assistants.toml"
    empty.write_text("")
    with pytest.raises(autorun.RunError, match="no assistants in .*assistants.toml: add one"):
        autorun.pick_assistant([], None, tmp_path, empty)


# ---------------------------------------------- effort, limits, no helpers (for the test battery)
def test_an_effort_level_is_added_from_effort_args(tmp_path):
    conf = tmp_path / "a.toml"
    conf.write_text('[[assistant]]\nname = "Claude Code"\ncommand = ["claude-x", "{prompt}"]\n'
                    'effort_args = ["--effort", "{effort}"]\n'
                    '[[assistant]]\nname = "Other"\ncommand = ["other-x", "{prompt}"]\n')
    claude, other = A.load(conf)
    assert autorun.with_effort(claude, "high", conf)["command"][-2:] == ["--effort", "high"]
    assert autorun.with_effort(other, None, conf) is other
    with pytest.raises(autorun.RunError, match='"Other" has no effort_args'):
        autorun.with_effort(other, "high", conf)


def test_tokens_used_is_one_number():
    assert autorun.used_tokens({"reported": True, "input": 1000, "output": 50, "total": None}) == 1050
    assert autorun.used_tokens({"reported": True, "input": 10, "output": 5, "total": 99}) == 99
    assert autorun.used_tokens({"reported": False, "how": "text output"}) is None


@needs_sims
def test_a_run_stops_at_its_limit_of_calls(tmp_path, monkeypatch):
    import json
    conf = _stand_in(tmp_path, monkeypatch)
    ref = tmp_path / "Adder.v"
    ref.write_text(ADDER)
    printed = []
    code = autorun.prompt("Implement the provided adder.", assistant="stand", files=[str(ref)], workspace=tmp_path / "ws",
                          assistants_path=str(conf), ui_port=0, mcp_port=18765, timeout_s=300, out=printed.append,
                          max_calls=2, effort="low")
    out = "\n".join(printed)
    assert code == 1 and "limit reached: " in out and "(limit 2)" in out
    [summary] = (tmp_path / "ws" / "runs").glob("*/summary.json")
    s = json.loads(summary.read_text())
    assert s["stopped_by_limit"].startswith("limit reached") and not s["success"]
    assert s["limits"] == {"tokens": None, "calls": 2, "minutes": 5.0} and s["helpers"] is True
    assert s["calls"]["n"] < 8                                   # the stand-in makes more than that when let finish
    assert s["command"][-2:] == ["--effort", "low"] and s["effort"] == "low"
    assert "--effort low" in (summary.parent / "report.txt").read_text()


@needs_sims
def test_a_run_stops_at_its_limit_of_tokens(tmp_path, monkeypatch):
    import json
    conf = _stand_in(tmp_path, monkeypatch, output="claude-stream-json")
    ref = tmp_path / "Adder.v"
    ref.write_text(ADDER)
    code = autorun.prompt("Implement the provided adder.", assistant="stand", files=[str(ref)], workspace=tmp_path / "ws",
                          assistants_path=str(conf), ui_port=0, mcp_port=18765, timeout_s=300, out=lambda *_: None,
                          max_tokens=1)
    [summary] = (tmp_path / "ws" / "runs").glob("*/summary.json")
    s = json.loads(summary.read_text())
    assert code == 1 and "tokens (limit 1)" in s["stopped_by_limit"] and s["tokens_used"] >= 1


@needs_sims
def test_without_helpers_the_automatic_tools_are_not_offered(tmp_path, monkeypatch):
    import json
    conf = _stand_in(tmp_path, monkeypatch)                      # the stand-in uses auto_place
    ref = tmp_path / "Adder.v"
    ref.write_text(ADDER)
    code = autorun.prompt("Implement the provided adder.", assistant="stand", files=[str(ref)], workspace=tmp_path / "ws",
                          assistants_path=str(conf), ui_port=0, mcp_port=18765, timeout_s=300, out=lambda *_: None,
                          no_helpers=True)
    [run] = (tmp_path / "ws" / "runs").glob("*")
    s = json.loads((run / "summary.json").read_text())
    assert code == 1 and s["helpers"] is False and not s["success"]
    assert "auto_place" in (run / "report.txt").read_text()


def test_a_program_connected_at_a_fixed_address_is_not_sent_to_a_busy_one(tmp_path, monkeypatch):
    """Codex, Antigravity, ... are connected once at 8765. While the page holds that address,
    a run of theirs would work on the page's open workspace: refused, with the reason."""
    import socket
    conf = _stand_in(tmp_path, monkeypatch)
    conf.write_text(conf.read_text() + 'setup = "connect it once: stand-in mcp add rhythmock {mcp_url}"\n')
    from rhythmock import assistants as A
    [entry] = A.load(conf)
    assert A.fixed_address(entry)
    assert not A.fixed_address({**entry, "command": entry["command"] + ["{mcp_url}"]})   # given the address: fine
    busy = socket.socket()                            # "the page", holding the fixed address
    busy.bind(("127.0.0.1", 0))
    busy.listen()
    monkeypatch.setattr(A, "FIXED_PORT", busy.getsockname()[1])
    try:
        with pytest.raises(autorun.RunError, match="fixed address .*in use, normally by the page"):
            autorun.prompt("anything", assistant="stand", workspace=tmp_path / "ws", assistants_path=str(conf),
                           ui_port=0, mcp_port=busy.getsockname()[1], timeout_s=30)
    finally:
        busy.close()
    assert not (tmp_path / "ws" / "runs").exists()                  # refused before anything was made


@needs_sims
def test_an_agent_program_is_verified_from_the_page(pdk, tmp_path, monkeypatch):
    """The owner: verify via the UI. The page runs agent verify --record in the background; its
    own MCP server (the same process under pixi run ui) turns agent calls away meanwhile."""
    import json
    import urllib.request
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser
    from rhythmock import agent_pause
    from rhythmock.api import Session
    from rhythmock.ui import serve
    conf = _stand_in(tmp_path, monkeypatch, output="claude-stream-json", verified=None)
    _verify_case(tmp_path, monkeypatch)
    monkeypatch.setattr(agent_pause, "serving_port", A.FIXED_PORT)     # as under pixi run ui: the page's own server
    httpd = serve(Session(pdk, tmp_path / "ws"), port=0, block=False, assistants_path=conf)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        with pw.sync_playwright() as p:
            browser = _browser(p)
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors, asked = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("dialog", lambda d: (asked.append(d.message), d.accept()))
            page.goto(base)
            page.click("#tabs [data-tab=assist]")
            page.wait_for_function("[...document.getElementById('aname').options].some(o => o.value == 'Stand-in')")
            assert "(untested)" in page.inner_text("#aname")
            page.click("#baverify")
            page.wait_for_selector("#averify .pill")
            assert any("AI allowance" in m and "turned away" in m for m in asked)
            assert agent_pause.refusing() and "verifying the agent program" in agent_pause.refusing()
            # meanwhile the page's own agent task waits: it would use the paused server
            req = urllib.request.Request(base + "/api/assistant/ask", method="POST",
                                         data=json.dumps({"name": "Stand-in", "request": "hi"}).encode())
            try:
                urllib.request.urlopen(req)
                raise AssertionError("an agent task started during the verify")
            except urllib.error.HTTPError as e:
                assert "is being verified" in json.loads(e.read())["error"]
            page.wait_for_function("document.querySelector('#averify .pill') && "
                                   "document.querySelector('#averify .pill').textContent != 'verifying'", timeout=240_000)
            card = page.inner_text("#averify")
            assert "verified" in card and "not verified" not in card, card
            assert "VERIFIED." in page.inner_text("#averifylog") and "turned away during it: 0" in card
            assert "tail -f" in card
            assert agent_pause.refusing() is None                       # the pause ended with the test
            assert "Stand-in" in A.recorded_verifications()
            page.wait_for_function("![...document.getElementById('aname').options].some(o => o.text.includes('untested'))")
            assert not errors
            browser.close()
    finally:
        if agent_pause.refusing():
            agent_pause.stop()
        httpd.shutdown()
