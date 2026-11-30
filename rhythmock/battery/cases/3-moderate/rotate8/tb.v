`timescale 1ns/1ps
// Self-checking testbench: tries every input combination and compares with a
// reference written differently from the design. Prints PASS or FAIL.
module tb;
  reg [7:0] d; reg [2:0] sh; wire [7:0] y; reg [7:0] m; integer k;
  integer i, errors, checks;
  rotate8 dut(.d(d), .sh(sh), .y(y));
  initial begin
    errors = 0; checks = 0;
    for (i = 0; i < 2048; i = i + 1) begin
      {sh, d} = i[10:0]; m = d; for (k = 0; k < sh; k = k + 1) m = {m[6:0], m[7]};
      #1;
      checks = checks + 1;
      if (y !== m) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at d=%b sh=%d", d, sh);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
