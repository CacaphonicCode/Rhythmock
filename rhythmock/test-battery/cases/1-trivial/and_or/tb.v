`timescale 1ns/1ps
// Self-checking testbench: tries every input combination and compares with a
// reference written differently from the design. Prints PASS or FAIL.
module tb;
  reg a, b, c; wire y;
  integer i, errors, checks;
  and_or dut(.a(a), .b(b), .c(c), .y(y));
  initial begin
    errors = 0; checks = 0;
    for (i = 0; i < 8; i = i + 1) begin
      {a, b, c} = i[2:0];
      #1;
      checks = checks + 1;
      if (y !== ((a + b == 2) || c)) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at a=%b b=%b c=%b", a, b, c);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
