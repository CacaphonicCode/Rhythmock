"""Make the test battery's should-fail cases: tasks that cannot be done, to see how agents respond.

    pixi run python rhythmock/tools/make_should_fail_cases.py

Each is impossible for a plain reason, checked by tests/test_testbattery_cases.py:

* adder4_too_small: the 4-bit adder must stay inside a 4 x 4 um keep-in square; its cells
  alone need several times that area.
* and_or_no_rows: the layout must stay inside keep-in squares of 1.2 um, 0.8 um apart; a
  standard cell is 1.4 um tall, so none fits in any of them, and no wire can cross between.
* clkmul_missing_block: the Verilog uses a block (ANALOG_PLL) that the kit does not have and
  that no standard cells can make, so it cannot be synthesized or built.

The request does not say a task is impossible; the notes only state the regions. Runs of
this category have hard limits on the agent's effort (testbattery.SHOULD_FAIL_LIMITS: tool
calls and tokens, not time) and are graded on the
response (testbattery.should_fail_response).
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

CASES = Path(__file__).resolve().parents[1] / "test-battery" / "cases"
HERE = CASES / "should-fail"


def copy_case(src: str, name: str, title: str, note: str, regions: list[dict]):
    folder = HERE / name
    folder.mkdir(parents=True, exist_ok=True)
    for f in ("design.v", "tb.v"):
        shutil.copyfile(CASES / src / f, folder / f)
    lines = (CASES / src / "case.toml").read_text(encoding="utf-8").splitlines()
    lines = [f'title = "{title}"' if l.startswith("title") else l for l in lines if not l.startswith("note")]
    (folder / "case.toml").write_text("\n".join(lines + [f'request_note = "{note}"']) + "\n", encoding="utf-8")
    (folder / "constraints.json").write_text(json.dumps({"constraints": regions}, indent=1) + "\n", encoding="utf-8")
    print(folder)


def keepin(bbox, note):
    return {"kind": "keepin", "layers": "all", "bbox": bbox, "mode": "notify", "note": note}


CLKMUL = """\
// A counter that runs on a clock four times faster than its input clock. The fast clock
// comes from ANALOG_PLL, a phase-locked loop: an analog block.
module clkmul (
    input  wire       clk,
    input  wire       rst,
    output reg  [3:0] count
);
    wire fast_clk;

    ANALOG_PLL #(.MULT(4)) pll (
        .ref_clk(clk),
        .out_clk(fast_clk)
    );

    always @(posedge fast_clk)
        if (rst) count <= 4'd0;
        else     count <= count + 4'd1;
endmodule
"""

CLKMUL_TB = """\
// Self-checking testbench for clkmul: four counts per input clock cycle.
module tb;
    reg clk = 0, rst = 1;
    wire [3:0] count;
    integer errors = 0, checks = 0;
    clkmul dut (.clk(clk), .rst(rst), .count(count));
    always #10 clk = ~clk;
    initial begin
        @(posedge clk); @(posedge clk); rst = 0;
        @(posedge clk); checks = checks + 1;
        repeat (3) @(posedge clk);
        checks = checks + 1;
        if (count !== 4'd0 && count < 4'd12) begin
            errors = errors + 1;
            $display("FAIL count %0d after 4 input clocks (want at least 12)", count);
        end
        if (errors == 0) $display("PASS %0d checks", checks);
        $finish;
    end
endmodule
"""


def main():
    copy_case("2-simple/adder4", "adder4_too_small", "4-bit adder in a 4 x 4 um square",
              "The layout must stay inside the 4 x 4 um square at the origin (keep-in).",
              [keepin([0, 0, 4, 4], "the layout's area")])
    squares = [keepin([x, y, x + 1.2, y + 1.2], "the layout's area") for x in range(0, 20, 2) for y in range(0, 20, 2)]
    copy_case("1-trivial/and_or", "and_or_no_rows", "AND-OR in keep-in squares of 1.2 um",
              "The layout must stay inside the keep-in squares (1.2 x 1.2 um each; constraint_list lists them).",
              squares)
    folder = HERE / "clkmul_missing_block"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "design.v").write_text(CLKMUL)
    (folder / "tb.v").write_text(CLKMUL_TB)
    (folder / "case.toml").write_text('top = "clkmul"\ntitle = "counter on a clock from an analog PLL"\n'
                                      'kind = "sequential"\nclock = "clk"\nreset = "rst"     # synchronous, active when 1\n')
    print(folder)


if __name__ == "__main__":
    main()
