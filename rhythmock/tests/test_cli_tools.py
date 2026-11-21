"""`rhythmock tool`: every agent tool from the command line (clitool.py), enough to do
a whole implementation from scratch with nothing but commands."""
import json
import shutil

import pytest

from rhythmock import cli
from rhythmock import workspaces as W
from rhythmock.api import Session
from rhythmock.ui import tool_table

AND2 = "module and2(input a, input b, output y);\n  assign y = a & b;\nendmodule\n"
TB = """`timescale 1ns/1ps
module tb; reg a, b; wire y; and2 dut(.a(a), .b(b), .y(y));
initial begin a=1; b=1; #1 if (y !== 1) $display("FAIL"); else $display("PASS"); $finish; end
endmodule
"""


def run(capsys, *args):
    code = cli.main(list(args))
    out = capsys.readouterr()
    return code, out.out, out.err


def tool(capsys, name, *args):
    code, out, err = run(capsys, "-w", "Scratch", "tool", name, *args)
    assert code == 0, f"{name}: {err}"
    return json.loads(out)


def test_every_agent_tool_is_on_the_command_line(pdk, tmp_path, capsys):
    code, out, _ = run(capsys, "--workspace", str(tmp_path / "ws"), "tool", "--list", "--json")
    listed = {t["name"] for t in json.loads(out)}
    assert code == 0 and listed == set(tool_table(Session(pdk, tmp_path / "ws")))
    assert len(listed) >= 47
    code, out, _ = run(capsys, "--workspace", str(tmp_path / "ws"), "tool", "layout_place", "--doc")
    assert code == 0 and out.startswith("layout_place(design: str, instance: str, x: float")


def test_mistakes_say_how_to_fix_them(tmp_path, capsys):
    ws = str(tmp_path / "ws")
    code, _, err = run(capsys, "--workspace", ws, "tool", "run_drc", "desgn=x")
    assert code == 2 and "missing required argument 'design'" in err and "unknown argument 'desgn'" in err
    code, _, err = run(capsys, "--workspace", ws, "tool", "run_drcc", "design=x")
    assert code == 2 and 'no tool "run_drcc"' in err and "run_drc" in err
    code, _, err = run(capsys, "--workspace", ws, "tool", "run_drc", "design")
    assert code == 2 and "not key=value" in err
    code, _, err = run(capsys, "--workspace", ws, "tool", "render", "design=nothing_here")
    assert code == 2 and err.startswith("error:")


def test_a_whole_design_from_scratch_with_command_line_tools_only(tmp_path, capsys):
    """Verilog in; synthesis, placement, power, routing, hand edits, undo, saves,
    obstacles, DRC, LVS, simulation, picture and GDS out; all by `rhythmock tool`."""
    src = tmp_path / "and2.v"
    src.write_text(AND2)
    assert run(capsys, "workspace", "new", "Scratch")[0] == 0
    assert run(capsys, "-w", "Scratch", "inputs", "add", str(src))[0] == 0
    v = str(W.root() / "Scratch" / "inputs" / "and2.v")
    s = tool(capsys, "synthesize", "design=and2", "top=and2", f"verilog_path={v}")
    assert s["n_instances"] >= 1
    assert "y" in json.dumps(tool(capsys, "schematic_get", "design=and2"))
    if shutil.which("iverilog"):
        tb = tmp_path / "tb.v"
        tb.write_text(TB)
        r = tool(capsys, "verilog_simulate", "design=and2", f"testbench_path={tb}")
        assert "PASS" in json.dumps(r)
    assert tool(capsys, "auto_place", "design=and2")["placed"] >= 1
    assert tool(capsys, "add_power_straps", "design=and2")["nets"] == ["VDD", "VSS"]
    assert tool(capsys, "auto_route", "design=and2")["failed"] == []
    assert tool(capsys, "design_save", "design=and2", "label=routed")
    # hand edits: a stray shape, found, then undone; JSON values and @file values
    shapes = tmp_path / "shapes.json"
    shapes.write_text(json.dumps([{"type": "rect", "layer": "metal1", "bbox": [-5, -5, -4, -4]}]))
    tool(capsys, "layout_add_shapes", "design=and2", f"shapes=@{shapes}")
    assert tool(capsys, "layout_query", "design=and2", "bbox=[-5.5,-5.5,-3.5,-3.5]")["objects"]
    tool(capsys, "undo", "design=and2")
    assert not tool(capsys, "layout_query", "design=and2", "bbox=[-5.5,-5.5,-3.5,-3.5]")["objects"]
    assert tool(capsys, "design_history", "design=and2")
    # an obstacle zone (the owner's, so it can be changed), listed, then removed again
    c = tool(capsys, "constraint_add", "design=and2", "kind=keepout", "bbox=[50,50,60,60]", 'layers=["metal3"]')
    cid = c.get("id") or c.get("constraint", {}).get("id")
    assert any(x["id"] == cid for x in tool(capsys, "constraint_list", "design=and2")["constraints"])
    tool(capsys, "constraint_remove", "design=and2", f"id={cid}")
    # the checks an implementation must pass
    drc = tool(capsys, "run_drc", "design=and2")
    assert drc["clean"] and drc["n_violations"] == 0
    assert tool(capsys, "run_lvs", "design=and2")["match"]
    if shutil.which("ngspice"):
        sim = tool(capsys, "simulate_logic", "design=and2", "source=both")
        assert sim["n_steps"] == 4
    assert tool(capsys, "render", "design=and2")["image"].endswith(".png")
    gds = tool(capsys, "export_gds", "design=and2")
    assert gds["bytes"] > 0
    summary = tool(capsys, "design_summary", "design=and2")
    assert summary["designs"][0]["done"] is True
    # every call is in the activity log, marked as coming from the command line
    log = [json.loads(x) for x in (W.root() / "Scratch" / "activity.jsonl").read_text().splitlines()]
    assert {"synthesize", "auto_route", "run_lvs", "export_gds"} <= {r["tool"] for r in log if r["source"] == "cli"}


def test_text_arguments_stay_text_and_args_json_works(tmp_path, capsys):
    from rhythmock import clitool as T
    tools = tool_table(Session("../USER-DATA/ProcessDesignKit/freepdk45", tmp_path / "ws"))
    a = T.parse_arguments(tools["layout_place"], ["design=007", "instance=u1", "x=1.5", "y=0", "orient=R90"])
    assert a == {"design": "007", "instance": "u1", "x": 1.5, "y": 0, "orient": "R90"}
    a = T.parse_arguments(tools["run_drc"], ["limit=5"], '{"design": "d", "bbox": [0, 0, 1, 1]}')
    assert a == {"design": "d", "bbox": [0, 0, 1, 1], "limit": 5}
    with pytest.raises(T.ToolUsageError, match="--args"):
        T.parse_arguments(tools["run_drc"], [], "{not json")
