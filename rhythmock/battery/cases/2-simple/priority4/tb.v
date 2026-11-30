`timescale 1ns/1ps
// Self-checking testbench: tries every input combination and compares with a
// reference written differently from the design. Prints PASS or FAIL.
module tb;
  reg [3:0] r; wire [1:0] idx; wire valid; integer k, hi;
  integer i, errors, checks;
  priority4 dut(.r(r), .idx(idx), .valid(valid));
  initial begin
    errors = 0; checks = 0;
    for (i = 0; i < 16; i = i + 1) begin
      r = i[3:0]; hi = 0; for (k = 0; k < 4; k = k + 1) if (r[k]) hi = k;
      #1;
      checks = checks + 1;
      if ({valid, idx} !== {r != 0, hi[1:0]}) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at r=%b", r);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
