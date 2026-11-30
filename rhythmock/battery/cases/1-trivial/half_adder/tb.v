`timescale 1ns/1ps
// Self-checking testbench: tries every input combination and compares with a
// reference written differently from the design. Prints PASS or FAIL.
module tb;
  reg a, b; wire s, c;
  integer i, errors, checks;
  half_adder dut(.a(a), .b(b), .s(s), .c(c));
  initial begin
    errors = 0; checks = 0;
    for (i = 0; i < 4; i = i + 1) begin
      {a, b} = i[1:0];
      #1;
      checks = checks + 1;
      if ({c, s} !== a + b) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at a=%b b=%b", a, b);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
