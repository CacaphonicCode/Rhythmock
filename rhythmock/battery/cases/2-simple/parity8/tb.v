`timescale 1ns/1ps
// Self-checking testbench: tries every input combination and compares with a
// reference written differently from the design. Prints PASS or FAIL.
module tb;
  reg [7:0] d; wire odd; integer k, n;
  integer i, errors, checks;
  parity8 dut(.d(d), .odd(odd));
  initial begin
    errors = 0; checks = 0;
    for (i = 0; i < 256; i = i + 1) begin
      d = i[7:0]; n = 0; for (k = 0; k < 8; k = k + 1) n = n + d[k];
      #1;
      checks = checks + 1;
      if (odd !== (n % 2)) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at d=%b", d);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
