`timescale 1ns/1ps
// Self-checking testbench: tries every input combination and compares with a
// reference written differently from the design. Prints PASS or FAIL.
module tb;
  reg [3:0] a, b; wire eq, lt, gt; integer d;
  integer i, errors, checks;
  comparator4 dut(.a(a), .b(b), .eq(eq), .lt(lt), .gt(gt));
  initial begin
    errors = 0; checks = 0;
    for (i = 0; i < 256; i = i + 1) begin
      {a, b} = i[7:0]; d = a - b;
      #1;
      checks = checks + 1;
      if ({eq, lt, gt} !== {d == 0, d < 0, d > 0}) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at a=%d b=%d", a, b);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
