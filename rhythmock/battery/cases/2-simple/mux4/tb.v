`timescale 1ns/1ps
// Self-checking testbench: tries every input combination and compares with a
// reference written differently from the design. Prints PASS or FAIL.
module tb;
  reg [3:0] d; reg [1:0] s; wire y;
  integer i, errors, checks;
  mux4 dut(.d(d), .s(s), .y(y));
  initial begin
    errors = 0; checks = 0;
    for (i = 0; i < 64; i = i + 1) begin
      {s, d} = i[5:0];
      #1;
      checks = checks + 1;
      if (y !== ((d >> s) & 1)) begin
        errors = errors + 1;
        if (errors <= 10) $display("FAIL at d=%b s=%d", d, s);
      end
    end
    if (errors == 0) $display("PASS %0d checks", checks);
    else $display("FAIL %0d of %0d checks", errors, checks);
    $finish;
  end
endmodule
