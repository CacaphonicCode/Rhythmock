`timescale 1ns/1ps
// Self-checking testbench: tries every input combination and compares with a
// reference written differently from the design. Prints PASS or FAIL.
module tb;
  reg a; wire y;
  integer i, errors, checks;
  inv dut(.a(a), .y(y));
  initial begin
    errors = 0; checks = 0;
    for (i = 0; i < 2; i = i + 1) begin
      a = i[0];
      #1;
      checks = checks + 1;
      if (y !== !a) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at a=%b", a);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
