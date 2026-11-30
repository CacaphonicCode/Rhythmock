`timescale 1ns/1ps
// Self-checking testbench: tries every input combination and compares with a
// reference written differently from the design. Prints PASS or FAIL.
module tb;
  reg [3:0] a, b; reg [1:0] op; wire [3:0] y; wire zero; reg [3:0] m;
  integer i, errors, checks;
  alu4 dut(.a(a), .b(b), .op(op), .y(y), .zero(zero));
  initial begin
    errors = 0; checks = 0;
    for (i = 0; i < 1024; i = i + 1) begin
      {op, a, b} = i[9:0]; m = op == 0 ? a + b : op == 1 ? a + (~b) + 1 : op == 2 ? a & b : a | b;
      #1;
      checks = checks + 1;
      if ({y, zero} !== {m, m == 0}) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at op=%d a=%d b=%d", op, a, b);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
