"""Parametric Verilog: synthesis with parameter overrides, and (with Icarus Verilog)
testbench simulation. The owner's example: an agent writes a parametric adder,
simulates it, and synthesizes it at chosen widths."""
import shutil

import pytest

from rhythmock.api import ApiError, Session

ADDER = """module add #(parameter A_WIDTH = 2, parameter B_WIDTH = 2, parameter S_WIDTH = 3)
  (input [A_WIDTH-1:0] a, input [B_WIDTH-1:0] b, output [S_WIDTH-1:0] s);
  assign s = a + b;
endmodule
"""


def test_parameters_override_the_top_modules_defaults(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("d", "add", verilog_source=ADDER)
    assert len(S.sch("d").ports) == 2 + 2 + 3
    r = S.synthesize("d", "add", verilog_source=ADDER, parameters={"A_WIDTH": 4, "B_WIDTH": 4, "S_WIDTH": 5})
    assert r["parameters"] == {"A_WIDTH": 4, "B_WIDTH": 4, "S_WIDTH": 5}
    assert len(S.sch("d").ports) == 4 + 4 + 5 and "s[4]" in S.sch("d").ports
    assert (tmp_path / "d" / "source.v").read_text() == ADDER           # kept for verilog_simulate
    with pytest.raises(ApiError, match="NOPE"):
        S.synthesize("d", "add", verilog_source=ADDER, parameters={"NOPE": 3})
    with pytest.raises(ApiError, match="bad parameter name"):
        S.synthesize("d", "add", verilog_source=ADDER, parameters={"A; rm -rf": 3})


iverilog = pytest.mark.skipif(not shutil.which("iverilog"), reason="Icarus Verilog not installed (it comes with pixi)")

TB = """module tb;
  reg [3:0] a, b; wire [4:0] s; integer i, j, bad = 0;
  add #(.A_WIDTH(4), .B_WIDTH(4), .S_WIDTH(5)) dut(.a(a), .b(b), .s(s));
  initial begin
    $dumpfile("tb.vcd"); $dumpvars(0, tb);
    for (i = 0; i < 16; i = i + 1) for (j = 0; j < 16; j = j + 1) begin
      a = i; b = j; #1;
      if (s !== i + j) begin bad = bad + 1; $display("FAIL %0d + %0d = %0d", i, j, s); end
    end
    $display("done, %0d failures", bad); $finish;
  end
endmodule
"""


@iverilog
def test_a_testbench_runs_against_the_designs_verilog(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("d", "add", verilog_source=ADDER, parameters={"A_WIDTH": 4, "B_WIDTH": 4, "S_WIDTH": 5})
    r = S.verilog_simulate("d", testbench_source=TB)
    assert r["ok"] and r["finished"] and r["finish_time"] == 256 and r["flagged_lines"] == []
    assert "done, 0 failures" in r["output"] and r["waveforms"][0].endswith("d/sim/tb.vcd")
    # a broken design is caught by the testbench: its FAIL lines are picked out
    S.synthesize("bad", "add", verilog_source=ADDER.replace("a + b", "a - b"))
    r = S.verilog_simulate("bad", testbench_source=TB)
    assert r["ok"] and r["flagged_lines"] and r["flagged_lines"][0].startswith("FAIL")


@iverilog
def test_compile_errors_timeouts_and_parameters(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    r = S.verilog_simulate(testbench_source="module tb; initial begin oops end endmodule")
    assert not r["ok"] and r["stage"] == "compile" and any("syntax error" in l for l in r["log"])
    r = S.verilog_simulate(testbench_source="module tb; reg c = 0; always #1 c = ~c; endmodule", timeout_s=1)
    assert not r["ok"] and "$finish" in r["error"]
    top = """module top #(parameter N = 1); initial begin $display("N=%0d", N); $finish; end endmodule"""
    assert "N=7" in S.verilog_simulate(testbench_source=top, top="top", parameters={"N": 7})["output"]
    with pytest.raises(ApiError, match="no Verilog kept"):
        S.layout_add_shapes("x", [{"type": "rect", "layer": "metal1", "bbox": [0, 0, 1, 1]}])
        S.verilog_simulate("x", testbench_source=top)
