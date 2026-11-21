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
