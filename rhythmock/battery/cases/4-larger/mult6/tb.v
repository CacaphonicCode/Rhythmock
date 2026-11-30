`timescale 1ns/1ps
// Self-checking testbench: tries every input combination and compares with a
// reference written differently from the design. Prints PASS or FAIL.
module tb;
  reg [5:0] a, b; wire [11:0] p; integer k, m;
  integer i, errors, checks;
  mult6 dut(.a(a), .b(b), .p(p));
  initial begin
    errors = 0; checks = 0;
    for (i = 0; i < 4096; i = i + 1) begin
      {a, b} = i[11:0]; m = 0; for (k = 0; k < 6; k = k + 1) if (b[k]) m = m + (a << k);
      #1;
      checks = checks + 1;
      if (p !== m) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at a=%d b=%d", a, b);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
